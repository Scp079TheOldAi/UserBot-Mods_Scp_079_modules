# meta developer: @nercymods & @Scp079Modules
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/1797464285246.jpg
# meta desc: Speech-to-text via OpenAI & Groq Whisper with multi-key rotation and API model/limit parsing
# requires: openai
# scope: hikka_min 1.6.2
# License: MIT - You can modify this file but must keep author credit

import asyncio
import hashlib
import html
import io
import logging
import os
import re
import shutil
import tempfile
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from hikkatl.errors import (
    ChannelPrivateError,
    ChatGuestSendForbiddenError,
    ChatWriteForbiddenError,
    FloodWaitError,
    SlowModeWaitError,
)
from hikkatl.tl.functions.channels import GetFullChannelRequest
from hikkatl.tl.types import Channel, Message
from openai import (
    APIConnectionError,
    APIStatusError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    RateLimitError,
)

try:
    from .. import loader, utils
    from ..inline.types import InlineCall
except ImportError:
    from hikka import loader, utils
    from hikka.inline.types import InlineCall


logger = logging.getLogger(__name__)

# Centralized default module configuration
DEFAULT_CONFIG: Dict[str, Any] = {
    "api_key": "",               # Up to 10 OpenAI keys (comma/space/newline separated)
    "groq_api_key": "",          # Up to 10 Groq keys (comma/space/newline separated)
    "overflow_mode": "pages",    # pages | split | file | truncate
    "split_delay": 0.8,
    "temperature": 0.2,
    "prompt": "",
    "auto_voice": True,
    "auto_video": True,
    "ignore_outgoing": False,
    "expandable_quote": True,
}

MAX_API_KEYS = 10
MAX_MEMORY_DOWNLOAD_SIZE = 16 * 1024 * 1024
MAX_TELEGRAM_TEXT_LEN = 4096
SAFE_CHUNK_ESCAPED_LEN = 3450
EXPANDABLE_THRESHOLD = 500
MAX_CONCURRENT_JOBS = 3

TRANSCRIPT_CACHE_SIZE = 64
TRANSCRIPT_CACHE_TTL = 600
MODELS_CACHE_TTL = 900
PAGINATION_STATES_MAX = 80
SLOWMODE_CACHE_TTL = 60

DIRECT_API_EXTS = frozenset({
    ".ogg",
    ".mp3",
    ".m4a",
    ".wav",
    ".mpeg",
    ".mpga",
    ".mp4",
    ".webm",
    ".flac",
})

OGG_ALIAS_EXTS = frozenset({".oga", ".ogg"})

CONVERTIBLE_AUDIO_EXTS = frozenset({
    ".opus",
    ".aac",
    ".wma",
    ".amr",
    ".aiff",
    ".caf",
})

VIDEO_EXTS = frozenset({
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
    ".3gp",
    ".m4v",
})

LANG_CODE_RE = re.compile(r"^[a-zA-Z]{2,3}$")
DURATION_TOKEN_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(d|h|ms|m|s)", re.IGNORECASE)
KEY_SPLIT_RE = re.compile(r"[\s,;]+")


class ApiKeyMissingError(Exception):
    """Raised when no API keys are configured for the provider."""


class NoModelsAvailableError(Exception):
    """Raised when the provider API returns zero speech-to-text models."""


class FfmpegMissingError(Exception):
    """Raised when system FFmpeg binary is not found in PATH."""


class AudioConversionError(Exception):
    """Raised when FFmpeg fails to extract or transcode audio."""


@dataclass
class ParsedModelInfo:
    model_id: str
    provider: str  # "openai" | "groq"
    owned_by: str = ""
    created_ts: Optional[int] = None
    active: bool = True
    extra_fields: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderModelsSnapshot:
    provider: str
    models: List[ParsedModelInfo] = field(default_factory=list)
    rate_headers: Dict[str, str] = field(default_factory=dict)
    fetched_at: float = 0.0


def _parse_api_keys(raw: Any) -> List[str]:
    """
    Parses up to MAX_API_KEYS (10) unique API keys from flexible user input:
    'key1,key2', 'key1, key2', 'key1 ,key2', 'key1 key2', newlines, or semicolons.
    """
    if not raw:
        return []
    seen: Set[str] = set()
    keys: List[str] = []
    for part in KEY_SPLIT_RE.split(str(raw).strip()):
        token = part.strip().strip("'\"")
        if token and token not in seen:
            seen.add(token)
            keys.append(token)
            if len(keys) >= MAX_API_KEYS:
                break
    return keys


def _is_stt_model(model_id: str) -> bool:
    """Filters speech-to-text models from /v1/models response."""
    mid = (model_id or "").lower()
    if "tts" in mid or "realtime" in mid or "audio-preview" in mid:
        return False
    return ("whisper" in mid) or ("transcribe" in mid)


def _parse_duration_to_seconds(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None

    try:
        return float(s)
    except ValueError:
        pass

    matches = DURATION_TOKEN_RE.findall(s)
    if not matches:
        return None

    total = 0.0
    for val_str, unit in matches:
        val = float(val_str)
        u = unit.lower()
        if u == "d":
            total += val * 86400.0
        elif u == "h":
            total += val * 3600.0
        elif u == "m":
            total += val * 60.0
        elif u == "s":
            total += val
        elif u == "ms":
            total += val / 1000.0
    return total


def _format_seconds_human(seconds: float, *, is_ru: bool) -> str:
    if seconds < 0:
        seconds = 0.0
    hours = seconds / 3600.0
    minutes = seconds / 60.0

    if is_ru:
        if hours >= 1.0:
            return f"{hours:.2f} ч ({minutes:.1f} мин / {int(round(seconds))} сек)"
        if minutes >= 1.0:
            return f"{minutes:.1f} мин ({int(round(seconds))} сек)"
        return f"{seconds:.1f} сек"

    if hours >= 1.0:
        return f"{hours:.2f} h ({minutes:.1f} min / {int(round(seconds))} s)"
    if minutes >= 1.0:
        return f"{minutes:.1f} min ({int(round(seconds))} s)"
    return f"{seconds:.1f} s"


def _split_text_for_telegram(raw_text: str, max_escaped_len: int = SAFE_CHUNK_ESCAPED_LEN) -> List[str]:
    text = (raw_text or "").strip()
    if not text:
        return []

    if len(html.escape(text)) <= max_escaped_len:
        return [text]

    chunks: List[str] = []
    pos = 0
    total = len(text)

    while pos < total:
        remaining = text[pos:]
        if len(html.escape(remaining)) <= max_escaped_len:
            chunks.append(remaining.strip())
            break

        lo = 1
        hi = min(total - pos, max_escaped_len)
        best = 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if len(html.escape(text[pos : pos + mid])) <= max_escaped_len:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1

        candidate = text[pos : pos + best]
        min_snap = max(1, int(best * 0.45))
        split_at = best

        for sep in ("\n\n", "\n", ". ", "! ", "? ", "; ", ", ", " "):
            idx = candidate.rfind(sep)
            if idx >= min_snap:
                split_at = idx + (1 if sep in (". ", "! ", "? ", "; ", ", ") else len(sep))
                break

        piece = text[pos : pos + split_at].strip()
        if piece:
            chunks.append(piece)
        pos += split_at
        while pos < total and text[pos] in (" ", "\n", "\r"):
            pos += 1

    return chunks or [text[:max_escaped_len]]


@loader.tds
class WhisperMod(loader.Module):
    """Module for speech recognition using OpenAI Whisper and Groq APIs."""

    strings = {
        "name": "WhisperMod",
        "_cls_doc": "Module for speech recognition using OpenAI Whisper and Groq APIs",
        "_cfg_api_key": "OpenAI API keys (up to 10, separated by comma/space/newline).",
        "_cfg_groq_api_key": "Groq API keys (up to 10, separated by comma/space/newline).",
        "_cfg_overflow_mode": "Overflow mode: pages | split | file | truncate.",
        "_cfg_split_delay": "Min delay (sec) between parts in split mode (auto-adjusted for slowmode).",
        "_cfg_temperature": "Sampling temperature (0.0–1.0).",
        "_cfg_prompt": "Optional prompt / vocabulary hint.",
        "_cfg_auto_voice": "Auto-transcribe voice messages in enabled chats.",
        "_cfg_auto_video": "Auto-transcribe video notes in enabled chats.",
        "_cfg_ignore_outgoing": "Skip outgoing voice/video notes in auto mode.",
        "_cfg_expandable_quote": "Collapse transcripts >500 chars into an expandable quote.",
        "audio_not_found": "⚠️ Reply to a voice message, video note, or audio/video file.",
        "recognized": "🎙 <b>{provider} · {model}</b>\n{transcription}",
        "recognized_part": "🎙 <b>{provider} · {model}</b> [<code>{part}/{total}</code>]\n{transcription}",
        "recognized_file_caption": "🎙 <b>{provider} · {model}</b> — <code>transcript.txt</code>",
        "recognized_truncated_suffix": "\n\n<i>… [truncated]</i>",
        "empty_result": "🔇 Empty transcript.",
        "error": "❌ <b>Transcription failed:</b>",
        "recognition": "🧠 Transcribing (<i>{provider} · {model}</i>)...",
        "converting": "⚙️ Converting audio...",
        "downloading": "⬇️ Downloading media...",
        "fetching_models": "🔄 Fetching models from API...",
        "no_models_in_api": "❌ {provider} returned no STT models.",
        "autowhisper_enabled": "✅ Auto-transcription ON (<i>{provider}</i>)\n\n{limits_block}",
        "autowhisper_disabled": "🛑 Auto-transcription OFF.",
        "no_api": "⚠️ Set <code>{key_name}</code> in <code>{prefix}cfg WhisperMod</code> (up to 10 keys).",
        "no_any_api": "⚠️ Set <code>api_key</code> or <code>groq_api_key</code> in <code>{prefix}cfg WhisperMod</code>.",
        "invalid_key": "❌ Invalid {provider} API key(s).",
        "rate_limited": "⏳ {provider} rate limit hit on all keys.",
        "api_conn_error": "🌐 {provider} API connection error.",
        "api_status_error": "❌ <b>{provider} HTTP {status}:</b>\n<code>{detail}</code>",
        "ffmpeg_missing": "❌ <code>ffmpeg</code> not found in <code>PATH</code>.",
        "conversion_error": "❌ <b>FFmpeg error:</b>\n<code>{detail}</code>",
        "session_expired": "⌛ Session expired. Run command again.",
        "models_title": "🎛 <b>{provider} STT models</b>",
        "models_selected_banner": "✅ Active: <code>{model}</code>",
        "models_count_line": "▪ Models: <code>{count}</code> | Keys: <code>{keys_count}</code>",
        "models_none_found": "<i>No STT models returned by {provider}.</i>",
        "models_fetch_error": "❌ <b>{provider} models error:</b>\n<code>{error}</code>",
        "model_unknown_arg": "⚠️ <code>{model}</code> not found in {provider} API.",
        "btn_refresh_models": "🔄 Refresh",
        "btn_file": "📁 .txt",
        "btn_close": "✖️ Close",
        "file_sent": "Sent transcript.txt",
        "model_selected_toast": "Set: {model}",
        "lim_header": "📊 <b>API limits</b> (<code>{model}</code>)",
        "lim_owner": "▪ Owner: <code>{owner}</code>{released}",
        "lim_api_field": "▪ {key}: <code>{val}</code>",
        "lim_audio_quota": "▪ Audio quota: <code>{val}</code>",
        "lim_audio_reset": "▪ Audio reset: <code>{val}</code>",
        "lim_req_quota": "▪ Requests: <code>{val}</code>",
        "lim_req_reset": "▪ Requests reset: <code>{val}</code>",
        "lim_tok_quota": "▪ Tokens: <code>{val}</code>",
        "lim_tok_reset": "▪ Tokens reset: <code>{val}</code>",
        "lim_raw_header": "▪ {header}: <code>{val}</code>",
        "lim_no_headers_yet": "<i>No x-ratelimit-* headers cached yet.</i>",
        "groq_instructions": (
            "🔑 <b>Groq API setup</b>\n\n"
            "1. Sign in at <a href='https://console.groq.com/home'>console.groq.com</a>\n"
            "2. Create a key in <a href='https://console.groq.com/keys'>API Keys</a>\n"
            "3. Set <code>groq_api_key</code> via <code>{prefix}cfg WhisperMod</code> (up to 10 keys: <code>key1, key2</code>)\n"
            "4. Run <code>{prefix}wmodels</code> to pick a model and check limits\n\n"
            "<b>Status</b>\n"
            "▪ OpenAI: <code>{openai_keys}</code> keys · <code>{openai_model}</code>\n"
            "▪ Groq: <code>{groq_keys}</code> keys · <code>{groq_model}</code>\n"
            "▪ FFmpeg: {ffmpeg_state}\n"
            "▪ Overflow: <code>{overflow_mode}</code>"
        ),
        "state_available": "✅ ok",
        "state_missing": "❌ missing",
        "state_auto": "auto",
    }

    strings_ru = {
        "name": "WhisperMod",
        "_cls_doc": "Транскрибация через OpenAI и Groq Whisper.",
        "_cfg_api_key": "Ключи OpenAI API (до 10 шт., через запятую/пробел/перенос).",
        "_cfg_groq_api_key": "Ключи Groq API (до 10 шт., через запятую/пробел/перенос).",
        "_cfg_overflow_mode": "Режим длинного текста: pages | split | file | truncate.",
        "_cfg_split_delay": "Мин. задержка (сек) между частями в split (учитывает slowmode).",
        "_cfg_temperature": "Температура сэмплирования (0.0–1.0).",
        "_cfg_prompt": "Опциональная подсказка контекста / терминов.",
        "_cfg_auto_voice": "Автораспознавание голосовых в включённых чатах.",
        "_cfg_auto_video": "Автораспознавание кружков в включённых чатах.",
        "_cfg_ignore_outgoing": "Игнорировать свои голосовые и кружки в авторежиме.",
        "_cfg_expandable_quote": "Сворачивать текст >500 символов в expandable-цитату.",
        "audio_not_found": "⚠️ Ответь на голосовое, кружок или аудио/видеофайл.",
        "recognized": "🎙 <b>{provider} · {model}</b>\n{transcription}",
        "recognized_part": "🎙 <b>{provider} · {model}</b> [<code>{part}/{total}</code>]\n{transcription}",
        "recognized_file_caption": "🎙 <b>{provider} · {model}</b> — <code>transcript.txt</code>",
        "recognized_truncated_suffix": "\n\n<i>… [обрезано]</i>",
        "empty_result": "🔇 Пустой результат.",
        "error": "❌ <b>Ошибка транскрибации:</b>",
        "recognition": "🧠 Распознавание (<i>{provider} · {model}</i>)...",
        "converting": "⚙️ Конвертация аудио...",
        "downloading": "⬇️ Скачивание...",
        "fetching_models": "🔄 Запрос моделей из API...",
        "no_models_in_api": "❌ {provider} не вернул STT-модели.",
        "autowhisper_enabled": "✅ Автораспознавание включено (<i>{provider}</i>)\n\n{limits_block}",
        "autowhisper_disabled": "🛑 Автораспознавание выключено.",
        "no_api": "⚠️ Укажи <code>{key_name}</code> в <code>{prefix}cfg WhisperMod</code> (до 10 ключей).",
        "no_any_api": "⚠️ Укажи <code>api_key</code> или <code>groq_api_key</code> в <code>{prefix}cfg WhisperMod</code>.",
        "invalid_key": "❌ Неверный API-ключ(и) {provider}.",
        "rate_limited": "⏳ Лимит {provider} исчерпан на всех ключах.",
        "api_conn_error": "🌐 Ошибка соединения с {provider} API.",
        "api_status_error": "❌ <b>{provider} HTTP {status}:</b>\n<code>{detail}</code>",
        "ffmpeg_missing": "❌ <code>ffmpeg</code> не найден в <code>PATH</code>.",
        "conversion_error": "❌ <b>Ошибка FFmpeg:</b>\n<code>{detail}</code>",
        "session_expired": "⌛ Сессия устарела. Вызови команду заново.",
        "models_title": "🎛 <b>Модели STT · {provider}</b>",
        "models_selected_banner": "✅ Активная: <code>{model}</code>",
        "models_count_line": "▪ Моделей: <code>{count}</code> | Ключей: <code>{keys_count}</code>",
        "models_none_found": "<i>{provider} не вернул STT-моделей.</i>",
        "models_fetch_error": "❌ <b>Ошибка получения моделей {provider}:</b>\n<code>{error}</code>",
        "model_unknown_arg": "⚠️ Модель <code>{model}</code> не найдена в API {provider}.",
        "btn_refresh_models": "🔄 Обновить",
        "btn_file": "📁 .txt",
        "btn_close": "✖️ Закрыть",
        "file_sent": "Отправлен transcript.txt",
        "model_selected_toast": "Выбрана: {model}",
        "lim_header": "📊 <b>Лимиты API</b> (<code>{model}</code>)",
        "lim_owner": "▪ Владелец: <code>{owner}</code>{released}",
        "lim_api_field": "▪ {key}: <code>{val}</code>",
        "lim_audio_quota": "▪ Аудио-квота: <code>{val}</code>",
        "lim_audio_reset": "▪ Сброс аудио: <code>{val}</code>",
        "lim_req_quota": "▪ Запросы: <code>{val}</code>",
        "lim_req_reset": "▪ Сброс запросов: <code>{val}</code>",
        "lim_tok_quota": "▪ Токены: <code>{val}</code>",
        "lim_tok_reset": "▪ Сброс токенов: <code>{val}</code>",
        "lim_raw_header": "▪ {header}: <code>{val}</code>",
        "lim_no_headers_yet": "<i>Заголовков x-ratelimit-* пока нет (появятся после первого запроса).</i>",
        "groq_instructions": (
            "🔑 <b>Настройка Groq API</b>\n\n"
            "1. Войди на <a href='https://console.groq.com/home'>console.groq.com</a>\n"
            "2. Создай ключ в <a href='https://console.groq.com/keys'>API Keys</a>\n"
            "3. Укажи <code>groq_api_key</code> в <code>{prefix}cfg WhisperMod</code> (до 10 ключей: <code>ключ1, ключ2</code>)\n"
            "4. Вызови <code>{prefix}wmodels</code> для выбора модели и просмотра лимитов\n\n"
            "<b>Статус</b>\n"
            "▪ OpenAI: <code>{openai_keys}</code> кл. · <code>{openai_model}</code>\n"
            "▪ Groq: <code>{groq_keys}</code> кл. · <code>{groq_model}</code>\n"
            "▪ FFmpeg: {ffmpeg_state}\n"
            "▪ Переполнение: <code>{overflow_mode}</code>"
        ),
        "state_available": "✅ есть",
        "state_missing": "❌ нет",
        "state_auto": "авто",
    }

    strings_uk = strings_ru

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "api_key",
                DEFAULT_CONFIG["api_key"],
                lambda: self.strings("_cfg_api_key"),
                validator=loader.validators.Hidden(),
            ),
            loader.ConfigValue(
                "groq_api_key",
                DEFAULT_CONFIG["groq_api_key"],
                lambda: self.strings("_cfg_groq_api_key"),
                validator=loader.validators.Hidden(),
            ),
            loader.ConfigValue(
                "overflow_mode",
                DEFAULT_CONFIG["overflow_mode"],
                lambda: self.strings("_cfg_overflow_mode"),
                validator=loader.validators.Choice(["pages", "split", "file", "truncate"]),
            ),
            loader.ConfigValue(
                "split_delay",
                DEFAULT_CONFIG["split_delay"],
                lambda: self.strings("_cfg_split_delay"),
                validator=loader.validators.Float(minimum=0.0, maximum=30.0),
            ),
            loader.ConfigValue(
                "temperature",
                DEFAULT_CONFIG["temperature"],
                lambda: self.strings("_cfg_temperature"),
                validator=loader.validators.Float(minimum=0.0, maximum=1.0),
            ),
            loader.ConfigValue(
                "prompt",
                DEFAULT_CONFIG["prompt"],
                lambda: self.strings("_cfg_prompt"),
                validator=loader.validators.String(),
            ),
            loader.ConfigValue(
                "auto_voice",
                DEFAULT_CONFIG["auto_voice"],
                lambda: self.strings("_cfg_auto_voice"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "auto_video",
                DEFAULT_CONFIG["auto_video"],
                lambda: self.strings("_cfg_auto_video"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "ignore_outgoing",
                DEFAULT_CONFIG["ignore_outgoing"],
                lambda: self.strings("_cfg_ignore_outgoing"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "expandable_quote",
                DEFAULT_CONFIG["expandable_quote"],
                lambda: self.strings("_cfg_expandable_quote"),
                validator=loader.validators.Boolean(),
            ),
        )
        self._clients: Dict[Tuple[str, str], AsyncOpenAI] = {}
        self._client_lock = asyncio.Lock()
        self._key_index: Dict[str, int] = {"openai": 0, "groq": 0}
        self._active_tasks: Set[Tuple[int, int]] = set()
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENT_JOBS)

        self._transcript_cache: "OrderedDict[str, Tuple[float, str]]" = OrderedDict()
        self._models_cache: Dict[str, ProviderModelsSnapshot] = {}
        self._live_rate_headers: Dict[str, Dict[str, str]] = {"openai": {}, "groq": {}}
        self._page_states: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._slowmode_cache: Dict[int, Tuple[float, int]] = {}

    async def client_ready(self, client, db):
        self._client = client
        self._db = db
        saved_limits = self.get("rate_limits", {})
        if isinstance(saved_limits, dict):
            for p in ("openai", "groq"):
                if isinstance(saved_limits.get(p), dict):
                    self._live_rate_headers[p] = dict(saved_limits[p])
        asyncio.create_task(self._prewarm_models())

    async def _prewarm_models(self):
        for prov in ("openai", "groq"):
            try:
                if self._get_api_keys(prov):
                    await self._fetch_provider_models(prov, force_refresh=False)
            except Exception:
                logger.debug("Background model prewarm skipped for %s", prov)

    async def on_unload(self):
        async with self._client_lock:
            for client in self._clients.values():
                try:
                    await client.close()
                except Exception:
                    pass
            self._clients.clear()
        self._active_tasks.clear()
        self._transcript_cache.clear()
        self._models_cache.clear()
        self._page_states.clear()
        self._slowmode_cache.clear()

    # ─── Multi-Key Pool (up to 10 keys) & Model DB Helpers ──

    def _get_api_keys(self, provider_key: str) -> List[str]:
        cfg_key = "groq_api_key" if provider_key == "groq" else "api_key"
        return _parse_api_keys(self.config[cfg_key])

    def _get_stored_model(self, provider_key: str) -> str:
        val = self.get(f"selected_model_{provider_key}", "")
        return str(val or "").strip()

    def _set_stored_model(self, provider_key: str, model_id: str):
        self.set(f"selected_model_{provider_key}", (model_id or "").strip())

    def _save_rate_headers(self, provider_key: str, headers: Dict[str, str]):
        if not headers:
            return
        merged = dict(self._live_rate_headers.get(provider_key, {}))
        merged.update(headers)
        self._live_rate_headers[provider_key] = merged
        try:
            self.set("rate_limits", self._live_rate_headers)
        except Exception:
            pass

    async def _get_client_for_key(self, provider_key: str, api_key: str) -> AsyncOpenAI:
        base_url = "https://api.groq.com/openai/v1" if provider_key == "groq" else None
        cache_key = (provider_key, api_key)
        async with self._client_lock:
            active_set = set(self._get_api_keys(provider_key))
            stale = [k for k in self._clients if k[0] == provider_key and k[1] not in active_set]
            for k in stale:
                old = self._clients.pop(k)
                try:
                    await old.close()
                except Exception:
                    pass

            client = self._clients.get(cache_key)
            if client is None:
                client = AsyncOpenAI(
                    api_key=api_key,
                    base_url=base_url,
                    timeout=60.0,
                    max_retries=2,
                )
                self._clients[cache_key] = client
        return client

    def _ordered_keys(self, provider_key: str) -> List[Tuple[int, str]]:
        keys = self._get_api_keys(provider_key)
        if not keys:
            key_name = "groq_api_key" if provider_key == "groq" else "api_key"
            raise ApiKeyMissingError(key_name)
        start = self._key_index.get(provider_key, 0) % len(keys)
        return [((start + i) % len(keys), keys[(start + i) % len(keys)]) for i in range(len(keys))]

    async def _resolve_active_model(self, provider_key: str) -> str:
        stored = self._get_stored_model(provider_key)
        if stored:
            return stored

        snap = await self._fetch_provider_models(provider_key, force_refresh=False)
        if not snap.models:
            prov_title = "Groq" if provider_key == "groq" else "OpenAI"
            raise NoModelsAvailableError(prov_title)

        chosen = snap.models[0].model_id
        self._set_stored_model(provider_key, chosen)
        return chosen

    @staticmethod
    def _extract_ratelimit_headers(headers: Any) -> Dict[str, str]:
        extracted: Dict[str, str] = {}
        if not headers:
            return extracted
        try:
            for k, v in headers.items():
                kl = str(k).lower()
                if kl.startswith("x-ratelimit-"):
                    extracted[kl] = str(v)
        except Exception:
            pass
        return extracted

    @staticmethod
    def _parse_model_object(item: Any, provider_key: str) -> ParsedModelInfo:
        mid = str(getattr(item, "id", "") or "").strip()
        extra: Dict[str, Any] = {}

        raw_extra = getattr(item, "model_extra", None)
        if isinstance(raw_extra, dict):
            extra.update(raw_extra)

        if hasattr(item, "model_dump"):
            try:
                dumped = item.model_dump()
                if isinstance(dumped, dict):
                    for k, v in dumped.items():
                        if k not in ("id", "object", "owned_by", "created") and v is not None:
                            extra[k] = v
            except Exception:
                pass

        active = bool(extra.pop("active", getattr(item, "active", True)))
        return ParsedModelInfo(
            model_id=mid,
            provider=provider_key,
            owned_by=str(getattr(item, "owned_by", "") or ""),
            created_ts=getattr(item, "created", None),
            active=active,
            extra_fields=extra,
        )

    async def _fetch_provider_models(
        self,
        provider_key: str,
        *,
        force_refresh: bool = False,
    ) -> ProviderModelsSnapshot:
        now = time.monotonic()
        cached = self._models_cache.get(provider_key)
        if (
            not force_refresh
            and cached is not None
            and (now - cached.fetched_at) < MODELS_CACHE_TTL
        ):
            return cached

        ordered = self._ordered_keys(provider_key)
        last_exc: Optional[Exception] = None
        page = None
        rate_headers: Dict[str, str] = {}

        for key_idx, api_key in ordered:
            try:
                client = await self._get_client_for_key(provider_key, api_key)
                try:
                    raw_resp = await client.models.with_raw_response.list()
                    rate_headers = self._extract_ratelimit_headers(raw_resp.headers)
                    page = raw_resp.parse()
                except (AttributeError, TypeError):
                    page = await client.models.list()
                self._key_index[provider_key] = key_idx
                break
            except (AuthenticationError, RateLimitError) as exc:
                last_exc = exc
                continue

        if page is None:
            if last_exc:
                raise last_exc
            raise RuntimeError("No API response")

        if rate_headers:
            self._save_rate_headers(provider_key, rate_headers)

        parsed_list: List[ParsedModelInfo] = []
        for item in getattr(page, "data", None) or []:
            mid = str(getattr(item, "id", "") or "").strip()
            if not mid or not _is_stt_model(mid):
                continue
            info = self._parse_model_object(item, provider_key)
            if info.active:
                parsed_list.append(info)

        parsed_list.sort(key=lambda m: m.model_id.lower())

        cur_stored = self._get_stored_model(provider_key)
        if parsed_list and (not cur_stored or all(m.model_id != cur_stored for m in parsed_list)):
            self._set_stored_model(provider_key, parsed_list[0].model_id)

        snap = ProviderModelsSnapshot(
            provider=provider_key,
            models=parsed_list,
            rate_headers=self._live_rate_headers.get(provider_key, {}),
            fetched_at=now,
        )
        self._models_cache[provider_key] = snap
        return snap

    async def _fetch_single_model_details(
        self,
        provider_key: str,
        model_id: str,
    ) -> Optional[ParsedModelInfo]:
        try:
            for key_idx, api_key in self._ordered_keys(provider_key):
                try:
                    client = await self._get_client_for_key(provider_key, api_key)
                    try:
                        raw_resp = await client.models.with_raw_response.retrieve(model_id)
                        headers = self._extract_ratelimit_headers(raw_resp.headers)
                        if headers:
                            self._save_rate_headers(provider_key, headers)
                        obj = raw_resp.parse()
                    except (AttributeError, TypeError):
                        obj = await client.models.retrieve(model_id)
                    self._key_index[provider_key] = key_idx
                    info = self._parse_model_object(obj, provider_key)
                    snap = self._models_cache.get(provider_key)
                    if snap:
                        for idx, existing in enumerate(snap.models):
                            if existing.model_id == model_id:
                                snap.models[idx] = info
                                break
                        snap.rate_headers = self._live_rate_headers.get(provider_key, {})
                    return info
                except (AuthenticationError, RateLimitError):
                    continue
        except Exception:
            logger.debug("Single model retrieve skipped for %s/%s", provider_key, model_id)
        return None

    # ─── Dynamic API Metadata & Rate-Limit Formatter ────────

    def _is_ru_locale(self) -> bool:
        try:
            lang = str(self._db.get("hikka.translations", "lang", "en")).lower()
            return lang.startswith(("ru", "uk"))
        except Exception:
            return True

    def _format_model_limits_block(
        self,
        provider_key: str,
        model_id: str,
        meta: Optional[ParsedModelInfo] = None,
        live_headers: Optional[Dict[str, str]] = None,
    ) -> str:
        is_ru = self._is_ru_locale()
        headers = dict(self._live_rate_headers.get(provider_key, {}))
        if live_headers:
            headers.update(live_headers)

        lines = [self.strings("lim_header").format(model=html.escape(model_id))]

        if meta:
            owner = meta.owned_by or ("Groq" if provider_key == "groq" else "OpenAI")
            released_str = ""
            if meta.created_ts:
                try:
                    dt_s = datetime.fromtimestamp(meta.created_ts, tz=timezone.utc).strftime("%Y-%m-%d")
                    released_str = f" · <code>{dt_s}</code>"
                except Exception:
                    pass
            lines.append(
                self.strings("lim_owner").format(
                    owner=html.escape(owner),
                    released=released_str,
                )
            )

            for k, v in meta.extra_fields.items():
                if v is None or v == "" or v == [] or v == {}:
                    continue
                val_str = f"{v:,}" if isinstance(v, int) and not isinstance(v, bool) else str(v)
                lines.append(
                    self.strings("lim_api_field").format(
                        key=html.escape(str(k)),
                        val=html.escape(val_str),
                    )
                )

        if not headers:
            lines.append(self.strings("lim_no_headers_yet"))
            return "\n".join(lines)

        consumed: Set[str] = set()

        lim_aud = headers.get("x-ratelimit-limit-audio-seconds")
        rem_aud = headers.get("x-ratelimit-remaining-audio-seconds")
        rst_aud = headers.get("x-ratelimit-reset-audio-seconds")
        if lim_aud or rem_aud:
            consumed.update({
                "x-ratelimit-limit-audio-seconds",
                "x-ratelimit-remaining-audio-seconds",
            })
            lim_sec = _parse_duration_to_seconds(lim_aud)
            rem_sec = _parse_duration_to_seconds(rem_aud)
            if lim_sec is not None and rem_sec is not None:
                val = (
                    f"{_format_seconds_human(rem_sec, is_ru=is_ru)} / "
                    f"{_format_seconds_human(lim_sec, is_ru=is_ru)}"
                )
            elif lim_sec is not None:
                val = _format_seconds_human(lim_sec, is_ru=is_ru)
            elif rem_sec is not None:
                val = _format_seconds_human(rem_sec, is_ru=is_ru)
            else:
                val = f"{rem_aud or '?'} / {lim_aud or '?'}"
            lines.append(self.strings("lim_audio_quota").format(val=html.escape(val)))

        if rst_aud:
            consumed.add("x-ratelimit-reset-audio-seconds")
            rst_sec = _parse_duration_to_seconds(rst_aud)
            rst_val = _format_seconds_human(rst_sec, is_ru=is_ru) if rst_sec is not None else rst_aud
            lines.append(self.strings("lim_audio_reset").format(val=html.escape(rst_val)))

        lim_req = headers.get("x-ratelimit-limit-requests")
        rem_req = headers.get("x-ratelimit-remaining-requests")
        rst_req = headers.get("x-ratelimit-reset-requests")
        if lim_req or rem_req:
            consumed.update({
                "x-ratelimit-limit-requests",
                "x-ratelimit-remaining-requests",
            })
            val = f"{rem_req} / {lim_req}" if (rem_req and lim_req) else (lim_req or rem_req or "")
            lines.append(self.strings("lim_req_quota").format(val=html.escape(val)))

        if rst_req:
            consumed.add("x-ratelimit-reset-requests")
            rst_sec = _parse_duration_to_seconds(rst_req)
            rst_val = _format_seconds_human(rst_sec, is_ru=is_ru) if rst_sec is not None else rst_req
            lines.append(self.strings("lim_req_reset").format(val=html.escape(rst_val)))

        lim_tok = headers.get("x-ratelimit-limit-tokens")
        rem_tok = headers.get("x-ratelimit-remaining-tokens")
        rst_tok = headers.get("x-ratelimit-reset-tokens")
        if lim_tok or rem_tok:
            consumed.update({
                "x-ratelimit-limit-tokens",
                "x-ratelimit-remaining-tokens",
            })
            val = f"{rem_tok} / {lim_tok}" if (rem_tok and lim_tok) else (lim_tok or rem_tok or "")
            lines.append(self.strings("lim_tok_quota").format(val=html.escape(val)))

        if rst_tok:
            consumed.add("x-ratelimit-reset-tokens")
            rst_sec = _parse_duration_to_seconds(rst_tok)
            rst_val = _format_seconds_human(rst_sec, is_ru=is_ru) if rst_sec is not None else rst_tok
            lines.append(self.strings("lim_tok_reset").format(val=html.escape(rst_val)))

        for hk in sorted(headers.keys()):
            if hk in consumed:
                continue
            hv = headers[hk]
            if "second" in hk or "reset" in hk or "duration" in hk:
                parsed_s = _parse_duration_to_seconds(hv)
                if parsed_s is not None:
                    hv = _format_seconds_human(parsed_s, is_ru=is_ru)
            lines.append(
                self.strings("lim_raw_header").format(
                    header=html.escape(hk),
                    val=html.escape(hv),
                )
            )

        return "\n".join(lines)

    # ─── Caches & Pagination Store ──────────────────────────

    def _cache_get_transcript(self, key: str) -> Optional[str]:
        if not key:
            return None
        entry = self._transcript_cache.get(key)
        if not entry:
            return None
        ts, text = entry
        if time.monotonic() - ts > TRANSCRIPT_CACHE_TTL:
            self._transcript_cache.pop(key, None)
            return None
        self._transcript_cache.move_to_end(key)
        return text

    def _cache_put_transcript(self, key: str, text: str):
        if not key or not text:
            return
        self._transcript_cache[key] = (time.monotonic(), text)
        self._transcript_cache.move_to_end(key)
        while len(self._transcript_cache) > TRANSCRIPT_CACHE_SIZE:
            self._transcript_cache.popitem(last=False)

    def _page_state_put(self, data: Dict[str, Any]) -> str:
        skey = hashlib.md5(f"{time.time_ns()}:{len(self._page_states)}".encode()).hexdigest()[:12]
        self._page_states[skey] = data
        self._page_states.move_to_end(skey)
        while len(self._page_states) > PAGINATION_STATES_MAX:
            self._page_states.popitem(last=False)
        return skey

    def _page_state_get(self, skey: str) -> Optional[Dict[str, Any]]:
        st = self._page_states.get(skey)
        if st is not None:
            self._page_states.move_to_end(skey)
        return st

    async def _get_chat_slowmode(self, chat_id: int) -> int:
        now = time.monotonic()
        cached = self._slowmode_cache.get(chat_id)
        if cached and (now - cached[0]) < SLOWMODE_CACHE_TTL:
            return cached[1]

        seconds = 0
        try:
            entity = await self.client.get_entity(chat_id)
            if isinstance(entity, Channel) and getattr(entity, "megagroup", False):
                full = await self.client(GetFullChannelRequest(entity))
                seconds = int(getattr(full.full_chat, "slowmode_seconds", 0) or 0)
        except Exception:
            seconds = 0

        self._slowmode_cache[chat_id] = (now, seconds)
        return seconds

    @staticmethod
    def _unwrap_message(msg_or_list) -> Optional[Message]:
        if isinstance(msg_or_list, list):
            return msg_or_list[0] if msg_or_list else None
        return msg_or_list

    @staticmethod
    def _inspect_media(message: Optional[Message]) -> Tuple[bool, bool, int, str, str]:
        if not message or getattr(message, "photo", None):
            return False, False, 0, "", ""

        file_obj = getattr(message, "file", None)
        file_size = int(getattr(file_obj, "size", 0) or 0)
        raw_ext = str(getattr(file_obj, "ext", "") or "").lower()
        doc = getattr(message, "document", None)
        unique_id = str(getattr(doc, "id", "") or f"{message.chat_id}:{message.id}")

        if getattr(message, "voice", None):
            return True, False, file_size, ".ogg", unique_id

        if getattr(message, "audio", None):
            ext = ".ogg" if raw_ext in OGG_ALIAS_EXTS else (raw_ext or ".mp3")
            return True, False, file_size, ext, unique_id

        if getattr(message, "video_note", None) or getattr(message, "video", None):
            return True, True, file_size, raw_ext or ".mp4", unique_id

        if not doc:
            return False, False, 0, "", ""

        mime = str(getattr(doc, "mime_type", "") or "").lower()
        if mime.startswith("audio/"):
            ext = ".ogg" if raw_ext in OGG_ALIAS_EXTS else (raw_ext or ".mp3")
            return True, False, file_size, ext, unique_id
        if mime.startswith("video/"):
            return True, True, file_size, raw_ext or ".mp4", unique_id

        if raw_ext in OGG_ALIAS_EXTS:
            return True, False, file_size, ".ogg", unique_id
        if raw_ext in DIRECT_API_EXTS or raw_ext in CONVERTIBLE_AUDIO_EXTS:
            return True, False, file_size, raw_ext, unique_id
        if raw_ext in VIDEO_EXTS:
            return True, True, file_size, raw_ext, unique_id

        return False, False, 0, "", ""

    def _disable_chat_auto_modes(self, chat_id: str):
        for key in ("autowhspr", "gautowhspr", "gautowhisper"):
            state = self.get(key, {})
            if isinstance(state, dict) and chat_id in state:
                state.pop(chat_id, None)
                self.set(key, state)

    def _toggle_auto_mode(
        self,
        setting_name: str,
        opposite_setting_name: str,
        chat_id: str,
    ) -> bool:
        current_state = self.get(setting_name, {})
        if not isinstance(current_state, dict):
            current_state = {}

        enabled = not bool(current_state.get(chat_id, False))
        if enabled:
            current_state[chat_id] = True
            opposite_state = self.get(opposite_setting_name, {})
            if isinstance(opposite_state, dict) and chat_id in opposite_state:
                opposite_state.pop(chat_id, None)
                self.set(opposite_setting_name, opposite_state)
        else:
            current_state.pop(chat_id, None)

        self.set(setting_name, current_state)
        return enabled

    def _should_auto_transcribe(self, message: Message) -> bool:
        if self.config["ignore_outgoing"] and getattr(message, "out", False):
            return False
        if (
            getattr(message, "gif", False)
            or getattr(message, "sticker", False)
            or getattr(message, "photo", False)
        ):
            return False

        is_voice = bool(getattr(message, "voice", False))
        is_video_note = bool(getattr(message, "video_note", False))
        return (is_voice and self.config["auto_voice"]) or (
            is_video_note and self.config["auto_video"]
        )

    @staticmethod
    def _resolve_language(override_arg: str = "") -> Optional[str]:
        cand = (override_arg or "").strip()
        if cand and LANG_CODE_RE.fullmatch(cand):
            return cand.lower()
        return None

    # ─── FFmpeg Audio Extraction ────────────────────────────

    @staticmethod
    async def _transcode_to_mono_mp3(input_path: str, output_path: str):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise FfmpegMissingError()

        process = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            input_path,
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "48k",
            output_path,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()

        if process.returncode != 0:
            detail = (
                stderr.decode("utf-8", errors="replace").strip()[-600:]
                if stderr
                else "Unknown FFmpeg exit code"
            )
            raise AudioConversionError(detail)

        if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
            raise AudioConversionError("Empty output stream (media may have no audio track)")

    # ─── API Transcription Call with Key Rotation ───────────

    async def _call_whisper_api(
        self,
        provider_key: str,
        model: str,
        file_payload: Any,
        language: Optional[str],
    ) -> str:
        try:
            temperature = float(self.config["temperature"])
        except (TypeError, ValueError):
            temperature = 0.2
        temperature = max(0.0, min(1.0, temperature))

        prompt = (self.config["prompt"] or "").strip() or None
        kwargs: Dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "temperature": temperature,
        }
        if language:
            kwargs["language"] = language

        ordered = self._ordered_keys(provider_key)
        last_exc: Optional[Exception] = None

        for key_idx, api_key in ordered:
            client = await self._get_client_for_key(provider_key, api_key)

            if isinstance(file_payload, tuple):
                send_file: Any = file_payload
            else:
                file_payload.seek(0)
                send_file = file_payload

            try:
                try:
                    raw_resp = await client.audio.transcriptions.with_raw_response.create(
                        file=send_file,
                        **kwargs,
                    )
                    headers = self._extract_ratelimit_headers(raw_resp.headers)
                    if headers:
                        self._save_rate_headers(provider_key, headers)
                    response = raw_resp.parse()
                except (AttributeError, TypeError):
                    response = await client.audio.transcriptions.create(
                        file=send_file,
                        **kwargs,
                    )

                self._key_index[provider_key] = key_idx
                text = getattr(response, "text", None)
                if text is None and isinstance(response, str):
                    text = response
                return (text or "").strip()
            except (AuthenticationError, RateLimitError) as exc:
                last_exc = exc
                logger.warning(
                    "Whisper key #%d for %s failed (%s), rotating to next key...",
                    key_idx + 1,
                    provider_key,
                    type(exc).__name__,
                )
                continue

        if last_exc:
            raise last_exc
        raise RuntimeError("No API keys available")

    # ─── Delivery & Overflow Modes (pages / split / file / truncate) ─

    async def _edit_status(
        self,
        anchor_message: Message,
        status_message: Optional[Message],
        text: str,
    ):
        if status_message is not None:
            try:
                await self.client.edit_message(
                    anchor_message.chat_id,
                    status_message.id,
                    text,
                )
                return
            except Exception:
                logger.debug("Could not edit Whisper status message", exc_info=True)

        try:
            await utils.answer(anchor_message, text)
        except Exception:
            logger.exception("Could not deliver Whisper status/result")

    def _render_page_card(self, state: Dict[str, Any], page_idx: int) -> Tuple[str, List[List[dict]]]:
        pages: List[str] = state["pages"]
        total = len(pages)
        page_idx = page_idx % total
        provider = html.escape(state["provider"])
        model = html.escape(state["model"])
        body = html.escape(pages[page_idx])

        text = self.strings("recognized_part").format(
            provider=provider,
            model=model,
            part=page_idx + 1,
            total=total,
            transcription=body,
        )

        skey = state["skey"]
        kb: List[List[dict]] = []
        if total > 1:
            kb.append([
                {"text": "◀️", "callback": self._cb_page, "args": (skey, page_idx - 1)},
                {"text": f"{page_idx + 1} / {total}", "callback": self._cb_noop},
                {"text": "▶️", "callback": self._cb_page, "args": (skey, page_idx + 1)},
            ])
        kb.append([
            {"text": self.strings("btn_file"), "callback": self._cb_send_txt, "args": (skey,)},
            {"text": self.strings("btn_close"), "action": "close"},
        ])
        return text, kb

    async def _cb_noop(self, call: InlineCall):
        try:
            await call.answer()
        except Exception:
            pass

    async def _cb_page(self, call: InlineCall, skey: str, page_idx: int):
        state = self._page_state_get(skey)
        if not state:
            await call.edit(text=self.strings("session_expired"))
            return
        text, kb = self._render_page_card(state, page_idx)
        await call.edit(text=text, reply_markup=kb)

    async def _cb_send_txt(self, call: InlineCall, skey: str):
        state = self._page_state_get(skey)
        if not state:
            try:
                await call.answer(self.strings("session_expired"), show_alert=True)
            except Exception:
                pass
            return

        buf = io.BytesIO(state["raw_text"].encode("utf-8"))
        buf.name = "transcript.txt"
        try:
            await self.client.send_file(
                state["chat_id"],
                buf,
                caption=self.strings("recognized_file_caption").format(
                    provider=html.escape(state["provider"]),
                    model=html.escape(state["model"]),
                ),
                reply_to=state.get("reply_to"),
            )
            try:
                await call.answer(self.strings("file_sent"))
            except Exception:
                pass
        except Exception as exc:
            try:
                await call.answer(str(exc)[:120], show_alert=True)
            except Exception:
                pass

    async def _send_split_messages(
        self,
        anchor_message: Message,
        status_message: Optional[Message],
        chunks: List[str],
        provider: str,
        model: str,
        reply_to_id: Optional[int],
    ):
        total = len(chunks)
        prov_escaped = html.escape(provider)
        model_escaped = html.escape(model)

        first_text = self.strings("recognized_part").format(
            provider=prov_escaped,
            model=model_escaped,
            part=1,
            total=total,
            transcription=html.escape(chunks[0]),
        )
        await self._edit_status(anchor_message, status_message, first_text)

        if total <= 1:
            return

        chat_id = int(anchor_message.chat_id)
        chat_slowmode = await self._get_chat_slowmode(chat_id)
        min_delay = float(self.config["split_delay"] or 0.8)
        step_delay = max(float(chat_slowmode) + 0.3 if chat_slowmode > 0 else 0.0, min_delay)

        for idx, chunk in enumerate(chunks[1:], 2):
            if step_delay > 0:
                await asyncio.sleep(step_delay)

            part_text = self.strings("recognized_part").format(
                provider=prov_escaped,
                model=model_escaped,
                part=idx,
                total=total,
                transcription=html.escape(chunk),
            )

            for _attempt in range(3):
                try:
                    await self.client.send_message(
                        chat_id,
                        part_text,
                        reply_to=reply_to_id,
                    )
                    break
                except SlowModeWaitError as exc:
                    wait_s = min(float(getattr(exc, "seconds", 5)) + 0.5, 120.0)
                    await asyncio.sleep(wait_s)
                except FloodWaitError as exc:
                    wait_s = float(getattr(exc, "seconds", 3))
                    if wait_s > 60:
                        logger.warning("FloodWait too long (%ss) while splitting Whisper output", wait_s)
                        return
                    await asyncio.sleep(wait_s + 0.5)
                except (
                    ChatGuestSendForbiddenError,
                    ChatWriteForbiddenError,
                    ChannelPrivateError,
                ):
                    return
                except Exception:
                    logger.exception("Failed sending Whisper split part %d/%d", idx, total)
                    return

    async def _send_file_transcript(
        self,
        anchor_message: Message,
        status_message: Optional[Message],
        transcription: str,
        provider: str,
        model: str,
        reply_to_id: Optional[int],
    ):
        preview_escaped = html.escape(transcription[:1200] + ("…" if len(transcription) > 1200 else ""))
        caption = (
            self.strings("recognized_file_caption").format(
                provider=html.escape(provider),
                model=html.escape(model),
            )
            + f"\n\n<blockquote expandable>{preview_escaped}</blockquote>"
        )
        buf = io.BytesIO(transcription.encode("utf-8"))
        buf.name = "transcript.txt"

        try:
            await self.client.send_file(
                anchor_message.chat_id,
                buf,
                caption=caption,
                reply_to=reply_to_id,
            )
            if status_message is not None:
                try:
                    await status_message.delete()
                except Exception:
                    pass
        except Exception:
            logger.exception("Failed to send transcript.txt, falling back to split mode")
            chunks = _split_text_for_telegram(transcription)
            await self._send_split_messages(
                anchor_message, status_message, chunks, provider, model, reply_to_id
            )

    async def _deliver_transcription(
        self,
        anchor_message: Message,
        status_message: Optional[Message],
        transcription: str,
        provider: str,
        model: str,
        reply_to_id: Optional[int],
    ):
        if not transcription:
            await self._edit_status(anchor_message, status_message, self.strings("empty_result"))
            return

        escaped = html.escape(transcription)
        if self.config["expandable_quote"] and len(transcription) > EXPANDABLE_THRESHOLD:
            body = f"<blockquote expandable>{escaped}</blockquote>"
        else:
            body = escaped

        single_msg = self.strings("recognized").format(
            provider=html.escape(provider),
            model=html.escape(model),
            transcription=body,
        )

        if len(single_msg) <= MAX_TELEGRAM_TEXT_LEN:
            await self._edit_status(anchor_message, status_message, single_msg)
            return

        mode = (self.config["overflow_mode"] or "pages").lower()

        if mode == "truncate":
            suffix = self.strings("recognized_truncated_suffix")
            header_budget = len(
                self.strings("recognized").format(
                    provider=html.escape(provider),
                    model=html.escape(model),
                    transcription=suffix,
                )
            )
            allowed = max(200, MAX_TELEGRAM_TEXT_LEN - header_budget - 32)
            cut_chunks = _split_text_for_telegram(transcription, max_escaped_len=allowed)
            trunc_text = self.strings("recognized").format(
                provider=html.escape(provider),
                model=html.escape(cut_chunks[0]) + suffix,
            )
            await self._edit_status(anchor_message, status_message, trunc_text)
            return

        if mode == "file":
            await self._send_file_transcript(
                anchor_message, status_message, transcription, provider, model, reply_to_id
            )
            return

        chunks = _split_text_for_telegram(transcription, max_escaped_len=SAFE_CHUNK_ESCAPED_LEN)

        if mode == "pages" and len(chunks) > 1:
            state: Dict[str, Any] = {
                "pages": chunks,
                "provider": provider,
                "model": model,
                "raw_text": transcription,
                "chat_id": int(anchor_message.chat_id),
                "reply_to": reply_to_id,
            }
            skey = self._page_state_put(state)
            state["skey"] = skey
            text, kb = self._render_page_card(state, 0)
            target = status_message or anchor_message
            try:
                await self.inline.form(text=text, message=target, reply_markup=kb)
                return
            except Exception:
                logger.debug("Inline pagination unavailable, falling back to split mode", exc_info=True)

        await self._send_split_messages(
            anchor_message, status_message, chunks, provider, model, reply_to_id
        )

    # ─── Core Transcription Pipeline ────────────────────────

    async def _process_transcription(
        self,
        message: Message,
        *,
        use_groq: bool = False,
        reply_to: Optional[int] = None,
        lang_override: str = "",
    ):
        provider_key = "groq" if use_groq else "openai"
        provider_label = "Groq" if use_groq else "OpenAI"
        media_message = message if reply_to is not None else await message.get_reply_message()

        is_supported, is_video, file_size, norm_ext, unique_id = self._inspect_media(media_message)
        if not media_message or not is_supported:
            if reply_to is None:
                await utils.answer(message, self.strings("audio_not_found"))
            return

        task_key = (int(media_message.chat_id), int(media_message.id))
        if task_key in self._active_tasks:
            return
        self._active_tasks.add(task_key)

        status_message: Optional[Message] = None
        tmpdir: Optional[str] = None

        try:
            self._ordered_keys(provider_key)
            model = await self._resolve_active_model(provider_key)
            language = self._resolve_language(lang_override)

            if reply_to is not None:
                try:
                    raw_status = await self.client.send_message(
                        message.chat_id,
                        self.strings("downloading"),
                        reply_to=reply_to,
                    )
                    status_message = self._unwrap_message(raw_status)
                except (
                    ChatGuestSendForbiddenError,
                    ChatWriteForbiddenError,
                    ChannelPrivateError,
                ):
                    self._disable_chat_auto_modes(str(message.chat_id))
                    return
            else:
                raw_status = await utils.answer(message, self.strings("downloading"))
                status_message = self._unwrap_message(raw_status)

            target_reply = reply_to if reply_to is not None else media_message.id

            cache_key = f"{unique_id}:{provider_label}:{model}:{language or 'auto'}"
            cached_text = self._cache_get_transcript(cache_key)
            if cached_text is not None:
                await self._deliver_transcription(
                    message, status_message, cached_text, provider_label, model, target_reply
                )
                return

            async with self._semaphore:
                can_direct_api = norm_ext in DIRECT_API_EXTS

                if can_direct_api and (file_size == 0 or file_size <= MAX_MEMORY_DOWNLOAD_SIZE):
                    mem_buf = io.BytesIO()
                    await media_message.download_media(file=mem_buf)
                    raw_bytes = mem_buf.getvalue()
                    if not raw_bytes:
                        raise RuntimeError("Telegram returned an empty media stream")

                    await self._edit_status(
                        message,
                        status_message,
                        self.strings("recognition").format(
                            provider=provider_label,
                            model=html.escape(model),
                        ),
                    )
                    filename = f"media{norm_ext or '.ogg'}"
                    try:
                        transcription = await self._call_whisper_api(
                            provider_key, model, (filename, raw_bytes), language
                        )
                        self._cache_put_transcript(cache_key, transcription)
                        await self._deliver_transcription(
                            message, status_message, transcription, provider_label, model, target_reply
                        )
                        return
                    except BadRequestError:
                        if not shutil.which("ffmpeg"):
                            raise
                        tmpdir = tempfile.mkdtemp(prefix="hikka_whspr_")
                        src_path = os.path.join(tmpdir, filename)
                        with open(src_path, "wb") as fh:
                            fh.write(raw_bytes)
                        out_path = os.path.join(tmpdir, "transcoded.mp3")
                        await self._edit_status(message, status_message, self.strings("converting"))
                        await self._transcode_to_mono_mp3(src_path, out_path)

                        await self._edit_status(
                            message,
                            status_message,
                            self.strings("recognition").format(
                                provider=provider_label,
                                model=html.escape(model),
                            ),
                        )
                        with open(out_path, "rb") as audio_fh:
                            transcription = await self._call_whisper_api(
                                provider_key, model, audio_fh, language
                            )
                        self._cache_put_transcript(cache_key, transcription)
                        await self._deliver_transcription(
                            message, status_message, transcription, provider_label, model, target_reply
                        )
                        return

                if not can_direct_api and not shutil.which("ffmpeg"):
                    raise FfmpegMissingError()

                tmpdir = tempfile.mkdtemp(prefix="hikka_whspr_")
                downloaded_path = await media_message.download_media(file=tmpdir)
                if not downloaded_path or not os.path.isfile(downloaded_path):
                    raise RuntimeError("Telegram did not return a downloaded file")

                if can_direct_api and not is_video:
                    api_target_path = downloaded_path
                    if Path(downloaded_path).suffix.lower() == ".oga":
                        renamed = os.path.join(tmpdir, "voice.ogg")
                        os.replace(downloaded_path, renamed)
                        api_target_path = renamed
                else:
                    await self._edit_status(message, status_message, self.strings("converting"))
                    api_target_path = os.path.join(tmpdir, "transcoded.mp3")
                    await self._transcode_to_mono_mp3(downloaded_path, api_target_path)

                await self._edit_status(
                    message,
                    status_message,
                    self.strings("recognition").format(
                        provider=provider_label,
                        model=html.escape(model),
                    ),
                )

                try:
                    with open(api_target_path, "rb") as audio_fh:
                        transcription = await self._call_whisper_api(
                            provider_key, model, audio_fh, language
                        )
                except BadRequestError:
                    if api_target_path.endswith("transcoded.mp3") or not shutil.which("ffmpeg"):
                        raise
                    await self._edit_status(message, status_message, self.strings("converting"))
                    compressed_path = os.path.join(tmpdir, "transcoded.mp3")
                    await self._transcode_to_mono_mp3(api_target_path, compressed_path)
                    await self._edit_status(
                        message,
                        status_message,
                        self.strings("recognition").format(
                            provider=provider_label,
                            model=html.escape(model),
                        ),
                    )
                    with open(compressed_path, "rb") as audio_fh:
                        transcription = await self._call_whisper_api(
                            provider_key, model, audio_fh, language
                        )

                self._cache_put_transcript(cache_key, transcription)
                await self._deliver_transcription(
                    message, status_message, transcription, provider_label, model, target_reply
                )

        except ApiKeyMissingError as exc:
            text = self.strings("no_api").format(
                key_name=str(exc),
                prefix=self.get_prefix(),
            )
            if status_message is not None:
                await self._edit_status(message, status_message, text)
            elif reply_to is None:
                await utils.answer(message, text)

        except NoModelsAvailableError as exc:
            await self._edit_status(
                message,
                status_message,
                self.strings("no_models_in_api").format(provider=html.escape(str(exc))),
            )

        except AuthenticationError:
            await self._edit_status(
                message,
                status_message,
                self.strings("invalid_key").format(provider=provider_label),
            )

        except RateLimitError:
            await self._edit_status(
                message,
                status_message,
                self.strings("rate_limited").format(provider=provider_label),
            )

        except APIConnectionError:
            await self._edit_status(
                message,
                status_message,
                self.strings("api_conn_error").format(provider=provider_label),
            )

        except APIStatusError as exc:
            detail = html.escape(str(getattr(exc, "message", exc))[:400])
            await self._edit_status(
                message,
                status_message,
                self.strings("api_status_error").format(
                    provider=provider_label,
                    status=getattr(exc, "status_code", "ERR"),
                    detail=detail,
                ),
            )

        except FfmpegMissingError:
            await self._edit_status(message, status_message, self.strings("ffmpeg_missing"))

        except AudioConversionError as exc:
            logger.error("Audio conversion failed: %s", exc)
            await self._edit_status(
                message,
                status_message,
                self.strings("conversion_error").format(detail=html.escape(str(exc)[:400])),
            )

        except Exception as exc:
            logger.exception("Whisper transcription error")
            error_text = (
                f"{self.strings('error')}\n"
                f"<code>{html.escape(str(exc)[:600])}</code>"
            )
            await self._edit_status(message, status_message, error_text)

        finally:
            self._active_tasks.discard(task_key)
            if tmpdir:
                shutil.rmtree(tmpdir, ignore_errors=True)

    # ─── Interactive Model Browser & Selector (.wmodels) ──────

    def _render_models_view(
        self,
        provider_key: str,
        snap: ProviderModelsSnapshot,
        *,
        just_selected: bool = False,
    ) -> Tuple[str, List[List[dict]]]:
        prov_title = "OpenAI" if provider_key == "openai" else "Groq"
        current_model = self._get_stored_model(provider_key)
        keys_count = len(self._get_api_keys(provider_key))

        lines = [self.strings("models_title").format(provider=prov_title) + "\n"]
        if just_selected:
            lines.append(
                self.strings("models_selected_banner").format(model=html.escape(current_model))
            )

        lines.append(
            self.strings("models_count_line").format(
                count=len(snap.models),
                keys_count=keys_count,
            )
        )

        if not snap.models:
            lines.append("\n" + self.strings("models_none_found").format(provider=prov_title))
        else:
            lines.append("")
            active_meta = next((m for m in snap.models if m.model_id == current_model), None)
            lines.append(
                self._format_model_limits_block(
                    provider_key,
                    current_model,
                    meta=active_meta,
                    live_headers=snap.rate_headers,
                )
            )

        kb: List[List[dict]] = []

        prov_row: List[dict] = []
        if self._get_api_keys("openai"):
            lbl = "✅ OpenAI" if provider_key == "openai" else "OpenAI"
            prov_row.append({"text": lbl, "callback": self._cb_switch_provider, "args": ("openai",)})
        if self._get_api_keys("groq"):
            lbl = "✅ Groq" if provider_key == "groq" else "Groq"
            prov_row.append({"text": lbl, "callback": self._cb_switch_provider, "args": ("groq",)})
        if len(prov_row) > 1:
            kb.append(prov_row)

        row_buf: List[dict] = []
        for idx, m_info in enumerate(snap.models[:16]):
            is_cur = m_info.model_id == current_model
            btn_text = f"{'🔘 ' if is_cur else ''}{m_info.model_id}"
            row_buf.append({
                "text": btn_text[:34],
                "callback": self._cb_select_model,
                "args": (provider_key, idx),
            })
            if len(row_buf) == 2:
                kb.append(row_buf)
                row_buf = []
        if row_buf:
            kb.append(row_buf)

        kb.append([
            {"text": self.strings("btn_refresh_models"), "callback": self._cb_refresh_models, "args": (provider_key,)},
            {"text": self.strings("btn_close"), "action": "close"},
        ])

        return "\n".join(lines), kb

    async def _cb_switch_provider(self, call: InlineCall, provider_key: str):
        prov_title = "OpenAI" if provider_key == "openai" else "Groq"
        await call.edit(text=self.strings("fetching_models"))
        try:
            snap = await self._fetch_provider_models(provider_key, force_refresh=False)
            cur = self._get_stored_model(provider_key)
            if cur:
                await self._fetch_single_model_details(provider_key, cur)
            text, kb = self._render_models_view(provider_key, snap, just_selected=False)
            await call.edit(text=text, reply_markup=kb)
        except Exception as exc:
            await call.edit(
                text=self.strings("models_fetch_error").format(
                    provider=prov_title,
                    error=html.escape(str(exc)[:300]),
                ),
                reply_markup=[[{"text": self.strings("btn_close"), "action": "close"}]],
            )

    async def _cb_refresh_models(self, call: InlineCall, provider_key: str):
        prov_title = "OpenAI" if provider_key == "openai" else "Groq"
        await call.edit(text=self.strings("fetching_models"))
        try:
            snap = await self._fetch_provider_models(provider_key, force_refresh=True)
            cur = self._get_stored_model(provider_key)
            if cur:
                await self._fetch_single_model_details(provider_key, cur)
            text, kb = self._render_models_view(provider_key, snap, just_selected=False)
            await call.edit(text=text, reply_markup=kb)
        except Exception as exc:
            await call.edit(
                text=self.strings("models_fetch_error").format(
                    provider=prov_title,
                    error=html.escape(str(exc)[:300]),
                ),
                reply_markup=[[{"text": self.strings("btn_close"), "action": "close"}]],
            )

    async def _cb_select_model(self, call: InlineCall, provider_key: str, model_idx: int):
        snap = self._models_cache.get(provider_key)
        if not snap or not (0 <= model_idx < len(snap.models)):
            try:
                snap = await self._fetch_provider_models(provider_key, force_refresh=True)
            except Exception:
                await call.edit(text=self.strings("session_expired"))
                return
            if not (0 <= model_idx < len(snap.models)):
                await call.edit(text=self.strings("session_expired"))
                return

        chosen_model = snap.models[model_idx].model_id
        self._set_stored_model(provider_key, chosen_model)

        try:
            await call.answer(self.strings("model_selected_toast").format(model=chosen_model))
        except Exception:
            pass

        await self._fetch_single_model_details(provider_key, chosen_model)
        text, kb = self._render_models_view(provider_key, snap, just_selected=True)
        await call.edit(text=text, reply_markup=kb)

    # ─── Commands ───────────────────────────────────────────

    @loader.command(
        ru_doc="[openai|groq] [модель] — список STT-моделей из API, выбор и лимиты",
        ua_doc="[openai|groq] [модель] — список STT-моделей з API, вибір та ліміти",
        alias="whispermodels",
    )
    async def wmodels(self, message: Message):
        """[openai|groq] [model_id] — list API STT models, select model, view limits"""
        has_openai = bool(self._get_api_keys("openai"))
        has_groq = bool(self._get_api_keys("groq"))

        if not has_openai and not has_groq:
            await utils.answer(
                message,
                self.strings("no_any_api").format(prefix=self.get_prefix()),
            )
            return

        args = utils.get_args_raw(message).strip().split()
        target_provider: Optional[str] = None
        target_model: Optional[str] = None

        if args:
            first = args[0].lower()
            if first in ("openai", "oai"):
                target_provider = "openai"
                if len(args) > 1:
                    target_model = args[1]
            elif first in ("groq", "grq"):
                target_provider = "groq"
                if len(args) > 1:
                    target_model = args[1]
            else:
                target_model = args[0]

        if target_provider is None:
            target_provider = "groq" if has_groq else "openai"

        if not self._get_api_keys(target_provider):
            key_name = "groq_api_key" if target_provider == "groq" else "api_key"
            await utils.answer(
                message,
                self.strings("no_api").format(key_name=key_name, prefix=self.get_prefix()),
            )
            return

        status = await utils.answer(message, self.strings("fetching_models"))
        prov_title = "OpenAI" if target_provider == "openai" else "Groq"

        try:
            snap = await self._fetch_provider_models(target_provider, force_refresh=True)
        except Exception as exc:
            await utils.answer(
                status,
                self.strings("models_fetch_error").format(
                    provider=prov_title,
                    error=html.escape(str(exc)[:300]),
                ),
            )
            return

        just_selected = False

        if target_model:
            matched = next(
                (m for m in snap.models if m.model_id.lower() == target_model.lower()),
                None,
            )
            if not matched:
                await utils.answer(
                    status,
                    self.strings("model_unknown_arg").format(
                        model=html.escape(target_model),
                        provider=prov_title,
                    ),
                )
                return
            self._set_stored_model(target_provider, matched.model_id)
            just_selected = True

        active_id = self._get_stored_model(target_provider)
        if active_id:
            await self._fetch_single_model_details(target_provider, active_id)

        text, kb = self._render_models_view(target_provider, snap, just_selected=just_selected)
        target_msg = self._unwrap_message(status) or message
        try:
            await self.inline.form(text=text, message=target_msg, reply_markup=kb)
        except Exception:
            await utils.answer(target_msg, text)

    @loader.command(
        ru_doc="[язык] — транскрибация через OpenAI (реплай на аудио/кружок/видео)",
        ua_doc="[мова] — транскрибація через OpenAI (реплай на аудіо/кружок/відео)",
    )
    async def whisper(self, message: Message):
        """[lang] — transcribe via OpenAI (reply to audio/voice/video)"""
        lang = utils.get_args_raw(message).strip()
        await self._process_transcription(
            message,
            use_groq=False,
            lang_override=lang,
        )

    @loader.command(
        ru_doc="[язык] — транскрибация через Groq (реплай на аудио/кружок/видео)",
        ua_doc="[мова] — транскрибація через Groq (реплай на аудіо/кружок/відео)",
    )
    async def gwhisper(self, message: Message):
        """[lang] — transcribe via Groq (reply to audio/voice/video)"""
        lang = utils.get_args_raw(message).strip()
        await self._process_transcription(
            message,
            use_groq=True,
            lang_override=lang,
        )

    @loader.command(
        ru_doc="Вкл/выкл автотранскрибацию OpenAI в чате",
        ua_doc="Увімк/вимк автотранскрибацію OpenAI у чаті",
    )
    async def autowhspr(self, message: Message):
        """Toggle OpenAI auto-transcription in current chat"""
        chat_id = str(message.chat_id)
        enabled = self._toggle_auto_mode("autowhspr", "gautowhspr", chat_id)
        if enabled:
            try:
                model = await self._resolve_active_model("openai")
            except Exception:
                model = self._get_stored_model("openai") or "auto"
            snap = self._models_cache.get("openai")
            meta = next((m for m in snap.models if m.model_id == model), None) if snap else None
            limits_block = self._format_model_limits_block("openai", model, meta=meta)
            await utils.answer(
                message,
                self.strings("autowhisper_enabled").format(
                    provider=f"OpenAI · {html.escape(model)}",
                    limits_block=limits_block,
                ),
            )
        else:
            await utils.answer(message, self.strings("autowhisper_disabled"))

    @loader.command(
        ru_doc="Вкл/выкл автотранскрибацию Groq в чате",
        ua_doc="Увімк/вимк автотранскрибацію Groq у чаті",
    )
    async def gautowhspr(self, message: Message):
        """Toggle Groq auto-transcription in current chat"""
        chat_id = str(message.chat_id)
        enabled = self._toggle_auto_mode("gautowhspr", "autowhspr", chat_id)
        if enabled:
            try:
                model = await self._resolve_active_model("groq")
            except Exception:
                model = self._get_stored_model("groq") or "auto"
            snap = self._models_cache.get("groq")
            meta = next((m for m in snap.models if m.model_id == model), None) if snap else None
            limits_block = self._format_model_limits_block("groq", model, meta=meta)
            await utils.answer(
                message,
                self.strings("autowhisper_enabled").format(
                    provider=f"Groq · {html.escape(model)}",
                    limits_block=limits_block,
                ),
            )
        else:
            await utils.answer(message, self.strings("autowhisper_disabled"))

    @loader.command(
        ru_doc="Настройка Groq API и статус модуля",
        ua_doc="Налаштування Groq API та статус модуля",
    )
    async def gguide(self, message: Message):
        """Groq API setup guide and module status"""
        oai_keys = len(self._get_api_keys("openai"))
        grq_keys = len(self._get_api_keys("groq"))
        ffmpeg_ok = bool(shutil.which("ffmpeg"))

        oai_model = self._get_stored_model("openai") or self.strings("state_auto")
        grq_model = self._get_stored_model("groq") or self.strings("state_auto")

        text = self.strings("groq_instructions").format(
            prefix=self.get_prefix(),
            openai_keys=oai_keys,
            openai_model=html.escape(oai_model),
            groq_keys=grq_keys,
            groq_model=html.escape(grq_model),
            ffmpeg_state=self.strings("state_available") if ffmpeg_ok else self.strings("state_missing"),
            overflow_mode=self.config["overflow_mode"],
        )
        await utils.answer(message, text)

    # ─── Watcher ────────────────────────────────────────────

    @loader.watcher(only_media=True)
    async def watcher(self, message: Message):
        """Unified auto-transcription watcher for voice and round video notes."""
        if not self._should_auto_transcribe(message):
            return

        chat_id = str(message.chat_id)
        groq_state = self.get("gautowhspr", {})
        if isinstance(groq_state, dict) and groq_state.get(chat_id, False):
            await self._process_transcription(
                message,
                use_groq=True,
                reply_to=message.id,
            )
            return

        openai_state = self.get("autowhspr", {})
        if isinstance(openai_state, dict) and openai_state.get(chat_id, False):
            await self._process_transcription(
                message,
                use_groq=False,
                reply_to=message.id,
            )
