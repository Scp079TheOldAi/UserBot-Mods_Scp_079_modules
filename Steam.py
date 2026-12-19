# meta developer: @Scp079Modules
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/steam_banner.jpg
# License: MIT - You can modify this file but must keep author credit
# scope: hikka_min 1.6.2

from .. import loader, utils
from ..inline.types import InlineCall

import asyncio
import aiohttp
import socket
import struct
import ipaddress
import random
import math
import re
import time
import html
import json
import logging
from collections import OrderedDict
from datetime import datetime, timezone
from html.parser import HTMLParser
import secrets
from urllib.parse import quote, urlsplit

logger = logging.getLogger(__name__)

STEAMID64_BASE = 76561197960265728

# Самозакрывающиеся HTML5-теги
HTML_VOID_TAGS = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
})



TF2_CLASS_FILTERS = (
    ("all", "Все"),
    ("scout", "Scout"),
    ("soldier", "Soldier"),
    ("pyro", "Pyro"),
    ("demoman", "Demo"),
    ("heavy", "Heavy"),
    ("engineer", "Engi"),
    ("medic", "Medic"),
    ("sniper", "Sniper"),
    ("spy", "Spy"),
    ("mvm", "MvM"),
    ("halloween", "Halloween"),
)

def _tf2_ach_category(apiname: str, name: str = "", desc: str = "") -> str:
    api = (apiname or "").upper()
    txt = f"{api} {name} {desc}".lower()
    if "MVM" in api or "MANN_VS_MACHINE" in api or "mvm" in txt:
        return "mvm"
    if "HALLOWEEN" in api or "TF_HALLOWEEN" in api or "scream fortress" in txt or "хэллоуин" in txt or "мерзмиссии" in txt:
        return "halloween"
    for cls_key in ("scout", "soldier", "pyro", "demoman", "heavy", "engineer", "medic", "sniper", "spy"):
        if f"_{cls_key.upper()}_" in api or api.startswith(f"TF_{cls_key.upper()}"):
            return cls_key
    return "all"

def _ach_rarity_badge(pct: float) -> str:
    if pct < 1.0:
        return "💎"
    if pct < 5.0:
        return "🟣"
    if pct < 20.0:
        return "🔵"
    return "⚪"

def _update_type_badge(title: str) -> str:
    low = (title or "").lower()
    if any(k in low for k in ("hotfix", "хотфикс", "fix", "фикс")):
        return "🔧"
    if any(k in low for k in ("devblog", "blog", "дневник", "state of")):
        return "📝"
    if any(k in low for k in ("halloween", "christmas", "event", "ивент", "сезон", "season", "scream fortress", "swissmas")):
        return "🎉"
    if any(k in low for k in ("major", "update", "обновление", "release", "wipe", "вайп")):
        return "🚀"
    return "📌"

def _rel_time_ru(ts: int) -> str:
    if not ts:
        return ""
    diff = max(0, int(time.time()) - int(ts))
    if diff < 3600:
        return f"{max(1, diff // 60)} мин. назад"
    if diff < 86400:
        return f"{diff // 3600} ч. назад"
    days = diff // 86400
    if days == 1:
        return "вчера"
    if days < 30:
        return f"{days} дн. назад"
    months = days // 30
    return f"{months} мес. назад" if months < 12 else f"{months // 12} г. назад"

def _cc_to_flag(cc: str) -> str:
    """Алгоритмически вычисляет региональный индикатор Юникода (флаг) из ISO-кода страны."""
    cc = (cc or "").strip().upper()
    if len(cc) == 2 and cc.isalpha():
        return "".join(chr(127397 + ord(c)) for c in cc)
    return ""


class _SteamCommentParser(HTMLParser):
    """Стековый HTML-парсер комментариев Steam Community."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.comments: list[dict] = []
        self._stack: list[tuple[str, set[str]]] = []
        self._cur: dict | None = None
        self._comment_level: int | None = None
        self._author_level: int | None = None
        self._time_level: int | None = None
        self._text_level: int | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        tag = tag.lower()
        attrs_dict = dict(attrs)
        classes = set((attrs_dict.get("class") or "").split())

        if tag in HTML_VOID_TAGS:
            if self._cur is not None and self._text_level is not None:
                if tag == "br":
                    self._cur["text"].append("\n")
                elif tag == "img":
                    alt = (attrs_dict.get("alt") or "").strip()
                    if alt:
                        self._cur["text"].append(f" {alt} ")
            return

        self._stack.append((tag, classes))
        level = len(self._stack)

        if (
            self._comment_level is None
            and tag == "div"
            and "commentthread_comment" in classes
            and "commentthread_comment_content" not in classes
        ):
            self._comment_level = level
            self._cur = {"author": [], "author_url": "", "time": "", "text": []}
            return

        if self._cur is None:
            return

        if self._author_level is None and "commentthread_author_link" in classes:
            self._author_level = level
            href = (attrs_dict.get("href") or "").strip()
            if href:
                self._cur["author_url"] = href
            return

        if self._time_level is None and "commentthread_comment_timestamp" in classes:
            self._time_level = level
            title_dt = (attrs_dict.get("title") or "").strip()
            if title_dt:
                self._cur["time"] = title_dt
            return

        if self._text_level is None and "commentthread_comment_text" in classes:
            self._text_level = level
            return

    def handle_endtag(self, tag: str):
        tag = tag.lower()
        if tag in HTML_VOID_TAGS or not self._stack:
            return

        pop_idx = None
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                pop_idx = i
                break
        if pop_idx is None:
            return

        while len(self._stack) > pop_idx:
            cur_level = len(self._stack)
            self._stack.pop()

            if self._author_level == cur_level:
                self._author_level = None
            if self._time_level == cur_level:
                self._time_level = None
            if self._text_level == cur_level:
                self._text_level = None
            if self._comment_level == cur_level:
                self._comment_level = None
                if self._cur is not None:
                    author = re.sub(r"\s+", " ", "".join(self._cur["author"])).strip()
                    raw_body = "".join(self._cur["text"])
                    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw_body.splitlines()]
                    body = "\n".join(ln for ln in lines if ln).strip()
                    if author and body:
                        self.comments.append(
                            {
                                "author": author,
                                "author_url": self._cur["author_url"],
                                "time": self._cur["time"],
                                "text": body,
                            }
                        )
                self._cur = None

    def handle_data(self, data: str):
        if self._cur is None:
            return
        if self._author_level is not None:
            self._cur["author"].append(data)
        elif self._time_level is not None and not self._cur["time"]:
            t = data.strip()
            if t:
                self._cur["time"] = t
        elif self._text_level is not None:
            self._cur["text"].append(data)


class _SteamFriendsHTMLParser(HTMLParser):
    """Стековый HTML-парсер списка друзей Steam Community."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.friends: list[dict] = []
        self._stack: list[str] = []
        self._cur: dict | None = None
        self._card_level: int | None = None
        self._content_level: int | None = None
        self._small_level: int | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        tag = tag.lower()
        if tag in HTML_VOID_TAGS:
            return
        attrs_dict = dict(attrs)
        classes = set((attrs_dict.get("class") or "").split())

        self._stack.append(tag)
        level = len(self._stack)

        if self._card_level is None and "friend_block_v2" in classes:
            self._card_level = level
            state = "offline"
            if "in-game" in classes:
                state = "in-game"
            elif "online" in classes:
                state = "online"
            self._cur = {
                "steamid": (attrs_dict.get("data-steamid") or "").strip(),
                "state": state,
                "name_parts": [],
                "status_parts": [],
            }
            return

        if self._cur is None:
            return

        if self._content_level is None and "friend_block_content" in classes:
            self._content_level = level
        elif self._content_level is not None and self._small_level is None and "friend_small_text" in classes:
            self._small_level = level

    def handle_endtag(self, tag: str):
        tag = tag.lower()
        if tag in HTML_VOID_TAGS or not self._stack:
            return
        pop_idx = None
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i] == tag:
                pop_idx = i
                break
        if pop_idx is None:
            return

        while len(self._stack) > pop_idx:
            cur_level = len(self._stack)
            self._stack.pop()
            if self._small_level == cur_level:
                self._small_level = None
            if self._content_level == cur_level:
                self._content_level = None
            if self._card_level == cur_level:
                self._card_level = None
                if self._cur and self._cur["steamid"]:
                    raw_sid = self._cur["steamid"]
                    if raw_sid.isdigit() and 10 <= len(raw_sid) <= 22:
                        name = re.sub(r"\s+", " ", "".join(self._cur["name_parts"])).strip()
                        status_txt = re.sub(r"\s+", " ", "".join(self._cur["status_parts"])).strip()
                        if name:
                            self.friends.append(
                                {
                                    "steamid": raw_sid,
                                    "name": name,
                                    "state": self._cur["state"],
                                    "status_text": status_txt,
                                }
                            )
                self._cur = None

    def handle_data(self, data: str):
        if self._cur is None:
            return
        if self._small_level is not None:
            self._cur["status_parts"].append(data)
        elif self._content_level is not None:
            self._cur["name_parts"].append(data)


class _SteamBadgesHTMLParser(HTMLParser):
    """Стековый HTML-парсер страницы значков Steam (/badges/) для работы без API-ключа."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.badges: list[dict] = []
        self._stack: list[str] = []
        self._cur: dict | None = None
        self._row_level: int | None = None
        self._title_level: int | None = None
        self._info_level: int | None = None
        self._progress_level: int | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        tag = tag.lower()
        if tag in HTML_VOID_TAGS:
            return
        attrs_dict = dict(attrs)
        classes = set((attrs_dict.get("class") or "").split())

        self._stack.append(tag)
        level = len(self._stack)

        if self._row_level is None and "badge_row" in classes:
            self._row_level = level
            self._cur = {"title": [], "info": [], "progress": []}
            return

        if self._cur is None:
            return

        if self._title_level is None and "badge_title" in classes:
            self._title_level = level
        elif self._info_level is None and "badge_info_description" in classes:
            self._info_level = level
        elif self._progress_level is None and "badge_progress_info" in classes:
            self._progress_level = level

    def handle_endtag(self, tag: str):
        tag = tag.lower()
        if tag in HTML_VOID_TAGS or not self._stack:
            return
        pop_idx = None
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i] == tag:
                pop_idx = i
                break
        if pop_idx is None:
            return

        while len(self._stack) > pop_idx:
            cur_level = len(self._stack)
            self._stack.pop()
            if self._title_level == cur_level:
                self._title_level = None
            if self._info_level == cur_level:
                self._info_level = None
            if self._progress_level == cur_level:
                self._progress_level = None
            if self._row_level == cur_level:
                self._row_level = None
                if self._cur:
                    title = re.sub(r"\s+", " ", "".join(self._cur["title"])).strip()
                    title = re.sub(r"\s*(?:Подробнее|View details|Details)\s*$", "", title, flags=re.IGNORECASE).strip()
                    info = re.sub(r"\s+", " ", "".join(self._cur["info"])).strip()
                    prog = re.sub(r"\s+", " ", "".join(self._cur["progress"])).strip()
                    if title or info:
                        self.badges.append({"title": title, "info": info, "progress": prog})
                self._cur = None

    def handle_data(self, data: str):
        if self._cur is None:
            return
        if self._title_level is not None:
            self._cur["title"].append(data)
        elif self._info_level is not None:
            self._cur["info"].append(data)
        elif self._progress_level is not None:
            self._cur["progress"].append(data)


class _SteamAchievementsHTMLParser(HTMLParser):
    """Стековый HTML-парсер витрины достижений Steam Community (/stats/{appid}/achievements/)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.achievements: list[dict] = []
        self._stack: list[tuple[str, set[str]]] = []
        self._cur: dict | None = None
        self._row_level: int | None = None
        self._txt_level: int | None = None
        self._h3_level: int | None = None
        self._h5_level: int | None = None
        self._pct_level: int | None = None

    @staticmethod
    def _extract_icon_stem(src: str) -> str:
        if not src:
            return ""
        clean = src.split("?", 1)[0].rstrip("/")
        fname = clean.rsplit("/", 1)[-1]
        stem = fname.rsplit(".", 1)[0] if "." in fname else fname
        return re.sub(r"[^a-zA-Z0-9_]+", "", stem).lower()

    @staticmethod
    def _parse_percent(raw: str) -> float | None:
        s = (raw or "").strip()
        if not s:
            return None
        if "<" in s and "0.1" in s.replace(",", "."):
            return 0.05
        m = re.search(r"(\d+(?:[.,]\d+)?)", s)
        if not m:
            return None
        try:
            return float(m.group(1).replace(",", "."))
        except ValueError:
            return None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        tag = tag.lower()
        attrs_dict = dict(attrs)
        classes = set((attrs_dict.get("class") or "").split())

        if tag in HTML_VOID_TAGS:
            if self._cur is not None:
                if tag == "img" and not self._cur["icon_stem"]:
                    src = (attrs_dict.get("src") or "").strip()
                    if src and ("apps/" in src or "images/" in src):
                        self._cur["icon_stem"] = self._extract_icon_stem(src)
                elif tag == "br" and self._txt_level is not None and self._h3_level is None and self._h5_level is None:
                    self._cur["fallback_txt"].append("\n")
            return

        self._stack.append((tag, classes))
        level = len(self._stack)

        if self._row_level is None and ("achieveRow" in classes or "achieveTxtHolder" in classes):
            self._row_level = level
            self._cur = {
                "title": [],
                "desc": [],
                "pct": [],
                "fallback_txt": [],
                "icon_stem": "",
            }
            return

        if self._cur is None:
            return

        if self._pct_level is None and "achievePercent" in classes:
            self._pct_level = level
        elif self._txt_level is None and "achieveTxt" in classes:
            self._txt_level = level
        elif self._txt_level is not None or self._row_level is not None:
            if self._h3_level is None and tag == "h3":
                self._h3_level = level
            elif self._h5_level is None and tag == "h5":
                self._h5_level = level

    def handle_endtag(self, tag: str):
        tag = tag.lower()
        if tag in HTML_VOID_TAGS or not self._stack:
            return
        pop_idx = None
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                pop_idx = i
                break
        if pop_idx is None:
            return

        while len(self._stack) > pop_idx:
            cur_level = len(self._stack)
            self._stack.pop()
            if self._h3_level == cur_level:
                self._h3_level = None
            if self._h5_level == cur_level:
                self._h5_level = None
            if self._txt_level == cur_level:
                self._txt_level = None
            if self._pct_level == cur_level:
                self._pct_level = None
            if self._row_level == cur_level:
                self._row_level = None
                if self._cur is not None:
                    title = re.sub(r"\s+", " ", "".join(self._cur["title"])).strip()
                    desc = re.sub(r"\s+", " ", "".join(self._cur["desc"])).strip()
                    if not title:
                        fb_lines = [
                            re.sub(r"\s+", " ", ln).strip()
                            for ln in "".join(self._cur["fallback_txt"]).splitlines()
                            if ln.strip()
                        ]
                        if fb_lines:
                            title = fb_lines[0]
                            if len(fb_lines) > 1 and not desc:
                                desc = fb_lines[1]
                    pct_val = self._parse_percent("".join(self._cur["pct"]))
                    if title:
                        self.achievements.append(
                            {
                                "display_name": title,
                                "description": desc,
                                "percent": pct_val,
                                "icon_stem": self._cur["icon_stem"],
                                "order": len(self.achievements),
                            }
                        )
                self._cur = None

    def handle_data(self, data: str):
        if self._cur is None:
            return
        if self._pct_level is not None:
            self._cur["pct"].append(data)
        elif self._h3_level is not None:
            self._cur["title"].append(data)
        elif self._h5_level is not None:
            self._cur["desc"].append(data)
        elif self._txt_level is not None:
            self._cur["fallback_txt"].append(data)


class _A2SUDPProtocol(asyncio.DatagramProtocol):
    """Асинхронный UDP-протокол для прямых A2S_INFO / A2S_PLAYER запросов к серверам Valve Source/Steam."""

    def __init__(self, loop: asyncio.AbstractEventLoop):
        self.loop = loop
        self.transport: asyncio.DatagramTransport | None = None
        self.queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=16)

    def connection_made(self, transport: asyncio.BaseTransport):
        self.transport = transport  # type: ignore

    def datagram_received(self, data: bytes, addr):
        if len(data) <= 4096 and not self.queue.full():
            self.queue.put_nowait(data)

    def error_received(self, exc):
        pass


@loader.tds
class SteamMod(loader.Module):
    """Информационно-аналитический модуль для взаимодействия с сервисами и протоколами Steam."""

    strings = {
        "name": "Steam",
        "wait": "⏳ <b>Выполняется запрос к серверам Steam...</b>",
        "no_steamid": "⚠️ <b>Укажите SteamID, ник или ссылку на профиль (либо ответьте на сообщение).</b>",
        "invalid_steamid": "❌ <b>Идентификатор профиля не распознан или учётная запись не существует.</b>",
        "no_game": "⚠️ <b>Укажите AppID, ссылку, название продукта или ответьте на сообщение.</b>",
        "game_not_found": "❌ <b>Запрашиваемый продукт не найден в каталоге Steam.</b>",
        "no_args": "⚠️ <b>Укажите поисковый запрос или ответьте на сообщение.</b>",
        "net_err": "🌐 <b>Сбой соединения при обращении к серверам Valve.</b>",
        "rate_limited": "⏳ <b>Превышен лимит частоты запросов. Повторите попытку через несколько секунд.</b>",
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "steam_api_key",
                "",
                "Ключ Steam Web API (скрывается при отображении конфигурации)",
                validator=loader.validators.Hidden(loader.validators.String()),
            ),
            loader.ConfigValue(
                "default_steamid",
                "",
                "Профиль Steam по умолчанию (SteamID64, ссылка или custom URL — для команд без указания профиля)",
                validator=loader.validators.String(),
            ),
            loader.ConfigValue(
                "default_region",
                "kz",
                "Регион магазина по умолчанию (ISO-код страны: kz, ru, ua, us, tr, de...)",
                validator=loader.validators.String(),
            ),
            loader.ConfigValue(
                "base_currency",
                "RUB",
                "Базовая валюта для пересчёта цен и Торговой площадки (ISO-код: RUB, KZT, USD, EUR, UAH...)",
                validator=loader.validators.String(),
            ),
            loader.ConfigValue(
                "priority_regions",
                "kz,ru,ua,az,tr,ar,us,de,gb,pl,br,in",
                "Приоритетные регионы для быстрого режима цен (через запятую; названия и флаги парсятся динамически)",
                validator=loader.validators.String(),
            ),
            loader.ConfigValue(
                "price_mode",
                "top",
                "Режим загрузки цен по умолчанию: top (приоритетные) или all (все доступные регионы Steam)",
                validator=loader.validators.Choice(["top", "all"]),
            ),
            loader.ConfigValue(
                "allow_private_a2s",
                False,
                "Разрешить A2S-запросы к локальным/приватным IP-адресам (127.0.0.0/8, 10.0.0.0/8, 192.168.0.0/16)",
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "timeout",
                15,
                "Таймаут сетевых запросов (в секундах)",
                validator=loader.validators.Integer(minimum=5, maximum=60),
            ),
            loader.ConfigValue(
                "cache_time",
                300,
                "Время хранения кэшированных данных (в секундах)",
                validator=loader.validators.Integer(minimum=30, maximum=3600),
            ),
        )
        self.session: aiohttp.ClientSession | None = None
        self._ephemeral_session: aiohttp.ClientSession | None = None
        self._session_lock = asyncio.Lock()
        self.cache: OrderedDict = OrderedDict()
        self._max_cache_items = 400
        # Антифлуд: хранит метки времени последних вызовов по user_id и in-flight блокировки запросов
        self._rate_limits: dict[int, list[float]] = {}
        self._inflight_locks: dict[str, asyncio.Lock] = {}
        self._form_media: OrderedDict[str, bool] = OrderedDict()

    async def client_ready(self, client, db):
        self._client = client
        self._db = db
        await self._ensure_session()

    async def _ensure_session(self):
        async with self._session_lock:
            if self.session is None or self.session.closed:
                connector = aiohttp.TCPConnector(
                    limit=30,
                    limit_per_host=10,
                    ttl_dns_cache=300,
                    enable_cleanup_closed=True,
                )
                cookies = {
                    "birthtime": "568022401",
                    "lastagecheckage": "1-0-1988",
                    "wants_mature_content": "1",
                    "Steam_Language": "russian",
                }
                self.session = aiohttp.ClientSession(
                    connector=connector,
                    cookies=cookies,
                    headers={
                        "User-Agent": (
                            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/132.0.0.0 Safari/537.36"
                        ),
                        "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
                    },
                )
            if self._ephemeral_session is None or self._ephemeral_session.closed:
                self._ephemeral_session = aiohttp.ClientSession(
                    cookie_jar=aiohttp.DummyCookieJar(),
                    headers={
                        "User-Agent": (
                            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                            "AppleWebKit/537.36 (KHTML, like Gecko) "
                            "Chrome/132.0.0.0 Safari/537.36"
                        ),
                    },
                )

    async def on_unload(self):
        if self.session and not self.session.closed:
            await self.session.close()
        if self._ephemeral_session and not self._ephemeral_session.closed:
            await self._ephemeral_session.close()
        self.cache.clear()
        self._rate_limits.clear()
        self._inflight_locks.clear()
        self._form_media.clear()

    # ================= ЗАЩИТА МОДУЛЯ (SSRF, RATE-LIMIT, SANITIZATION, LOCKS) =================

    def _check_rate_limit(self, actor_id: int | None, limit: int = 12, window: float = 15.0) -> bool:
        """Защита от флуда и исчерпания лимитов API Valve (sliding window)."""
        if not actor_id:
            return True
        now = time.monotonic()
        history = self._rate_limits.get(actor_id, [])
        history = [ts for ts in history if now - ts < window]
        if len(history) >= limit:
            self._rate_limits[actor_id] = history
            return False
        history.append(now)
        self._rate_limits[actor_id] = history
        if len(self._rate_limits) > 500:
            stale = [uid for uid, hist in self._rate_limits.items() if not hist or (now - hist[-1] >= window)]
            for uid in stale:
                self._rate_limits.pop(uid, None)
            if len(self._rate_limits) > 500:
                oldest_key = min(
                    self._rate_limits,
                    key=lambda u: self._rate_limits[u][-1] if self._rate_limits[u] else 0.0,
                )
                self._rate_limits.pop(oldest_key, None)
        return True

    def _get_inflight_lock(self, key: str) -> asyncio.Lock:
        """Предотвращает дублирование идентичных сетевых запросов при одновременных кликах."""
        lock = self._inflight_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._inflight_locks[key] = lock
            if len(self._inflight_locks) > 250:
                for k in list(self._inflight_locks.keys())[:50]:
                    if not self._inflight_locks[k].locked():
                        self._inflight_locks.pop(k, None)
        return lock

    async def _validate_a2s_target(self, host: str, port: int) -> tuple[str | None, str | None]:
        """
        SSRF-защита для A2S-запросов: проверяет порт, резолвит DNS и блокирует
        loopback, link-local, multicast, reserved и частные сети (если не разрешено конфигом).
        """
        if not (1 <= port <= 65535):
            return None, "Недопустимый номер порта (ожидается 1–65535)."

        host = host.strip().strip("[]")
        if not host or len(host) > 253:
            return None, "Некорректный адрес сервера."

        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, family=socket.AF_INET, type=socket.SOCK_DGRAM)
        except Exception:
            return None, "Не удалось разрешить DNS-имя или IPv4-адрес сервера."

        if not infos:
            return None, "IPv4-адрес сервера не найден."

        resolved_ip = infos[0][4][0]
        try:
            ip_obj = ipaddress.ip_address(resolved_ip)
        except ValueError:
            return None, "Некорректный IP-адрес."

        if not ip_obj.is_global and not self.config["allow_private_a2s"]:
            return (
                None,
                "Запросы к локальным, приватным (RFC 1918 / CGNAT) и зарезервированным адресам "
                "отключены политикой безопасности модуля.",
            )

        return resolved_ip, None

    def _get_cc(self) -> str:
        cc = (self.config["default_region"] or "kz").strip().lower()
        return cc if re.match(r"^[a-z]{2}$", cc) else "kz"

    def _get_base_currency(self) -> str:
        cur = (self.config["base_currency"] or "RUB").strip().upper()
        return cur if re.match(r"^[A-Z]{3}$", cur) else "RUB"

    def _fmt_ts(self, ts: int | float, fmt: str = "%d.%m.%Y") -> str:
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        res = dt.strftime(fmt)
        return f"{res} UTC" if "%H:%M" in fmt else res

    def _validate_url(self, url: str) -> str:
        """Проверяет, что URL использует http/https без HTML-экранирования (для photo= и кнопок)."""
        if not url:
            return ""
        url = str(url).strip()
        if not re.match(r"^https?://", url, re.IGNORECASE):
            return ""
        try:
            parsed = urlsplit(url)
            if not parsed.hostname or parsed.scheme.lower() not in ("http", "https"):
                return ""
        except Exception:
            return ""
        return url

    def _safe_url(self, url: str) -> str:
        """Защита от HTML/URI-инъекций в атрибутах href."""
        valid = self._validate_url(url)
        return html.escape(valid, quote=True) if valid else ""

    def _mask_secret(self, text: str) -> str:
        if not text:
            return text
        api_key = self.config["steam_api_key"]
        if api_key and api_key in text:
            text = text.replace(api_key, "[СКРЫТО]")
        return re.sub(r"(key=)[A-Za-z0-9]{16,64}", r"\1[СКРЫТО]", text)

    def _visible_len(self, html_text: str) -> int:
        return len(html.unescape(re.sub(r"<[^>]+>", "", html_text or "")))

    def _form_key(self, obj) -> str | None:
        for attr in ("unit_id", "inline_message_id", "message_id", "id"):
            val = getattr(obj, attr, None)
            if val is not None:
                return f"{attr}:{val}"
        return None

    def _remember_form_media(self, obj, has_media: bool):
        key = self._form_key(obj)
        if not key:
            return
        self._form_media[key] = has_media
        self._form_media.move_to_end(key)
        while len(self._form_media) > 300:
            self._form_media.popitem(last=False)

    def _call_has_media(self, call: InlineCall, default: bool | None = None) -> bool:
        key = self._form_key(call)
        if key and key in self._form_media:
            return self._form_media[key]
        msg = getattr(call, "message", None)
        if msg is not None:
            if getattr(msg, "media", None) is not None or getattr(msg, "photo", None) is not None:
                return True
            if getattr(msg, "text", None) is not None:
                return False
        return bool(default) if default is not None else False

    async def _safe_form(
        self,
        text: str,
        message,
        reply_markup=None,
        photo: str | None = None,
    ):
        """Отправляет инлайн-форму с автоматическим фолбэком на текст при ошибке загрузки фото с CDN."""
        safe_photo = self._validate_url(photo) if photo else ""
        if safe_photo:
            cap_text = self._safe_trim_html(text, 880) if self._visible_len(text) > 960 else text
            try:
                form = await self.inline.form(
                    text=cap_text,
                    message=message,
                    photo=safe_photo,
                    reply_markup=reply_markup,
                )
                self._remember_form_media(form, True)
                return form
            except Exception as e:
                logger.debug(f"inline.form with photo failed, falling back to text: {self._mask_secret(str(e))}")

        body_text = self._safe_trim_html(text, 3750) if self._visible_len(text) > 3900 else text
        form = await self.inline.form(
            text=body_text,
            message=message,
            reply_markup=reply_markup,
        )
        self._remember_form_media(form, False)
        return form

    async def _safe_edit(
        self,
        call: InlineCall,
        text: str,
        reply_markup=None,
        photo: str | None = None,
        is_media_caption: bool | None = None,
    ):
        """Безопасное редактирование инлайн-сообщений с учётом типа (текст/медиа) и лимитов Telegram."""
        has_media = self._call_has_media(call, default=is_media_caption)
        send_photo = (self._validate_url(photo) or None) if (has_media and photo) else None

        if has_media and self._visible_len(text) > 960:
            text = self._safe_trim_html(text, 880)
        elif not has_media and self._visible_len(text) > 3900:
            text = self._safe_trim_html(text, 3750)

        try:
            kwargs = {"text": text, "reply_markup": reply_markup}
            if send_photo is not None:
                kwargs["photo"] = send_photo
            await call.edit(**kwargs)
            self._remember_form_media(call, has_media)
        except Exception as e:
            err_str = str(e).lower()
            if "not modified" in err_str:
                await call.answer()
                return
            if send_photo is not None and any(
                k in err_str for k in ("media", "photo", "webpage", "failed to get http", "bad request", "wrong file")
            ):
                try:
                    trimmed_fb = self._safe_trim_html(text, 880) if has_media else text
                    await call.edit(text=trimmed_fb, reply_markup=reply_markup)
                    self._remember_form_media(call, has_media)
                    return
                except Exception:
                    pass
            if "caption" in err_str or "too long" in err_str or "message_too_long" in err_str:
                trimmed = self._safe_trim_html(text, 760 if has_media else 3500)
                try:
                    fallback_kwargs = {"text": trimmed, "reply_markup": reply_markup}
                    if send_photo is not None:
                        fallback_kwargs["photo"] = send_photo
                    await call.edit(**fallback_kwargs)
                    return
                except Exception:
                    pass
            logger.debug(f"Inline edit error: {self._mask_secret(str(e))}")
            try:
                await call.answer("Не удалось обновить сообщение.", show_alert=False)
            except Exception:
                pass

    def _safe_trim_html(self, html_text: str, max_visible: int = 880) -> str:
        pages = self._paginate_html(html_text, chunk_size=max_visible)
        if not pages:
            return ""
        if len(pages) == 1:
            return pages[0]
        return pages[0] + "\n<i>… (текст сокращён)</i>"

    def _paginate_html(self, html_text: str, chunk_size: int = 700) -> list[str]:
        """Разбивает Telegram HTML на страницы с корректным закрытием и переоткрытием тегов."""
        if not html_text:
            return [""]

        tokens = re.findall(r"<[^>]+>|[^<]+", html_text)
        pages: list[str] = []
        current_parts: list[str] = []
        current_vis = 0
        open_tags: list[tuple[str, str]] = []

        def _flush():
            nonlocal current_parts, current_vis
            closing = "".join(f"</{name}>" for name, _ in reversed(open_tags))
            pages.append("".join(current_parts).rstrip() + closing)
            reopen = "".join(full for _, full in open_tags)
            current_parts = [reopen] if reopen else []
            current_vis = 0

        for tok in tokens:
            if tok.startswith("<") and tok.endswith(">"):
                m_close = re.match(r"^</([a-zA-Z0-9]+)\s*>$", tok)
                m_open = re.match(r"^<([a-zA-Z0-9]+)(?:\s[^>]*)?>$", tok)
                if m_close:
                    tname = m_close.group(1).lower()
                    for i in range(len(open_tags) - 1, -1, -1):
                        if open_tags[i][0] == tname:
                            open_tags.pop(i)
                            break
                    current_parts.append(tok)
                elif m_open and not tok.endswith("/>"):
                    tname = m_open.group(1).lower()
                    if tname not in HTML_VOID_TAGS:
                        open_tags.append((tname, tok))
                    current_parts.append(tok)
                else:
                    current_parts.append(tok)
            else:
                remaining = tok
                while remaining:
                    space_left = chunk_size - current_vis
                    if space_left <= 0:
                        _flush()
                        space_left = chunk_size
                    vis_rem = len(html.unescape(remaining))
                    if vis_rem <= space_left:
                        current_parts.append(remaining)
                        current_vis += vis_rem
                        break

                    cut_pos = min(len(remaining), max(1, space_left))
                    nl_pos = remaining.rfind("\n", 0, cut_pos)
                    sp_pos = remaining.rfind(" ", 0, cut_pos)
                    if nl_pos > cut_pos // 3:
                        split_at = nl_pos + 1
                    elif sp_pos > cut_pos // 3:
                        split_at = sp_pos + 1
                    else:
                        split_at = cut_pos

                    amp_pos = remaining.rfind("&", max(0, split_at - 8), split_at)
                    if amp_pos != -1 and ";" not in remaining[amp_pos:split_at]:
                        split_at = amp_pos if amp_pos > 0 else split_at

                    part = remaining[:split_at]
                    current_parts.append(part)
                    current_vis += len(html.unescape(part))
                    remaining = remaining[split_at:].lstrip("\n")
                    _flush()

        if current_parts and self._visible_len("".join(current_parts)) > 0:
            closing = "".join(f"</{name}>" for name, _ in reversed(open_tags))
            pages.append("".join(current_parts).rstrip() + closing)

        return pages or [""]

    def _format_expandable(self, raw_html_text: str, max_len: int = 240) -> str:
        if not raw_html_text:
            return ""
        text = re.sub(r"<br\s*/?>", "\n", raw_html_text, flags=re.IGNORECASE)
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if not text:
            return ""
        if len(text) > max_len:
            text = text[: max_len - 3].rstrip() + "..."
        escaped = utils.escape_html(text)
        if len(text) > 95 or "\n" in text:
            return f"<blockquote expandable>{escaped}</blockquote>"
        return f"<blockquote>{escaped}</blockquote>"

    def _format_steam_bbcode(self, raw_content: str) -> str:
        if not raw_content:
            return "<i>Описание изменений отсутствует.</i>"

        text = html.unescape(raw_content)
        text = re.sub(r"\[img\].*?\[/img\]", "", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"\[previewyoutube=.*?\].*?\[/previewyoutube\]", "", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
        text = re.sub(r"</p>|</div>|</li>|</h[1-6]>", "\n", text, flags=re.IGNORECASE)
        text = re.sub(r"<li[^>]*>", "• ", text, flags=re.IGNORECASE)
        text = re.sub(r"<[^>]+>", "", text)

        text = utils.escape_html(text)

        text = re.sub(r"\[h[1-3]\](.*?)\[/h[1-3]\]", r"\n<b>\1</b>\n", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"\[b\](.*?)\[/b\]", r"<b>\1</b>", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"\[i\](.*?)\[/i\]", r"<i>\1</i>", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"\[u\](.*?)\[/u\]", r"<u>\1</u>", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"\[strike\](.*?)\[/strike\]", r"<s>\1</s>", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"\[code\](.*?)\[/code\]", r"<code>\1</code>", text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"\[/?list\]|\[/?olist\]", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\[\*\]\s*", "• ", text)

        def _repl_url(match):
            raw_href = html.unescape(match.group(1)).strip().strip('"\' ')
            safe_href = self._safe_url(raw_href)
            label = match.group(2).strip() or safe_href
            if not safe_href:
                return label
            return f"<a href='{safe_href}'>{label}</a>"

        text = re.sub(
            r"\[url=(?:&quot;|&#x27;|&#39;|\"|')?(https?://[^\]]+?)(?:&quot;|&#x27;|&#39;|\"|')?\](.*?)\[/url\]",
            _repl_url,
            text,
            flags=re.IGNORECASE | re.DOTALL,
        )
        text = re.sub(r"\[/url\]|\[url=[^\]]*\]", "", text, flags=re.IGNORECASE)
        def _keep_or_strip_bracket(m_br):
            inner = m_br.group(1).strip()
            if re.fullmatch(r"(?:PC|MAC|LINUX|FIX|FIXED|HOTFIX|WIP|TF2|MVM|CS2|RUST|NEW|UI|AUDIO|NET|DEV)", inner, re.IGNORECASE):
                return f"<code>[{inner.upper()}]</code>"
            return ""
        text = re.sub(r"\[([a-zA-Z0-9_=*\"\'-]{2,14})\]", _keep_or_strip_bracket, text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        return text or "<i>Описание изменений отсутствует.</i>"

    def _clean_html_block(self, raw_html: str) -> str:
        if not raw_html:
            return ""
        text = re.sub(r"<br\s*/?>", "\n", raw_html, flags=re.IGNORECASE)
        text = re.sub(r"</li>", "\n", text, flags=re.IGNORECASE)
        text = re.sub(r"<li[^>]*>", "• ", text, flags=re.IGNORECASE)
        text = re.sub(r"</?(?:strong|b)[^>]*>", "", text, flags=re.IGNORECASE)
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        return "\n".join(lines)

    def _extract_js_object(self, text: str, var_name: str):
        """Извлекает JS-объект (g_rgAppContextData, g_rgCurrencyData и т.п.) через JSONDecoder без прыжков по HTML."""
        if not text:
            return None
        m = re.search(rf"\b{re.escape(var_name)}\s*=\s*", text)
        if not m:
            return None
        idx = m.end()
        n = len(text)
        while idx < n and text[idx] in " \t\r\n":
            idx += 1
        if idx >= n or text[idx] != "{":
            return None
        try:
            obj, _ = json.JSONDecoder().raw_decode(text, idx)
            return obj
        except Exception:
            return None

    def _extract_version_from_text(self, title: str, body: str = "") -> str | None:
        patterns = [
            r"\b(?:v|ver|version|patch|update|обновление|версия|патч)[\s.:#-]*([0-9]+(?:\.[0-9]+){1,3}[a-zA-Z0-9_-]*)",
            r"\b([0-9]+\.[0-9]+(?:\.[0-9]+){0,2}[a-zA-Z]?)\b",
            r"\b(?:build|сборка)[\s.#:-]*([0-9]{4,10})\b",
        ]
        for source in (title, body[:300]):
            if not source:
                continue
            for pat in patterns:
                m = re.search(pat, source, re.IGNORECASE)
                if m:
                    ver = m.group(1)
                    if ver.isdigit() and 1990 <= int(ver) <= 2035:
                        continue
                    return ver if ver.lower().startswith("v") or "." not in ver else f"v{ver}"
        return None

    async def _get_query_text(self, m) -> str:
        args = utils.get_args_raw(m)
        if args:
            return args.strip()

        reply = await m.get_reply_message()
        if not reply:
            return ""

        if getattr(reply, "entities", None):
            for ent in reply.entities:
                url = getattr(ent, "url", None)
                if url and any(
                    d in url for d in ("steamcommunity.com", "steampowered.com", "steamdb.info")
                ):
                    return url.strip()

        raw_reply = (reply.raw_text or "").strip()
        if len(raw_reply) > 128 and not self._looks_like_url(raw_reply):
            return ""
        return raw_reply

    def _get_cache(self, key: str, custom_ttl: int | None = None):
        entry = self.cache.get(key)
        if not entry:
            return None
        ttl = custom_ttl if custom_ttl is not None else entry.get("ttl", self.config["cache_time"])
        if time.time() - entry["ts"] > ttl:
            self.cache.pop(key, None)
            return None
        self.cache.move_to_end(key)
        return entry["data"]

    def _set_cache(self, key: str, data, ttl: int | None = None):
        if key in self.cache:
            self.cache.move_to_end(key)
        self.cache[key] = {
            "data": data,
            "ts": time.time(),
            "ttl": ttl if ttl is not None else self.config["cache_time"],
        }
        while len(self.cache) > self._max_cache_items:
            self.cache.popitem(last=False)

    async def _fetch(
        self,
        url: str,
        as_json: bool = False,
        retry_429: bool = False,
        headers: dict | None = None,
        cookies: dict | None = None,
        method: str = "GET",
        data: dict | None = None,
        max_bytes: int = 4_000_000,
    ):
        await self._ensure_session()
        timeout = aiohttp.ClientTimeout(total=self.config["timeout"])
        attempts = 3 if retry_429 else 1

        for attempt in range(attempts):
            try:
                client = self._ephemeral_session if cookies else self.session
                req_fn = client.post if method == "POST" else client.get
                kwargs = {"timeout": timeout, "headers": headers}
                if cookies:
                    kwargs["cookies"] = cookies
                if data is not None and method == "POST":
                    kwargs["data"] = data
                async with req_fn(url, **kwargs) as resp:
                    if resp.status in (429, 502, 503, 504) and attempt < attempts - 1:
                        retry_after = resp.headers.get("Retry-After", "")
                        try:
                            wait_sec = min(10.0, max(1.0, float(retry_after)))
                        except (ValueError, TypeError):
                            wait_sec = 1.5 * (attempt + 1)
                        await asyncio.sleep(wait_sec)
                        continue
                    if resp.status != 200:
                        logger.debug(f"HTTP {resp.status} for {self._mask_secret(url)}")
                        return None
                    raw = await resp.content.read(max_bytes + 1)
                    if len(raw) > max_bytes:
                        logger.warning(f"Response truncated (> {max_bytes} bytes) for {self._mask_secret(url)}")
                        raw = raw[:max_bytes]
                    text = raw.decode("utf-8", errors="replace")
                    if as_json:
                        try:
                            return json.loads(text)
                        except json.JSONDecodeError as je:
                            logger.debug(f"JSON decode error for {self._mask_secret(url)}: {je}")
                            return None
                    return text
            except Exception as e:
                logger.debug(f"HTTP request failed: {self._mask_secret(str(e))}")
                if attempt < attempts - 1:
                    await asyncio.sleep(1.0)
                    continue
                return None
        return None

    # ================= ДИНАМИЧЕСКИЙ ПАРСИНГ ВАЛЮТ, КУРСОВ И РЕГИОНОВ STEAM =================

    async def _get_steam_currencies(self) -> dict:
        """
        Динамически парсит таблицу валют Steam (g_rgCurrencyData: код, eCurrencyCode, символ)
        прямо из JS-скриптов Steam Community Market.
        """
        cached = self._get_cache("steam_currencies_live", custom_ttl=86400)
        if cached is not None:
            return cached

        async with self._get_inflight_lock("steam_currencies_live"):
            cached = self._get_cache("steam_currencies_live", custom_ttl=86400)
            if cached is not None:
                return cached

            currencies: dict = {}
            market_html = await self._fetch("https://steamcommunity.com/market/")
            if market_html:
                obj = self._extract_js_object(market_html, "g_rgCurrencyData")
                if isinstance(obj, dict) and obj:
                    currencies = obj
                else:
                    script_urls = re.findall(
                        r'<script[^>]+src=["\'](https?://[^"\']+(?:global|economy|market)[^"\']*\.js[^"\']*)["\']',
                        market_html,
                        re.IGNORECASE,
                    )
                    for s_url in script_urls[:6]:
                        js_text = await self._fetch(s_url)
                        if js_text and "g_rgCurrencyData" in js_text:
                            obj = self._extract_js_object(js_text, "g_rgCurrencyData")
                            if isinstance(obj, dict) and obj:
                                currencies = obj
                                break

            if currencies:
                self._set_cache("steam_currencies_live", currencies, ttl=86400)
            return currencies

    async def _get_currency_meta(self, cur_code: str) -> tuple[int, str]:
        """Возвращает (steam_currency_id, symbol) динамически из g_rgCurrencyData."""
        cur_code = cur_code.upper()
        currencies = await self._get_steam_currencies()
        entry = currencies.get(cur_code)
        if isinstance(entry, dict):
            cid = int(entry.get("eCurrencyCode") or 1)
            sym = entry.get("strSymbol") or cur_code
            return cid, sym
        fallback_map = {
            "USD": (1, "$"), "GBP": (2, "£"), "EUR": (3, "€"),
            "RUB": (5, "₽"), "PLN": (6, "zł"), "BRL": (7, "R$"),
            "TRY": (17, "₺"), "UAH": (18, "₴"), "INR": (24, "₹"),
            "ARS": (34, "ARS$"), "KZT": (37, "₸"),
        }
        return fallback_map.get(cur_code, (1, cur_code))

    async def _get_countries_catalog(self) -> list[dict]:
        """Динамически загружает каталог стран (ISO-код, русское название, валюты, население)."""
        cached = self._get_cache("restcountries_catalog", custom_ttl=86400)
        if cached is not None:
            return cached

        data = await self._fetch(
            "https://restcountries.com/v3.1/all?fields=cca2,currencies,translations,population",
            as_json=True,
        )
        catalog = data if isinstance(data, list) else []
        if catalog:
            self._set_cache("restcountries_catalog", catalog, ttl=86400)
        return catalog

    async def _get_dynamic_regions(self, mode: str = "top") -> list[tuple[str, str]]:
        """
        Динамически формирует список ценовых регионов Steam из живых данных:
        g_rgCurrencyData (Steam) + REST Countries / Steam Store + локальная генерация эмодзи-флагов.
        """
        prio_raw = (self.config["priority_regions"] or "").lower()
        prio_codes = [c.strip() for c in re.split(r"[,\s]+", prio_raw) if re.match(r"^[a-z]{2}$", c.strip())]
        default_cc = self._get_cc()
        if default_cc not in prio_codes:
            prio_codes.insert(0, default_cc)

        cache_key = f"dyn_regions_{mode}_{'_'.join(prio_codes)}"
        cached = self._get_cache(cache_key, custom_ttl=43200)
        if cached:
            return cached

        steam_curs, countries = await asyncio.gather(
            self._get_steam_currencies(),
            self._get_countries_catalog(),
        )

        by_cc: dict[str, dict] = {}
        best_by_cur: dict[str, dict] = {}

        for c in countries:
            cc = (c.get("cca2") or "").lower()
            if not cc:
                continue
            rus_name = ((c.get("translations") or {}).get("rus") or {}).get("common") or cc.upper()
            flag = _cc_to_flag(cc)
            pop = int(c.get("population") or 0)
            info = {"cc": cc, "label": f"{flag} {rus_name}".strip(), "pop": pop}
            by_cc[cc] = info

            for cur_code in (c.get("currencies") or {}).keys():
                cur_u = cur_code.upper()
                if cur_u not in best_by_cur or pop > best_by_cur[cur_u]["pop"]:
                    best_by_cur[cur_u] = info

        if not by_cc:
            join_html = await self._fetch("https://store.steampowered.com/join/?l=russian")
            if join_html:
                opts = re.findall(r'<option\s+value="([A-Z]{2})"[^>]*>([^<]+)</option>', join_html)
                for code2, cname in opts:
                    cc = code2.lower()
                    flag = _cc_to_flag(cc)
                    by_cc[cc] = {"cc": cc, "label": f"{flag} {html.unescape(cname.strip())}".strip(), "pop": 0}

        regions: list[tuple[str, str]] = []
        seen: set[str] = set()

        def _add_cc(cc: str):
            cc = cc.lower()
            if cc in seen:
                return
            seen.add(cc)
            if cc in by_cc:
                lbl = by_cc[cc]["label"]
            else:
                flag = _cc_to_flag(cc)
                lbl = f"{flag} {cc.upper()}".strip()
            regions.append((cc, lbl))

        for cc in prio_codes:
            _add_cc(cc)

        if mode == "all":
            for cur_code in steam_curs.keys():
                cur_u = cur_code.upper()
                if cur_u in best_by_cur:
                    _add_cc(best_by_cur[cur_u]["cc"])

        self._set_cache(cache_key, regions, ttl=43200)
        return regions

    async def _get_fx_rates(self) -> dict:
        cached = self._get_cache("fx_rates_usd", custom_ttl=43200)
        if cached:
            return cached
        data = await self._fetch("https://open.er-api.com/v6/latest/USD", as_json=True)
        rates = (data or {}).get("rates", {})
        if rates:
            self._set_cache("fx_rates_usd", rates, ttl=43200)
        return rates

    def _convert_currency(self, amount: float, src_cur: str, dst_cur: str, rates: dict) -> float | None:
        if not rates or not src_cur or not dst_cur:
            return None
        src_cur, dst_cur = src_cur.upper(), dst_cur.upper()
        if src_cur == dst_cur:
            return amount
        r_src, r_dst = rates.get(src_cur), rates.get(dst_cur)
        if not r_src or not r_dst:
            return None
        return (amount / r_src) * r_dst

    # ================= КОНВЕРТАЦИЯ И РАЗРЕШЕНИЕ ИДЕНТИФИКАТОРОВ =================

    @staticmethod
    def _is_valid_steamid64(val: str | int) -> bool:
        s = str(val).strip()
        if not s.isdigit():
            return False
        n = int(s)
        return STEAMID64_BASE < n < STEAMID64_BASE + 2**32

    @staticmethod
    def _extract_host_path(raw: str) -> tuple[str, list[str]]:
        s = (raw or "").strip().strip("<>()[]\"'.,;")
        cand = s if re.match(r"^https?://", s, re.IGNORECASE) else f"https://{s}"
        try:
            p = urlsplit(cand)
            return (p.hostname or "").lower(), [seg for seg in (p.path or "").split("/") if seg]
        except Exception:
            return "", []

    def _convert_steam_ids(self, steamid64: str) -> dict:
        sid64 = int(steamid64)
        account_id = sid64 - STEAMID64_BASE
        y = account_id % 2
        z = account_id // 2
        return {
            "permalink": f"https://steamcommunity.com/profiles/{sid64}",
            "steamid64": str(sid64),
            "steamid2_0": f"STEAM_0:{y}:{z}",
            "steamid2_1": f"STEAM_1:{y}:{z}",
            "steamid3": f"[U:1:{account_id}]",
            "account_id": str(account_id),
            "hex": f"steam:{hex(sid64)[2:]}",
        }

    @staticmethod
    def _looks_like_url(token: str) -> bool:
        low = (token or "").strip().lower()
        if not low:
            return False
        if low.startswith(("http://", "https://", "www.")):
            return True
        if any(
            dom in low
            for dom in ("steamcommunity.com/", "steampowered.com/", "steamdb.info/", "t.me/", "vk.com/", "youtu.be/")
        ):
            return True
        return bool(re.match(r"^[a-z0-9-]+\.[a-z]{2,12}/\S*", low))

    @staticmethod
    def _parse_steam_profile_url(url: str) -> str | dict | None:
        """
        Строго проверяет, что URL ведёт именно на профиль пользователя Steam:
        steamcommunity.com/profiles/7656119... или steamcommunity.com/id/<vanity>.
        Отклоняет ссылки на игры, группы, маркет, мастерскую и сторонние сайты.
        """
        raw = (url or "").strip().strip("<>()[]\"'.,;")
        if not raw:
            return None
        candidate = raw if re.match(r"^https?://", raw, re.IGNORECASE) else f"https://{raw}"
        try:
            parsed = urlsplit(candidate)
        except Exception:
            return None
        host = (parsed.hostname or "").lower()
        if host not in ("steamcommunity.com", "www.steamcommunity.com"):
            return None
        path_parts = [p for p in (parsed.path or "").split("/") if p]
        if len(path_parts) < 2:
            return None
        kind = path_parts[0].lower()
        ident = path_parts[1]
        if kind == "profiles":
            if re.fullmatch(r"7656119[0-9]{10}", ident):
                return ident
            return None
        if kind == "id":
            if re.fullmatch(r"[a-zA-Z0-9_-]{2,64}", ident):
                return {"type": "custom", "value": ident}
            return None
        return None

    def _extract_profile_tokens(
        self,
        text: str,
        entities=None,
        allow_bare_vanity: bool = False,
    ) -> tuple[list[str], list[str]]:
        """
        Извлекает профили Steam (ссылки на профили, SteamID64, SteamID2/3, Hex, vanity)
        из текста и скрытых гиперссылок (entities).
        Возвращает (валидные_токены_профилей, невалидные_ссылки_не_на_профиль).
        """
        valid: list[str] = []
        bad_urls: list[str] = []
        seen: set[str] = set()

        def _push_valid(tok: str):
            norm = tok.strip().lower()
            if norm and norm not in seen:
                seen.add(norm)
                valid.append(tok.strip())

        def _push_bad(u: str):
            if u not in bad_urls:
                bad_urls.append(u)

        raw = (text or "").strip()
        # Собираем URL из текста и скрытых гиперссылок (entities) с сохранением порядка чтения
        positioned_urls: list[tuple[int, str]] = []

        url_pat = re.compile(
            r"(?:https?://[^\s<>()\[\]\"']+|(?:www\.)?(?:steamcommunity\.com|store\.steampowered\.com|steampowered\.com|steamdb\.info)/[^\s<>()\[\]\"']+)",
            re.IGNORECASE,
        )
        scrubbed = raw
        for m in url_pat.finditer(raw):
            u = m.group(0).rstrip(".,;:!?)")
            positioned_urls.append((m.start(), u))
            scrubbed = scrubbed.replace(m.group(0), " ")

        if entities:
            for idx, ent in enumerate(entities):
                ent_url = getattr(ent, "url", None)
                if not ent_url:
                    continue
                pos = getattr(ent, "offset", None)
                order_pos = int(pos) if isinstance(pos, int) else (len(raw) + idx + 1)
                positioned_urls.append((order_pos, ent_url))

        positioned_urls.sort(key=lambda x: x[0])
        for _pos, u in positioned_urls:
            if self._parse_steam_profile_url(u) is not None:
                _push_valid(u)
            elif self._looks_like_url(u):
                _push_bad(u)

        if not raw:
            return valid, bad_urls

        # 3) Явные идентификаторы Steam в оставшемся тексте
        for pat in (
            r"\b7656119[0-9]{10}\b",
            r"\[U:1:\d+\]",
            r"\bSTEAM_[0-5]:[01]:\d+\b",
            r"\bsteam:[0-9a-fA-F]{15,16}\b",
        ):
            for m in re.finditer(pat, scrubbed, re.IGNORECASE):
                _push_valid(m.group(0))
                scrubbed = scrubbed.replace(m.group(0), " ")

        # 4) Vanity-имена (для аргументов команды — любые подходящие токены;
        # для ответа на сообщение — только если всё сообщение целиком состоит из 1-2 коротких ников)
        rem_tokens = [t.strip("<>()[]\"'.,;") for t in scrubbed.split() if t.strip("<>()[]\"'.,;")]
        for tok in rem_tokens:
            if self._looks_like_url(tok):
                if self._parse_steam_profile_url(tok) is not None:
                    _push_valid(tok)
                else:
                    _push_bad(tok)
            elif allow_bare_vanity and re.fullmatch(r"[a-zA-Z0-9_-]{2,32}", tok):
                _push_valid(tok)

        if not allow_bare_vanity and not valid and not bad_urls and 1 <= len(rem_tokens) <= 2:
            if all(re.fullmatch(r"[a-zA-Z0-9_-]{2,32}", t) for t in rem_tokens):
                for t in rem_tokens:
                    _push_valid(t)

        return valid, bad_urls

    async def _resolve_two_profiles(self, m, cmd_name: str = "steamcompare") -> tuple[str | None, str | None, str | None]:
        """
        Универсальный разбор 2 профилей для .steamcompare и .steamcoop:
        • 2 ссылки/ID в команде
        • 1 ссылка/ID в команде + 1 из ответа на сообщение (включая скрытые ссылки)
        • 2 ссылки/ID из ответа на сообщение (включая скрытые ссылки)
        • 1 ссылка/ID + default_steamid из конфигурации
        Все URL строго проверяются на принадлежность именно к профилю Steam.
        """
        args_raw = utils.get_args_raw(m).strip()
        arg_tokens, arg_bad_urls = self._extract_profile_tokens(
            args_raw,
            entities=getattr(m, "entities", None),
            allow_bare_vanity=True,
        )

        if arg_bad_urls:
            return (
                None,
                None,
                "❌ <b>Указанная ссылка не ведёт на профиль пользователя Steam.</b>\n"
                "Используйте ссылки вида <code>steamcommunity.com/id/...</code>, "
                "<code>steamcommunity.com/profiles/7656119...</code> или SteamID.",
            )

        reply_tokens: list[str] = []
        reply_bad_urls: list[str] = []
        reply = await m.get_reply_message()
        if reply:
            reply_tokens, reply_bad_urls = self._extract_profile_tokens(
                reply.raw_text or "",
                entities=getattr(reply, "entities", None),
                allow_bare_vanity=False,
            )

        # Объединяем цели: сначала из команды, затем недостающие из ответа (без дублей)
        combined: list[str] = list(arg_tokens)
        seen_low = {t.lower() for t in combined}
        for rt in reply_tokens:
            if rt.lower() not in seen_low:
                seen_low.add(rt.lower())
                combined.append(rt)

        # Если из ответа ничего валидного не извлеклось, но в ответе были не-профильные ссылки — сообщаем об этом
        if len(combined) < 2 and reply_bad_urls and not reply_tokens:
            return (
                None,
                None,
                "❌ <b>В сообщении, на которое вы ответили, нет ссылки на профиль Steam</b> "
                "(обнаружена сторонняя ссылка или ссылка на игру/группу).\n"
                "Нужна ссылка вида <code>steamcommunity.com/id/...</code> или <code>steamcommunity.com/profiles/7656119...</code>.",
            )

        if not combined:
            return (
                None,
                None,
                f"⚠️ <b>Укажите 2 профиля Steam.</b>\n"
                f"• В команде: <code>.{cmd_name} &lt;ссылка/ID 1&gt; &lt;ссылка/ID 2&gt;</code>\n"
                f"• Команда + ответ: <code>.{cmd_name} &lt;ссылка/ID 1&gt;</code> в ответ на сообщение со 2-й ссылкой\n"
                f"• Из ответа: <code>.{cmd_name}</code> в ответ на сообщение с двумя ссылками на профили",
            )

        if len(combined) == 1:
            default_sid = await self._resolve_steamid(None)
            if not default_sid:
                return (
                    None,
                    None,
                    "⚠️ <b>Найден только 1 профиль.</b>\n"
                    "Укажите второй профиль в команде, ответьте на сообщение со ссылкой на профиль "
                    "или задайте <code>default_steamid</code> в <code>.config Steam</code>.",
                )
            sid2 = await self._resolve_steamid(combined[0])
            if not sid2:
                return None, None, self.strings["invalid_steamid"]
            if default_sid == sid2:
                return None, None, "⚠️ <b>Указан один и тот же профиль Steam — сравнивать не с кем.</b>"
            return default_sid, sid2, None

        sid1, sid2 = await asyncio.gather(
            self._resolve_steamid(combined[0]),
            self._resolve_steamid(combined[1]),
        )
        if not sid1 or not sid2:
            return None, None, self.strings["invalid_steamid"]
        if sid1 == sid2:
            return None, None, "⚠️ <b>Обе ссылки ведут на один и тот же профиль Steam.</b>"
        return sid1, sid2, None

    def _extract_steam_id_raw(self, text: str):
        if not text:
            return None
        text = text.strip()

        # Если передана ссылка — строго проверяем, что это ссылка на профиль Steam
        if self._looks_like_url(text):
            return self._parse_steam_profile_url(text)

        m_url = re.search(
            r"https?://[^\s<>()\[\]\"']+|(?:www\.)?steamcommunity\.com/[^\s<>()\[\]\"']+",
            text,
            re.IGNORECASE,
        )
        if m_url:
            return self._parse_steam_profile_url(m_url.group(0))

        m64 = re.search(r"\b(7656119[0-9]{10})\b", text)
        if m64:
            return m64.group(1)

        m3 = re.search(r"\[U:1:(\d+)\]", text, re.IGNORECASE)
        if m3:
            acc_id = int(m3.group(1))
            if 0 < acc_id < 2**32:
                return str(acc_id + STEAMID64_BASE)

        m32 = re.search(r"\bSTEAM_([0-5]):([01]):(\d+)\b", text, re.IGNORECASE)
        if m32:
            _, y, z = m32.groups()
            acc_id = int(z) * 2 + int(y)
            if 0 < acc_id < 2**32:
                return str(acc_id + STEAMID64_BASE)

        m_hex = re.search(r"\bsteam:([0-9a-fA-F]{15,16})\b", text, re.IGNORECASE)
        if m_hex:
            val = int(m_hex.group(1), 16)
            if STEAMID64_BASE < val < STEAMID64_BASE + 2**32:
                return str(val)

        if re.match(r"^[a-zA-Z0-9_-]{2,32}$", text):
            return {"type": "custom", "value": text}

        return None

    async def _resolve_steamid(self, raw_input: str | None) -> str | None:
        if not raw_input:
            raw_input = (self.config["default_steamid"] or "").strip()
            if not raw_input:
                return None

        extracted = self._extract_steam_id_raw(raw_input)
        if not extracted:
            return None
        if isinstance(extracted, str):
            return extracted

        custom = extracted["value"]
        cache_key = f"vanity_{custom.lower()}"
        cached = self._get_cache(cache_key)
        if cached:
            return cached

        api_key = self.config["steam_api_key"]
        if api_key:
            url = (
                f"https://api.steampowered.com/ISteamUser/ResolveVanityURL/v1/"
                f"?key={api_key}&vanityurl={quote(custom)}"
            )
            data = await self._fetch(url, as_json=True)
            if data and data.get("response", {}).get("success") == 1:
                sid = data["response"]["steamid"]
                self._set_cache(cache_key, sid)
                return sid

        xml_text = await self._fetch(f"https://steamcommunity.com/id/{quote(custom)}/?xml=1")
        if xml_text:
            m = re.search(r"<steamID64>(\d+)</steamID64>", xml_text)
            if m:
                sid = m.group(1)
                self._set_cache(cache_key, sid)
                return sid

        html_text = await self._fetch(f"https://steamcommunity.com/id/{quote(custom)}/")
        if html_text:
            pdata = self._extract_js_object(html_text, "g_rgProfileData")
            if isinstance(pdata, dict) and pdata.get("steamid"):
                sid = str(pdata["steamid"]).strip()
                if self._is_valid_steamid64(sid):
                    self._set_cache(cache_key, sid)
                    return sid

        return None

    async def _resolve_appid(self, raw_input: str) -> str | None:
        raw_input = raw_input.strip()
        if raw_input.isdigit():
            return raw_input

        host, parts = self._extract_host_path(raw_input)
        if host in ("store.steampowered.com", "steamcommunity.com", "steamdb.info") and len(parts) >= 2:
            if parts[0].lower() == "app" and parts[1].isdigit():
                return parts[1]

        results = await self._search_games(raw_input, limit=1)
        if results:
            return str(results[0]["id"])
        return None

    # ================= МНОГОУРОВНЕВЫЙ ПАРСИНГ ДОСТИЖЕНИЙ (6 ИСТОЧНИКОВ + 3 HTML-ПАРСЕРА) =================

    @staticmethod
    def _has_cyrillic(text: str) -> bool:
        return bool(re.search(r"[а-яА-ЯёЁ]", text or ""))

    @classmethod
    def _count_cyrillic_schema(cls, smap: dict[str, dict]) -> int:
        if not smap:
            return 0
        return sum(
            1
            for v in smap.values()
            if isinstance(v, dict)
            and (cls._has_cyrillic(v.get("display_name", "")) or cls._has_cyrillic(v.get("description", "")))
        )

    @staticmethod
    def _norm_ach_key(name: str) -> str:
        return re.sub(r"[^a-z0-9]", "", (name or "").lower())

    @staticmethod
    def _strip_ach_prefix(name: str) -> str:
        s = re.sub(r"^(?:ach_|achievement_|stat_|tf_|hl2_|cs_|portal_|l4d_|dota_|new_achievement_\d+_\d+_?)", "", (name or "").lower())
        return re.sub(r"[^a-z0-9]", "", s)

    def _parse_achievements_html_any(self, page_html: str) -> dict[str, dict]:
        """
        Трёхуровневый парсер HTML-страницы достижений Steam Community:
        1) Стековый HTMLParser (_SteamAchievementsHTMLParser) — не зависит от порядка атрибутов и пробелов.
        2) Терпимый regex-парсер по блокам achieveTxtHolder / achieveRow.
        3) Извлечение встроенных JSON-объектов (если страница отдана в новом WebUI-формате).
        """
        out: dict[str, dict] = {}
        if not page_html:
            return out

        # Парсер 1: стековый HTMLParser
        try:
            parser = _SteamAchievementsHTMLParser()
            parser.feed(page_html)
            for idx, item in enumerate(parser.achievements):
                out[f"__idx_{idx}"] = {
                    "apiname": "",
                    "display_name": item["display_name"],
                    "description": item.get("description", ""),
                    "percent": item.get("percent"),
                    "icon_stem": item.get("icon_stem", ""),
                    "order": idx,
                }
        except Exception as e:
            logger.debug(f"Achievements HTMLParser error: {e}")

        if out:
            return out

        # Парсер 2: терпимый regex по achieveTxtHolder / achieveRow (любой порядок атрибутов)
        blocks = re.split(r'<div\b[^>]*class=["\'][^"\']*\bachieve(?:Row|TxtHolder)\b[^"\']*["\'][^>]*>', page_html, flags=re.IGNORECASE)[1:]
        for idx, blk in enumerate(blocks):
            blk = blk[:3000]
            m_title = re.search(r"<h3\b[^>]*>(.*?)</h3>", blk, re.DOTALL | re.IGNORECASE)
            if not m_title:
                m_title = re.search(r'class=["\'][^"\']*\bachieveTxt\b[^"\']*["\'][^>]*>.*?<div[^>]*>(.*?)</div>', blk, re.DOTALL | re.IGNORECASE)
            m_desc = re.search(r"<h5\b[^>]*>(.*?)</h5>", blk, re.DOTALL | re.IGNORECASE)
            m_pct = re.search(r'class=["\'][^"\']*\bachievePercent\b[^"\']*["\'][^>]*>\s*([^<]+)<', blk, re.IGNORECASE)
            m_img = re.search(r'<img\b[^>]*src=["\']([^"\']+/(?:apps|images)/[^"\']+)["\']', blk, re.IGNORECASE)
            if m_title:
                dname = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", m_title.group(1)))).strip()
                desc = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", m_desc.group(1)))).strip() if m_desc else ""
                pct_val = _SteamAchievementsHTMLParser._parse_percent(m_pct.group(1)) if m_pct else None
                icon_stem = _SteamAchievementsHTMLParser._extract_icon_stem(m_img.group(1)) if m_img else ""
                if dname:
                    out[f"__idx_{idx}"] = {
                        "apiname": "",
                        "display_name": dname,
                        "description": desc,
                        "percent": pct_val,
                        "icon_stem": icon_stem,
                        "order": idx,
                    }

        if out:
            return out

        # Парсер 3: поиск встроенных JSON-данных достижений в HTML-атрибутах / скриптах
        for pat in (
            r'data-achievements=["\']([^"\']+)["\']',
            r'data-rgachievements=["\']([^"\']+)["\']',
            r'g_rgAchievements\s*=\s*(\[.*?\]);',
        ):
            m_j = re.search(pat, page_html, re.DOTALL | re.IGNORECASE)
            if not m_j:
                continue
            try:
                parsed = json.loads(html.unescape(m_j.group(1)))
                arr = parsed.get("achievements", []) if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
                for idx, a in enumerate(arr):
                    if not isinstance(a, dict):
                        continue
                    apiname = (a.get("internal_name") or a.get("name") or a.get("apiName") or "").strip()
                    dname = (a.get("localized_name") or a.get("displayName") or a.get("title") or "").strip()
                    desc = (a.get("localized_desc") or a.get("description") or "").strip()
                    pct_val = _SteamAchievementsHTMLParser._parse_percent(str(a.get("player_percent_unlocked") or a.get("percent") or ""))
                    if dname:
                        k = apiname.lower() if apiname else f"__idx_{idx}"
                        out[k] = {
                            "apiname": apiname,
                            "display_name": dname,
                            "description": desc,
                            "percent": pct_val,
                            "icon_stem": "",
                            "order": idx,
                        }
                if out:
                    break
            except Exception:
                continue

        return out

    async def _fetch_ach_html(self, appid: str, lang: str) -> dict[str, dict]:
        """Загружает и парсит официальную витрину достижений Steam Community (с учётом редиректов и cookie языка)."""
        req_headers = {
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.6" if lang == "russian" else "en-US,en;q=0.9",
        }
        req_cookies = {"Steam_Language": lang}

        urls = [
            f"https://steamcommunity.com/stats/{appid}/achievements/?l={lang}",
            f"https://steamcommunity.com/stats/{appid}/achievements/?l={lang}&tab=achievements",
        ]
        if str(appid) == "440":
            urls.insert(0, f"https://steamcommunity.com/stats/TF2/achievements/?l={lang}")
        for url in urls:
            page_html = await self._fetch(
                url,
                retry_429=True,
                headers=req_headers,
                cookies=req_cookies,
                max_bytes=8_000_000,
            )
            if not page_html:
                continue
            parsed = self._parse_achievements_html_any(page_html)
            if parsed:
                return parsed
            # Если Steam перенаправил на канонический slug (напр. /stats/TF2/achievements), пробуем канонический URL с ?l={lang}
            m_canon = re.search(r'steamcommunity\.com/stats/([a-zA-Z0-9_-]+)/achievements', page_html)
            if m_canon and m_canon.group(1) != str(appid):
                slug = m_canon.group(1)
                slug_html = await self._fetch(
                    f"https://steamcommunity.com/stats/{slug}/achievements/?l={lang}",
                    retry_429=True,
                    headers=req_headers,
                    cookies=req_cookies,
                    max_bytes=8_000_000,
                )
                if slug_html:
                    parsed_slug = self._parse_achievements_html_any(slug_html)
                    if parsed_slug:
                        return parsed_slug
        return {}

    async def _fetch_ach_schema_api(self, appid: str, lang: str, version: str = "v2") -> dict[str, dict]:
        """Получает схему достижений через официальный ISteamUserStats/GetSchemaForGame/{v2|v1}."""
        api_key = self.config["steam_api_key"]
        if not api_key:
            return {}

        lang_variants = [lang]
        if lang == "russian":
            lang_variants.append("ru")
        elif lang == "english":
            lang_variants.append("en")
            lang_variants.append("")

        best: dict[str, dict] = {}
        best_cyr = -1
        for l_code in lang_variants:
            l_part = f"&l={l_code}" if l_code else ""
            data = await self._fetch(
                f"https://api.steampowered.com/ISteamUserStats/GetSchemaForGame/{version}/"
                f"?key={api_key}&appid={appid}{l_part}&format=json",
                as_json=True,
                retry_429=True,
                max_bytes=8_000_000,
            )
            achs = (
                (data or {})
                .get("game", {})
                .get("availableGameStats", {})
                .get("achievements", [])
            )
            if not isinstance(achs, list) or not achs:
                continue
            cur_map: dict[str, dict] = {}
            for idx, a in enumerate(achs):
                if not isinstance(a, dict):
                    continue
                apiname = (a.get("name") or "").strip()
                dname = (a.get("displayName") or "").strip()
                desc = (a.get("description") or "").strip()
                icon_stem = _SteamAchievementsHTMLParser._extract_icon_stem(a.get("icon") or "")
                if apiname and dname:
                    cur_map[apiname.lower()] = {
                        "apiname": apiname,
                        "display_name": dname,
                        "description": desc,
                        "percent": None,
                        "icon_stem": icon_stem,
                        "order": idx,
                    }
            if cur_map:
                cyr = self._count_cyrillic_schema(cur_map)
                if cyr > best_cyr:
                    best = cur_map
                    best_cyr = cyr
                if lang == "russian" and cyr > 0:
                    return best
                if lang != "russian":
                    return best
        return best

    async def _fetch_ach_player_service_api(self, appid: str, lang: str) -> dict[str, dict]:
        """Получает схему достижений через IPlayerService/GetGameAchievements/v1 (query + input_json)."""
        api_key = self.config["steam_api_key"]
        urls: list[str] = []
        inp_json = quote(json.dumps({"appid": int(appid), "language": lang}, separators=(",", ":"))) if str(appid).isdigit() else ""

        if api_key:
            urls.append(
                f"https://api.steampowered.com/IPlayerService/GetGameAchievements/v1/"
                f"?key={api_key}&appid={appid}&language={lang}"
            )
            if inp_json:
                urls.append(
                    f"https://api.steampowered.com/IPlayerService/GetGameAchievements/v1/"
                    f"?key={api_key}&input_json={inp_json}"
                )
        urls.append(
            f"https://api.steampowered.com/IPlayerService/GetGameAchievements/v1/"
            f"?appid={appid}&language={lang}"
        )
        if inp_json:
            urls.append(
                f"https://api.steampowered.com/IPlayerService/GetGameAchievements/v1/"
                f"?input_json={inp_json}"
            )

        for url in urls:
            data = await self._fetch(url, as_json=True, retry_429=True, max_bytes=8_000_000)
            achs = (data or {}).get("response", {}).get("achievements", [])
            if not isinstance(achs, list) or not achs:
                continue
            out: dict[str, dict] = {}
            for idx, a in enumerate(achs):
                if not isinstance(a, dict):
                    continue
                apiname = (a.get("internal_name") or a.get("name") or "").strip()
                dname = (a.get("localized_name") or a.get("displayName") or "").strip()
                desc = (a.get("localized_desc") or a.get("description") or "").strip()
                pct_val = _SteamAchievementsHTMLParser._parse_percent(str(a.get("player_percent_unlocked") or ""))
                icon_stem = _SteamAchievementsHTMLParser._extract_icon_stem(a.get("icon") or "")
                if apiname and dname:
                    out[apiname.lower()] = {
                        "apiname": apiname,
                        "display_name": dname,
                        "description": desc,
                        "percent": pct_val,
                        "icon_stem": icon_stem,
                        "order": idx,
                    }
            if out:
                return out
        return {}

    async def _fetch_ach_steamhunters(self, appid: str) -> dict[str, dict]:
        """Публичное резервное зеркало официальных английских названий и описаний достижений (SteamHunters API)."""
        data = await self._fetch(
            f"https://steamhunters.com/api/public/apps/{appid}/achievements",
            as_json=True,
            retry_429=True,
            max_bytes=8_000_000,
        )
        arr = data if isinstance(data, list) else ((data or {}).get("achievements", []) if isinstance(data, dict) else [])
        out: dict[str, dict] = {}
        if not isinstance(arr, list):
            return out
        for idx, a in enumerate(arr):
            if not isinstance(a, dict):
                continue
            apiname = (a.get("apiName") or a.get("name") or "").strip()
            dname = (a.get("name") or a.get("displayName") or "").strip()
            if apiname and dname == apiname and a.get("displayName"):
                dname = str(a["displayName"]).strip()
            desc = (a.get("description") or "").strip()
            pct_val = None
            for pk in ("steamPercentage", "percentage", "percent"):
                if a.get(pk) is not None:
                    try:
                        pct_val = float(a[pk])
                        break
                    except (ValueError, TypeError):
                        pass
            if dname:
                k = apiname.lower() if apiname else f"__idx_{idx}"
                out[k] = {
                    "apiname": apiname,
                    "display_name": dname,
                    "description": desc,
                    "percent": pct_val,
                    "icon_stem": "",
                    "order": idx,
                }
        return out

    async def _get_achievement_schema(self, appid: str) -> dict[str, dict]:
        """
        6-уровневое получение официальных названий и описаний достижений Steam:
        1) ISteamUserStats/GetSchemaForGame/v2 (russian -> ru)
        2) Steam Community HTML витрина /stats/{appid}/achievements/?l=russian (стековый HTMLParser + regex + JSON)
        3) IPlayerService/GetGameAchievements/v1 (russian, query + input_json)
        4) ISteamUserStats/GetSchemaForGame/v1 (legacy russian)
        5) Официальный английский из уровней 1–3 (если русской локализации нет или она недоступна)
        6) Публичное зеркало SteamHunters API (официальные английские названия/описания, если все эндпоинты Valve недоступны)
        """
        cache_key = f"ach_schema_v4_{appid}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        async with self._get_inflight_lock(cache_key):
            cached = self._get_cache(cache_key)
            if cached is not None:
                return cached

            best_schema: dict[str, dict] = {}
            best_cyr = 0

            def _consider(candidate: dict[str, dict]):
                nonlocal best_schema, best_cyr
                if not candidate:
                    return
                cyr = self._count_cyrillic_schema(candidate)
                if not best_schema or cyr > best_cyr or (cyr == best_cyr and len(candidate) > len(best_schema)):
                    best_schema = candidate
                    best_cyr = cyr

            # --- ЭТАП A: Поиск официальной русской локализации ---
            # Параллельно опрашиваем GetSchemaForGame/v2 (если есть ключ) и HTML-витрину сообщества
            t_api_ru = self._fetch_ach_schema_api(appid, "russian", "v2")
            t_html_ru = self._fetch_ach_html(appid, "russian")
            s_api_ru, s_html_ru = await asyncio.gather(t_api_ru, t_html_ru)

            _consider(s_api_ru)
            _consider(s_html_ru)

            # Если оба вернули данные, но у API отсутствуют описания скрытых достижений, дополняем из HTML по совпадению названия/иконки
            if s_api_ru and s_html_ru and best_schema is s_api_ru:
                html_by_title = {v["display_name"].lower(): v for v in s_html_ru.values() if v.get("display_name")}
                html_by_stem = {v["icon_stem"]: v for v in s_html_ru.values() if v.get("icon_stem")}
                for v in best_schema.values():
                    if not v.get("description"):
                        h_match = html_by_title.get(v["display_name"].lower()) or (
                            html_by_stem.get(v["icon_stem"]) if v.get("icon_stem") else None
                        )
                        if h_match and h_match.get("description"):
                            v["description"] = h_match["description"]

            # Уровень 3: IPlayerService/GetGameAchievements/v1 (если кириллицы ещё нет)
            if best_cyr == 0:
                s_ps_ru = await self._fetch_ach_player_service_api(appid, "russian")
                _consider(s_ps_ru)

            # Уровень 4: Legacy GetSchemaForGame/v1 (если кириллицы ещё нет)
            if best_cyr == 0 and self.config["steam_api_key"]:
                s_v1_ru = await self._fetch_ach_schema_api(appid, "russian", "v1")
                _consider(s_v1_ru)

            # --- ЭТАП B: Если русские источники вообще ничего не вернули, берём официальный английский ---
            if not best_schema:
                en_api, en_html = await asyncio.gather(
                    self._fetch_ach_schema_api(appid, "english", "v2"),
                    self._fetch_ach_html(appid, "english"),
                )
                _consider(en_api)
                _consider(en_html)

            if not best_schema:
                _consider(await self._fetch_ach_player_service_api(appid, "english"))

            # --- ЭТАП C: Публичное зеркало SteamHunters (чистый английский, если Valve недоступен) ---
            if not best_schema:
                _consider(await self._fetch_ach_steamhunters(appid))

            # Умное кэширование: русский кэшируем на 24ч, только английский — на 1ч, пустое — не кэшируем вовсе
            if best_schema:
                ttl = 86400 if best_cyr > 0 else 3600
                self._set_cache(cache_key, best_schema, ttl=ttl)
            return best_schema

    def _humanize_ach_code(self, apiname: str) -> str:
        """Резервное форматирование системного кода, если все схемы недоступны."""
        cleaned = re.sub(r"^(?:ACH_|ACHIEVEMENT_|STAT_|NEW_ACHIEVEMENT_\d+_\d+_?)", "", apiname, flags=re.IGNORECASE)
        cleaned = cleaned.replace("_", " ").strip()
        return cleaned.title() if cleaned else apiname

    def _lookup_ach_meta(self, apiname: str, schema_map: dict[str, dict], indexes: dict[str, dict]) -> dict | None:
        if not apiname or not schema_map:
            return None
        low = apiname.lower()
        if low in schema_map:
            return schema_map[low]
        nk = self._norm_ach_key(low)
        if nk and nk in indexes["norm"]:
            return indexes["norm"][nk]
        if nk and nk in indexes["icon"]:
            return indexes["icon"][nk]
        sk = self._strip_ach_prefix(low)
        if sk and sk in indexes["stripped"]:
            return indexes["stripped"][sk]
        return None

    def _build_schema_indexes(self, schema_map: dict[str, dict]) -> dict[str, dict]:
        norm_idx: dict[str, dict] = {}
        icon_idx: dict[str, dict] = {}
        stripped_idx: dict[str, dict] = {}
        for k, v in schema_map.items():
            if not isinstance(v, dict):
                continue
            if not k.startswith("__idx_"):
                nk = self._norm_ach_key(k)
                if nk and nk not in norm_idx:
                    norm_idx[nk] = v
                sk = self._strip_ach_prefix(k)
                if sk and sk not in stripped_idx:
                    stripped_idx[sk] = v
            stem = v.get("icon_stem") or ""
            if stem:
                n_stem = self._norm_ach_key(stem)
                if n_stem and n_stem not in icon_idx:
                    icon_idx[n_stem] = v
                s_stem = self._strip_ach_prefix(stem)
                if s_stem and s_stem not in stripped_idx:
                    stripped_idx[s_stem] = v
        return {"norm": norm_idx, "icon": icon_idx, "stripped": stripped_idx}

    async def _get_enriched_global_achievements(self, appid: str) -> list[dict]:
        """Возвращает глобальные достижения с официальными русскими (или английскими, если перевода нет) названиями и описаниями."""
        enriched_cache_key = f"ach_enriched_v4_{appid}"
        cached = self._get_cache(enriched_cache_key)
        if cached is not None:
            return cached

        glob_task = self._fetch(
            f"https://api.steampowered.com/ISteamUserStats/GetGlobalAchievementPercentagesForApp/v2/?gameid={appid}",
            as_json=True,
            retry_429=True,
            max_bytes=8_000_000,
        )
        schema_task = self._get_achievement_schema(appid)
        glob_res, schema_map = await asyncio.gather(glob_task, schema_task)

        raw_achs = (glob_res or {}).get("achievementpercentages", {}).get("achievements", [])

        def _finalize(items: list[dict], has_real_names: bool) -> list[dict]:
            if items and has_real_names:
                has_ru = any(self._has_cyrillic(x.get("name", "")) or self._has_cyrillic(x.get("description", "")) for x in items)
                self._set_cache(enriched_cache_key, items, ttl=86400 if has_ru else 3600)
            return items

        # Ветка 1: схема получена из HTML-витрины (__idx_...) и содержит проценты
        html_entries = [v for k, v in schema_map.items() if k.startswith("__idx_") and isinstance(v, dict)]
        if html_entries and any(e.get("percent") is not None for e in html_entries):
            html_entries.sort(key=lambda x: (x["percent"] if x.get("percent") is not None else 101.0, x.get("order", 0)))
            res_list = [
                {
                    "apiname": "",
                    "name": e["display_name"],
                    "description": e.get("description", ""),
                    "percent": float(e["percent"]) if e.get("percent") is not None else 0.0,
                    "is_raw_code": False,
                }
                for e in html_entries
            ]
            return _finalize(res_list, True)

        # Ветка 2: глобальные проценты не получены, но схема содержит свои проценты
        if not raw_achs:
            api_entries = [v for k, v in schema_map.items() if isinstance(v, dict) and v.get("display_name")]
            if api_entries:
                api_entries.sort(key=lambda x: (x["percent"] if x.get("percent") is not None else 101.0, x.get("order", 0)))
                res_list = [
                    {
                        "apiname": e.get("apiname", ""),
                        "name": e["display_name"],
                        "description": e.get("description", ""),
                        "percent": float(e["percent"]) if e.get("percent") is not None else 0.0,
                        "is_raw_code": False,
                    }
                    for e in api_entries
                ]
                return _finalize(res_list, True)
            return []

        # Ветка 3: сопоставляем глобальные проценты со схемой по 4 индексам (exact, norm, icon_stem, stripped)
        indexes = self._build_schema_indexes(schema_map)
        enriched: list[dict] = []
        matched_count = 0

        for a in raw_achs:
            apiname = (a.get("name") or "").strip()
            pct = float(a.get("percent", 0))
            meta = self._lookup_ach_meta(apiname, schema_map, indexes)
            if isinstance(meta, dict) and meta.get("display_name"):
                disp = meta["display_name"]
                desc = meta.get("description", "")
                is_raw = False
                matched_count += 1
            else:
                disp = self._humanize_ach_code(apiname)
                desc = ""
                is_raw = True
            enriched.append(
                {
                    "apiname": apiname,
                    "name": disp,
                    "description": desc,
                    "percent": pct,
                    "is_raw_code": is_raw,
                }
            )

        # Если совпадений мало (< 50%), пробуем напрямую схему с процентами или SteamHunters
        if matched_count < len(raw_achs) * 0.5:
            # Пробуем список из самой схемы, если в ней есть проценты
            pct_entries = [
                v for v in schema_map.values()
                if isinstance(v, dict) and v.get("display_name") and v.get("percent") is not None
            ]
            if len(pct_entries) >= len(raw_achs) * 0.5:
                pct_entries.sort(key=lambda x: (x["percent"], x.get("order", 0)))
                res_list = [
                    {
                        "apiname": e.get("apiname", ""),
                        "name": e["display_name"],
                        "description": e.get("description", ""),
                        "percent": float(e["percent"]),
                        "is_raw_code": False,
                    }
                    for e in pct_entries
                ]
                return _finalize(res_list, True)

            # Резервный запрос к SteamHunters для подстановки официальных английских названий вместо сырых кодов
            sh_map = await self._fetch_ach_steamhunters(appid)
            if sh_map:
                sh_indexes = self._build_schema_indexes(sh_map)
                sh_matched = 0
                for item in enriched:
                    if item["is_raw_code"]:
                        m_sh = self._lookup_ach_meta(item["apiname"], sh_map, sh_indexes)
                        if m_sh and m_sh.get("display_name"):
                            item["name"] = m_sh["display_name"]
                            item["description"] = m_sh.get("description", "")
                            item["is_raw_code"] = False
                            sh_matched += 1
                matched_count += sh_matched

        enriched.sort(key=lambda x: x["percent"])
        return _finalize(enriched, matched_count > 0)

    # ================= ПОЛНЫЙ ДИНАМИЧЕСКИЙ ПАРСИНГ ПРОФИЛЯ =================

    def _parse_profile_html_extras(self, html_text: str, profile: dict):
        """Извлекает максимум данных напрямую из HTML страницы профиля (работает без API-ключа)."""
        if not html_text:
            return

        rg_prof = self._extract_js_object(html_text, "g_rgProfileData")
        if isinstance(rg_prof, dict):
            if rg_prof.get("personaname") and not profile.get("name"):
                profile["name"] = html.unescape(str(rg_prof["personaname"]))
            if rg_prof.get("summary") and not profile.get("summary"):
                profile["summary"] = str(rg_prof["summary"])
            m_c = re.search(r"steamcommunity\.com/id/([^/?#]+)", rg_prof.get("url", ""))
            if m_c and not profile.get("custom_url"):
                profile["custom_url"] = m_c.group(1)

        if not profile.get("name"):
            m_name = re.search(r'<span\s+class="actual_persona_name">([^<]+)</span>', html_text)
            if m_name:
                profile["name"] = html.unescape(m_name.group(1).strip())

        if not profile.get("avatar"):
            m_av = re.search(
                r'<div\s+class="playerAvatarAutoSizeInner"[^>]*>.*?<img[^>]+src="([^"]+)"',
                html_text,
                re.DOTALL,
            )
            if m_av:
                profile["avatar"] = m_av.group(1)

        if not profile.get("real_name") or not profile.get("location"):
            m_real = re.search(
                r'<div\s+class="header_real_name[^"]*">(.*?)</div>',
                html_text,
                re.DOTALL,
            )
            if m_real:
                block = m_real.group(1)
                m_bdi = re.search(r"<bdi>([^<]+)</bdi>", block)
                if m_bdi and not profile.get("real_name"):
                    profile["real_name"] = html.unescape(m_bdi.group(1).strip())
                loc_clean = re.sub(r"<bdi>.*?</bdi>", "", block, flags=re.DOTALL)
                loc_clean = re.sub(r"<[^>]+>", " ", loc_clean)
                loc_clean = re.sub(r"\s+", " ", html.unescape(loc_clean)).strip()
                if loc_clean and not profile.get("location"):
                    profile["location"] = loc_clean

        if "level" not in profile:
            lvl_m = re.search(r'<span\s+class="friendPlayerLevelNum">(\d+)</span>', html_text)
            if lvl_m:
                profile["level"] = int(lvl_m.group(1))

        m_badge = re.search(
            r'<div\s+class="favorite_badge_description">\s*<div\s+class="name[^"]*">([^<]+)</div>\s*<div\s+class="xp">([^<]+)</div>',
            html_text,
            re.DOTALL,
        )
        if m_badge:
            profile["featured_badge"] = f"{html.unescape(m_badge.group(1).strip())} ({html.unescape(m_badge.group(2).strip())})"

        m_hdr = re.search(r'<div\s+class="profile_in_game_header">([^<]+)</div>', html_text)
        m_gname = re.search(r'<div\s+class="profile_in_game_name">([^<]+)</div>', html_text)
        if m_hdr:
            profile["html_status_header"] = html.unescape(m_hdr.group(1).strip())
        if m_gname:
            profile["html_game_name"] = html.unescape(m_gname.group(1).strip())

        if "profile_private_info" in html_text and profile.get("privacy") != "public":
            profile["privacy"] = "private"

        counters = re.findall(
            r'<span[^>]*class="count_link_label"[^>]*>(.*?)</span>'
            r'(?:[\s\xa0]|&nbsp;)*'
            r'<span[^>]*class="profile_count_link_total"[^>]*>\s*([\d,\s\xa0]+)\s*</span>',
            html_text,
            re.DOTALL,
        )
        parsed_counters = []
        seen_labels = set()
        for raw_lbl, raw_val in counters:
            lbl = html.unescape(re.sub(r"<[^>]+>", "", raw_lbl)).strip()
            clean_val = re.sub(r"[^\d]", "", raw_val)
            if lbl and clean_val and lbl.lower() not in seen_labels:
                seen_labels.add(lbl.lower())
                parsed_counters.append((lbl, int(clean_val)))
        if parsed_counters:
            profile["counters_list"] = parsed_counters
            profile["counters"] = {k.lower(): v for k, v in parsed_counters}

        comm_cnt_m = re.search(r'id="commentthread_Profile_\d+_totalcount">([\d,\s]+)<', html_text)
        if comm_cnt_m:
            profile["comments_total"] = int(re.sub(r"[^\d]", "", comm_cnt_m.group(1)) or 0)

        ban_blocks = re.findall(
            r'<div\s+class="profile_ban[^"]*">(.*?)</div>',
            html_text,
            re.DOTALL,
        )
        if ban_blocks:
            clean_bans = []
            for b in ban_blocks:
                txt = re.sub(r'<span\s+class="profile_ban_info">.*?</span>', "", b, flags=re.DOTALL)
                txt = re.sub(r"<[^>]+>", " ", txt)
                txt = re.sub(r"\s+", " ", html.unescape(txt)).strip()
                if txt:
                    clean_bans.append(txt)
            if clean_bans:
                profile["html_bans"] = clean_bans

        recent_blocks = re.findall(
            r'<div\s+class="recent_game">(.*?)<div\s+style="clear:\s*both;"></div>\s*</div>',
            html_text,
            re.DOTALL,
        )
        html_recent = []
        for blk in recent_blocks[:6]:
            m_gn = re.search(r'<div\s+class="game_name">\s*<a[^>]+href="[^"]*/app/(\d+)[^"]*"[^>]*>([^<]+)</a>', blk)
            m_det = re.search(r'<div\s+class="game_info_details">(.*?)</div>', blk, re.DOTALL)
            if m_gn:
                det_txt = ""
                if m_det:
                    det_txt = re.sub(r"<br\s*/?>", " • ", m_det.group(1), flags=re.IGNORECASE)
                    det_txt = re.sub(r"<[^>]+>", " ", det_txt)
                    det_txt = re.sub(r"\s+", " ", html.unescape(det_txt)).strip()
                html_recent.append(
                    {
                        "appid": m_gn.group(1),
                        "name": html.unescape(m_gn.group(2).strip()),
                        "details": det_txt,
                    }
                )
        if html_recent:
            profile["recent_html_games"] = html_recent

        m_2w = re.search(r'<div\s+class="recentgame_quicklinks[^"]*">\s*<h2>([^<]+)</h2>', html_text)
        if m_2w:
            profile["html_recent_summary"] = html.unescape(m_2w.group(1).strip())

    async def _get_profile_data(self, steamid: str) -> dict | None:
        cache_key = f"prof_{steamid}"
        cached = self._get_cache(cache_key)
        if cached:
            return cached

        async with self._get_inflight_lock(cache_key):
            cached = self._get_cache(cache_key)
            if cached:
                return cached

            profile = {"steamid": steamid}
            api_key = self.config["steam_api_key"]

            tasks = [
                self._fetch(f"https://steamcommunity.com/profiles/{steamid}/?xml=1"),
                self._fetch(f"https://steamcommunity.com/profiles/{steamid}/?l=russian"),
            ]
            if api_key:
                tasks.extend(
                    [
                        self._fetch(
                            f"https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/"
                            f"?key={api_key}&steamids={steamid}",
                            as_json=True,
                        ),
                        self._fetch(
                            f"https://api.steampowered.com/IPlayerService/GetSteamLevel/v1/"
                            f"?key={api_key}&steamid={steamid}",
                            as_json=True,
                        ),
                        self._fetch(
                            f"https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/"
                            f"?key={api_key}&steamid={steamid}&include_appinfo=1&include_played_free_games=1",
                            as_json=True,
                        ),
                        self._fetch(
                            f"https://api.steampowered.com/IPlayerService/GetRecentlyPlayedGames/v1/"
                            f"?key={api_key}&steamid={steamid}&count=6",
                            as_json=True,
                        ),
                        self._fetch(
                            f"https://api.steampowered.com/ISteamUser/GetPlayerBans/v1/"
                            f"?key={api_key}&steamids={steamid}",
                            as_json=True,
                        ),
                    ]
                )

            results = await asyncio.gather(*tasks)
            xml_text, html_text = results[0], results[1]

            if xml_text:
                xml_patterns = {
                    "name": r"<steamID><!\[CDATA\[(.*?)\]\]></steamID>",
                    "real_name": r"<realName><!\[CDATA\[(.*?)\]\]></realName>",
                    "avatar": r"<avatarFull><!\[CDATA\[(.*?)\]\]></avatarFull>",
                    "online_state": r"<onlineState>(.*?)</onlineState>",
                    "state_msg": r"<stateMessage><!\[CDATA\[(.*?)\]\]></stateMessage>",
                    "privacy": r"<privacyState>(.*?)</privacyState>",
                    "member_since": r"<memberSince>(.*?)</memberSince>",
                    "location": r"<location><!\[CDATA\[(.*?)\]\]></location>",
                    "custom_url": r"<customURL><!\[CDATA\[(.*?)\]\]></customURL>",
                    "summary": r"<summary><!\[CDATA\[(.*?)\]\]></summary>",
                    "hours_2weeks_xml": r"<hoursPlayed2Wk>(.*?)</hoursPlayed2Wk>",
                    "vac_xml": r"<vacBanned>(\d+)</vacBanned>",
                    "trade_xml": r"<tradeBanState>(.*?)</tradeBanState>",
                    "limited_xml": r"<isLimitedAccount>(\d+)</isLimitedAccount>",
                }
                for key, pat in xml_patterns.items():
                    m = re.search(pat, xml_text, re.DOTALL)
                    if m and m.group(1).strip():
                        profile[key] = html.unescape(m.group(1).strip())

                recent_xml = re.findall(
                    r"<mostPlayedGame>\s*<gameName><!\[CDATA\[(.*?)\]\]></gameName>.*?"
                    r"<hoursPlayed>(.*?)</hoursPlayed>\s*<hoursOnRecord>(.*?)</hoursOnRecord>",
                    xml_text,
                    re.DOTALL,
                )
                if recent_xml:
                    profile["recent_xml_games"] = [
                        {
                            "name": html.unescape(g[0].strip()),
                            "hours_2w": g[1].strip(),
                            "hours_total": g[2].strip(),
                        }
                        for g in recent_xml
                    ]

            self._parse_profile_html_extras(html_text, profile)

            if api_key and len(results) >= 7:
                summary_json, level_json, owned_json, recent_json, bans_json = (
                    results[2],
                    results[3],
                    results[4],
                    results[5],
                    results[6],
                )
                ban_players = (bans_json or {}).get("players", [])
                if ban_players and isinstance(ban_players[0], dict):
                    profile["bans_info"] = ban_players[0]
                    self._set_cache(f"bans_{steamid}", ban_players[0])
                players = (summary_json or {}).get("response", {}).get("players", [])
                if players:
                    p = players[0]
                    profile["name"] = p.get("personaname") or profile.get("name")
                    profile["avatar"] = p.get("avatarfull") or profile.get("avatar")
                    profile["real_name"] = p.get("realname") or profile.get("real_name")
                    profile["country"] = p.get("loccountrycode")
                    profile["time_created"] = p.get("timecreated")
                    profile["last_logoff"] = p.get("lastlogoff")
                    profile["game_playing"] = p.get("gameextrainfo")
                    profile["persona_state"] = p.get("personastate", 0)

                    vis_state = p.get("communityvisibilitystate")
                    if vis_state == 3:
                        profile["privacy"] = "public"
                    elif vis_state == 2:
                        profile["privacy"] = "friendsonly"
                    elif vis_state == 1:
                        profile["privacy"] = "private"

                lvl = (level_json or {}).get("response", {}).get("player_level")
                if lvl is not None:
                    profile["level"] = lvl

                owned_resp = (owned_json or {}).get("response", {})
                if owned_resp.get("game_count") is not None:
                    profile["owned_games_count"] = owned_resp["game_count"]
                    games_list = owned_resp.get("games", [])
                    games_list.sort(key=lambda x: x.get("playtime_forever", 0), reverse=True)
                    profile["top_owned_games"] = games_list[:8]
                    profile["all_owned_games_map"] = {
                        int(g["appid"]): {
                            "appid": int(g["appid"]),
                            "name": g.get("name", f"App {g['appid']}"),
                            "playtime": int(g.get("playtime_forever", 0) or 0),
                            "playtime_2w": int(g.get("playtime_2weeks", 0) or 0),
                        }
                        for g in games_list
                    }

                recent_resp = (recent_json or {}).get("response", {})
                if recent_resp.get("games"):
                    profile["recent_api_games"] = recent_resp["games"][:5]

            if not profile.get("name"):
                return None

            profile["is_private"] = profile.get("privacy") in ("private", "friendsonly")
            self._set_cache(cache_key, profile)
            return profile

    async def _get_owned_games_dynamic(self, steamid: str) -> list[dict]:
        """
        100% динамический список игр профиля:
        1) Из GetOwnedGames (если задан API-ключ и библиотека открыта).
        2) Из встроенного JSON var rgGames = [...] на странице /profiles/{steamid}/games/?tab=all (работает без API-ключа!).
        """
        cache_key = f"owned_dyn_{steamid}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        prof = await self._get_profile_data(steamid) or {}
        if prof.get("all_owned_games_map"):
            games = list(prof["all_owned_games_map"].values())
            self._set_cache(cache_key, games)
            return games

        games_html = await self._fetch(
            f"https://steamcommunity.com/profiles/{steamid}/games/?tab=all&l=russian",
            max_bytes=12_000_000,
        )
        games: list[dict] = []
        if games_html:
            raw_list = None
            # 1) Современный Steam React WebUI: data-profile-gameslist="..."
            m_react = re.search(r'data-profile-gameslist=["\']([^"\']+)["\']', games_html)
            if m_react:
                try:
                    parsed_cfg = json.loads(html.unescape(m_react.group(1)))
                    if isinstance(parsed_cfg, dict) and isinstance(parsed_cfg.get("rgGames"), list):
                        raw_list = parsed_cfg["rgGames"]
                except Exception:
                    raw_list = None

            # 2) Фолбэк на классический var rgGames = [...]
            if raw_list is None:
                m = re.search(r"var\s+rgGames\s*=\s*", games_html)
                if m:
                    idx = m.end()
                    while idx < len(games_html) and games_html[idx] in " \t\r\n":
                        idx += 1
                    if idx < len(games_html) and games_html[idx] == "[":
                        try:
                            dec_list, _ = json.JSONDecoder().raw_decode(games_html, idx)
                            if isinstance(dec_list, list):
                                raw_list = dec_list
                        except Exception:
                            raw_list = None

            if isinstance(raw_list, list):
                for item in raw_list:
                    if not isinstance(item, dict) or not item.get("appid"):
                        continue
                    if item.get("playtime_forever") is not None:
                        try:
                            mins = int(str(item["playtime_forever"]).replace(",", "").replace(" ", "").strip())
                        except (ValueError, TypeError):
                            mins = 0
                    else:
                        hrs_str = str(item.get("hours_forever") or "0").replace(",", "").strip()
                        try:
                            mins = int(float(hrs_str) * 60)
                        except ValueError:
                            mins = 0
                    try:
                        mins_2w = int(item.get("playtime_2weeks") or 0)
                    except (ValueError, TypeError):
                        mins_2w = 0
                    games.append(
                        {
                            "appid": int(item["appid"]),
                            "name": html.unescape(str(item.get("name") or f"App {item['appid']}")),
                            "playtime": max(0, mins),
                            "playtime_2w": max(0, mins_2w),
                        }
                    )

        self._set_cache(cache_key, games)
        return games

    async def _get_profile_comments(self, steamid: str) -> tuple[list[dict], int]:
        """3-уровневый парсер комментариев профиля Steam."""
        cache_key = f"comments_{steamid}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        comments_html = ""
        total_count = 0
        req_headers = {
            "Referer": f"https://steamcommunity.com/profiles/{steamid}/",
            "X-Requested-With": "XMLHttpRequest",
        }

        ajax_url = f"https://steamcommunity.com/comment/Profile/render/{steamid}/-1/"
        ajax_data = await self._fetch(
            ajax_url,
            as_json=True,
            method="POST",
            data={"start": "0", "count": "30", "feature2": "-1", "l": "russian"},
            headers=req_headers,
        )
        if not (isinstance(ajax_data, dict) and ajax_data.get("success") and ajax_data.get("comments_html")):
            ajax_data = await self._fetch(
                f"{ajax_url}?start=0&count=30&feature2=-1&l=russian",
                as_json=True,
                headers=req_headers,
            )

        if isinstance(ajax_data, dict) and ajax_data.get("success"):
            comments_html = ajax_data.get("comments_html", "")
            total_count = int(ajax_data.get("total_count", 0) or 0)

        if not comments_html:
            all_html = await self._fetch(f"https://steamcommunity.com/profiles/{steamid}/allcomments?l=russian")
            if all_html:
                comments_html = all_html
                m_cnt = re.search(r'id="commentthread_Profile_\d+_totalcount">([\d,\s]+)<', all_html)
                if m_cnt:
                    total_count = int(re.sub(r"[^\d]", "", m_cnt.group(1)) or 0)

        if not comments_html:
            page_html = await self._fetch(f"https://steamcommunity.com/profiles/{steamid}/?l=russian")
            if page_html:
                comments_html = page_html
                m_cnt = re.search(r'id="commentthread_Profile_\d+_totalcount">([\d,\s]+)<', page_html)
                if m_cnt:
                    total_count = int(re.sub(r"[^\d]", "", m_cnt.group(1)) or 0)

        comments = []
        if comments_html:
            parser = _SteamCommentParser()
            parser.feed(comments_html)
            comments = parser.comments

        if total_count < len(comments):
            total_count = len(comments)

        result = (comments, total_count)
        self._set_cache(cache_key, result)
        return result

    async def _get_profile_inventory(self, steamid: str) -> dict:
        """100% динамический парсер инвентаря Steam с сохранением всех contextid для каждой игры."""
        cache_key = f"inv_{steamid}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        inv_url = f"https://steamcommunity.com/profiles/{steamid}/inventory/?l=russian"
        html_text = await self._fetch(inv_url)

        items_by_game: list[dict] = []
        status = "ok"

        if html_text:
            app_ctx = self._extract_js_object(html_text, "g_rgAppContextData")
            if isinstance(app_ctx, dict) and app_ctx:
                for appid_str, app_info in app_ctx.items():
                    if not isinstance(app_info, dict):
                        continue
                    gname = html.unescape(str(app_info.get("name") or f"App {appid_str}"))
                    total_assets = 0
                    ctx_list: list[tuple[str, int]] = []

                    contexts = app_info.get("rgContexts", {})
                    if isinstance(contexts, dict) and contexts:
                        for cid_str, ctx in contexts.items():
                            if not isinstance(ctx, dict):
                                continue
                            try:
                                cnt = int(ctx.get("asset_count", 0) or 0)
                            except (ValueError, TypeError):
                                cnt = 0
                            cid_clean = str(ctx.get("id") or cid_str)
                            if cnt > 0:
                                total_assets += cnt
                                ctx_list.append((cid_clean, cnt))
                    else:
                        try:
                            total_assets = int(app_info.get("asset_count", 0) or 0)
                        except (ValueError, TypeError):
                            total_assets = 0
                        if total_assets > 0:
                            ctx_list.append(("2", total_assets))

                    # Если rgContexts пуст или отдал 0, но у игры есть asset_count
                    if total_assets == 0:
                        try:
                            fallback_cnt = int(app_info.get("asset_count", 0) or 0)
                        except (ValueError, TypeError):
                            fallback_cnt = 0
                        if fallback_cnt > 0:
                            total_assets = fallback_cnt
                            if not ctx_list:
                                ctx_list.append(("2", fallback_cnt))

                    if total_assets > 0:
                        ctx_list.sort(key=lambda x: x[1], reverse=True)
                        # Для Steam Community (753) всегда проверяем стандартные контексты 1 (гифты), 6 (карточки/смайлы/фоны), 2
                        all_cids = [c[0] for c in ctx_list]
                        if str(appid_str) == "753":
                            for extra_cid in ("6", "1", "2"):
                                if extra_cid not in all_cids:
                                    all_cids.append(extra_cid)
                        items_by_game.append(
                            {
                                "appid": str(appid_str),
                                "contextid": all_cids[0] if all_cids else "2",
                                "contexts": all_cids or ["2"],
                                "name": gname,
                                "count": total_assets,
                            }
                        )
                items_by_game.sort(key=lambda x: x["count"], reverse=True)
            else:
                low_html = html_text.lower()
                if any(
                    marker in low_html
                    for marker in (
                        "profile_private_info",
                        "this inventory is not available",
                        "инвентарь скрыт",
                        "inventory is currently private",
                        "currently private",
                    )
                ):
                    status = "private"

        if not items_by_game and status != "private":
            prof = await self._get_profile_data(steamid) or {}
            candidate_apps: list[tuple[str, str]] = []
            seen_aids: set[str] = set()

            for g in prof.get("top_owned_games", [])[:6]:
                aid = str(g.get("appid", ""))
                if aid and aid not in seen_aids:
                    seen_aids.add(aid)
                    candidate_apps.append((aid, g.get("name") or f"App {aid}"))

            for g in prof.get("recent_html_games", [])[:5]:
                aid = str(g.get("appid", ""))
                if aid and aid not in seen_aids:
                    seen_aids.add(aid)
                    candidate_apps.append((aid, g.get("name") or f"App {aid}"))

            if candidate_apps:
                ref_headers = {"Referer": f"https://steamcommunity.com/profiles/{steamid}/inventory/"}
                sem = asyncio.Semaphore(2)

                async def _probe(aid: str, gname: str):
                    async with sem:
                        res = await self._fetch(
                            f"https://steamcommunity.com/inventory/{steamid}/{aid}/2?l=russian&count=1",
                            as_json=True,
                            headers=ref_headers,
                        )
                    if isinstance(res, dict) and res.get("success") == 1:
                        cnt = int(res.get("total_inventory_count", 0) or 0)
                        if cnt > 0:
                            return {
                                "appid": aid,
                                "contextid": "2",
                                "contexts": ["2"],
                                "name": gname,
                                "count": cnt,
                            }
                    return None

                probed = await asyncio.gather(*[_probe(a, n) for a, n in candidate_apps])
                items_by_game = [p for p in probed if p]
                items_by_game.sort(key=lambda x: x["count"], reverse=True)

            if not items_by_game:
                status = "empty_or_private"

        result = {
            "status": status,
            "games": items_by_game,
            "total_items": sum(g["count"] for g in items_by_game),
        }
        self._set_cache(cache_key, result)
        return result

    async def _get_inventory_items_preview(self, steamid: str, appid: str, contextids: list[str]) -> list[dict]:
        """Загружает предметы по всем доступным контекстам выбранного раздела инвентаря."""
        ctx_key = "_".join(contextids)
        cache_key = f"inv_items_{steamid}_{appid}_{ctx_key}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        grouped: dict[str, dict] = {}
        headers = {"Referer": f"https://steamcommunity.com/profiles/{steamid}/inventory/"}

        for cid in contextids[:6]:
            start_assetid = None
            for _page_guard in range(3):  # до 300 предметов на контекст без перегрузки API
                url = f"https://steamcommunity.com/inventory/{steamid}/{appid}/{cid}?l=russian&count=100"
                if start_assetid:
                    url += f"&start_assetid={quote(str(start_assetid))}"
                data = await self._fetch(url, as_json=True, retry_429=True, headers=headers)
                if not isinstance(data, dict) or data.get("success") != 1:
                    break

                desc_map = {}
                for d in data.get("descriptions", []):
                    key = f"{d.get('classid')}_{d.get('instanceid', '0')}"
                    desc_map[key] = d

                for asset in data.get("assets", []):
                    key = f"{asset.get('classid')}_{asset.get('instanceid', '0')}"
                    d = desc_map.get(key)
                    if not d:
                        continue
                    name = d.get("market_name") or d.get("name") or "Предмет"
                    amt = int(asset.get("amount", 1) or 1)
                    if name not in grouped:
                        grouped[name] = {
                            "name": name,
                            "count": 0,
                            "tradable": bool(d.get("tradable")),
                            "marketable": bool(d.get("marketable")),
                            "type": d.get("type", ""),
                        }
                    grouped[name]["count"] += amt

                if data.get("more_items") and data.get("last_assetid"):
                    start_assetid = data["last_assetid"]
                    await asyncio.sleep(0.35)
                else:
                    break

        items = sorted(grouped.values(), key=lambda x: (-x["count"], x["name"]))
        if items:
            self._set_cache(cache_key, items)
        return items

    async def _get_friends_data(self, steamid: str) -> list[dict]:
        cache_key = f"friends_unified_{steamid}"
        cached = self._get_cache(cache_key)
        if cached is not None:
            return cached

        api_key = self.config["steam_api_key"]
        friends: list[dict] = []

        if api_key:
            url = (
                f"https://api.steampowered.com/ISteamUser/GetFriendList/v1/"
                f"?key={api_key}&steamid={steamid}&relationship=friend"
            )
            data = await self._fetch(url, as_json=True)
            friends_raw = (data or {}).get("friendslist", {}).get("friends", [])
            if friends_raw:
                friends = [{"steamid": f["steamid"], "from_api": True} for f in friends_raw]

        if not friends:
            html_text = await self._fetch(f"https://steamcommunity.com/profiles/{steamid}/friends/?l=russian")
            if html_text:
                parser = _SteamFriendsHTMLParser()
                parser.feed(html_text)
                friends = parser.friends
                friends.sort(
                    key=lambda f: 0 if f["state"] == "in-game" else 1 if f["state"] == "online" else 2
                )

        self._set_cache(cache_key, friends)
        return friends

    async def _get_bans_data(self, steamid: str) -> dict:
        cache_key = f"bans_{steamid}"
        cached = self._get_cache(cache_key)
        if cached:
            return cached

        api_key = self.config["steam_api_key"]
        if api_key:
            url = (
                f"https://api.steampowered.com/ISteamUser/GetPlayerBans/v1/"
                f"?key={api_key}&steamids={steamid}"
            )
            data = await self._fetch(url, as_json=True)
            players = (data or {}).get("players", [])
            if players:
                self._set_cache(cache_key, players[0])
                return players[0]

        prof = await self._get_profile_data(steamid) or {}
        fallback = {
            "VACBanned": prof.get("vac_xml") == "1",
            "NumberOfVACBans": 1 if prof.get("vac_xml") == "1" else 0,
            "DaysSinceLastBan": 0,
            "NumberOfGameBans": 0,
            "CommunityBanned": False,
            "EconomyBan": prof.get("trade_xml", "none").lower(),
            "html_bans": prof.get("html_bans", []),
            "fallback_mode": True,
        }
        self._set_cache(cache_key, fallback)
        return fallback

    # ================= ДАННЫЕ ИГР, ОБНОВЛЕНИЯ, PROTONDB, ЦЕНЫ =================

    async def _get_protondb_rating(self, appid: str) -> dict:
        cache_key = f"proton_{appid}"
        cached = self._get_cache(cache_key, custom_ttl=3600)
        if cached is not None:
            return cached
        data = await self._fetch(
            f"https://www.protondb.com/api/v1/reports/summaries/{appid}.json",
            as_json=True,
        )
        res = data if isinstance(data, dict) else {}
        self._set_cache(cache_key, res, ttl=3600)
        return res

    async def _get_game_store_tags(self, appid: str) -> list[str]:
        """Динамически парсит пользовательские теги со страницы игры в Steam Store."""
        cache_key = f"tags_{appid}"
        cached = self._get_cache(cache_key, custom_ttl=3600)
        if cached is not None:
            return cached
        page_html = await self._fetch(f"https://store.steampowered.com/app/{appid}/?l=russian")
        tags = []
        if page_html:
            raw_tags = re.findall(r'<a[^>]*class="app_tag"[^>]*>(.*?)</a>', page_html, re.DOTALL)
            for t in raw_tags[:12]:
                clean = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", t))).strip()
                if clean:
                    tags.append(clean)
        self._set_cache(cache_key, tags, ttl=3600)
        return tags

    async def _get_game_updates(self, appid: str) -> list[dict]:
        """
        5-уровневый динамический парсер обновлений, патчноутов и devblog-анонсов Steam:
        1) Steam Partner Events AJAX API (store.steampowered.com/events/ajaxgetpartnereventspageable/) —
           основной источник для Rust, CS2, Dota 2, DayZ и современных игр (event_type 12/13/14 = патчноуты и крупные обновления).
        2) ISteamNews/GetNewsForApp/v2 с фильтром steam_community_announcements.
        3) ISteamNews/GetNewsForApp/v2 по всем лентам новостей (включая официальные блоги разработчиков).
        4) Официальный RSS-поток сообщества Steam (steamcommunity.com/games/{appid}/rss/).
        5) Встроенные JSON-события со страницы store.steampowered.com/news/app/{appid}.
        """
        cache_key = f"updates_{appid}"
        cached = self._get_cache(cache_key, custom_ttl=900)
        if cached is not None:
            return cached

        async with self._get_inflight_lock(cache_key):
            cached = self._get_cache(cache_key, custom_ttl=900)
            if cached is not None:
                return cached
            return await self._fetch_game_updates_uncached(appid, cache_key)

    async def _fetch_game_updates_uncached(self, appid: str, cache_key: str) -> list[dict]:
        updates: list[dict] = []
        seen_gids: set[str] = set()
        seen_signatures: set[str] = set()
        seen_body_fps: set[str] = set()

        def _push_update(gid: str, title: str, ts: int, body: str, url_str: str) -> bool:
            clean_t = re.sub(r"\s+", " ", html.unescape(title or "")).strip()
            if not clean_t:
                return False
            date_str = self._fmt_ts(ts, "%d.%m.%Y") if ts else "N/A"
            norm_t = re.sub(r"[^a-zа-яё0-9]+", " ", clean_t.lower()).strip()
            sig = f"{date_str}|{norm_t}"

            plain_body = re.sub(r"\[[^\]]+\]|<[^>]+>", " ", html.unescape(body or ""))
            plain_body = re.sub(r"\s+", " ", plain_body).strip().lower()
            body_fp = f"{date_str}|{plain_body[:140]}" if len(plain_body) >= 35 else ""

            if (gid and gid in seen_gids) or sig in seen_signatures or (body_fp and body_fp in seen_body_fps):
                return False

            if gid:
                seen_gids.add(gid)
            seen_signatures.add(sig)
            if body_fp:
                seen_body_fps.add(body_fp)

            updates.append(
                {
                    "gid": gid or str(len(updates)),
                    "title": clean_t,
                    "date": date_str,
                    "timestamp": ts,
                    "version": self._extract_version_from_text(clean_t, body),
                    "contents": body,
                    "url": self._validate_url(url_str),
                }
            )
            return True

        keywords = (
            "patch", "update", "hotfix", "release", "build", "changelog", "notes",
            "devblog", "wipe", "season", "state of the game", "labor of love",
            "патч", "обновлен", "фикс", "исправлен", "верси", "вайп", "сезон", "список изменений",
        )

        # --- УРОВЕНЬ 1: Steam Adjacent Partner Events API (работает без clan_accountid для всех игр: Terraria, Rust, CS2 и др.) ---
        for lang_try in ("russian", "english"):
            adj_url = (
                f"https://store.steampowered.com/events/ajaxgetadjacentpartnerevents/"
                f"?appid={appid}&count_before=0&count_after=15&l={lang_try}"
            )
            adj_data = await self._fetch(adj_url, as_json=True, max_bytes=12_000_000)
            events = (adj_data or {}).get("events", []) if isinstance(adj_data, dict) else []
            if events:
                patch_events = []
                other_events = []
                for ev in events:
                    if not isinstance(ev, dict):
                        continue
                    etype = int(ev.get("event_type") or 0)
                    ann = ev.get("announcement_body") or {}
                    headline = (ann.get("headline") or ev.get("event_name") or "").strip()
                    if etype in (12, 13, 14) or any(k in headline.lower() for k in keywords):
                        patch_events.append(ev)
                    else:
                        other_events.append(ev)

                for ev in (patch_events + other_events):
                    ann = ev.get("announcement_body") or {}
                    title = (ann.get("headline") or ev.get("event_name") or "").strip()
                    body = ann.get("body") or ""
                    ts = int(ann.get("posttime") or ev.get("rtime32_start_time") or 0)
                    gid = str(ann.get("gid") or ev.get("gid") or "")
                    _push_update(
                        gid=gid,
                        title=title,
                        ts=ts,
                        body=body,
                        url_str=f"https://store.steampowered.com/news/app/{appid}/view/{gid}" if gid else "",
                    )
                    if len(updates) >= 8:
                        break
            if updates:
                break

        # --- УРОВЕНЬ 2 и 3: ISteamNews / GetNewsForApp/v2 (с maxlength=10000 и max_bytes=12MB против обрезки гигантских постов) ---
        if len(updates) < 5:
            news_ann, news_all = await asyncio.gather(
                self._fetch(
                    f"https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
                    f"?appid={appid}&count=20&maxlength=10000&feeds=steam_community_announcements",
                    as_json=True,
                    max_bytes=12_000_000,
                ),
                self._fetch(
                    f"https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
                    f"?appid={appid}&count=20&maxlength=10000",
                    as_json=True,
                    max_bytes=12_000_000,
                ),
            )
            items_ann = (news_ann or {}).get("appnews", {}).get("newsitems", [])
            items_all = (news_all or {}).get("appnews", {}).get("newsitems", [])
            combined_items = items_ann + [it for it in items_all if it not in items_ann]

            for item in combined_items:
                tags = [t.lower() for t in item.get("tags", [])]
                title = item.get("title", "").strip()
                body = item.get("contents", "")
                feed_name = (item.get("feedname") or "").lower()
                is_patch = (
                    "patchnotes" in tags
                    or feed_name == "steam_community_announcements"
                    or any(k in title.lower() for k in keywords)
                )
                if is_patch:
                    _push_update(
                        gid=str(item.get("gid", "")),
                        title=title,
                        ts=int(item.get("date", 0) or 0),
                        body=body,
                        url_str=item.get("url", ""),
                    )
                    if len(updates) >= 8:
                        break

            # Если патч-фильтры не сработали, берём свежие анонсы как есть
            if not updates and combined_items:
                for item in combined_items:
                    _push_update(
                        gid=str(item.get("gid", "")),
                        title=item.get("title", "").strip(),
                        ts=int(item.get("date", 0) or 0),
                        body=item.get("contents", ""),
                        url_str=item.get("url", ""),
                    )
                    if len(updates) >= 8:
                        break

        # --- УРОВЕНЬ 4: Официальный RSS-поток сообщества Steam (steamcommunity.com/games/{appid}/rss/) ---
        if not updates:
            rss_xml = await self._fetch(f"https://steamcommunity.com/games/{appid}/rss/", max_bytes=8_000_000)
            if rss_xml and "<item>" in rss_xml:
                rss_items = re.findall(r"<item>(.*?)</item>", rss_xml, re.DOTALL)
                for r_item in rss_items[:12]:
                    m_t = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", r_item, re.DOTALL)
                    m_d = re.search(r"<description>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</description>", r_item, re.DOTALL)
                    m_l = re.search(r"<link>(.*?)</link>", r_item, re.DOTALL)
                    m_p = re.search(r"<pubDate>(.*?)</pubDate>", r_item, re.DOTALL)
                    m_g = re.search(r"<guid[^>]*>(.*?)</guid>", r_item, re.DOTALL)
                    r_title = m_t.group(1).strip() if m_t else ""
                    r_body = m_d.group(1).strip() if m_d else ""
                    r_link = m_l.group(1).strip() if m_l else ""
                    r_gid = ""
                    if m_g:
                        m_gid_num = re.search(r"(\d{10,25})", m_g.group(1))
                        r_gid = m_gid_num.group(1) if m_gid_num else m_g.group(1).strip()
                    r_ts = 0
                    if m_p:
                        try:
                            from email.utils import parsedate_to_datetime
                            r_ts = int(parsedate_to_datetime(m_p.group(1).strip()).timestamp())
                        except Exception:
                            r_ts = 0
                    _push_update(gid=r_gid, title=r_title, ts=r_ts, body=r_body, url_str=r_link)
                    if len(updates) >= 8:
                        break

        # --- УРОВЕНЬ 5: Встроенный JSON новостей со страницы store.steampowered.com/news/app/{appid} ---
        if not updates:
            news_html = await self._fetch(
                f"https://store.steampowered.com/news/app/{appid}?l=russian",
                max_bytes=8_000_000,
            )
            if news_html:
                for pat in (r'data-initialevents="([^"]+)"', r'data-initial_events="([^"]+)"'):
                    m_init = re.search(pat, news_html)
                    if m_init:
                        try:
                            parsed_events = json.loads(html.unescape(m_init.group(1)))
                            events_list = parsed_events.get("events", []) if isinstance(parsed_events, dict) else []
                            for ev in events_list:
                                ann = ev.get("announcement_body") or {}
                                title = (ann.get("headline") or ev.get("event_name") or "Обновление").strip()
                                body = ann.get("body") or ""
                                ts = int(ann.get("posttime") or ev.get("rtime32_start_time") or 0)
                                gid = str(ann.get("gid") or ev.get("gid") or "")
                                _push_update(
                                    gid=gid,
                                    title=title,
                                    ts=ts,
                                    body=body,
                                    url_str=f"https://store.steampowered.com/news/app/{appid}/view/{gid}",
                                )
                                if len(updates) >= 8:
                                    break
                        except Exception:
                            pass
                    if updates:
                        break

        updates.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
        updates = updates[:8]
        if updates:
            self._set_cache(cache_key, updates, ttl=900)
        return updates

    async def _get_gc_and_uptodate_info(self, appid: str) -> dict:
        """
        Уровень 2 проверки (официальные эндпоинты Valve Web API):
        1) IGCVersion_{appid}/GetServerVersion/v1/ (актуальная версия сервера/клиента для игр Valve: TF2 440, Dota 2 570, CS2 730 и др.).
        2) ISteamApps/UpToDateCheck/v1/?appid={appid}&version=0 (проверка актуальной версии протокола/сборки).
        """
        cache_key = f"valve_gc_utd_{appid}"
        cached = self._get_cache(cache_key, custom_ttl=900)
        if cached is not None:
            return cached

        gc_task = self._fetch(
            f"https://api.steampowered.com/IGCVersion_{appid}/GetServerVersion/v1/",
            as_json=True,
        )
        utd_task = self._fetch(
            f"https://api.steampowered.com/ISteamApps/UpToDateCheck/v1/?appid={appid}&version=0",
            as_json=True,
        )
        gc_res, utd_res = await asyncio.gather(gc_task, utd_task)

        info: dict = {}
        try:
            gc_node = (gc_res or {}).get("result")
            if isinstance(gc_node, dict) and gc_node.get("success"):
                if gc_node.get("deploy_version") is not None:
                    info["gc_deploy_version"] = str(gc_node["deploy_version"])
                if gc_node.get("active_version") is not None:
                    info["gc_active_version"] = str(gc_node["active_version"])
                if gc_node.get("min_allowed_version") is not None:
                    info["gc_min_version"] = str(gc_node["min_allowed_version"])
        except Exception:
            pass

        try:
            utd_node = (utd_res or {}).get("response")
            if isinstance(utd_node, dict) and utd_node.get("success"):
                if utd_node.get("required_version") is not None:
                    info["required_version"] = str(utd_node["required_version"])
                if utd_node.get("message"):
                    info["utd_message"] = str(utd_node["message"]).strip()
        except Exception:
            pass

        if info:
            self._set_cache(cache_key, info, ttl=900)
        return info

    async def _get_game_build_info(self, appid: str, use_cache: bool = True, skip_store_api: bool = False) -> dict:
        cache_key = f"build_{appid}"
        if use_cache:
            cached = self._get_cache(cache_key, custom_ttl=900)
            if cached is not None:
                return cached

        details = await self._get_steam_build_details(appid, use_cache=use_cache, skip_store_api=skip_store_api)
        info: dict = {}
        if details.get("buildid"):
            info["buildid"] = details["buildid"]
        if details.get("date_str"):
            info["date_str"] = details["date_str"]
        if details.get("gc_active_version"):
            info["gc_active_version"] = details["gc_active_version"]
        if details.get("required_version"):
            info["required_version"] = details["required_version"]

        if info:
            self._set_cache(cache_key, info, ttl=900)
        return info

    async def _get_steam_build_details(self, appid: str, use_cache: bool = True, skip_store_api: bool = False) -> dict:
        """
        Многоуровневый 100% динамический сбор и верификация технических данных Steam:
        - Уровень 1: SteamCMD / PICS API (api.steamcmd.net/v1/info/{appid}) — BuildID, ChangeNumber, ветки, Depots, Manifest GID, бинарники запуска.
        - Уровень 2: Valve Game Coordinator & UpToDateCheck API — active_version, deploy_version, min_allowed_version, required_version.
        - Уровень 3: Steam Store appdetails + Steam News — пакеты подписок (sub/packages), DLC, платформы, дата релиза и номер сборки из патчноутов.
        """
        cache_key = f"steam_pics_full_{appid}"
        if use_cache and not skip_store_api:
            cached = self._get_cache(cache_key, custom_ttl=900)
            if cached is not None:
                return cached

        pics_task = self._fetch(f"https://api.steamcmd.net/v1/info/{appid}", as_json=True)
        gc_utd_task = self._get_gc_and_uptodate_info(appid)
        cc = self._get_cc()

        if skip_store_api:
            data, gc_utd = await asyncio.gather(pics_task, gc_utd_task)
            store_res = None
        else:
            store_task = self._fetch(
                f"https://store.steampowered.com/api/appdetails?appids={appid}&l=russian&cc={cc}&filters=basic,packages,platforms,release_date",
                as_json=True,
            )
            data, gc_utd, store_res = await asyncio.gather(pics_task, gc_utd_task, store_task)

        result: dict = {
            "buildid": "",
            "date_str": "",
            "change_number": "",
            "installdir": "",
            "branches": [],
            "depots": [],
            "executables": [],
            "packages": [],
            "dlc_count": 0,
            "total_size": 0,
            "gc_deploy_version": gc_utd.get("gc_deploy_version", ""),
            "gc_active_version": gc_utd.get("gc_active_version", ""),
            "gc_min_version": gc_utd.get("gc_min_version", ""),
            "required_version": gc_utd.get("required_version", ""),
            "sources_ok": [],
            "sources_warn": [],
        }

        # --- УРОВЕНЬ 1: PICS / SteamCMD ---
        pics_ok = False
        try:
            app_node = None
            if isinstance(data, dict):
                data_map = data.get("data")
                if isinstance(data_map, dict) and isinstance(data_map.get(str(appid)), dict):
                    app_node = data_map[str(appid)]

            if app_node:
                if app_node.get("_change_number"):
                    result["change_number"] = str(app_node["_change_number"])

                config_node = app_node.get("config") or {}
                depots_node = app_node.get("depots") or {}

                if config_node.get("installdir"):
                    result["installdir"] = str(config_node["installdir"])

                launch_node = config_node.get("launch") or {}
                if isinstance(launch_node, dict):
                    seen_exes = set()
                    for _idx, l_item in launch_node.items():
                        if not isinstance(l_item, dict):
                            continue
                        exe = (l_item.get("executable") or "").strip()
                        if not exe:
                            continue
                        l_cfg = l_item.get("config") or {}
                        os_tag = (l_cfg.get("oslist") or "").strip()
                        arch_tag = (l_cfg.get("osarch") or "").strip()
                        desc = (l_item.get("description") or "").strip()
                        key = f"{exe}|{os_tag}|{arch_tag}"
                        if key in seen_exes:
                            continue
                        seen_exes.add(key)
                        result["executables"].append(
                            {
                                "exe": exe,
                                "os": os_tag,
                                "arch": arch_tag,
                                "desc": desc,
                            }
                        )

                branches = depots_node.get("branches") or {}
                public_branch = branches.get("public") or {}
                if public_branch:
                    if public_branch.get("buildid"):
                        result["buildid"] = str(public_branch["buildid"])
                    if public_branch.get("timeupdated"):
                        ts = int(public_branch["timeupdated"])
                        result["date_str"] = self._fmt_ts(ts, "%d.%m.%Y %H:%M")

                branch_list = []
                for b_name, b_meta in branches.items():
                    if isinstance(b_meta, dict) and b_meta.get("buildid"):
                        b_ts = int(b_meta.get("timeupdated") or 0)
                        branch_list.append(
                            {
                                "name": str(b_name),
                                "buildid": str(b_meta["buildid"]),
                                "timeupdated": b_ts,
                                "date_str": self._fmt_ts(b_ts, "%d.%m.%Y %H:%M") if b_ts else "",
                                "pwd": bool(b_meta.get("pwdrequired")),
                            }
                        )
                branch_list.sort(key=lambda x: x["timeupdated"], reverse=True)
                result["branches"] = branch_list

                depots_list = []
                total_bytes = 0
                for dep_id, dep_val in depots_node.items():
                    if not str(dep_id).isdigit() or not isinstance(dep_val, dict):
                        continue
                    manifests = dep_val.get("manifests") or {}
                    pub_man = manifests.get("public")
                    gid = ""
                    size_bytes = 0
                    download_bytes = 0
                    if isinstance(pub_man, dict):
                        gid = str(pub_man.get("gid") or "")
                        try:
                            size_bytes = int(pub_man.get("size") or 0)
                        except (ValueError, TypeError):
                            size_bytes = 0
                        try:
                            download_bytes = int(pub_man.get("download") or 0)
                        except (ValueError, TypeError):
                            download_bytes = 0
                    elif pub_man:
                        gid = str(pub_man)

                    cfg = dep_val.get("config") or {}
                    os_list = (cfg.get("oslist") or "").strip()
                    os_arch = (cfg.get("osarch") or "").strip()
                    lang = (cfg.get("language") or "").strip()
                    dep_name = (dep_val.get("name") or "").strip()
                    if not dep_name:
                        meta_parts = [p for p in (os_list.upper(), f"{os_arch}-bit" if os_arch else "", lang.upper()) if p]
                        dep_name = f"Depot {dep_id}" + (f" ({', '.join(meta_parts)})" if meta_parts else "")

                    if gid or size_bytes or dep_val.get("name"):
                        total_bytes += size_bytes
                        depots_list.append(
                            {
                                "id": str(dep_id),
                                "name": dep_name,
                                "gid": gid,
                                "size": size_bytes,
                                "download": download_bytes,
                                "os": os_list,
                                "lang": lang,
                            }
                        )

                depots_list.sort(key=lambda x: (-x["size"], int(x["id"])))
                result["depots"] = depots_list
                result["total_size"] = total_bytes

                if result["buildid"] or result["depots"] or result["executables"]:
                    pics_ok = True
        except Exception:
            pass

        if pics_ok:
            result["sources_ok"].append("Steam PICS")
        else:
            result["sources_warn"].append("Steam PICS (неполный ответ)")

        # --- УРОВЕНЬ 2: Valve Game Coordinator & UpToDateCheck ---
        if gc_utd:
            result["sources_ok"].append("Valve GC / UpToDateCheck")
            # Если PICS не отдал buildid, подставляем версию из GC или UpToDateCheck
            if not result["buildid"]:
                fb_ver = gc_utd.get("gc_active_version") or gc_utd.get("required_version")
                if fb_ver and fb_ver != "0":
                    result["buildid"] = fb_ver
        else:
            result["sources_warn"].append("Valve GC API")

        # --- УРОВЕНЬ 3: Steam Store AppDetails (пакеты/подписки и DLC) + Новости ---
        store_node = (store_res or {}).get(str(appid), {}) if not skip_store_api else {}
        if not skip_store_api and (not store_node.get("success") or not isinstance(store_node.get("data"), dict)):
            # Пробуем регион US для скрытых в локальном CC игр
            store_us = await self._fetch(
                f"https://store.steampowered.com/api/appdetails?appids={appid}&l=russian&cc=us&filters=basic,packages,platforms,release_date",
                as_json=True,
            )
            store_node = (store_us or {}).get(str(appid), {})

        if store_node.get("success") and isinstance(store_node.get("data"), dict):
            sdata = store_node["data"]
            result["sources_ok"].append("Steam Store API")
            result["dlc_count"] = len(sdata.get("dlc") or [])
            for pkg_group in sdata.get("package_groups") or []:
                if not isinstance(pkg_group, dict):
                    continue
                for sub in pkg_group.get("subs") or []:
                    if not isinstance(sub, dict):
                        continue
                    sub_id = str(sub.get("packageid") or "")
                    opt_txt = re.sub(r"<[^>]+>", " ", str(sub.get("option_text") or "")).strip()
                    opt_txt = re.sub(r"\s+", " ", html.unescape(opt_txt))
                    if sub_id:
                        result["packages"].append(
                            {
                                "subid": sub_id,
                                "name": opt_txt[:75] or f"Package {sub_id}",
                                "is_free": bool(sub.get("is_free_license")),
                            }
                        )
            if not result["date_str"]:
                rel_d = (sdata.get("release_date") or {}).get("date")
                if rel_d:
                    result["release_date"] = str(rel_d)

        # Резервное извлечение версии/билда из новостей, если ни PICS, ни GC не дали версию
        if not result["buildid"]:
            updates = await self._get_game_updates(appid)
            if updates:
                result["sources_ok"].append("Steam News")
                if updates[0].get("version"):
                    result["buildid"] = updates[0]["version"]
                if not result["date_str"] and updates[0].get("date"):
                    result["date_str"] = updates[0]["date"]

        has_any_data = bool(
            result["buildid"]
            or result["depots"]
            or result["executables"]
            or result["packages"]
            or result["gc_active_version"]
            or result["required_version"]
        )
        # Если skip_store_api=True, не перезаписываем полный кэш steam_pics_full (чтобы кнопка "Билды и файлы" загрузила и пакеты Store)
        if not skip_store_api:
            self._set_cache(cache_key, result, ttl=900 if has_any_data else 30)
        return result

    async def _get_game_data(self, appid: str) -> dict | None:
        cc = self._get_cc()
        cache_key = f"game_{appid}_{cc}"
        cached = self._get_cache(cache_key, custom_ttl=900)
        if cached:
            return cached

        async with self._get_inflight_lock(cache_key):
            cached = self._get_cache(cache_key, custom_ttl=900)
            if cached:
                return cached

            store_task = self._fetch(
                f"https://store.steampowered.com/api/appdetails?appids={appid}&l=russian&cc={cc}",
                as_json=True,
                retry_429=True,
            )
            online_task = self._fetch(
                f"https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid={appid}",
                as_json=True,
            )
            reviews_task = self._fetch(
                f"https://store.steampowered.com/appreviews/{appid}?json=1&language=all&purchase_type=all",
                as_json=True,
            )
            charts_task = self._fetch(f"https://steamcharts.com/app/{appid}")
            build_task = self._get_game_build_info(appid, skip_store_api=True)
            updates_task = self._get_game_updates(appid)

            store_res, online_res, reviews_res, charts_html, build_info, updates = await asyncio.gather(
                store_task, online_task, reviews_task, charts_task, build_task, updates_task
            )

            app_block = (store_res or {}).get(str(appid), {}) if isinstance(store_res, dict) else {}
            region_fallback = None
            region_fallback_reason = None

            # Если основной регион не вернул данные (возможен временный 429 или мягкий лимит Steam Store),
            # делаем одну контрольную повторную попытку по тому же региону перед переключением на запасной.
            if not app_block.get("success") or not app_block.get("data"):
                await asyncio.sleep(0.6)
                retry_res = await self._fetch(
                    f"https://store.steampowered.com/api/appdetails?appids={appid}&l=russian&cc={cc}",
                    as_json=True,
                    retry_429=True,
                )
                if isinstance(retry_res, dict):
                    store_res = retry_res
                    app_block = retry_res.get(str(appid), {})

            if not app_block.get("success") or not app_block.get("data"):
                explicitly_blocked = isinstance(store_res, dict) and (store_res.get(str(appid), {}).get("success") is False)
                for fallback_cc in ("kz", "us", "de"):
                    if fallback_cc == cc:
                        continue
                    fb_res = await self._fetch(
                        f"https://store.steampowered.com/api/appdetails?appids={appid}&l=russian&cc={fallback_cc}",
                        as_json=True,
                        retry_429=True,
                    )
                    fb_block = (fb_res or {}).get(str(appid), {}) if isinstance(fb_res, dict) else {}
                    if fb_block.get("success") and fb_block.get("data"):
                        app_block = fb_block
                        region_fallback = fallback_cc.upper()
                        region_fallback_reason = "blocked" if explicitly_blocked else "api_error"
                        break

            if not app_block.get("success") or not app_block.get("data"):
                return None

            game = app_block["data"]
            game["used_cc"] = cc.upper()
            game["region_fallback"] = region_fallback
            game["region_fallback_reason"] = region_fallback_reason
            game["build_info"] = build_info
            game["updates"] = updates

            curr_players = (online_res or {}).get("response", {}).get("player_count")
            peak_24h = None
            peak_all = None

            if charts_html:
                stat_nums = re.findall(
                    r'<div class="app-stat">\s*<span class="num">([\d,]+)</span>',
                    charts_html,
                )
                if len(stat_nums) >= 1 and curr_players is None:
                    curr_players = int(stat_nums[0].replace(",", ""))
                if len(stat_nums) >= 2:
                    peak_24h = int(stat_nums[1].replace(",", ""))
                if len(stat_nums) >= 3:
                    peak_all = int(stat_nums[2].replace(",", ""))

            game["online_stats"] = {
                "current": curr_players,
                "peak_24h": peak_24h,
                "peak_all": peak_all,
            }
            game["reviews_summary"] = (reviews_res or {}).get("query_summary", {})

            self._set_cache(cache_key, game, ttl=900)
            return game

    async def _search_games(self, query: str, limit: int = 5) -> list:
        cc = self._get_cc()
        url = f"https://store.steampowered.com/api/storesearch/?term={quote(query)}&l=russian&cc={cc}"
        data = await self._fetch(url, as_json=True)
        return (data or {}).get("items", [])[:limit]

    async def _smart_search_games(self, query: str, limit: int = 5) -> tuple[list, bool]:
        """
        Умный поиск по каталогу Steam:
        1) Прямой запрос через storesearch.
        2) Если точных результатов нет — пробует динамические подсказки Steam (SearchSuggest)
           и усечённые/пословные запросы, возвращая похожие продукты с флагом is_fuzzy=True.
        """
        direct = await self._search_games(query, limit=limit)
        if direct:
            return direct, False

        cc = self._get_cc()
        seen_ids: set[str] = set()
        fuzzy_items: list[dict] = []

        # Попытка 1: живые подсказки автодополнения Steam Store
        suggest_html = await self._fetch(
            f"https://store.steampowered.com/search/suggest?term={quote(query)}&f=games&cc={cc}&l=russian"
        )
        if suggest_html:
            matches = re.findall(
                r'data-ds-appid="(\d+)".*?<div class="match_name">([^<]+)</div>\s*(?:<div class="match_price">([^<]*)</div>)?',
                suggest_html,
                re.DOTALL,
            )
            for aid, m_name, m_price in matches:
                if aid in seen_ids:
                    continue
                seen_ids.add(aid)
                fuzzy_items.append(
                    {
                        "id": int(aid),
                        "name": html.unescape(m_name.strip()),
                        "price_text": html.unescape((m_price or "").strip()),
                    }
                )
                if len(fuzzy_items) >= limit:
                    return fuzzy_items, True

        # Попытка 2: поиск по отдельным значимым словам или усечённому корню (на случай опечатки в конце)
        tokens = [t for t in re.findall(r"[a-zA-Zа-яА-ЯёЁ0-9]+", query) if len(t) >= 3]
        candidates: list[str] = []
        if len(query.strip()) >= 5:
            candidates.append(query.strip()[:-2])
        for tok in sorted(tokens, key=len, reverse=True)[:3]:
            if tok.lower() != query.strip().lower():
                candidates.append(tok)
            if len(tok) >= 5:
                candidates.append(tok[:-1])

        for cand in candidates:
            sub_res = await self._search_games(cand, limit=limit)
            for item in sub_res:
                aid = str(item.get("id"))
                if aid and aid not in seen_ids:
                    seen_ids.add(aid)
                    fuzzy_items.append(item)
                    if len(fuzzy_items) >= limit:
                        return fuzzy_items, True

        return fuzzy_items, bool(fuzzy_items)

    async def _get_regional_prices(self, appid: str, mode: str = "top") -> dict:
        base_cur = self._get_base_currency()
        prio_key = re.sub(r"[^a-z,]", "", (self.config["priority_regions"] or "").lower())
        cache_key = f"reg_prices_{mode}_{base_cur}_{prio_key}_{appid}"
        cached = self._get_cache(cache_key)
        if cached:
            return cached

        target_regions, rates, (_, base_sym) = await asyncio.gather(
            self._get_dynamic_regions(mode=mode),
            self._get_fx_rates(),
            self._get_currency_meta(base_cur),
        )
        sem = asyncio.Semaphore(3)

        async def _fetch_region(cc: str, label: str, idx: int) -> dict:
            await asyncio.sleep((idx % 3) * 0.2)
            async with sem:
                res = await self._fetch(
                    f"https://store.steampowered.com/api/appdetails?appids={appid}&cc={cc}&filters=price_overview",
                    as_json=True,
                    retry_429=True,
                )

            if res is None:
                return {
                    "cc": cc,
                    "sort_val": 10**13,
                    "disc": 0,
                    "line": f"• {label} ({cc.upper()}): <i>ошибка сети / лимит</i>",
                }

            app_block = res.get(str(appid), {})
            if not app_block.get("success"):
                return {
                    "cc": cc,
                    "sort_val": 10**12,
                    "disc": 0,
                    "line": f"• {label} ({cc.upper()}): <i>недоступно</i>",
                }

            app_data = app_block.get("data")
            if not isinstance(app_data, dict) or not app_data.get("price_overview"):
                return {
                    "cc": cc,
                    "sort_val": 10**11,
                    "disc": 0,
                    "line": f"• {label} ({cc.upper()}): <i>бесплатно / нет цены</i>",
                }

            po = app_data["price_overview"]
            final_str = utils.escape_html(str(po.get("final_formatted", "N/A")))
            disc = int(po.get("discount_percent", 0) or 0)
            src_cur = po.get("currency", "")
            final_num = (po.get("final", 0) or 0) / 100.0

            converted = self._convert_currency(final_num, src_cur, base_cur, rates)
            conv_part = ""
            if converted is not None and src_cur.upper() != base_cur:
                conv_part = f" (~{converted:,.0f} {utils.escape_html(base_sym)})".replace(",", " ")

            disc_part = f" 🏷 <b>-{disc}%</b>" if disc > 0 else ""
            line = f"• {label}: <code>{final_str}</code>{conv_part}{disc_part}"

            return {
                "cc": cc,
                "sort_val": converted if converted is not None else 10**10,
                "disc": disc,
                "line": line,
            }

        items = await asyncio.gather(
            *[_fetch_region(cc, lbl, i) for i, (cc, lbl) in enumerate(target_regions)]
        )
        items.sort(key=lambda x: x["sort_val"])

        payload = {
            "lines": [i["line"] for i in items],
            "max_disc": max((i["disc"] for i in items), default=0),
            "mode": mode,
            "count": len(target_regions),
            "base_cur": base_cur,
        }
        self._set_cache(cache_key, payload)
        return payload

    async def _get_parsed_top_games(self, limit: int = 10) -> list[dict]:
        cache_key = f"parsed_top_{limit}"
        cached = self._get_cache(cache_key)
        if cached:
            return cached

        charts_data = await self._fetch(
            "https://api.steampowered.com/ISteamChartsService/GetMostPlayedGames/v1/",
            as_json=True,
        )
        ranks = (charts_data or {}).get("response", {}).get("ranks", [])[:limit]
        if not ranks:
            return []

        cc = self._get_cc()
        appids = [str(r["appid"]) for r in ranks]
        titles_map: dict[str, str] = {}
        missing_aids: list[str] = []

        for aid in appids:
            c_name = self._get_cache(f"app_title_{aid}", custom_ttl=86400)
            if c_name:
                titles_map[aid] = c_name
            else:
                missing_aids.append(aid)

        # Уровень 1: параллельный запрос индивидуальных appdetails?filters=basic (Steam запрещает списки appids для filters=basic!)
        if missing_aids:
            sem = asyncio.Semaphore(3)

            async def _fetch_single_title(aid: str, idx: int):
                await asyncio.sleep((idx % 3) * 0.15)
                async with sem:
                    for try_cc in dict.fromkeys((cc, "us")):
                        res = await self._fetch(
                            f"https://store.steampowered.com/api/appdetails?appids={aid}&filters=basic&l=russian&cc={try_cc}",
                            as_json=True,
                            retry_429=True,
                        )
                        node = (res or {}).get(aid) or {}
                        if node.get("success") and isinstance(node.get("data"), dict) and node["data"].get("name"):
                            t = node["data"]["name"]
                            titles_map[aid] = t
                            self._set_cache(f"app_title_{aid}", t, ttl=86400)
                            return

                    # Уровень 2: поиск по точному AppID в storesearch (работает даже для игр с региональным локом)
                    sr = await self._fetch(
                        f"https://store.steampowered.com/api/storesearch/?term={aid}&l=russian&cc=us",
                        as_json=True,
                    )
                    for item in (sr or {}).get("items", []):
                        if str(item.get("id")) == aid and item.get("name"):
                            t = str(item["name"]).strip()
                            titles_map[aid] = t
                            self._set_cache(f"app_title_{aid}", t, ttl=86400)
                            return

                    # Уровень 3: страница сообщества Steam Community
                    comm_html = await self._fetch(f"https://steamcommunity.com/app/{aid}")
                    if comm_html:
                        m_app = re.search(r'<div\s+class="apphub_AppName[^"]*">([^<]+)</div>', comm_html)
                        if not m_app:
                            m_app = re.search(r"<title>\s*(?:Сообщество Steam|Steam Community)\s*::\s*([^<]+)</title>", comm_html)
                        if m_app:
                            t = html.unescape(m_app.group(1).strip())
                            if t:
                                titles_map[aid] = t
                                self._set_cache(f"app_title_{aid}", t, ttl=86400)

            await asyncio.gather(*[_fetch_single_title(a, i) for i, a in enumerate(missing_aids)])

        live_sem = asyncio.Semaphore(5)

        async def _parse_single_rank(rank_item: dict) -> dict:
            aid = str(rank_item["appid"])
            async with live_sem:
                live_res = await self._fetch(
                    f"https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid={aid}",
                    as_json=True,
                )
            live_players = (live_res or {}).get("response", {}).get("player_count")
            peak_players = rank_item.get("peak_in_game", 0)
            return {
                "appid": aid,
                "name": titles_map.get(aid) or f"App {aid}",
                "current_players": live_players if live_players is not None else peak_players,
            }

        parsed = await asyncio.gather(*[_parse_single_rank(r) for r in ranks])
        self._set_cache(cache_key, parsed)
        return parsed

    async def _get_real_steam_stats(self) -> dict:
        cache_key = "global_steam_stats"
        cached = self._get_cache(cache_key)
        if cached:
            return cached

        cc = self._get_cc()
        userdata_task = self._fetch(
            "https://store.steampowered.com/stats/userdata.json", as_json=True
        )
        catalog_all_task = self._fetch(
            f"https://store.steampowered.com/search/results/?query=&cc={cc}&infinite=1&json=1",
            as_json=True,
        )
        catalog_games_task = self._fetch(
            f"https://store.steampowered.com/search/results/?query=&category1=998&cc={cc}&infinite=1&json=1",
            as_json=True,
        )
        catalog_dlc_task = self._fetch(
            f"https://store.steampowered.com/search/results/?query=&category1=21&cc={cc}&infinite=1&json=1",
            as_json=True,
        )
        catalog_specials_task = self._fetch(
            f"https://store.steampowered.com/search/results/?query=&specials=1&cc={cc}&infinite=1&json=1",
            as_json=True,
        )
        top_games_task = self._get_parsed_top_games(limit=10)

        userdata, cat_all, cat_games, cat_dlc, cat_spec, top_games = await asyncio.gather(
            userdata_task,
            catalog_all_task,
            catalog_games_task,
            catalog_dlc_task,
            catalog_specials_task,
            top_games_task,
        )

        online_now = 0
        peak_48h = 0
        min_48h = 0
        in_game_now = 0
        in_game_peak_48h = 0
        last_point_ts = 0

        if isinstance(userdata, list):
            for series in userdata:
                if not isinstance(series, dict):
                    continue
                label = str(series.get("label") or "").lower()
                pts = series.get("data") or []
                if not pts:
                    continue
                vals = [int(p[1]) for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2]
                if not vals:
                    continue
                if "in-game" in label or "ingame" in label:
                    in_game_now = vals[-1]
                    in_game_peak_48h = max(vals)
                elif not online_now:
                    online_now = vals[-1]
                    peak_48h = max(vals)
                    min_48h = min(vals)
                    raw_ts = pts[-1][0]
                    if raw_ts:
                        last_point_ts = int(raw_ts // 1000) if raw_ts > 10**11 else int(raw_ts)

        games_online = [
            (g["name"], g["current_players"])
            for g in top_games
            if g.get("current_players")
        ]
        games_online.sort(key=lambda x: x[1], reverse=True)
        top10_sum = sum(cnt for _, cnt in games_online)

        stats = {
            "online_now": online_now,
            "peak_48h": peak_48h,
            "min_48h": min_48h,
            "in_game_now": in_game_now,
            "in_game_peak_48h": in_game_peak_48h,
            "last_point_ts": last_point_ts,
            "total_products": int((cat_all or {}).get("total_count") or 0),
            "total_games": int((cat_games or {}).get("total_count") or 0),
            "total_dlc": int((cat_dlc or {}).get("total_count") or 0),
            "total_specials": int((cat_spec or {}).get("total_count") or 0),
            "games_online": games_online,
            "top10_sum": top10_sum,
            "cc": cc.upper(),
        }
        self._set_cache(cache_key, stats)
        return stats

    # ================= ПРЯМОЙ A2S UDP-ПАРСЕР ИГРОВЫХ СЕРВЕРОВ =================

    @staticmethod
    def _read_cstring(buf: bytes, offset: int) -> tuple[str, int]:
        end = buf.find(b"\x00", offset)
        if end == -1:
            return buf[offset:].decode("utf-8", errors="replace"), len(buf)
        return buf[offset:end].decode("utf-8", errors="replace"), end + 1

    async def _query_a2s_server(self, host: str, port: int) -> dict:
        """
        Выполняет прямой бинарный A2S_INFO (0x54) и A2S_PLAYER (0x55) запрос по UDP
        с поддержкой challenge-ответов (0x41).
        """
        resolved_ip, err = await self._validate_a2s_target(host, port)
        if err or not resolved_ip:
            return {"error": err or "Некорректная цель."}

        cache_key = f"a2s_{resolved_ip}_{port}"
        cached = self._get_cache(cache_key, custom_ttl=20)
        if cached:
            return cached

        loop = asyncio.get_running_loop()
        transport = None
        try:
            transport, protocol = await loop.create_datagram_endpoint(
                lambda: _A2SUDPProtocol(loop),
                remote_addr=(resolved_ip, port),
            )

            # 1. A2S_INFO
            a2s_info_req = b"\xff\xff\xff\xff\x54Source Engine Query\x00"
            t0 = time.perf_counter()
            transport.sendto(a2s_info_req)
            resp = await asyncio.wait_for(protocol.queue.get(), timeout=4.0)
            ping_ms = round((time.perf_counter() - t0) * 1000)

            # Обработка S2C_CHALLENGE (0x41) для A2S_INFO (актуально для CS2 / современных билдов Source)
            if len(resp) >= 9 and resp[:5] == b"\xff\xff\xff\xff\x41":
                challenge = resp[5:9]
                t0 = time.perf_counter()
                transport.sendto(a2s_info_req + challenge)
                resp = await asyncio.wait_for(protocol.queue.get(), timeout=4.0)
                ping_ms = round((time.perf_counter() - t0) * 1000)

            if len(resp) >= 4 and resp[:4] == b"\xfe\xff\xff\xff":
                return {"error": "Сервер отправил фрагментированный A2S-пакет (multi-packet не поддерживается)."}
            if len(resp) < 6 or resp[:5] != b"\xff\xff\xff\xff\x49":
                return {"error": "Сервер вернул некорректный A2S_INFO пакет или не использует протокол Source."}

            off = 6  # пропускаем header (4) + 'I' (1) + protocol (1)
            srv_name, off = self._read_cstring(resp, off)
            map_name, off = self._read_cstring(resp, off)
            folder, off = self._read_cstring(resp, off)
            game_desc, off = self._read_cstring(resp, off)

            if off + 9 > len(resp):
                return {"error": "Неполный пакет A2S_INFO от сервера."}

            appid, players, max_players, bots, srv_type, env, visibility, vac = struct.unpack_from(
                "<HBBBBBBB", resp, off
            )
            off += 9
            version, off = self._read_cstring(resp, off)

            # Extra Data Flag (EDF) — порядок по спецификации Valve
            if off < len(resp):
                edf = resp[off]
                off += 1
                if edf & 0x80:  # port
                    off += 2
                if edf & 0x10:  # steamid
                    off += 8
                if edf & 0x40:  # SourceTV: port (2) + name (cstring)
                    off += 2
                    _, off = self._read_cstring(resp, off)
                if edf & 0x20:  # keywords
                    _, off = self._read_cstring(resp, off)
                if edf & 0x01 and off + 8 <= len(resp):  # GameID (64-bit)
                    game_id = struct.unpack_from("<Q", resp, off)[0]
                    real_appid = game_id & 0xFFFFFF
                    if real_appid:
                        appid = real_appid

            # Сбрасываем возможные запоздалые дубликаты A2S_INFO перед A2S_PLAYER
            while not protocol.queue.empty():
                protocol.queue.get_nowait()

            # 2. A2S_PLAYER (опционально, с таймаутом 2.5 сек)
            players_list: list[dict] = []
            try:
                transport.sendto(b"\xff\xff\xff\xff\x55\xff\xff\xff\xff")
                p_resp = await asyncio.wait_for(protocol.queue.get(), timeout=2.5)
                if len(p_resp) >= 9 and p_resp[:5] == b"\xff\xff\xff\xff\x41":
                    p_chal = p_resp[5:9]
                    transport.sendto(b"\xff\xff\xff\xff\x55" + p_chal)
                    p_resp = await asyncio.wait_for(protocol.queue.get(), timeout=2.5)

                if len(p_resp) >= 6 and p_resp[:5] == b"\xff\xff\xff\xff\x44":
                    p_count = p_resp[5]
                    p_off = 6
                    for _ in range(p_count):
                        if p_off >= len(p_resp):
                            break
                        _idx = p_resp[p_off]
                        p_off += 1
                        pname, p_off = self._read_cstring(p_resp, p_off)
                        if p_off + 8 > len(p_resp):
                            break
                        score, duration = struct.unpack_from("<lf", p_resp, p_off)
                        p_off += 8
                        safe_dur = int(duration) if (math.isfinite(duration) and duration >= 0) else 0
                        players_list.append(
                            {
                                "name": pname.strip() or "Подключается...",
                                "score": score,
                                "duration": safe_dur,
                            }
                        )
                    players_list.sort(key=lambda x: (-x["score"], -x["duration"]))
            except Exception:
                pass

            os_map = {ord("l"): "Linux", ord("w"): "Windows", ord("m"): "macOS", ord("o"): "macOS"}
            type_map = {ord("d"): "Выделенный", ord("l"): "Локальный", ord("p"): "SourceTV"}

            result = {
                "host": host,
                "ip": resolved_ip,
                "port": port,
                "ping": ping_ms,
                "name": srv_name,
                "map": map_name,
                "folder": folder,
                "game": game_desc,
                "appid": appid,
                "players": players,
                "max_players": max_players,
                "bots": bots,
                "server_type": type_map.get(srv_type, "Сервер"),
                "os": os_map.get(env, "N/A"),
                "password": bool(visibility),
                "vac": bool(vac),
                "version": version,
                "players_list": players_list,
            }
            self._set_cache(cache_key, result, ttl=20)
            return result
        except asyncio.TimeoutError:
            return {"error": "Сервер не ответил на UDP-запрос (таймаут или закрытый query-порт)."}
        except Exception as e:
            return {"error": f"Сетевая ошибка A2S: {utils.escape_html(str(e))}"}
        finally:
            if transport:
                transport.close()

    # ================= ДИНАМИЧЕСКИЙ ПАРСИНГ ГРУПП STEAM =================

    async def _get_group_data(self, raw_query: str) -> dict | None:
        """
        100% динамический парсер групп Steam Community:
        поддерживает custom URL (steamcommunity.com/groups/<name>), GID64 (steamcommunity.com/gid/<id>)
        и поиск по названию через /search/Groups/.
        """
        q = raw_query.strip()
        group_url = None
        m_grp = re.search(r"steamcommunity\.com/groups/([^/?#\s]+)", q)
        m_gid = re.search(r"steamcommunity\.com/gid/(\d+)", q)

        if m_grp:
            group_url = f"https://steamcommunity.com/groups/{quote(m_grp.group(1))}"
        elif m_gid:
            group_url = f"https://steamcommunity.com/gid/{m_gid.group(1)}"
        elif q.isdigit() and len(q) >= 15:
            group_url = f"https://steamcommunity.com/gid/{q}"
        elif re.match(r"^[a-zA-Z0-9_-]{2,64}$", q):
            # Проверяем прямое совпадение custom URL группы
            test_xml = await self._fetch(f"https://steamcommunity.com/groups/{quote(q)}/memberslistxml/?xml=1")
            if test_xml and "<groupID64>" in test_xml:
                group_url = f"https://steamcommunity.com/groups/{quote(q)}"

        if not group_url:
            # Динамический поиск группы через официальный AJAX-эндпоинт сообщества Steam
            sess_id = secrets.token_hex(12)
            ajax_res = await self._fetch(
                f"https://steamcommunity.com/search/SearchCommunityAjax"
                f"?text={quote(q)}&filter=groups&sessionid={sess_id}&steamid_user=false&page=1",
                as_json=True,
                cookies={"sessionid": sess_id},
                headers={
                    "Referer": "https://steamcommunity.com/search/groups/",
                    "X-Requested-With": "XMLHttpRequest",
                },
            )
            ajax_html = (ajax_res or {}).get("html", "") if isinstance(ajax_res, dict) else ""
            if ajax_html:
                m_found = re.search(r'href="(https://steamcommunity\.com/(?:groups|gid)/[^"?#/]+)"', ajax_html)
                if m_found:
                    group_url = m_found.group(1)

        if not group_url:
            return None

        cache_key = f"group_{group_url.lower()}"
        cached = self._get_cache(cache_key)
        if cached:
            return cached

        xml_text, page_html = await asyncio.gather(
            self._fetch(f"{group_url}/memberslistxml/?xml=1"),
            self._fetch(f"{group_url}?l=russian"),
        )
        if not xml_text and not page_html:
            return None

        info: dict = {"url": group_url}
        if xml_text:
            for key, pat in {
                "gid": r"<groupID64>(\d+)</groupID64>",
                "name": r"<groupName><!\[CDATA\[(.*?)\]\]></groupName>",
                "url_slug": r"<groupURL><!\[CDATA\[(.*?)\]\]></groupURL>",
                "headline": r"<headline><!\[CDATA\[(.*?)\]\]></headline>",
                "summary": r"<summary><!\[CDATA\[(.*?)\]\]></summary>",
                "avatar": r"<avatarFull><!\[CDATA\[(.*?)\]\]></avatarFull>",
                "member_count": r"<memberCount>(\d+)</memberCount>",
                "members_in_chat": r"<membersInChat>(\d+)</membersInChat>",
                "members_in_game": r"<membersInGame>(\d+)</membersInGame>",
                "members_online": r"<membersOnline>(\d+)</membersOnline>",
            }.items():
                m = re.search(pat, xml_text, re.DOTALL)
                if m and m.group(1).strip():
                    val = html.unescape(m.group(1).strip())
                    if key in ("member_count", "members_in_chat", "members_in_game", "members_online"):
                        info[key] = int(val)
                    else:
                        info[key] = val

        if page_html:
            if not info.get("name"):
                m_n = re.search(r'<div\s+class="grouppage_header_name"[^>]*>(.*?)<span', page_html, re.DOTALL)
                if m_n:
                    info["name"] = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", m_n.group(1)))).strip()

            m_tag = re.search(r'<span\s+class="grouppage_header_abbrev"[^>]*>(.*?)</span>', page_html, re.DOTALL)
            if m_tag:
                info["tag"] = html.unescape(re.sub(r"<[^>]+>", "", m_tag.group(1))).strip()

            # Дата создания группы
            m_founded = re.search(
                r'<div\s+class="data">([^<]+)</div>\s*<div\s+class="label">\s*(?:Основана|Founded)',
                page_html,
                re.IGNORECASE | re.DOTALL,
            )
            if not m_founded:
                m_founded = re.search(
                    r'(?:Основана|Founded)\s*</[^>]+>\s*<[^>]+>\s*([^<]+)<',
                    page_html,
                    re.IGNORECASE | re.DOTALL,
                )
            if m_founded:
                info["founded"] = html.unescape(m_founded.group(1).strip())

            # Основатель / администраторы со страницы группы
            founders: list[dict] = []
            admin_blocks = re.findall(
                r'<div\s+class="group_associated_account[^"]*"[^>]*>(.*?)</div>\s*</div>',
                page_html,
                re.DOTALL,
            )
            for blk in admin_blocks[:5]:
                m_link = re.search(r'<a[^>]+href="(https://steamcommunity\.com/(?:id|profiles)/[^"]+)"[^>]*>([^<]+)</a>', blk)
                if m_link:
                    founders.append(
                        {
                            "url": self._safe_url(m_link.group(1)),
                            "name": html.unescape(m_link.group(2).strip()),
                        }
                    )
            if not founders:
                # Альтернативная вёрстка блока администраторов
                m_adm_sec = re.search(
                    r'(?:Администраторы|Administrators|Основатель|Founder).*?(<div\s+class="member_block".*?)(?:<div\s+class="group_content_header"|</div>\s*</div>\s*</div>)',
                    page_html,
                    re.DOTALL | re.IGNORECASE,
                )
                if m_adm_sec:
                    links = re.findall(
                        r'<a[^>]+href="(https://steamcommunity\.com/(?:id|profiles)/[^"]+)"[^>]*>([^<]+)</a>',
                        m_adm_sec.group(1),
                    )
                    for u, n in links[:5]:
                        n_clean = html.unescape(n.strip())
                        if n_clean:
                            founders.append({"url": self._safe_url(u), "name": n_clean})
            if founders:
                info["founders"] = founders

        if not info.get("name"):
            return None

        self._set_cache(cache_key, info)
        return info

    # ================= ДИНАМИЧЕСКИЙ ПАРСИНГ ЗНАЧКОВ И КАРТОЧЕК =================

    async def _get_badges_data(self, steamid: str) -> dict:
        """
        100% динамический сбор значков, текущего XP, остатка XP до следующего уровня
        и почти собранных наборов карточек (API + стековый HTML-парсер /badges/).
        """
        cache_key = f"badges_{steamid}"
        cached = self._get_cache(cache_key)
        if cached:
            return cached

        api_key = self.config["steam_api_key"]
        badges_list: list[dict] = []
        player_xp = None
        player_level = None
        xp_needed_next = None
        xp_current_level = None
        near_sets: list[dict] = []

        if api_key:
            data = await self._fetch(
                f"https://api.steampowered.com/IPlayerService/GetBadges/v1/"
                f"?key={api_key}&steamid={steamid}",
                as_json=True,
            )
            resp = (data or {}).get("response", {})
            if resp:
                player_xp = resp.get("player_xp")
                player_level = resp.get("player_level")
                xp_needed_next = resp.get("player_xp_needed_to_level_up")
                xp_current_level = resp.get("player_xp_needed_current_level")
                for b in resp.get("badges", []):
                    badges_list.append(
                        {
                            "badgeid": b.get("badgeid"),
                            "appid": b.get("appid"),
                            "level": b.get("level", 1),
                            "xp": b.get("xp", 0),
                            "completion_time": b.get("completion_time", 0),
                        }
                    )
                badges_list.sort(key=lambda x: (-x["xp"], -x["completion_time"]))

        # Парсим HTML страницы /badges/ для получения названий значков и незавершённых наборов карточек
        badges_html = await self._fetch(f"https://steamcommunity.com/profiles/{steamid}/badges/?l=russian")
        html_badges: list[dict] = []
        if badges_html:
            if player_level is None:
                m_lvl = re.search(r'<span\s+class="friendPlayerLevelNum">(\d+)</span>', badges_html)
                if m_lvl:
                    player_level = int(m_lvl.group(1))

            if player_xp is None:
                m_xp = re.search(
                    r'class="profile_xp_block_xp"[^>]*>[^\d<]{0,30}([\d,.\s]+)\s*XP',
                    badges_html,
                    re.IGNORECASE,
                )
                if not m_xp:
                    m_xp = re.search(
                        r'(?:Всего опыта|Total XP|XP)[^\d<]{0,15}([\d,.\s]+)\s*XP',
                        badges_html,
                        re.IGNORECASE,
                    )
                if m_xp:
                    digits = re.sub(r"[^\d]", "", m_xp.group(1))
                    if digits:
                        player_xp = int(digits)

            if xp_needed_next is None:
                m_rem = re.search(
                    r'(?:Осталось|needed to level up|до следующего уровня)[^\d]{0,25}([\d,.\s]+)\s*XP',
                    badges_html,
                    re.IGNORECASE,
                )
                if m_rem:
                    digits = re.sub(r"[^\d]", "", m_rem.group(1))
                    if digits:
                        xp_needed_next = int(digits)

            parser = _SteamBadgesHTMLParser()
            parser.feed(badges_html)
            html_badges = parser.badges

            # Ищем прогресс карточек вида "4 из 5" / "4 of 5" / "7 / 8"
            for hb in html_badges:
                prog = hb.get("progress", "")
                m_cards = re.search(r"(\d+)\s*(?:из|of|/)\s*(\d+)", prog, re.IGNORECASE)
                if m_cards:
                    have = int(m_cards.group(1))
                    need = int(m_cards.group(2))
                    if 0 < have < need:
                        near_sets.append(
                            {
                                "title": hb["title"] or hb["info"] or "Набор карточек",
                                "have": have,
                                "need": need,
                                "missing": need - have,
                                "ratio": have / need,
                            }
                        )
            near_sets.sort(key=lambda x: (-x["ratio"], x["missing"]))

        # Если API отдал точный XP, вычисляем остаток аналитически при необходимости
        if player_level is not None and player_xp is not None and xp_needed_next is None:
            full_blocks, rem = divmod(player_level + 1, 10)
            next_lvl_total_xp = 500 * full_blocks * (full_blocks + 1) + rem * (full_blocks + 1) * 100
            if next_lvl_total_xp > player_xp:
                xp_needed_next = next_lvl_total_xp - player_xp

        result = {
            "player_level": player_level,
            "player_xp": player_xp,
            "xp_needed_next": xp_needed_next,
            "xp_current_level": xp_current_level,
            "api_badges": badges_list,
            "html_badges": html_badges,
            "near_sets": near_sets,
        }
        self._set_cache(cache_key, result)
        return result

    # ================= РЕНДЕР КАРТОЧЕК И КЛАВИАТУР =================

    def _render_game_card(self, game: dict, appid: str) -> str:
        name = utils.escape_html(game.get("name", "Неизвестно"))
        lines = [f"🎮 <b>{name}</b> (<code>{appid}</code>)"]

        fb_cc = game.get("region_fallback")
        if fb_cc:
            if game.get("region_fallback_reason") == "api_error":
                lines.append(
                    f"ℹ️ <b>Регион {game.get('used_cc')}:</b> <i>временный сбой API (показаны данные {fb_cc})</i>"
                )
            else:
                lines.append(
                    f"🚫 <b>Регион {game.get('used_cc')}:</b> <i>недоступно в магазине (данные {fb_cc})</i>"
                )

        price_lbl = f"Цена ({fb_cc})" if fb_cc else "Цена"
        if game.get("is_free"):
            lines.append(f"💳 <b>{price_lbl}:</b> Бесплатно")
        elif game.get("price_overview"):
            po = game["price_overview"]
            final_fmt = utils.escape_html(po.get("final_formatted", ""))
            disc = po.get("discount_percent", 0)
            if disc > 0:
                init_fmt = utils.escape_html(po.get("initial_formatted", ""))
                lines.append(f"💳 <b>{price_lbl}:</b> {final_fmt} (🏷 <b>-{disc}%</b> от <s>{init_fmt}</s>)")
            else:
                lines.append(f"💳 <b>{price_lbl}:</b> {final_fmt}")

        online_stats = game.get("online_stats", {})
        curr_p = online_stats.get("current")
        peak_24 = online_stats.get("peak_24h")
        peak_all = online_stats.get("peak_all")
        if any(v is not None for v in (curr_p, peak_24, peak_all)):
            parts = []
            if curr_p is not None:
                parts.append(f"сейчас <code>{curr_p:,}</code>")
            if peak_24 is not None:
                parts.append(f"24ч <code>{peak_24:,}</code>")
            if peak_all is not None:
                parts.append(f"пик <code>{peak_all:,}</code>")
            lines.append("👥 <b>Онлайн:</b> " + " • ".join(parts))

        rev = game.get("reviews_summary", {})
        total_rev = rev.get("total_reviews", 0)
        pos = rev.get("total_positive", 0)
        neg = rev.get("total_negative", 0)
        meta_score = game.get("metacritic", {}).get("score")

        if total_rev > 0:
            pct = (pos / total_rev) * 100
            desc = utils.escape_html(rev.get("review_score_desc", ""))
            icon = "🟢" if pct >= 80 else "🟡" if pct >= 60 else "🔴"
            meta_part = f" • MC <code>{meta_score}</code>" if meta_score else ""
            lines.append(
                f"⭐ <b>Отзывы:</b> {icon} <b>{desc}</b> <code>{pct:.1f}%</code> "
                f"(👍{pos:,} / 👎{neg:,}){meta_part}"
            )
        elif meta_score:
            lines.append(f"⭐ <b>Metacritic:</b> <code>{meta_score}/100</code>")

        devs = game.get("developers", [])
        if devs:
            lines.append(f"🏢 <b>Разработчик:</b> {utils.escape_html(', '.join(devs[:2]))}")

        rel = game.get("release_date", {}).get("date")
        if rel:
            lines.append(f"📅 <b>Релиз:</b> {utils.escape_html(rel)}")

        build_info = game.get("build_info", {})
        updates = game.get("updates", [])
        latest_ver = updates[0]["version"] if (updates and updates[0].get("version")) else None
        build_id = build_info.get("buildid")
        last_upd_date = build_info.get("date_str") or (updates[0]["date"] if updates else None)

        if latest_ver or build_id or last_upd_date:
            v_parts = []
            if latest_ver:
                v_parts.append(f"<code>{utils.escape_html(latest_ver)}</code>")
            if build_id:
                v_parts.append(f"Build <code>{build_id}</code>")
            if last_upd_date:
                v_parts.append(f"от <code>{last_upd_date}</code>")
            lines.append(f"🔄 <b>Обновление:</b> {' • '.join(v_parts)}")

        genres = [g["description"] for g in game.get("genres", [])[:4]]
        if genres:
            lines.append(f"🗂 <b>Жанры:</b> {utils.escape_html(', '.join(genres))}")

        desc_block = self._format_expandable(game.get("short_description", ""), max_len=220)
        if desc_block:
            lines.append(f"\n{desc_block}")

        return "\n".join(lines)

    def _game_keyboard(self, appid: str) -> list:
        return [
            [
                {"text": "💱 Цены по регионам", "callback": self._cb_game_prices, "args": (appid, self.config["price_mode"], None, 0)},
                {"text": "🔄 Патчи и билды", "callback": self._cb_game_updates, "args": (appid,)},
            ],
            [
                {"text": "💻 Требования и Deck", "callback": self._cb_game_reqs, "args": (appid, 0)},
                {"text": "🖼 Скриншоты", "callback": self._cb_game_screens, "args": (appid, 0)},
            ],
            [
                {"text": "📰 Новости", "callback": self._cb_game_news, "args": (appid,)},
                {"text": "🏆 Достижения", "callback": self._cb_game_ach_global, "args": (appid, 0)},
            ],
            [
                {"text": "🛒 Магазин", "url": f"https://store.steampowered.com/app/{appid}/"},
                {"text": "🔧 Мастерская", "url": f"https://steamcommunity.com/app/{appid}/workshop/"},
                {"text": "📊 Маркет", "url": f"https://steamcommunity.com/market/search?appid={appid}"},
            ],
            [{"text": "✖️ Закрыть", "action": "close"}],
        ]

    def _render_profile_card(self, prof: dict) -> str:
        sid = prof["steamid"]
        is_private = prof.get("is_private", False)
        name = utils.escape_html(prof.get("name", "Неизвестно"))

        lines = [
            f"👤 <b>Профиль Steam:</b> {name}",
            f"🆔 <b>SteamID64:</b> <code>{sid}</code>",
        ]

        if prof.get("custom_url"):
            lines.append(f"🏷 <b>Custom URL:</b> <code>{utils.escape_html(prof['custom_url'])}</code>")

        if prof.get("real_name"):
            lines.append(f"🪪 <b>Имя:</b> {utils.escape_html(prof['real_name'])}")

        privacy = prof.get("privacy", "")
        priv_str = (
            "🔓 Открытый"
            if privacy == "public"
            else "🔐 Только для друзей"
            if privacy == "friendsonly"
            else "🔒 Приватный"
        )
        lvl_part = f" • 🎖 Ур. <code>{prof['level']}</code>" if prof.get("level") is not None else ""
        lines.append(f"👁 <b>Доступ:</b> {priv_str}{lvl_part}")

        if prof.get("featured_badge"):
            lines.append(f"🏅 <b>Значок:</b> {utils.escape_html(prof['featured_badge'])}")

        if prof.get("game_playing"):
            status_str = f"🎮 В игре: <b>{utils.escape_html(prof['game_playing'])}</b>"
        elif prof.get("html_game_name"):
            status_str = f"🎮 В игре: <b>{utils.escape_html(prof['html_game_name'])}</b>"
        elif prof.get("online_state") == "in-game":
            msg = re.sub(r"<[^>]+>", " ", prof.get("state_msg", "В игре")).strip()
            status_str = f"🎮 {utils.escape_html(msg)}"
        elif prof.get("online_state") == "online" or prof.get("persona_state") == 1:
            status_str = "🟢 В сети"
        elif prof.get("html_status_header"):
            hdr = prof["html_status_header"]
            icon = "🟢" if "сети" in hdr.lower() and "не в сети" not in hdr.lower() else "⚫"
            status_str = f"{icon} {utils.escape_html(hdr)}"
        else:
            status_str = "⚫ Не в сети"
            if prof.get("last_logoff"):
                dt_str = self._fmt_ts(prof["last_logoff"], "%d.%m.%Y %H:%M")
                status_str += f" ({dt_str})"
        lines.append(f"📡 <b>Статус:</b> {status_str}")

        if prof.get("time_created"):
            dt_reg = self._fmt_ts(prof["time_created"], "%d.%m.%Y")
            years = round((time.time() - prof["time_created"]) / (365.25 * 86400), 1)
            lines.append(f"📅 <b>Регистрация:</b> {dt_reg} ({years} г.)")
        elif prof.get("member_since"):
            lines.append(f"📅 <b>Регистрация:</b> {utils.escape_html(prof['member_since'])}")

        if prof.get("location") or prof.get("country"):
            loc = prof.get("location") or prof.get("country")
            lines.append(f"🌍 <b>Регион:</b> {utils.escape_html(loc)}")

        metrics = []
        if prof.get("owned_games_count") is not None:
            metrics.append(f"Игр: <code>{prof['owned_games_count']}</code>")
        for lbl, val in prof.get("counters_list", [])[:6]:
            if prof.get("owned_games_count") is not None and lbl.lower() in ("игры", "games"):
                continue
            metrics.append(f"{utils.escape_html(lbl)}: <code>{val:,}</code>")
        if prof.get("hours_2weeks_xml"):
            metrics.append(f"2 нед.: <code>{utils.escape_html(prof['hours_2weeks_xml'])} ч.</code>")
        elif prof.get("html_recent_summary"):
            metrics.append(utils.escape_html(prof["html_recent_summary"]))

        if metrics:
            lines.append(f"📊 {' • '.join(metrics[:6])}")
        elif is_private:
            lines.append("📊 <i>Статистика скрыта настройками приватности</i>")

        b_info = prof.get("bans_info") or {}
        vac_cnt = int(b_info.get("NumberOfVACBans", 0) or (1 if prof.get("vac_xml") == "1" else 0))
        game_cnt = int(b_info.get("NumberOfGameBans", 0) or 0)
        comm_banned = bool(b_info.get("CommunityBanned", False))
        html_bans = prof.get("html_bans") or []

        ban_tags = []
        if vac_cnt > 0:
            ban_tags.append(f"VAC: {vac_cnt}")
        if game_cnt > 0:
            ban_tags.append(f"Game Ban: {game_cnt}")
        if comm_banned:
            ban_tags.append("Сообщество")
        if not ban_tags and html_bans:
            ban_tags.append(f"Есть ({len(html_bans)})")

        vac_str = f"🔴 {', '.join(ban_tags)}" if ban_tags else "🟢 Банов нет"

        econ_api = str(b_info.get("EconomyBan") or "none").lower()
        trade_raw = str(prof.get("trade_xml") or "None")
        if econ_api not in ("none", ""):
            trade_str = f"🔴 Обмен: {utils.escape_html(econ_api)}"
        elif trade_raw.lower() != "none":
            trade_str = f"🔴 Обмен: {utils.escape_html(trade_raw)}"
        else:
            trade_str = "🟢 Обмен ОК"

        lim_str = "⚠️ <$5" if prof.get("limited_xml") == "1" else "✅ Полный"
        lines.append(f"🛡️ {vac_str} • {trade_str} • {lim_str}")

        summary = prof.get("summary", "")
        if summary and "No information given" not in summary:
            bio_block = self._format_expandable(summary, max_len=180)
            if bio_block:
                lines.append(f"\n{bio_block}")

        lines.append(
            f"\n🔗 <a href='https://steamdb.info/calculator/{sid}/'>SteamDB</a> • "
            f"<a href='https://steamrep.com/profiles/{sid}'>SteamRep</a>"
        )
        return "\n".join(lines)

    def _profile_keyboard(self, steamid: str) -> list:
        return [
            [
                {"text": "🆔 Все SteamID", "callback": self._cb_prof_ids, "args": (steamid,)},
                {"text": "🎮 Игры и часы", "callback": self._cb_prof_games, "args": (steamid,)},
            ],
            [
                {"text": "🏅 Значки и XP", "callback": self._cb_prof_badges, "args": (steamid, 0)},
                {"text": "💰 Стоимость библиотеки", "callback": self._cb_prof_worth, "args": (steamid,)},
            ],
            [
                {"text": "🎒 Инвентарь", "callback": self._cb_prof_inv, "args": (steamid, 0)},
                {"text": "👥 Друзья", "callback": self._cb_prof_friends, "args": (steamid, 0)},
            ],
            [
                {"text": "💬 Комментарии", "callback": self._cb_prof_comments, "args": (steamid, 0)},
                {"text": "🔒 Блокировки", "callback": self._cb_prof_bans, "args": (steamid,)},
            ],
            [
                {"text": "🌐 Профиль в Steam", "url": f"https://steamcommunity.com/profiles/{steamid}"},
                {"text": "✖️ Закрыть", "action": "close"},
            ],
        ]

    # ================= ИНЛАЙН-ОБРАБОТЧИКИ ИГР =================

    async def _cb_game_main(self, call: InlineCall, appid: str):
        game = await self._get_game_data(appid)
        if not game:
            await call.answer("Не удалось получить данные о продукте.", show_alert=True)
            return
        await self._safe_edit(
            call,
            text=self._render_game_card(game, appid),
            photo=self._safe_url(game.get("header_image", "")) or None,
            reply_markup=self._game_keyboard(appid),
        )

    async def _cb_game_reqs(self, call: InlineCall, appid: str, page: int = 0):
        game, proton, tags = await asyncio.gather(
            self._get_game_data(appid),
            self._get_protondb_rating(appid),
            self._get_game_store_tags(appid),
        )
        if not game:
            await call.answer("Данные об игре недоступны.", show_alert=True)
            return

        title = utils.escape_html(game.get("name", appid))
        platforms = game.get("platforms", {})
        plat_list = []
        if platforms.get("windows"):
            plat_list.append("🪟 Windows")
        if platforms.get("mac"):
            plat_list.append("🍎 macOS")
        if platforms.get("linux"):
            plat_list.append("🐧 Linux")

        tier_raw = (proton.get("tier") or proton.get("trendingTier") or "").strip()
        tier_str = tier_raw.capitalize() if tier_raw else "Нет данных"
        dlc_cnt = len(game.get("dlc", []))

        header_lines = [
            f"💻 <b>Технические данные — {title}</b>",
            f"🖥️ <b>Платформы:</b> {', '.join(plat_list) or 'N/A'}",
            f"🎮 <b>ProtonDB (Linux / Deck):</b> <code>{utils.escape_html(tier_str)}</code>",
            f"🧩 <b>Дополнений (DLC):</b> <code>{dlc_cnt}</code>",
        ]
        if tags:
            header_lines.append(f"🏷 <b>Теги:</b> {utils.escape_html(', '.join(tags[:6]))}")
        header = "\n".join(header_lines) + "\n\n"

        pc_req = game.get("pc_requirements") or {}
        parts = []
        if isinstance(pc_req, dict):
            min_req = self._clean_html_block(pc_req.get("minimum", ""))
            rec_req = self._clean_html_block(pc_req.get("recommended", ""))
            # Удаляем дублирующийся встроенный заголовок из HTML Steam ("Минимальные:", "Рекомендованные:", "Minimum:", "Recommended:")
            min_req = re.sub(r"^(?:Минимальные|Minimum)\s*:?\s*\n?", "", min_req, flags=re.IGNORECASE).strip()
            rec_req = re.sub(r"^(?:Рекомендуемые|Рекомендованные|Recommended)\s*:?\s*\n?", "", rec_req, flags=re.IGNORECASE).strip()
            if min_req:
                parts.append(f"<b>Минимальные:</b>\n{utils.escape_html(min_req)}")
            if rec_req:
                parts.append(f"<b>Рекомендуемые:</b>\n{utils.escape_html(rec_req)}")

        # Извлекаем официальные примечания к ОС/платформам (например, сноску * о поддержке Windows 10+)
        legal_notes = []
        for field_key in ("pc_requirements", "mac_requirements", "linux_requirements"):
            req_obj = game.get(field_key)
            if isinstance(req_obj, dict):
                for sub_k in ("minimum", "recommended"):
                    raw_s = req_obj.get(sub_k, "")
                    if "*" in raw_s:
                        cleaned_s = self._clean_html_block(raw_s)
                        for ln in cleaned_s.splitlines():
                            if ln.startswith("*") and len(ln) > 3 and ln not in legal_notes:
                                legal_notes.append(ln)
        if any("*" in p for p in parts) and not legal_notes:
            legal_notes.append("* Примечание Steam: официальная поддержка клиента Steam для Windows 7/8/8.1 прекращена с 1 января 2024 г. (требуется Windows 10 или новее).")
        if legal_notes:
            parts.append("<i>" + "\n".join(utils.escape_html(n) for n in legal_notes[:2]) + "</i>")

        full_body = "\n\n".join(parts) if parts else "<i>Системные требования не указаны.</i>"
        pages = self._paginate_html(full_body, chunk_size=560)
        page = page % len(pages)

        kb = []
        if len(pages) > 1:
            kb.extend(self._build_page_nav(self._cb_game_reqs, (appid,), page, len(pages), f"Стр. {page + 1}/{len(pages)}"))
        kb.append([{"text": "◀️ Вернуться к карточке", "callback": self._cb_game_main, "args": (appid,)}])

        await self._safe_edit(call, text=header + pages[page], reply_markup=kb)

    async def _cb_game_build_files(self, call: InlineCall, appid: str, page: int = 0):
        """Отображает полную техническую информацию о билдах, GC-версиях, ветках, пакетах и депо из Steam."""
        game, details = await asyncio.gather(
            self._get_game_data(appid),
            self._get_steam_build_details(appid),
        )
        title = utils.escape_html(game["name"]) if game else f"App {appid}"
        branches = details.get("branches") or []
        depots = details.get("depots") or []
        executables = details.get("executables") or []
        packages = details.get("packages") or []
        total_size = details.get("total_size") or 0

        def _fmt_size(num_bytes: int) -> str:
            if num_bytes <= 0:
                return ""
            for unit in ("Б", "КБ", "МБ", "ГБ"):
                if num_bytes < 1024.0:
                    return f"{num_bytes:.1f} {unit}" if unit != "Б" else f"{int(num_bytes)} Б"
                num_bytes /= 1024.0
            return f"{num_bytes:.1f} ТБ"

        lines = [f"📦 <b>Билды и структура файлов Steam — {title}</b> (<code>{appid}</code>)\n"]

        if details.get("buildid"):
            dt_part = f" от <code>{details['date_str']}</code>" if details.get("date_str") else ""
            lines.append(f"🏷 <b>Актуальный BuildID / Версия:</b> <code>{utils.escape_html(details['buildid'])}</code>{dt_part}")
        if details.get("change_number"):
            lines.append(f"🧾 <b>PICS ChangeNumber:</b> <code>#{utils.escape_html(details['change_number'])}</code>")
        if details.get("installdir"):
            lines.append(f"📂 <b>Каталог установки:</b> <code>{utils.escape_html(details['installdir'])}</code>")
        if total_size > 0:
            lines.append(f"💾 <b>Суммарный объём депо:</b> <code>{_fmt_size(total_size)}</code>")

        # Уровень 2: данные Game Coordinator / UpToDateCheck
        gc_parts = []
        if details.get("gc_active_version"):
            gc_parts.append(f"Active <code>{utils.escape_html(details['gc_active_version'])}</code>")
        if details.get("gc_deploy_version") and details.get("gc_deploy_version") != details.get("gc_active_version"):
            gc_parts.append(f"Deploy <code>{utils.escape_html(details['gc_deploy_version'])}</code>")
        if details.get("gc_min_version"):
            gc_parts.append(f"Min Client <code>{utils.escape_html(details['gc_min_version'])}</code>")
        if details.get("required_version") and details.get("required_version") not in (
            details.get("gc_active_version"),
            "0",
        ):
            gc_parts.append(f"Required <code>{utils.escape_html(details['required_version'])}</code>")
        if gc_parts:
            lines.append(f"🎯 <b>Valve Game Coordinator:</b> {' • '.join(gc_parts)}")

        if branches:
            lines.append("\n🌿 <b>Ветки сборки (Branches):</b>")
            for br in branches[:6]:
                b_dt = f" ({br['date_str']})" if br.get("date_str") else ""
                lock_ico = " 🔒" if br.get("pwd") else ""
                lines.append(f"• <code>{utils.escape_html(br['name'])}</code>{lock_ico}: Build <code>{utils.escape_html(str(br['buildid']))}</code>{b_dt}")

        if executables:
            lines.append("\n⚙️ <b>Исполняемые файлы запуска:</b>")
            for ex in executables[:5]:
                os_info = f" [{utils.escape_html(ex['os'].upper())}{' ' + utils.escape_html(ex['arch']) if ex.get('arch') else ''}]" if ex.get("os") else ""
                lines.append(f"• <code>{utils.escape_html(ex['exe'])}</code>{os_info}")

        kb = []
        if depots:
            per_page = 6
            total_pages = max(1, (len(depots) + per_page - 1) // per_page)
            page = page % total_pages
            chunk = depots[page * per_page : (page + 1) * per_page]

            lines.append(f"\n🗂 <b>Пакеты файлов / Depots ({len(depots)} • стр. {page + 1}/{total_pages}):</b>")
            for dep in chunk:
                dname = utils.escape_html(dep["name"])
                sz_str = _fmt_size(dep["size"])
                dl_str = _fmt_size(dep["download"])
                sz_part = f" • <code>{sz_str}</code>" if sz_str else ""
                if dl_str and dl_str != sz_str:
                    sz_part += f" (загрузка <code>{dl_str}</code>)"
                gid_part = f"\n   Manifest GID: <code>{utils.escape_html(str(dep['gid']))}</code>" if dep.get("gid") else ""
                lines.append(f"• <b>{dname}</b> (<code>{utils.escape_html(str(dep['id']))}</code>){sz_part}{gid_part}")

            if total_pages > 1:
                kb.extend(self._build_page_nav(self._cb_game_build_files, (appid,), page, total_pages, f"Depots {page + 1}/{total_pages}"))
        elif packages:
            lines.append(f"\n📦 <b>Пакеты подписок Steam Store ({len(packages)} • DLC: {details.get('dlc_count', 0)}):</b>")
            for pkg in packages[:6]:
                lines.append(f"• SubID <code>{utils.escape_html(str(pkg['subid']))}</code> — {utils.escape_html(pkg['name'])}")
            lines.append("<i>ℹ️ Детальные манифесты депо не отданы PICS-шлюзом для данного AppID.</i>")
        elif not details.get("buildid") and not gc_parts:
            lines.append("\n<i>Техническая информация о депо и манифестах недоступна для данного AppID.</i>")

        # Статус верификации источников
        ok_list = details.get("sources_ok") or []
        if ok_list:
            lines.append(f"\n✅ <i>Источники проверки: {', '.join(ok_list)}</i>")

        kb.append(
            [
                {"text": "🔄 Обновить", "callback": self._cb_game_build_refresh, "args": (appid,)},
                {"text": "📋 К списку патчей", "callback": self._cb_game_updates, "args": (appid,)},
            ]
        )
        kb.append([{"text": "🎮 Вернуться к карточке", "callback": self._cb_game_main, "args": (appid,)}])

        await self._safe_edit(call, text="\n".join(lines), reply_markup=kb)

    async def _cb_game_build_refresh(self, call: InlineCall, appid: str):
        self.cache.pop(f"steam_pics_full_{appid}", None)
        self.cache.pop(f"valve_gc_utd_{appid}", None)
        self.cache.pop(f"build_{appid}", None)
        await call.answer("🔄 Перепроверка источников Steam...", show_alert=False)
        await self._cb_game_build_files(call, appid, page=0)

    async def _cb_game_ach_global(
        self,
        call: InlineCall,
        appid: str,
        page: int = 0,
        sort_mode: str = "rare",
        cls_filter: str = "all",
    ):
        game, achs = await asyncio.gather(
            self._get_game_data(appid),
            self._get_enriched_global_achievements(appid),
        )
        title = utils.escape_html(game["name"]) if game else appid
        kb = []

        if not achs:
            text = f"🏆 <b>Достижения — {title}</b>\n\n<i>У данного продукта нет достижений Steam.</i>"
        else:
            filtered = list(achs)
            if str(appid) == "440" and cls_filter != "all":
                filtered = [
                    a for a in filtered
                    if _tf2_ach_category(a.get("apiname", ""), a.get("name", ""), a.get("description", "")) == cls_filter
                ]
                if not filtered:
                    filtered = list(achs)
                    cls_filter = "all"

            if sort_mode == "common":
                filtered.sort(key=lambda x: (-x.get("percent", 0.0), x.get("name", "")))
                sort_lbl = "🟢 От частых к редким"
            else:
                filtered.sort(key=lambda x: (x.get("percent", 101.0), x.get("name", "")))
                sort_lbl = "💎 От самых редких к частым"

            per_page = 6
            total_pages = max(1, (len(filtered) + per_page - 1) // per_page)
            page = page % total_pages
            chunk = filtered[page * per_page : (page + 1) * per_page]

            cls_lbl = f" • {cls_filter.upper()}" if (str(appid) == "440" and cls_filter != "all") else ""
            lines = [
                f"🏆 <b>Достижения — {title}</b>{cls_lbl} (<code>{len(filtered)}</code> • стр. {page + 1}/{total_pages})\n",
                f"{sort_lbl}:",
            ]
            for idx, a in enumerate(chunk, page * per_page + 1):
                pct = float(a.get("percent", 0.0) or 0.0)
                badge = _ach_rarity_badge(pct)
                raw_name = a.get("name") or ""
                if a.get("is_raw_code") and a.get("apiname"):
                    aname = f"<code>{utils.escape_html(a['apiname'])}</code>"
                else:
                    aname = f"<b>{utils.escape_html(raw_name)}</b>"
                desc = f"\n   <i>{utils.escape_html(a['description'])}</i>" if a.get("description") else ""
                lines.append(f"{idx}. {badge} {aname} — <code>{pct:.2f}%</code>{desc}")

            if all(a.get("is_raw_code") for a in chunk):
                lines.append("\n⚠️ <i>Схема названий Steam не ответила — показаны коды. Нажмите «🔄 Обновить».</i>")
            lines.append(f"\n<i>Личный прогресс:</i> <code>.steamach {appid} [профиль]</code>")
            text = "\n".join(lines)

            if total_pages > 1:
                kb.extend(
                    self._build_page_nav(
                        self._cb_game_ach_global,
                        (appid,),
                        page,
                        total_pages,
                    )
                )
                for row in kb:
                    for btn in row:
                        if btn.get("callback") is self._cb_game_ach_global and "args" in btn:
                            p_val = btn["args"][-1]
                            btn["args"] = (appid, p_val, sort_mode, cls_filter)

            next_sort = "common" if sort_mode == "rare" else "rare"
            sort_btn_txt = "🟢 Частые сначала" if sort_mode == "rare" else "💎 Редкие сначала"
            kb.append(
                [
                    {
                        "text": sort_btn_txt,
                        "callback": self._cb_game_ach_global,
                        "args": (appid, 0, next_sort, cls_filter),
                    }
                ]
            )

            if str(appid) == "440":
                row_c1, row_c2 = [], []
                for idx_c, (ck, clbl) in enumerate(TF2_CLASS_FILTERS):
                    mark = "•" if ck == cls_filter else ""
                    btn = {
                        "text": f"{mark}{clbl}{mark}",
                        "callback": self._cb_game_ach_global,
                        "args": (appid, 0, sort_mode, ck),
                    }
                    (row_c1 if idx_c < 6 else row_c2).append(btn)
                kb.append(row_c1)
                kb.append(row_c2)

        kb.append(
            [
                {"text": "🔄 Обновить", "callback": self._cb_game_ach_refresh, "args": (appid,)},
                {"text": "◀️ Карточка", "callback": self._cb_game_main, "args": (appid,)},
            ]
        )
        await self._safe_edit(call, text=text, reply_markup=kb)

    async def _cb_game_ach_refresh(self, call: InlineCall, appid: str):
        self.cache.pop(f"ach_schema_v4_{appid}", None)
        self.cache.pop(f"ach_enriched_v4_{appid}", None)
        await call.answer("🔄 Перезагрузка схемы достижений...", show_alert=False)
        await self._cb_game_ach_global(call, appid, page=0)

    async def _cb_game_updates(self, call: InlineCall, appid: str):
        game = await self._get_game_data(appid)
        title = utils.escape_html(game["name"]) if game else appid
        updates = (game.get("updates") if game else None) or await self._get_game_updates(appid)
        if game and updates and not game.get("updates"):
            game["updates"] = updates
        build_info = (game.get("build_info") if game else None) or await self._get_game_build_info(appid)

        if not updates:
            await self._safe_edit(
                call,
                text=f"🔄 <b>Обновления — {title}:</b>\n\n<i>Официальные журналы изменений не найдены.</i>",
                reply_markup=[
                    [{"text": "📦 Билды и файлы (Steam)", "callback": self._cb_game_build_files, "args": (appid, 0)}],
                    [{"text": "◀️ Вернуться к карточке", "callback": self._cb_game_main, "args": (appid,)}],
                ],
            )
            return

        lines = [f"🔄 <b>Обновления — {title}</b>"]
        if build_info.get("buildid"):
            upd_dt = f" • <code>{build_info['date_str']}</code>" if build_info.get("date_str") else ""
            lines.append(
                f"<blockquote>🏷 Актуальный билд: <code>{utils.escape_html(str(build_info['buildid']))}</code>{upd_dt}</blockquote>"
            )
        lines.append("")

        kb = []
        row = []
        for idx, upd in enumerate(updates[:8]):
            badge = _update_type_badge(upd["title"])
            rel = _rel_time_ru(upd.get("timestamp", 0))
            rel_s = f" <i>({rel})</i>" if rel else ""
            ver_badge = f" • <code>{utils.escape_html(upd['version'])}</code>" if upd.get("version") else ""
            body_lines = [ln for ln in (upd.get("contents") or "").splitlines() if ln.strip()]
            hint_s = f" <i>• ~{len(body_lines)} строк</i>" if len(body_lines) >= 20 else ""
            short_title = utils.escape_html(upd["title"])
            if len(short_title) > 40:
                short_title = short_title[:37] + "..."
            lines.append(f"{idx + 1}. {badge} <code>{upd['date']}</code>{rel_s}{ver_badge} — {short_title}{hint_s}")
            row.append(
                {
                    "text": f"{idx + 1}. {upd['date']}",
                    "callback": self._cb_game_update_detail,
                    "args": (appid, idx, 0),
                }
            )
            if len(row) == 2:
                kb.append(row)
                row = []
        if row:
            kb.append(row)

        kb.append([{"text": "📦 Билды и файлы (Steam)", "callback": self._cb_game_build_files, "args": (appid, 0)}])
        kb.append([{"text": "◀️ Вернуться к карточке", "callback": self._cb_game_main, "args": (appid,)}])
        await self._safe_edit(call, text="\n".join(lines), reply_markup=kb)

    async def _cb_game_update_detail(self, call: InlineCall, appid: str, idx: int, page: int = 0):
        game = await self._get_game_data(appid)
        updates = (game.get("updates") if game else None) or await self._get_game_updates(appid)
        if not updates or idx >= len(updates):
            await call.answer("Обновление не найдено.", show_alert=True)
            return

        upd = updates[idx]
        title = utils.escape_html(upd["title"])
        ver_str = f" • <code>{utils.escape_html(upd['version'])}</code>" if upd.get("version") else ""
        full_html = self._format_steam_bbcode(upd.get("contents", ""))
        pages = self._paginate_html(full_html, chunk_size=660)
        page = page % len(pages)

        page_info = f" ({page + 1}/{len(pages)})" if len(pages) > 1 else ""
        header = (
            f"📋 <b>{title}</b>{page_info}\n"
            f"📅 <code>{upd['date']}</code>{ver_str}\n\n"
        )

        kb = []
        if len(pages) > 1:
            kb.extend(self._build_page_nav(self._cb_game_update_detail, (appid, idx), page, len(pages)))

        nav_row = []
        if idx > 0:
            nav_row.append(
                {"text": "◀️ Новее", "callback": self._cb_game_update_detail, "args": (appid, idx - 1, 0)}
            )
        if idx < len(updates) - 1:
            nav_row.append(
                {"text": "Старее ▶️", "callback": self._cb_game_update_detail, "args": (appid, idx + 1, 0)}
            )
        if nav_row:
            kb.append(nav_row)

        if upd.get("url"):
            kb.append([{"text": "🌐 Открыть в Steam News", "url": upd["url"]}])
        kb.append([{"text": "📦 Билды и файлы (Steam)", "callback": self._cb_game_build_files, "args": (appid, 0)}])
        kb.append(
            [
                {"text": "📋 К списку", "callback": self._cb_game_updates, "args": (appid,)},
                {"text": "🎮 Карточка", "callback": self._cb_game_main, "args": (appid,)},
            ]
        )

        await self._safe_edit(call, text=header + pages[page], reply_markup=kb)

    async def _cb_game_prices(
        self,
        call: InlineCall,
        appid: str,
        mode: str = "top",
        deal_idx: int | None = None,
        page: int = 0,
    ):
        if mode == "all" and not self._get_cache(f"reg_prices_all_{self._get_base_currency()}_{appid}"):
            await call.answer("⏳ Выполняется сбор цен по всем регионам Steam (~12 сек)...", show_alert=False)

        game = await self._get_game_data(appid)
        title = utils.escape_html(game["name"]) if game else appid

        if game and game.get("is_free"):
            text = f"💱 <b>Региональные цены — {title}:</b>\n\nℹ️ Продукт бесплатен во всех регионах."
            kb = [[{"text": "◀️ Вернуться к карточке", "callback": self._cb_game_main, "args": (appid,)}]]
            await self._safe_edit(call, text=text, reply_markup=kb)
            return

        pdata = await self._get_regional_prices(appid, mode=mode)
        lines = pdata["lines"]
        per_page = 10
        total_pages = max(1, (len(lines) + per_page - 1) // per_page)
        page = page % total_pages
        chunk = lines[page * per_page : (page + 1) * per_page]

        disc_badge = f" • до <b>-{pdata['max_disc']}%</b>" if pdata["max_disc"] > 0 else ""
        header = (
            f"💱 <b>Цены — {title}</b> ({pdata['count']} рег.{disc_badge})\n"
            f"<i>Отсортировано по выгоде (пересчёт в {pdata['base_cur']}):</i>\n\n"
        )
        text = header + "\n".join(chunk)

        kb = []
        if total_pages > 1:
            kb.extend(self._build_page_nav(self._cb_game_prices, (appid, mode, deal_idx), page, total_pages))
        if mode == "top":
            kb.append(
                [
                    {
                        "text": "🌍 Загрузить все регионы Steam",
                        "callback": self._cb_game_prices,
                        "args": (appid, "all", deal_idx, 0),
                    }
                ]
            )
        kb.append([{"text": "◀️ Вернуться к карточке", "callback": self._cb_game_main, "args": (appid,)}])
        if deal_idx is not None:
            kb.append([{"text": "🏷 Вернуться к скидкам", "callback": self._cb_deal_nav, "args": (deal_idx,)}])

        await self._safe_edit(call, text=text, reply_markup=kb)

    async def _cb_game_news(self, call: InlineCall, appid: str):
        url = f"https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid={appid}&count=5&maxlength=150"
        data = await self._fetch(url, as_json=True)
        items = (data or {}).get("appnews", {}).get("newsitems", [])
        if not items:
            text = "📰 <b>Публикации по данному продукту отсутствуют.</b>"
        else:
            lines = [f"📰 <b>Актуальные публикации (AppID: {appid}):</b>\n"]
            for i, item in enumerate(items, 1):
                t = utils.escape_html(re.sub(r"<[^>]+>", "", item.get("title", "Без заголовка")))
                ts = item.get("date", 0)
                dt = self._fmt_ts(ts, "%d.%m.%y") if ts else ""
                link = self._safe_url(item.get("url", ""))
                if link:
                    lines.append(f"{i}. [{dt}] <a href='{link}'>{t}</a>")
                else:
                    lines.append(f"{i}. [{dt}] <b>{t}</b>")
            text = "\n".join(lines)

        await self._safe_edit(
            call,
            text=text,
            reply_markup=[
                [{"text": "◀️ Вернуться к карточке", "callback": self._cb_game_main, "args": (appid,)}]
            ],
        )

    async def _cb_game_screens(self, call: InlineCall, appid: str, idx: int):
        game = await self._get_game_data(appid)
        screens = [
            self._safe_url(s["path_full"])
            for s in (game or {}).get("screenshots", [])
            if s.get("path_full") and self._safe_url(s["path_full"])
        ]
        if not screens:
            await call.answer("Скриншоты отсутствуют.", show_alert=True)
            return

        idx = idx % len(screens)
        title = utils.escape_html(game.get("name", appid))
        nav_row = []
        if len(screens) > 1:
            nav_row.append({"text": "◀️", "callback": self._cb_game_screens, "args": (appid, idx - 1)})
            nav_row.append({"text": f"{idx + 1} / {len(screens)}", "callback": self._cb_noop})
            nav_row.append({"text": "▶️", "callback": self._cb_game_screens, "args": (appid, idx + 1)})

        kb = [nav_row] if nav_row else []
        kb.append([{"text": "◀️ Вернуться к карточке", "callback": self._cb_game_main, "args": (appid,)}])

        if self._call_has_media(call, default=True):
            await self._safe_edit(
                call,
                text=f"🖼 <b>Медиаматериалы — {title}</b> ({idx + 1}/{len(screens)})",
                photo=screens[idx],
                reply_markup=kb,
            )
        else:
            await self._safe_edit(
                call,
                text=(
                    f"🖼 <b>Медиаматериалы — {title}</b> ({idx + 1}/{len(screens)})\n\n"
                    f"🔗 <a href='{screens[idx]}'>Открыть скриншот #{idx + 1} в полном размере</a>"
                ),
                reply_markup=kb,
                is_media_caption=False,
            )

    def _build_page_nav(
        self,
        callback,
        base_args: tuple,
        page: int,
        total_pages: int,
        label: str | None = None,
    ) -> list[list[dict]]:
        """
        Формирует 1 или 2 ряда инлайн-кнопок пагинации (без обрезки текста в Telegram):
        - <= 10 стр.: [ ◀️ ] [ 1/8 ] [ ▶️ ]
        - 11..50 стр.: [ ⏪ -5 ] [ ◀️ ] [ 1/24 ] [ ▶️ ] [ +5 ⏩ ]
        - > 50 стр.:
            Ряд 1: [ ◀️ ] [ 1/87 ] [ ▶️ ]
            Ряд 2: [ ⏮ -10 ] [ ⏪ -5 ] [ +5 ⏩ ] [ +10 ⏭ ]
        """
        if total_pages <= 1:
            return []
        lbl = label or f"{page + 1}/{total_pages}"
        if total_pages > 50:
            row1 = [
                {"text": "◀️", "callback": callback, "args": (*base_args, page - 1)},
                {"text": lbl, "callback": self._cb_noop},
                {"text": "▶️", "callback": callback, "args": (*base_args, page + 1)},
            ]
            row2 = [
                {"text": "⏮ -10", "callback": callback, "args": (*base_args, page - 10)},
                {"text": "⏪ -5", "callback": callback, "args": (*base_args, page - 5)},
                {"text": "+5 ⏩", "callback": callback, "args": (*base_args, page + 5)},
                {"text": "+10 ⏭", "callback": callback, "args": (*base_args, page + 10)},
            ]
            return [row1, row2]
        if total_pages > 10:
            return [[
                {"text": "⏪ -5", "callback": callback, "args": (*base_args, page - 5)},
                {"text": "◀️", "callback": callback, "args": (*base_args, page - 1)},
                {"text": lbl, "callback": self._cb_noop},
                {"text": "▶️", "callback": callback, "args": (*base_args, page + 1)},
                {"text": "+5 ⏩", "callback": callback, "args": (*base_args, page + 5)},
            ]]
        return [[
            {"text": "◀️", "callback": callback, "args": (*base_args, page - 1)},
            {"text": lbl, "callback": self._cb_noop},
            {"text": "▶️", "callback": callback, "args": (*base_args, page + 1)},
        ]]

    async def _cb_noop(self, call: InlineCall):
        await call.answer()

    # ================= ИНЛАЙН-ОБРАБОТЧИКИ ПРОФИЛЯ =================

    async def _cb_prof_main(self, call: InlineCall, steamid: str):
        prof = await self._get_profile_data(steamid)
        if not prof:
            await call.answer("Не удалось загрузить данные профиля.", show_alert=True)
            return
        await self._safe_edit(
            call,
            text=self._render_profile_card(prof),
            photo=self._safe_url(prof.get("avatar", "")) or None,
            reply_markup=self._profile_keyboard(steamid),
        )

    async def _cb_prof_ids(self, call: InlineCall, steamid: str):
        prof = await self._get_profile_data(steamid) or {}
        ids = self._convert_steam_ids(steamid)
        acc_id = ids["account_id"]

        lines = [
            "🆔 <b>Все форматы идентификаторов</b>\n",
            f"• <b>Permalink:</b> <code>{ids['permalink']}</code>",
        ]
        if prof.get("custom_url"):
            lines.append(
                f"• <b>Custom URL:</b> <code>https://steamcommunity.com/id/{utils.escape_html(prof['custom_url'])}</code>"
            )

        lines.extend(
            [
                f"• <b>SteamID64:</b> <code>{ids['steamid64']}</code>",
                f"• <b>SteamID (0):</b> <code>{ids['steamid2_0']}</code>",
                f"• <b>SteamID (1/CS2):</b> <code>{ids['steamid2_1']}</code>",
                f"• <b>SteamID3:</b> <code>{ids['steamid3']}</code>",
                f"• <b>AccountID:</b> <code>{acc_id}</code>",
                f"• <b>Hex (FiveM/Rust):</b> <code>{ids['hex']}</code>",
                f"\n🔗 <a href='https://steamdb.info/calculator/{steamid}/'>SteamDB</a> • "
                f"<a href='https://steamrep.com/profiles/{steamid}'>SteamRep</a> • "
                f"<a href='https://csstats.gg/player/{steamid}'>CSStats</a> • "
                f"<a href='https://www.opendota.com/players/{acc_id}'>OpenDota</a> • "
                f"<a href='https://www.dotabuff.com/players/{acc_id}'>Dotabuff</a>",
            ]
        )

        await self._safe_edit(
            call,
            text="\n".join(lines),
            reply_markup=[
                [{"text": "◀️ Вернуться к профилю", "callback": self._cb_prof_main, "args": (steamid,)}]
            ],
        )

    async def _cb_prof_games(self, call: InlineCall, steamid: str):
        prof = await self._get_profile_data(steamid) or {}
        lines = [f"🎮 <b>Игровая активность</b> (<code>{steamid}</code>)\n"]

        games_cnt = prof.get("owned_games_count") or (prof.get("counters") or {}).get("игры") or (prof.get("counters") or {}).get("games")
        if games_cnt is not None:
            lines.append(f"📚 <b>Всего игр в библиотеке:</b> <code>{games_cnt:,}</code>\n")

        recent_api = prof.get("recent_api_games", [])
        top_owned = prof.get("top_owned_games", [])
        recent_xml = prof.get("recent_xml_games", [])
        recent_html = prof.get("recent_html_games", [])

        if recent_api:
            lines.append("🕒 <b>За последние 2 недели:</b>")
            for g in recent_api[:4]:
                gname = utils.escape_html(g.get("name", f"App {g.get('appid')}"))
                h2 = round(g.get("playtime_2weeks", 0) / 60, 1)
                ht = round(g.get("playtime_forever", 0) / 60, 1)
                lines.append(f"• <b>{gname}</b> — <code>{h2} ч.</code> (всего {ht} ч.)")
            lines.append("")

        if top_owned:
            lines.append("🏆 <b>Топ по общему времени:</b>")
            for i, g in enumerate(top_owned[:6], 1):
                gname = utils.escape_html(g.get("name", f"App {g.get('appid')}"))
                hrs = round(g.get("playtime_forever", 0) / 60, 1)
                lines.append(f"{i}. <b>{gname}</b> — <code>{hrs} ч.</code>")
        elif recent_xml:
            lines.append("🕒 <b>Недавняя активность (XML):</b>")
            for i, g in enumerate(recent_xml[:6], 1):
                gname = utils.escape_html(g["name"])
                lines.append(
                    f"{i}. <b>{gname}</b> — <code>{utils.escape_html(g['hours_2w'])} ч.</code> (всего {utils.escape_html(g['hours_total'])} ч.)"
                )
        elif recent_html:
            lines.append("🕒 <b>Недавняя активность:</b>")
            for i, g in enumerate(recent_html[:6], 1):
                gname = utils.escape_html(g["name"])
                det = f" — <i>{utils.escape_html(g['details'])}</i>" if g.get("details") else ""
                lines.append(f"{i}. <b>{gname}</b>{det}")
        elif not recent_api:
            lines.append("<i>🔒 Игровая статистика скрыта настройками приватности или активность отсутствует.</i>")

        await self._safe_edit(
            call,
            text="\n".join(lines),
            reply_markup=[
                [{"text": "🌐 Библиотека в Steam", "url": f"https://steamcommunity.com/profiles/{steamid}/games/?tab=all"}],
                [{"text": "◀️ Вернуться к профилю", "callback": self._cb_prof_main, "args": (steamid,)}],
            ],
        )

    async def _cb_prof_comments(self, call: InlineCall, steamid: str, page: int = 0):
        prof = await self._get_profile_data(steamid) or {}
        comments, total = await self._get_profile_comments(steamid)

        per_page = 5
        lines = [f"💬 <b>Комментарии в профиле</b> (всего: <code>{total:,}</code>)\n"]
        kb = []

        if comments:
            total_pages = max(1, (len(comments) + per_page - 1) // per_page)
            page = page % total_pages
            chunk = comments[page * per_page : (page + 1) * per_page]

            for c in chunk:
                author = utils.escape_html(c["author"])
                raw_text = c["text"]
                if len(raw_text) > 120:
                    raw_text = raw_text[:117].rstrip() + "..."
                body = utils.escape_html(raw_text)
                tm = f" <i>({utils.escape_html(c['time'])})</i>" if c.get("time") else ""
                lines.append(f"• <b>{author}</b>{tm}:\n  {body}")

            if total_pages > 1:
                kb.extend(self._build_page_nav(self._cb_prof_comments, (steamid,), page, total_pages))
        elif prof.get("is_private"):
            lines.append("<i>🔒 Стена комментариев скрыта настройками приватности профиля.</i>")
        else:
            lines.append("<i>Комментарии отсутствуют или отключены владельцем профиля.</i>")

        kb.append(
            [{"text": "✍️ Все комментарии в Steam", "url": f"https://steamcommunity.com/profiles/{steamid}/allcomments"}]
        )
        kb.append([{"text": "◀️ Вернуться к профилю", "callback": self._cb_prof_main, "args": (steamid,)}])

        await self._safe_edit(call, text="\n".join(lines), reply_markup=kb)

    async def _cb_prof_bans(self, call: InlineCall, steamid: str):
        bans = await self._get_bans_data(steamid)
        prof = await self._get_profile_data(steamid) or {}

        vac_banned = bans.get("VACBanned", False)
        vac_cnt = bans.get("NumberOfVACBans", 0)
        game_cnt = bans.get("NumberOfGameBans", 0)
        comm_banned = bans.get("CommunityBanned", False)
        econ = bans.get("EconomyBan", "none")
        days_since = bans.get("DaysSinceLastBan", 0)
        html_bans = bans.get("html_bans") or prof.get("html_bans") or []

        lines = [f"🔒 <b>Сводка блокировок</b> (<code>{steamid}</code>)\n"]

        if html_bans and bans.get("fallback_mode"):
            lines.append("🔴 <b>Обнаруженные блокировки (HTML профиля):</b>")
            for b in html_bans:
                lines.append(f"• {utils.escape_html(b)}")
            lines.append("")

        vac_str = "🔴 Активна" if vac_banned else "🟢 Отсутствует"
        comm_str = "🔴 Активна" if comm_banned else "🟢 Отсутствует"
        econ_str = f"🔴 {utils.escape_html(str(econ))}" if econ != "none" else "🟢 Отсутствуют"
        lim_str = "⚠️ Да (<$5)" if prof.get("limited_xml") == "1" else "🟢 Нет"

        lines.extend(
            [
                f"• <b>VAC:</b> {vac_str}" + (f" (кол-во: {vac_cnt})" if vac_cnt else ""),
                f"• <b>Game Ban:</b> {'🔴 ' + str(game_cnt) if game_cnt else '🟢 Отсутствуют'}",
                f"• <b>Сообщество:</b> {comm_str}",
                f"• <b>Обмен:</b> {econ_str}",
                f"• <b>Лимитированный:</b> {lim_str}",
            ]
        )

        if (vac_banned or game_cnt > 0) and not bans.get("fallback_mode"):
            if days_since > 0:
                ban_dt = self._fmt_ts(time.time() - days_since * 86400, "%d.%m.%Y")
                lines.append(f"• <b>Последний бан:</b> <code>{ban_dt}</code> ({days_since} дн. назад)")
            else:
                lines.append("• <b>Последний бан:</b> <code>Сегодня</code>")

        await self._safe_edit(
            call,
            text="\n".join(lines),
            reply_markup=[
                [{"text": "◀️ Вернуться к профилю", "callback": self._cb_prof_main, "args": (steamid,)}]
            ],
        )

    async def _cb_prof_inv(self, call: InlineCall, steamid: str, page: int = 0):
        prof = await self._get_profile_data(steamid) or {}
        inv = await self._get_profile_inventory(steamid)
        games = inv["games"]

        lines = [f"🎒 <b>Инвентарь Steam</b> (<code>{steamid}</code>)\n"]
        kb = []

        if games:
            lines.append(
                f"📦 <b>Всего предметов:</b> <code>{inv['total_items']:,}</code> "
                f"(разделов: <code>{len(games)}</code>)\n"
            )
            per_page = 8
            total_pages = max(1, (len(games) + per_page - 1) // per_page)
            page = page % total_pages
            chunk = games[page * per_page : (page + 1) * per_page]

            btn_row = []
            for idx, g in enumerate(chunk, page * per_page + 1):
                lines.append(f"{idx}. <b>{utils.escape_html(g['name'])}:</b> <code>{g['count']:,}</code> шт.")
                short_n = g["name"][:16] + "…" if len(g["name"]) > 17 else g["name"]
                btn_row.append(
                    {
                        "text": f"📁 {short_n}",
                        "callback": self._cb_prof_inv_app,
                        "args": (steamid, g["appid"], page, 0),
                    }
                )
                if len(btn_row) == 2:
                    kb.append(btn_row)
                    btn_row = []
            if btn_row:
                kb.append(btn_row)

            if total_pages > 1:
                kb.extend(self._build_page_nav(self._cb_prof_inv, (steamid,), page, total_pages))
        elif inv["status"] == "private" or prof.get("is_private"):
            lines.append("<i>🔒 Инвентарь пользователя закрыт настройками приватности.</i>")
        else:
            lines.append("<i>📭 Инвентарь пуст либо скрыт настройками приватности.</i>")

        kb.append([{"text": "🌐 Открыть в Steam", "url": f"https://steamcommunity.com/profiles/{steamid}/inventory/"}])
        kb.append([{"text": "◀️ Вернуться к профилю", "callback": self._cb_prof_main, "args": (steamid,)}])

        await self._safe_edit(call, text="\n".join(lines), reply_markup=kb)

    async def _cb_prof_inv_app(self, call: InlineCall, steamid: str, appid: str, back_page: int = 0, item_page: int = 0):
        inv = await self._get_profile_inventory(steamid)
        game_entry = next((g for g in inv["games"] if g["appid"] == appid), None)
        gname = game_entry["name"] if game_entry else f"App {appid}"
        contexts = game_entry.get("contexts", ["2"]) if game_entry else ["2"]
        items = await self._get_inventory_items_preview(steamid, appid, contexts)

        kb = []
        if not items:
            lines = [
                f"📦 <b>Инвентарь — {utils.escape_html(gname)}</b>\n",
                "<i>Не удалось загрузить предметы (лимит запросов Steam или раздел пуст).</i>",
            ]
        else:
            per_page = 12
            total_pages = max(1, (len(items) + per_page - 1) // per_page)
            item_page = item_page % total_pages
            chunk = items[item_page * per_page : (item_page + 1) * per_page]
            total_units = sum(it["count"] for it in items)

            lines = [
                f"📦 <b>Инвентарь — {utils.escape_html(gname)}</b>",
                f"<i>Позиций: {len(items)} (всего {total_units:,} шт.) • стр. {item_page + 1}/{total_pages}</i>\n",
            ]
            for i, it in enumerate(chunk, item_page * per_page + 1):
                cnt = f" ×{it['count']}" if it["count"] > 1 else ""
                tag = "💱" if it["marketable"] else ("🤝" if it["tradable"] else "🔒")
                lines.append(f"{i}. {tag} <b>{utils.escape_html(it['name'])}</b>{cnt}")
            lines.append("\n<i>💱 маркет • 🤝 обмен • 🔒 нельзя передать</i>")

            if total_pages > 1:
                kb.extend(self._build_page_nav(self._cb_prof_inv_app, (steamid, appid, back_page), item_page, total_pages))

        kb.append([{"text": "🌐 Раздел в Steam", "url": f"https://steamcommunity.com/profiles/{steamid}/inventory/#{appid}"}])
        kb.append(
            [
                {"text": "◀️ К инвентарю", "callback": self._cb_prof_inv, "args": (steamid, back_page)},
                {"text": "👤 Профиль", "callback": self._cb_prof_main, "args": (steamid,)},
            ]
        )
        await self._safe_edit(call, text="\n".join(lines), reply_markup=kb)

    async def _cb_prof_friends(self, call: InlineCall, steamid: str, page: int = 0):
        prof = await self._get_profile_data(steamid) or {}
        friends_raw = await self._get_friends_data(steamid)
        api_key = self.config["steam_api_key"]

        kb = []
        if not friends_raw:
            msg = (
                "<i>🔒 Список друзей скрыт настройками приватности профиля.</i>"
                if prof.get("is_private")
                else "<i>🔒 Список друзей скрыт либо у пользователя нет друзей.</i>"
            )
            text = f"👥 <b>Список друзей:</b>\n\n{msg}"
        else:
            total = len(friends_raw)
            per_page = 12
            total_pages = max(1, (total + per_page - 1) // per_page)
            page = page % total_pages
            chunk = friends_raw[page * per_page : (page + 1) * per_page]

            lines = [f"👥 <b>Друзья (всего: {total:,} • стр. {page + 1}/{total_pages}):</b>\n"]
            if chunk[0].get("from_api") and api_key:
                slice_ids = ",".join(f["steamid"] for f in chunk)
                sum_data = await self._fetch(
                    f"https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v2/?key={api_key}&steamids={slice_ids}",
                    as_json=True,
                )
                players = (sum_data or {}).get("response", {}).get("players", [])
                players.sort(key=lambda p: (0 if p.get("gameextrainfo") else 1 if p.get("personastate") == 1 else 2))
                for p in players:
                    st = "🎮" if p.get("gameextrainfo") else ("🟢" if p.get("personastate") == 1 else "⚫")
                    pname = utils.escape_html(p.get("personaname", "Неизвестно"))
                    g_extra = f" — <i>{utils.escape_html(p['gameextrainfo'][:22])}</i>" if p.get("gameextrainfo") else ""
                    lines.append(f"{st} <a href='https://steamcommunity.com/profiles/{p['steamid']}'>{pname}</a>{g_extra}")
            else:
                for f in chunk:
                    st = "🎮" if f["state"] == "in-game" else ("🟢" if f["state"] == "online" else "⚫")
                    pname = utils.escape_html(f["name"])
                    st_txt = f" — <i>{utils.escape_html(f['status_text'][:22])}</i>" if f.get("status_text") else ""
                    lines.append(f"{st} <a href='https://steamcommunity.com/profiles/{f['steamid']}'>{pname}</a>{st_txt}")

            text = "\n".join(lines)
            if total_pages > 1:
                kb.extend(self._build_page_nav(self._cb_prof_friends, (steamid,), page, total_pages))

        if friends_raw:
            text += "\n\n<i>🎮 в игре • 🟢 в сети • ⚫ не в сети</i>"
        kb.append([{"text": "🌐 Открыть в Steam", "url": f"https://steamcommunity.com/profiles/{steamid}/friends"}])
        kb.append([{"text": "◀️ Вернуться к профилю", "callback": self._cb_prof_main, "args": (steamid,)}])
        await self._safe_edit(call, text=text, reply_markup=kb)

    async def _cb_prof_badges(self, call: InlineCall, steamid: str, page: int = 0):
        text, kb = await self._build_badges_view(steamid, page=page, with_back_to_profile=True)
        await self._safe_edit(call, text=text, reply_markup=kb)

    async def _cb_prof_worth(self, call: InlineCall, steamid: str):
        await call.answer("⏳ Выполняется расчёт стоимости библиотеки...", show_alert=False)
        text, kb = await self._build_worth_view(steamid, with_back_to_profile=True)
        await self._safe_edit(call, text=text, reply_markup=kb)

    # ================= ФОНОВЫЙ ТРЕКЕР (.steamwatch) =================

    def _get_watchlist(self) -> dict:
        wl = self.get("watchlist", None)
        if wl is None and getattr(self, "_db", None):
            legacy = self._db.get("SteamMod", "watchlist", {}) or {}
            if legacy:
                self.set("watchlist", legacy)
                return dict(legacy)
            return {}
        return dict(wl) if isinstance(wl, dict) else {}

    def _save_watchlist(self, watchlist: dict):
        self.set("watchlist", watchlist)

    @loader.loop(interval=1800, autostart=True)
    async def _watch_loop(self):
        if not getattr(self, "_db", None) or not getattr(self, "_client", None):
            return
        watchlist: dict = self._get_watchlist()
        if not watchlist:
            return

        cc = self._get_cc()
        changed = False
        notifications = []

        for appid, meta in list(watchlist.items()):
            try:
                build_info, store_res = await asyncio.gather(
                    self._get_game_build_info(appid, use_cache=False, skip_store_api=True),
                    self._fetch(
                        f"https://store.steampowered.com/api/appdetails?appids={appid}&cc={cc}&filters=price_overview",
                        as_json=True,
                    ),
                )
                gname = utils.escape_html(meta.get("name", f"App {appid}"))

                new_build = build_info.get("buildid", "")
                old_build = meta.get("buildid", "")
                if new_build and old_build and new_build != old_build:
                    notifications.append(
                        f"🔄 <b>Вышло обновление {gname}</b> (<code>{appid}</code>)\n"
                        f"Build: <code>{utils.escape_html(old_build)}</code> → <code>{utils.escape_html(new_build)}</code>"
                    )
                    meta["buildid"] = new_build
                    changed = True
                elif new_build and not old_build:
                    meta["buildid"] = new_build
                    changed = True

                po = ((store_res or {}).get(str(appid), {}).get("data") or {}).get("price_overview") or {}
                new_disc = int(po.get("discount_percent", 0) or 0)
                old_disc = int(meta.get("discount", 0) or 0)
                if new_disc > old_disc and new_disc > 0:
                    price_str = utils.escape_html(str(po.get("final_formatted", "")))
                    notifications.append(
                        f"🏷 <b>Снижение цены на {gname}</b> (<code>{appid}</code>)\n"
                        f"Скидка: <b>-{new_disc}%</b> • Цена: <code>{price_str}</code>"
                    )
                    meta["discount"] = new_disc
                    changed = True
                elif new_disc != old_disc:
                    meta["discount"] = new_disc
                    changed = True

                await asyncio.sleep(1.2)
            except Exception as e:
                logger.debug(f"Watch loop error for {appid}: {e}")

        if changed:
            latest_wl = self._get_watchlist()
            for aid, meta in watchlist.items():
                if aid in latest_wl:
                    latest_wl[aid]["buildid"] = meta.get("buildid", latest_wl[aid].get("buildid", ""))
                    latest_wl[aid]["discount"] = meta.get("discount", latest_wl[aid].get("discount", 0))
            self._save_watchlist(latest_wl)

        if notifications:
            full_alert = "🔔 <b>Уведомления Steam Watch:</b>\n\n" + "\n\n".join(notifications)
            for chunk in self._paginate_html(full_alert, chunk_size=3800):
                try:
                    await self._client.send_message("me", chunk, parse_mode="html")
                except Exception as e:
                    logger.debug(f"Failed to send watch alert: {e}")

    # ================= БАЗОВЫЕ КОМАНДЫ МОДУЛЯ =================

    @loader.command(ru_doc="Карточка профиля Steam (ID, ссылка, ник или ответ)")
    async def steamprofile(self, m):
        """Get Steam profile details"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        query = await self._get_query_text(m)
        await utils.answer(m, self.strings["wait"])

        sid = await self._resolve_steamid(query or None)
        if not sid:
            await utils.answer(
                m,
                self.strings["no_steamid"] if not query else self.strings["invalid_steamid"],
            )
            return

        prof = await self._get_profile_data(sid)
        if not prof:
            await utils.answer(m, self.strings["invalid_steamid"])
            return

        await self._safe_form(
            text=self._render_profile_card(prof),
            message=m,
            photo=self._safe_url(prof.get("avatar", "")) or None,
            reply_markup=self._profile_keyboard(sid),
        )

    @loader.command(ru_doc="Карточка игры Steam (AppID, ссылка, название или ответ)")
    async def steamgame(self, m):
        """Get Steam product card"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        query = await self._get_query_text(m)
        if not query:
            await utils.answer(m, self.strings["no_game"])
            return

        await utils.answer(m, self.strings["wait"])
        appid = await self._resolve_appid(query)
        if not appid:
            await utils.answer(m, self.strings["game_not_found"])
            return

        game = await self._get_game_data(appid)
        if not game:
            await utils.answer(m, self.strings["game_not_found"])
            return

        await self._safe_form(
            text=self._render_game_card(game, appid),
            message=m,
            photo=self._safe_url(game.get("header_image", "")) or None,
            reply_markup=self._game_keyboard(appid),
        )

    @loader.command(ru_doc="Умный поиск игр в каталоге Steam")
    async def steamsearch(self, m):
        """Smart search products in Steam store with fuzzy suggestions"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        query = await self._get_query_text(m)
        if not query:
            await utils.answer(m, self.strings["no_args"])
            return

        await utils.answer(m, self.strings["wait"])
        items, is_fuzzy = await self._smart_search_games(query, limit=5)
        if not items:
            await utils.answer(m, self.strings["game_not_found"])
            return

        if is_fuzzy:
            lines = [
                f"🔍 <b>Точных совпадений по запросу «{utils.escape_html(query)}» не найдено.</b>",
                "💡 <b>Похожие продукты в каталоге Steam:</b>\n",
            ]
        else:
            lines = [f"🔍 <b>Результаты поиска «{utils.escape_html(query)}»:</b>\n"]

        kb = []
        num_buttons = []
        for idx, item in enumerate(items, 1):
            raw_name = item.get("name", "Неизвестно")
            name = utils.escape_html(raw_name)
            aid = str(item.get("id"))
            if item.get("price_text"):
                p_str = utils.escape_html(item["price_text"])
            else:
                price = item.get("price", {})
                if not price or price.get("final", 0) == 0:
                    p_str = "Бесплатно"
                else:
                    p_str = f"{price['final'] / 100:.2f} {utils.escape_html(price.get('currency', ''))}"
            lines.append(f"{idx}. <b>{name}</b> — <code>{p_str}</code> (<code>{aid}</code>)")
            if is_fuzzy:
                short_title = raw_name[:28] + "…" if len(raw_name) > 29 else raw_name
                kb.append([{"text": f"🎮 {idx}. {short_title}", "callback": self._cb_game_main, "args": (aid,)}])
            else:
                num_buttons.append({"text": f"🎮 {idx}", "callback": self._cb_game_main, "args": (aid,)})

        if num_buttons:
            kb.append(num_buttons)
        kb.append([{"text": "✖️ Закрыть", "action": "close"}])

        await self._safe_form(
            text="\n".join(lines),
            message=m,
            reply_markup=kb,
        )

    @loader.command(ru_doc="Сравнить цены продукта по регионам Steam (динамический парсинг валют и стран)")
    async def steamprice(self, m):
        """Compare product prices across dynamically parsed Steam regions"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        query = await self._get_query_text(m)
        if not query:
            await utils.answer(m, self.strings["no_game"])
            return

        await utils.answer(m, self.strings["wait"])
        appid = await self._resolve_appid(query)
        if not appid:
            await utils.answer(m, self.strings["game_not_found"])
            return

        game = await self._get_game_data(appid)
        title = utils.escape_html(game["name"]) if game else appid

        if game and game.get("is_free"):
            await self._safe_form(
                text=f"💱 <b>Региональные цены — {title}:</b>\n\nℹ️ Продукт бесплатен во всех регионах.",
                message=m,
                reply_markup=[
                    [{"text": "🎮 Карточка игры", "callback": self._cb_game_main, "args": (appid,)}],
                    [{"text": "✖️ Закрыть", "action": "close"}],
                ],
            )
            return

        mode = self.config["price_mode"]
        pdata = await self._get_regional_prices(appid, mode=mode)
        lines = pdata["lines"]
        per_page = 10
        total_pages = max(1, (len(lines) + per_page - 1) // per_page)
        disc_badge = f" • до <b>-{pdata['max_disc']}%</b>" if pdata["max_disc"] > 0 else ""

        text = (
            f"💱 <b>Цены — {title}</b> ({pdata['count']} рег.{disc_badge})\n"
            f"<i>Отсортировано по выгоде (пересчёт в {pdata['base_cur']}):</i>\n\n"
            + "\n".join(lines[:per_page])
        )

        kb = []
        if total_pages > 1:
            kb.extend(self._build_page_nav(self._cb_game_prices, (appid, mode, None), 0, total_pages))
        if mode == "top":
            kb.append(
                [{"text": "🌍 Загрузить все регионы Steam", "callback": self._cb_game_prices, "args": (appid, "all", None, 0)}]
            )
        kb.append([{"text": "🎮 Карточка продукта", "callback": self._cb_game_main, "args": (appid,)}])
        kb.append([{"text": "✖️ Закрыть", "action": "close"}])

        await self._safe_form(text=text, message=m, reply_markup=kb)

    @loader.command(ru_doc="Актуальные скидки в магазине Steam")
    async def steamdeals(self, m):
        """Browse current Steam specials"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        await utils.answer(m, self.strings["wait"])
        cc = self._get_cc()
        deals = []

        for try_cc in dict.fromkeys((cc, "kz", "us")):
            data = await self._fetch(
                f"https://store.steampowered.com/api/featuredcategories?cc={try_cc}&l=russian",
                as_json=True,
                retry_429=True,
            )
            if not isinstance(data, dict):
                continue
            # Собираем скидки из specials, dailydeal и top_sellers
            candidates = []
            for sec_key in ("specials", "dailydeal", "top_sellers", "coming_soon"):
                sec = data.get(sec_key)
                if isinstance(sec, dict) and isinstance(sec.get("items"), list):
                    candidates.extend(sec["items"])
            seen_ids = set()
            for d in candidates:
                if not isinstance(d, dict):
                    continue
                did = str(d.get("id") or "")
                if did and did not in seen_ids and int(d.get("discount_percent", 0) or 0) > 0:
                    seen_ids.add(did)
                    deals.append(d)
            if deals:
                deals = deals[:12]
                break

        # Фолбэк: динамический парсинг выдачи скидок Steam Store Search (/search/results/?specials=1)
        if not deals:
            search_data = await self._fetch(
                f"https://store.steampowered.com/search/results/?query=&start=0&count=15&specials=1&cc={cc}&l=russian&infinite=1",
                as_json=True,
                retry_429=True,
            )
            res_html = (search_data or {}).get("results_html", "")
            if res_html:
                blocks = re.split(r'<a\s+href="https://store\.steampowered\.com/app/', res_html)[1:]
                for blk in blocks[:12]:
                    m_id = re.match(r'(\d+)/', blk)
                    m_title = re.search(r'<span class="title">([^<]+)</span>', blk)
                    m_disc = re.search(r'-(\d+)%', blk)
                    m_img = re.search(r'<img[^>]+src="([^"]+)"', blk)
                    if m_id and m_title and m_disc:
                        aid_num = int(m_id.group(1))
                        deals.append(
                            {
                                "id": aid_num,
                                "name": html.unescape(m_title.group(1).strip()),
                                "discount_percent": int(m_disc.group(1)),
                                "final_price": 0,
                                "original_price": 0,
                                "currency": "",
                                "large_capsule_image": m_img.group(1) if m_img else f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{aid_num}/header.jpg",
                            }
                        )

        if not deals:
            await utils.answer(m, "❌ <b>Не удалось получить перечень актуальных скидок.</b>")
            return

        self._set_cache("current_deals", deals)
        await self._send_deal_page(m, deals, 0, is_edit=False)

    async def _send_deal_page(self, target, deals: list, idx: int, is_edit: bool):
        idx = idx % len(deals)
        deal = deals[idx]
        aid = str(deal["id"])
        name = utils.escape_html(deal.get("name", "Неизвестно"))
        disc = deal.get("discount_percent", 0)
        final_p = deal.get("final_price", 0) / 100
        orig_p = deal.get("original_price", 0) / 100
        curr = utils.escape_html(str(deal.get("currency", "")))
        cc = self._get_cc().upper()

        price_line = (
            f"💳 <b>Цена ({cc}):</b> <b>{final_p:.2f} {curr}</b> (вместо <s>{orig_p:.2f} {curr}</s>)"
            if final_p > 0
            else "💳 <b>Цена:</b> <i>см. в карточке или по регионам</i>"
        )
        text = (
            f"🏷 <b>Скидки Steam ({idx + 1}/{len(deals)})</b>\n\n"
            f"🎮 <b>Продукт:</b> {name} (<code>{aid}</code>)\n"
            f"📉 <b>Скидка:</b> <code>-{disc}%</code>\n"
            f"{price_line}"
        )

        kb = [
            [
                {"text": "◀️", "callback": self._cb_deal_nav, "args": (idx - 1,)},
                {"text": "🎮 Подробнее", "callback": self._cb_game_main, "args": (aid,)},
                {"text": "▶️", "callback": self._cb_deal_nav, "args": (idx + 1,)},
            ],
            [
                {"text": "💱 Цены по регионам", "callback": self._cb_game_prices, "args": (aid, self.config["price_mode"], idx, 0)},
                {"text": "✖️ Закрыть", "action": "close"},
            ],
        ]

        if is_edit:
            await self._safe_edit(target, text=text, photo=self._safe_url(deal.get("large_capsule_image", "")) or None, reply_markup=kb)
        else:
            await self._safe_form(
                text=text,
                message=target,
                photo=self._safe_url(deal.get("large_capsule_image", "")) or None,
                reply_markup=kb,
            )

    async def _cb_deal_nav(self, call: InlineCall, idx: int):
        deals = self._get_cache("current_deals")
        if not deals:
            await call.answer("Данные устарели. Вызовите .steamdeals заново.", show_alert=True)
            return
        await self._send_deal_page(call, deals, idx, is_edit=True)

    @loader.command(ru_doc="Топ-10 игр Steam по текущему онлайну")
    async def steamtop(self, m):
        """Top 10 Steam games by live player count"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        await utils.answer(m, self.strings["wait"])
        top_games = await self._get_parsed_top_games(limit=10)
        if not top_games:
            await utils.answer(m, self.strings["net_err"])
            return

        lines = ["🏆 <b>Топ-10 игр Steam по онлайну:</b>\n"]
        row1, row2 = [], []
        for idx, g in enumerate(top_games, 1):
            aid = g["appid"]
            gname = utils.escape_html(g["name"])
            curr = g["current_players"]
            lines.append(f"{idx}. <b>{gname}</b> — <code>{curr:,}</code>")
            btn = {"text": f"#{idx}", "callback": self._cb_game_main, "args": (aid,)}
            (row1 if idx <= 5 else row2).append(btn)

        await self._safe_form(
            text="\n".join(lines),
            message=m,
            reply_markup=[row1, row2, [{"text": "✖️ Закрыть", "action": "close"}]],
        )

    @loader.command(ru_doc="Глобальная статистика онлайна платформы Steam")
    async def steamstats(self, m):
        """Live Steam concurrent users statistics"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        await utils.answer(m, self.strings["wait"])
        stats = await self._get_real_steam_stats()
        await self._send_stats_form(m, stats, is_edit=False)

    async def _send_stats_form(self, target, stats: dict, is_edit: bool):
        online_now = stats.get("online_now", 0)
        in_game_now = stats.get("in_game_now", 0)
        in_game_pct = (in_game_now / online_now * 100) if (online_now and in_game_now) else 0.0

        lines = [
            "📊 <b>Глобальная статистика платформы Steam</b>\n",
            "🌐 <b>Активность пользователей:</b>",
            f"• 👥 <b>В сети сейчас:</b> <code>{online_now:,}</code>",
        ]
        if in_game_now:
            lines.append(f"• 🎮 <b>В игре сейчас:</b> <code>{in_game_now:,}</code> (<b>{in_game_pct:.1f}%</b> от онлайна)")
        lines.append(f"• 📈 <b>Пик в сети (48 ч.):</b> <code>{stats.get('peak_48h', 0):,}</code>")
        if stats.get("in_game_peak_48h"):
            lines.append(f"• 🔥 <b>Пик в игре (48 ч.):</b> <code>{stats['in_game_peak_48h']:,}</code>")
        if stats.get("min_48h"):
            lines.append(f"• 📉 <b>Минимум в сети (48 ч.):</b> <code>{stats['min_48h']:,}</code>")

        if stats.get("total_products") or stats.get("total_games"):
            lines.append(f"\n🗂 <b>Каталог Steam Store (регион {stats.get('cc', 'KZ')}):</b>")
            if stats.get("total_products"):
                lines.append(f"• Всего позиций: <code>{stats['total_products']:,}</code>")
            sub_parts = []
            if stats.get("total_games"):
                sub_parts.append(f"Игр: <code>{stats['total_games']:,}</code>")
            if stats.get("total_dlc"):
                sub_parts.append(f"DLC: <code>{stats['total_dlc']:,}</code>")
            if stats.get("total_specials"):
                sub_parts.append(f"Со скидкой: <code>{stats['total_specials']:,}</code>")
            if sub_parts:
                lines.append("• " + " • ".join(sub_parts))

        if stats.get("games_online"):
            lines.append("\n📌 <b>Лидеры по текущему онлайну (Топ-10):</b>")
            for idx, (name, cnt) in enumerate(stats["games_online"], 1):
                share = f" ({cnt / in_game_now * 100:.1f}%)" if in_game_now > 0 else ""
                lines.append(f"{idx}. <b>{utils.escape_html(name)}:</b> <code>{cnt:,}</code>{share}")
            if stats.get("top10_sum"):
                lines.append(f"\n∑ <i>Суммарный онлайн Топ-10:</i> <code>{stats['top10_sum']:,}</code>")

        if stats.get("last_point_ts"):
            lines.append(f"🕒 <i>Срез телеметрии Valve: {self._fmt_ts(stats['last_point_ts'], '%d.%m.%Y %H:%M')}</i>")

        kb = [
            [{"text": "🔄 Обновить", "callback": self._cb_refresh_stats}],
            [{"text": "✖️ Закрыть", "action": "close"}],
        ]
        if is_edit:
            await self._safe_edit(target, text="\n".join(lines), reply_markup=kb, is_media_caption=False)
        else:
            await self._safe_form(text="\n".join(lines), message=target, reply_markup=kb)

    async def _cb_refresh_stats(self, call: InlineCall):
        self.cache.pop("global_steam_stats", None)
        self.cache.pop("parsed_top_10", None)
        stats = await self._get_real_steam_stats()
        await self._send_stats_form(call, stats, is_edit=True)

    @loader.command(ru_doc="Статус и задержка серверов Valve по категориям (PC, Mobile, Консоли/Deck, TF2, CS2)")
    async def steamstatus(self, m):
        """Check Valve services availability and latency grouped by platform and services"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        await utils.answer(m, "📡 <b>Выполняется диагностика узлов инфраструктуры Valve...</b>")
        await self._ensure_session()

        grouped_nodes = [
            (
                "🖥️ <b>PC / Клиент и Магазин:</b>",
                [
                    ("Steam Store", "https://store.steampowered.com"),
                    ("Steam Community", "https://steamcommunity.com"),
                    ("Steam CDN / Static", "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/730/header.jpg"),
                ],
            ),
            (
                "📱 <b>Mobile / Авторизация и Web API:</b>",
                [
                    ("Steam Login / Guard", "https://login.steampowered.com"),
                    ("Steam Web API", "https://api.steampowered.com/ISteamWebAPIUtil/GetServerInfo/v1/"),
                ],
            ),
            (
                "🎮 <b>Консоли / Steam Deck и Инфраструктура:</b>",
                [
                    ("Steam Deck / Big Picture", "https://store.steampowered.com/steamdeck"),
                    ("SteamCMD / Depots API", "https://api.steamcmd.net/v1/info/730"),
                ],
            ),
            (
                "🎯 <b>Игровые координаторы (TF2 / Dota 2):</b>",
                [
                    ("TF2 Game Coordinator", "https://api.steampowered.com/IGCVersion_440/GetServerVersion/v1/"),
                    ("Dota 2 Game Coordinator", "https://api.steampowered.com/IGCVersion_570/GetServerVersion/v1/"),
                ],
            ),
        ]

        async def _ping(name: str, url: str) -> str:
            t0 = time.perf_counter()
            try:
                timeout = aiohttp.ClientTimeout(total=8)
                req_method = self.session.head if url.lower().endswith((".jpg", ".png", ".webp")) else self.session.get
                async with req_method(url, timeout=timeout) as resp:
                    ms = round((time.perf_counter() - t0) * 1000)
                    icon = "🟢" if resp.status < 400 else "🟡"
                    return f"• {icon} <b>{name}:</b> <code>{ms} мс</code> (HTTP {resp.status})"
            except Exception:
                return f"• 🔴 <b>{name}:</b> <i>недоступен / таймаут</i>"

        flat_tasks = []
        group_sizes = []
        for _hdr, items in grouped_nodes:
            group_sizes.append(len(items))
            for n, u in items:
                flat_tasks.append(_ping(n, u))

        flat_results = await asyncio.gather(*flat_tasks)

        lines = ["📡 <b>Состояние инфраструктуры Valve:</b>"]
        offset = 0
        for (hdr, _items), sz in zip(grouped_nodes, group_sizes):
            lines.append(f"\n{hdr}")
            lines.extend(flat_results[offset : offset + sz])
            offset += sz

        def _st_icon(state: str) -> str:
            return "🟢" if state == "normal" else "🟡" if state == "delayed" else "🔴"

        api_key = self.config["steam_api_key"]
        if api_key:
            cs_data = await self._fetch(
                f"https://api.steampowered.com/ICSGOServers_730/GetGameServersStatus/v1/?key={api_key}",
                as_json=True,
            )
            res = (cs_data or {}).get("result", {})
            if res:
                svcs = res.get("services", {})
                mm = res.get("matchmaking", {})
                sess = svcs.get("SessionsLogon", "unknown")
                comm = svcs.get("SteamCommunity", "unknown")
                sched = mm.get("scheduler", "unknown")
                searching = mm.get("searching_players", 0)
                lines.append("\n🔫 <b>Серверы Counter-Strike 2:</b>")
                lines.append(f"• Логин сессий: {_st_icon(sess)} <code>{utils.escape_html(str(sess))}</code>")
                lines.append(f"• Матчинг: {_st_icon(sched)} <code>{utils.escape_html(str(sched))}</code> (в поиске: <code>{searching:,}</code>)")
                lines.append(f"• Сообщество CS2: {_st_icon(comm)} <code>{utils.escape_html(str(comm))}</code>")

        await utils.answer(m, "\n".join(lines))

    @loader.command(ru_doc="Торговая площадка Steam: .steammarket <предмет> или .steammarket <игра/AppID> | <предмет>")
    async def steammarket(self, m):
        """Search Steam Community Market items and live prices"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        query = await self._get_query_text(m)
        if not query:
            await utils.answer(
                m,
                "⚠️ <b>Укажите предмет.</b>\n"
                "• По всем играм: <code>.steammarket AK-47 Redline</code>\n"
                "• С фильтром по игре: <code>.steammarket Rust | Big Grin</code> или <code>.steammarket 730 | AWP Asiimov</code>",
            )
            return

        await utils.answer(m, self.strings["wait"])
        appid = None
        search_term = query

        if "|" in query:
            game_part, item_part = [p.strip() for p in query.split("|", 1)]
            if game_part and item_part:
                appid = await self._resolve_appid(game_part)
                search_term = item_part
        else:
            parts = query.split(maxsplit=1)
            if len(parts) == 2 and parts[0].isdigit():
                appid = parts[0]
                search_term = parts[1].strip()

        url = (
            f"https://steamcommunity.com/market/search/render/"
            f"?query={quote(search_term)}&start=0&count=8&search_descriptions=0"
            f"&sort_column=popular&sort_dir=desc&norender=1"
        )
        if appid:
            url += f"&appid={appid}"

        data = await self._fetch(
            url,
            as_json=True,
            retry_429=True,
            headers={"Referer": "https://steamcommunity.com/market/"},
        )
        results = (data or {}).get("results", [])
        if not results:
            await utils.answer(m, "❌ <b>Предметы на Торговой площадке не найдены (или сработал лимит Steam).</b>")
            return

        cache_key = f"market_res_{time.time_ns()}"
        self._set_cache(cache_key, results, ttl=600)
        await self._send_market_page(m, cache_key, results, 0, is_edit=False)

    async def _send_market_page(self, target, cache_key: str, results: list, idx: int, is_edit: bool):
        idx = idx % len(results)
        item = results[idx]
        aid = item.get("asset_description", {}).get("appid") or item.get("appid") or 730
        hash_name = item.get("hash_name") or item.get("name", "")
        disp_name = utils.escape_html(item.get("name", hash_name))
        app_name = utils.escape_html(item.get("app_name", f"App {aid}"))
        listings = item.get("sell_listings", 0)
        fallback_price = item.get("sell_price_text", "N/A")

        cur_id, _ = await self._get_currency_meta(self._get_base_currency())
        ov_cache_key = f"market_ov_{aid}_{cur_id}_{hash_name}"
        ov = self._get_cache(ov_cache_key, custom_ttl=300)
        if ov is None:
            ov_url = (
                f"https://steamcommunity.com/market/priceoverview/"
                f"?appid={aid}&currency={cur_id}&market_hash_name={quote(hash_name)}"
            )
            ov = await self._fetch(
                ov_url,
                as_json=True,
                headers={"Referer": "https://steamcommunity.com/market/"},
            )
            if isinstance(ov, dict) and ov.get("success"):
                self._set_cache(ov_cache_key, ov, ttl=300)

        lowest = (ov or {}).get("lowest_price") or fallback_price
        median = (ov or {}).get("median_price")
        volume = (ov or {}).get("volume")

        lines = [
            f"🛒 <b>Торговая площадка Steam ({idx + 1}/{len(results)})</b>\n",
            f"📦 <b>Предмет:</b> {disp_name}",
            f"🎮 <b>Игра:</b> {app_name}",
            f"💵 <b>Мин. цена:</b> <code>{utils.escape_html(str(lowest))}</code>",
        ]
        if median:
            lines.append(f"📊 <b>Медианная цена:</b> <code>{utils.escape_html(str(median))}</code>")
        if volume:
            lines.append(f"📈 <b>Продаж за 24 ч.:</b> <code>{utils.escape_html(str(volume))}</code>")
        lines.append(f"🏷 <b>Лотов в продаже:</b> <code>{listings:,}</code>")

        icon_hash = item.get("asset_description", {}).get("icon_url")
        photo_url = (
            f"https://community.fastly.steamstatic.com/economy/image/{icon_hash}/360fx360f"
            if icon_hash
            else None
        )
        market_link = f"https://steamcommunity.com/market/listings/{aid}/{quote(hash_name)}"

        kb = []
        if len(results) > 1:
            kb.extend(self._build_page_nav(self._cb_market_nav, (cache_key,), idx, len(results)))
        kb.append([{"text": "🌐 Открыть лот в Steam", "url": market_link}])
        kb.append([{"text": "✖️ Закрыть", "action": "close"}])

        if is_edit:
            await self._safe_edit(target, text="\n".join(lines), photo=photo_url, reply_markup=kb)
        else:
            kwargs = {"text": "\n".join(lines), "message": target, "reply_markup": kb}
            if photo_url:
                kwargs["photo"] = photo_url
            await self._safe_form(**kwargs)

    async def _cb_market_nav(self, call: InlineCall, cache_key: str, idx: int):
        results = self._get_cache(cache_key)
        if not results:
            await call.answer("Результаты устарели. Повторите .steammarket.", show_alert=True)
            return
        await self._send_market_page(call, cache_key, results, idx, is_edit=True)

    @loader.command(ru_doc="Актуальные бесплатные раздачи игр со скидкой 100% в Steam")
    async def steamfree(self, m):
        """Find current 100%-off free giveaways on Steam"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        await utils.answer(m, self.strings["wait"])
        cc = self._get_cc()
        url = (
            f"https://store.steampowered.com/search/results/"
            f"?query=&start=0&count=25&maxprice=free&specials=1&cc={cc}&l=russian&infinite=1"
        )
        data = await self._fetch(url, as_json=True)
        res_html = (data or {}).get("results_html", "")

        freebies = []
        if res_html:
            blocks = re.split(r'(?=<a\s[^>]*data-ds-appid=")', res_html)
            seen = set()
            for blk in blocks:
                if "-100%" not in blk:
                    continue
                m_aid = re.search(r'data-ds-appid="(\d+)"', blk)
                m_title = re.search(r'<span class="title">([^<]+)</span>', blk)
                if m_aid and m_title:
                    aid = m_aid.group(1)
                    if aid in seen:
                        continue
                    seen.add(aid)
                    freebies.append({"appid": aid, "name": html.unescape(m_title.group(1).strip())})

        if not freebies:
            await utils.answer(
                m,
                "🎁 <b>Сейчас в Steam нет активных раздач со скидкой 100%</b> (или они недоступны в выбранном регионе).",
            )
            return

        lines = [f"🎁 <b>Бесплатные раздачи в Steam ({cc.upper()}) — скидка 100%:</b>\n"]
        kb = []
        row = []
        for i, item in enumerate(freebies[:10], 1):
            aid = item["appid"]
            gname = utils.escape_html(item["name"])
            lines.append(
                f"{i}. <a href='https://store.steampowered.com/app/{aid}/'><b>{gname}</b></a> (<code>{aid}</code>)"
            )
            row.append({"text": f"🎮 {i}", "callback": self._cb_game_main, "args": (aid,)})
            if len(row) == 5:
                kb.append(row)
                row = []
        if row:
            kb.append(row)
        kb.append([{"text": "✖️ Закрыть", "action": "close"}])

        await self._safe_form(text="\n".join(lines), message=m, reply_markup=kb)

    @loader.command(ru_doc="Сравнить два профиля Steam (2 в команде, 1 + ответ или 2 из ответа): .steamcompare [id1] [id2]")
    async def steamcompare(self, m):
        """Compare two Steam profiles and find common games"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        await utils.answer(m, self.strings["wait"])
        sid1, sid2, err_msg = await self._resolve_two_profiles(m, cmd_name="steamcompare")
        if err_msg or not sid1 or not sid2:
            await utils.answer(m, err_msg or self.strings["invalid_steamid"])
            return

        p1, p2, g1_list, g2_list, f1_list, f2_list = await asyncio.gather(
            self._get_profile_data(sid1),
            self._get_profile_data(sid2),
            self._get_owned_games_dynamic(sid1),
            self._get_owned_games_dynamic(sid2),
            self._get_friends_data(sid1),
            self._get_friends_data(sid2),
        )
        if not p1 or not p2:
            await utils.answer(m, self.strings["invalid_steamid"])
            return

        n1 = utils.escape_html(p1.get("name", sid1))
        n2 = utils.escape_html(p2.get("name", sid2))

        def _short_status(p: dict) -> str:
            if p.get("game_playing"):
                return f"🎮 {utils.escape_html(p['game_playing'][:18])}"
            if p.get("html_game_name"):
                return f"🎮 {utils.escape_html(p['html_game_name'][:18])}"
            if p.get("online_state") == "online" or p.get("persona_state") == 1:
                return "🟢 В сети"
            hdr = p.get("html_status_header", "")
            if hdr and "сети" in hdr.lower() and "не в сети" not in hdr.lower():
                return "🟢 В сети"
            return "⚫ Офлайн"

        def _age(p: dict) -> str:
            if p.get("time_created"):
                return f"{round((time.time() - p['time_created']) / (365.25 * 86400), 1)} г."
            return utils.escape_html(str(p.get("member_since") or "🔒"))

        def _games_cnt(p: dict, gl: list) -> str:
            if gl:
                return f"{len(gl):,}"
            c = p.get("counters", {})
            val = p.get("owned_games_count") or c.get("игры") or c.get("games")
            return f"{val:,}" if val is not None else "🔒"

        def _friends_cnt(p: dict, fl: list) -> str:
            if fl:
                return f"{len(fl):,}"
            c = p.get("counters", {})
            val = c.get("друзья") or c.get("friends")
            return f"{val:,}" if val is not None else "🔒"

        def _badges_cnt(p: dict) -> str:
            c = p.get("counters", {})
            val = c.get("значки") or c.get("badges")
            return f"{val:,}" if val is not None else "🔒"

        def _total_hours(gl: list) -> str:
            if not gl:
                return "🔒"
            hrs = sum(g["playtime"] for g in gl) / 60.0
            return f"{hrs:,.1f} ч.".replace(",", " ")

        def _recent_hours(p: dict, gl: list) -> str:
            if p.get("hours_2weeks_xml"):
                return f"{utils.escape_html(str(p['hours_2weeks_xml']))} ч."
            mins_2w = sum(g.get("playtime_2w", 0) for g in gl)
            if mins_2w > 0:
                return f"{round(mins_2w / 60.0, 1)} ч."
            return "0 ч." if gl else "🔒"

        def _unplayed_pct(gl: list) -> str:
            if not gl:
                return "🔒"
            zero = sum(1 for g in gl if g.get("playtime", 0) == 0)
            return f"{zero}/{len(gl)} ({zero / len(gl) * 100:.0f}%)"

        def _fav_game(gl: list) -> str:
            if not gl:
                return "🔒"
            top_g = max(gl, key=lambda x: x.get("playtime", 0))
            if top_g.get("playtime", 0) <= 0:
                return "—"
            h = round(top_g["playtime"] / 60.0, 1)
            return f"{utils.escape_html(top_g['name'][:20])} ({h} ч.)"

        def _sec_status(p: dict) -> str:
            bi = p.get("bans_info") or {}
            v_cnt = int(bi.get("NumberOfVACBans", 0) or (1 if p.get("vac_xml") == "1" else 0))
            g_cnt = int(bi.get("NumberOfGameBans", 0) or 0)
            c_ban = bool(bi.get("CommunityBanned", False))
            has_any_ban = v_cnt > 0 or g_cnt > 0 or c_ban or bool(p.get("html_bans"))

            econ = str(bi.get("EconomyBan") or "none").lower()
            trade_bad = econ not in ("none", "") or p.get("trade_xml", "None").lower() != "none"
            lim = p.get("limited_xml") == "1"

            if has_any_ban:
                b_lbl = []
                if v_cnt > 0:
                    b_lbl.append(f"VAC:{v_cnt}")
                if g_cnt > 0:
                    b_lbl.append(f"Game:{g_cnt}")
                if c_ban:
                    b_lbl.append("Comm")
                parts_s = [f"🔴 {'/'.join(b_lbl) if b_lbl else 'Бан'}"]
            else:
                parts_s = ["🟢 Чисто"]
            if trade_bad:
                parts_s.append("🚫 Трейд")
            if lim:
                parts_s.append("⚠️ <$5")
            return " ".join(parts_s)

        lines = [
            "⚖️ <b>Детальное сравнение профилей Steam</b>\n",
            f"1️⃣ <a href='https://steamcommunity.com/profiles/{sid1}'><b>{n1}</b></a> ({_short_status(p1)})",
            f"2️⃣ <a href='https://steamcommunity.com/profiles/{sid2}'><b>{n2}</b></a> ({_short_status(p2)})\n",
            f"🎖 <b>Уровень:</b> <code>{p1.get('level', '🔒')}</code> vs <code>{p2.get('level', '🔒')}</code>",
            f"📅 <b>Возраст:</b> <code>{_age(p1)}</code> vs <code>{_age(p2)}</code>",
            f"🌍 <b>Регион:</b> <code>{utils.escape_html(str(p1.get('country') or p1.get('location') or '🔒')[:16])}</code> vs "
            f"<code>{utils.escape_html(str(p2.get('country') or p2.get('location') or '🔒')[:16])}</code>",
            f"📚 <b>Игр:</b> <code>{_games_cnt(p1, g1_list)}</code> vs <code>{_games_cnt(p2, g2_list)}</code>",
            f"⏱ <b>Всего часов:</b> <code>{_total_hours(g1_list)}</code> vs <code>{_total_hours(g2_list)}</code>",
            f"🕒 <b>За 2 недели:</b> <code>{_recent_hours(p1, g1_list)}</code> vs <code>{_recent_hours(p2, g2_list)}</code>",
            f"📦 <b>Не играл (0 ч.):</b> <code>{_unplayed_pct(g1_list)}</code> vs <code>{_unplayed_pct(g2_list)}</code>",
            f"👥 <b>Друзья:</b> <code>{_friends_cnt(p1, f1_list)}</code> vs <code>{_friends_cnt(p2, f2_list)}</code>",
            f"🏅 <b>Значки:</b> <code>{_badges_cnt(p1)}</code> vs <code>{_badges_cnt(p2)}</code>",
            f"🛡️ <b>Репутация:</b> {_sec_status(p1)} vs {_sec_status(p2)}",
            f"⭐ <b>Топ-1 игра (1):</b> {_fav_game(g1_list)}",
            f"⭐ <b>Топ-1 игра (2):</b> {_fav_game(g2_list)}",
        ]

        # Общие друзья (если списки открыты у обоих)
        if f1_list and f2_list:
            f1_ids = {f["steamid"] for f in f1_list if f.get("steamid")}
            f2_ids = {f["steamid"] for f in f2_list if f.get("steamid")}
            common_friends = f1_ids & f2_ids
            lines.append(f"👥 <b>Общих друзей:</b> <code>{len(common_friends)}</code>")

        m1 = {g["appid"]: g for g in g1_list}
        m2 = {g["appid"]: g for g in g2_list}
        if m1 and m2:
            common_ids = set(m1.keys()) & set(m2.keys())
            lines.append(f"🤝 <b>Общих игр:</b> <code>{len(common_ids)}</code>")
            if common_ids:
                common_sorted = sorted(
                    common_ids,
                    key=lambda aid: m1[aid]["playtime"] + m2[aid]["playtime"],
                    reverse=True,
                )[:6]
                lines.append("\n🎮 <b>Топ общих игр (часы 1️⃣ / 2️⃣):</b>")
                for aid in common_sorted:
                    gname = utils.escape_html(m1[aid]["name"])
                    h1 = round(m1[aid]["playtime"] / 60, 1)
                    h2 = round(m2[aid]["playtime"] / 60, 1)
                    lead = "🥇" if h1 > h2 else ("🥈" if h2 > h1 else "🤝")
                    lines.append(f"• {lead} <b>{gname}</b> — <code>{h1} ч.</code> / <code>{h2} ч.</code>")
        else:
            lines.append("\n<i>🔒 Игровая библиотека одного из профилей скрыта — список общих игр недоступен.</i>")

        kb = [
            [
                {"text": "🤝 Кооперативные игры", "callback": self._cb_coop_run, "args": (sid1, sid2, 0)},
                {"text": "✖️ Закрыть", "action": "close"},
            ]
        ]
        await self._safe_form(text="\n".join(lines), message=m, reply_markup=kb)

    @loader.command(ru_doc="Достижения в игре (с полным переводом названий и описаний): .steamach <игра/AppID> [профиль]")
    async def steamach(self, m):
        """Show game achievements progress and rarest global achievements with localized names"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        raw = await self._get_query_text(m)
        if not raw:
            await utils.answer(m, "⚠️ <b>Синтаксис:</b> <code>.steamach &lt;AppID/игра&gt; [профиль]</code>")
            return

        await utils.answer(m, self.strings["wait"])
        target_sid = None
        game_query = raw

        if "|" in raw:
            g_part, p_part = [p.strip() for p in raw.split("|", 1)]
            if g_part:
                game_query = g_part
            if p_part:
                target_sid = await self._resolve_steamid(p_part)
        else:
            parts = raw.split()
            if len(parts) >= 2:
                last_tok = parts[-1]
                is_explicit_id = (
                    "steamcommunity.com" in last_tok
                    or re.match(r"^7656119\d{10}$", last_tok)
                    or re.match(r"^STEAM_[0-5]:[01]:\d+$", last_tok, re.IGNORECASE)
                    or re.match(r"^\[U:1:\d+\]$", last_tok, re.IGNORECASE)
                    or re.match(r"^steam:[0-9a-fA-F]{15,16}$", last_tok, re.IGNORECASE)
                )
                if is_explicit_id:
                    target_sid = await self._resolve_steamid(last_tok)
                    game_query = " ".join(parts[:-1])
                elif len(parts) == 2 and parts[0].isdigit():
                    resolved_cand = await self._resolve_steamid(last_tok)
                    if resolved_cand:
                        target_sid = resolved_cand
                        game_query = parts[0]

        if not target_sid:
            target_sid = await self._resolve_steamid(None)

        appid = await self._resolve_appid(game_query)
        if not appid:
            await utils.answer(m, self.strings["game_not_found"])
            return

        game_task = self._get_game_data(appid)
        enriched_glob_task = self._get_enriched_global_achievements(appid)
        schema_task = self._get_achievement_schema(appid)

        api_key = self.config["steam_api_key"]
        tasks = [game_task, enriched_glob_task, schema_task]
        if api_key and target_sid:
            tasks.append(
                self._fetch(
                    f"https://api.steampowered.com/ISteamUserStats/GetPlayerAchievements/v1/"
                    f"?appid={appid}&key={api_key}&steamid={target_sid}&l=russian",
                    as_json=True,
                )
            )

        res = await asyncio.gather(*tasks)
        game, g_achs, schema_map = res[0], res[1], res[2]
        user_res = res[3] if len(res) > 3 else None

        title = utils.escape_html(game["name"]) if game else f"App {appid}"
        lines = [f"🏆 <b>Достижения — {title}</b> (<code>{appid}</code>)\n"]

        if user_res and (user_res.get("playerstats") or {}).get("success"):
            u_achs = user_res["playerstats"].get("achievements", [])
            unlocked = [a for a in u_achs if a.get("achieved") == 1]
            total = len(u_achs)
            pct = (len(unlocked) / total * 100) if total else 0
            filled = int(pct // 10)
            bar = "🟩" * filled + "⬜" * (10 - filled)
            lines.append(f"👤 <b>Прогресс (<code>{target_sid}</code>):</b> <code>{len(unlocked)}/{total}</code> (<b>{pct:.1f}%</b>)")
            lines.append(f"{bar}\n")
            if unlocked:
                unlocked.sort(key=lambda x: x.get("unlocktime", 0), reverse=True)
                lines.append("🕒 <b>Последние открытые:</b>")
                s_indexes = self._build_schema_indexes(schema_map)
                for a in unlocked[:5]:
                    apiname = (a.get("apiname") or "").strip()
                    meta = self._lookup_ach_meta(apiname, schema_map, s_indexes)
                    has_meta = isinstance(meta, dict) and bool(meta.get("display_name"))
                    raw_disp = (a.get("name") or (meta["display_name"] if has_meta else "") or self._humanize_ach_code(apiname)).strip()
                    raw_desc = (a.get("description") or (meta.get("description", "") if has_meta else "")).strip()
                    dt = self._fmt_ts(a["unlocktime"], "%d.%m.%Y") if a.get("unlocktime") else ""
                    desc_part = f" — <i>{utils.escape_html(raw_desc)}</i>" if raw_desc else ""
                    lines.append(
                        f"• <b>{utils.escape_html(raw_disp)}</b>{desc_part}"
                        + (f" ({dt})" if dt else "")
                    )
                lines.append("")
        elif api_key and target_sid:
            lines.append("<i>ℹ️ Личный прогресс недоступен (профиль закрыт или продукт отсутствует в библиотеке).</i>\n")

        if g_achs:
            lines.append(f"💎 <b>Самые редкие глобально (всего {len(g_achs)}):</b>")
            for i, a in enumerate(g_achs[:6], 1):
                aname = utils.escape_html(a["name"])
                desc = f"\n   <i>{utils.escape_html(a['description'])}</i>" if a.get("description") else ""
                lines.append(f"{i}. <b>{aname}</b> — <code>{a['percent']:.2f}%</code>{desc}")
        elif len(lines) <= 2:
            lines.append("<i>У данного продукта нет достижений Steam.</i>")

        kb = [
            [
                {"text": "📋 Все достижения (список)", "callback": self._cb_game_ach_global, "args": (appid, 0)},
                {"text": "🎮 Карточка игры", "callback": self._cb_game_main, "args": (appid,)},
            ],
            [{"text": "✖️ Закрыть", "action": "close"}],
        ]
        await self._safe_form(text="\n".join(lines), message=m, reply_markup=kb)

    @loader.command(ru_doc="Калькулятор опыта и карточек для уровня Steam: .steamlvl <текущий> <целевой>")
    async def steamlvl(self, m):
        """Calculate Steam XP and card sets needed to reach a target level"""
        raw = utils.get_args_raw(m).strip()
        nums = re.findall(r"\d+", raw)
        if not nums:
            await utils.answer(
                m,
                "⚠️ <b>Синтаксис:</b> <code>.steamlvl &lt;текущий&gt; &lt;целевой&gt;</code>\n"
                "Пример: <code>.steamlvl 15 50</code> (или <code>.steamlvl 50</code> от 0 ур.)",
            )
            return

        if len(nums) == 1:
            cur_lvl, dst_lvl = 0, int(nums[0])
        else:
            cur_lvl, dst_lvl = int(nums[0]), int(nums[1])

        if dst_lvl <= cur_lvl or dst_lvl > 5000:
            await utils.answer(m, "❌ <b>Целевой уровень должен быть больше текущего (и не выше 5000).</b>")
            return

        def _xp_for_level(lvl: int) -> int:
            full_blocks, rem = divmod(lvl, 10)
            return 500 * full_blocks * (full_blocks + 1) + rem * (full_blocks + 1) * 100

        cur_xp = _xp_for_level(cur_lvl)
        dst_xp = _xp_for_level(dst_lvl)
        need_xp = dst_xp - cur_xp
        sets_1 = need_xp // 100
        full_badges = (sets_1 + 4) // 5
        cur_showcases = min(20, cur_lvl // 10)
        dst_showcases = min(20, dst_lvl // 10)
        new_showcases = dst_showcases - cur_showcases

        text = (
            f"🎖 <b>Калькулятор уровня Steam: {cur_lvl} → {dst_lvl}</b>\n\n"
            f"• <b>Нужно опыта:</b> <code>{need_xp:,} XP</code>\n"
            f"• <b>Всего XP на {dst_lvl} ур.:</b> <code>{dst_xp:,} XP</code>\n"
            f"• <b>Сетов карточек (по 100 XP):</b> <code>{sets_1:,}</code>\n"
            f"• <b>Полных значков 5 ур. (по 500 XP):</b> <code>~{full_badges:,}</code>\n"
            f"• <b>Новых слотов для друзей:</b> <code>+{(dst_lvl - cur_lvl) * 5}</code>\n"
            f"• <b>Новых витрин за уровень:</b> <code>+{new_showcases}</code> "
            f"(всего за уровень: <code>{dst_showcases}/20</code>, макс. с Магазином очков: <code>40</code>)"
        )
        await utils.answer(m, text)

    @loader.command(ru_doc="Трекер обновлений и скидок: .steamwatch <add|del|list> [игра/AppID]")
    async def steamwatch(self, m):
        """Track Steam game updates (BuildID) and discounts"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        raw = utils.get_args_raw(m).strip()
        watchlist: dict = self._get_watchlist()

        if not raw or raw.lower() == "list":
            if not watchlist:
                await utils.answer(
                    m,
                    "🔔 <b>Список отслеживания пуст.</b>\n"
                    "Добавить игру: <code>.steamwatch add &lt;название/AppID&gt;</code>",
                )
                return
            lines = ["🔔 <b>Отслеживаемые игры (проверка каждые 30 мин):</b>\n"]
            for aid, meta in watchlist.items():
                gname = utils.escape_html(meta.get("name", f"App {aid}"))
                bld = utils.escape_html(str(meta.get("buildid") or "—"))
                disc = meta.get("discount", 0)
                d_str = f" • 🏷 -{disc}%" if disc > 0 else ""
                lines.append(f"• <b>{gname}</b> (<code>{aid}</code>) — Build <code>{bld}</code>{d_str}")
            lines.append("\n<i>Удалить:</i> <code>.steamwatch del &lt;AppID&gt;</code>")
            await utils.answer(m, "\n".join(lines))
            return

        parts = raw.split(maxsplit=1)
        action = parts[0].lower()
        target = parts[1].strip() if len(parts) > 1 else ""

        if action == "del" and target:
            aid = target if target.isdigit() else await self._resolve_appid(target)
            if aid and aid in watchlist:
                removed = watchlist.pop(aid)
                self._save_watchlist(watchlist)
                await utils.answer(
                    m,
                    f"🗑️ <b>{utils.escape_html(removed.get('name', aid))}</b> удалена из отслеживания.",
                )
            else:
                await utils.answer(m, "❌ <b>Игра не найдена в списке отслеживания.</b>")
            return

        if action == "add" and target:
            await utils.answer(m, self.strings["wait"])
            appid = await self._resolve_appid(target)
            if not appid:
                await utils.answer(m, self.strings["game_not_found"])
                return

            cc = self._get_cc()
            store_res, build_info = await asyncio.gather(
                self._fetch(
                    f"https://store.steampowered.com/api/appdetails?appids={appid}&cc={cc}&l=russian&filters=basic,price_overview",
                    as_json=True,
                ),
                self._get_game_build_info(appid, use_cache=False, skip_store_api=True),
            )
            app_block = (store_res or {}).get(str(appid), {})
            if not app_block.get("success") or not app_block.get("data"):
                await utils.answer(m, self.strings["game_not_found"])
                return

            gdata = app_block["data"]
            gname = gdata.get("name", f"App {appid}")
            buildid = build_info.get("buildid", "")
            disc = int((gdata.get("price_overview") or {}).get("discount_percent", 0) or 0)

            if str(appid) not in watchlist and len(watchlist) >= 25:
                await utils.answer(m, "⚠️ <b>Достигнут лимит списка отслеживания (максимум 25 продуктов).</b>")
                return

            watchlist[str(appid)] = {
                "name": gname,
                "buildid": buildid,
                "discount": disc,
            }
            self._save_watchlist(watchlist)
            await utils.answer(
                m,
                f"✅ <b>{utils.escape_html(gname)}</b> (<code>{appid}</code>) добавлена в трекер.\n"
                f"Текущий билд: <code>{utils.escape_html(buildid) or 'N/A'}</code> • Скидка: <code>-{disc}%</code>\n"
                "<i>Уведомления будут приходить в Избранное.</i>",
            )
            return

        await utils.answer(
            m,
            "⚠️ <b>Использование:</b>\n"
            "• <code>.steamwatch list</code>\n"
            "• <code>.steamwatch add &lt;игра/AppID&gt;</code>\n"
            "• <code>.steamwatch del &lt;AppID&gt;</code>",
        )

    # ================= НОВЫЕ КОМАНДЫ =================

    @loader.command(ru_doc="Прямой A2S-запрос к игровому серверу Source/Steam: .steamserver <IP:port>")
    async def steamserver(self, m):
        """Query any Source/Steam game server directly via UDP A2S protocol"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        raw = await self._get_query_text(m)
        if not raw:
            await utils.answer(
                m,
                "⚠️ <b>Укажите адрес сервера в формате</b> <code>IP:port</code> (или домен:порт).\n"
                "Пример: <code>.steamserver 185.137.235.10:27015</code>",
            )
            return

        cleaned = re.sub(r"^(?:steam://connect/|connect\s+)", "", raw.strip(), flags=re.IGNORECASE).strip()
        if ":" not in cleaned:
            await utils.answer(m, "⚠️ <b>Не указан порт.</b> Используйте формат <code>IP:port</code>.")
            return

        host, port_str = cleaned.rsplit(":", 1)
        if not port_str.isdigit():
            await utils.answer(m, "❌ <b>Номер порта должен быть целым числом (1–65535).</b>")
            return

        port = int(port_str)
        await utils.answer(m, "📡 <b>Отправка UDP A2S-запроса игровому серверу...</b>")
        await self._send_server_card(m, host, port, page=0, is_edit=False)

    async def _send_server_card(self, target, host: str, port: int, page: int = 0, is_edit: bool = False):
        info = await self._query_a2s_server(host, port)
        if info.get("error"):
            err_msg = f"❌ <b>Ошибка A2S-опроса:</b> {info['error']}"
            if is_edit:
                await self._safe_edit(
                    target,
                    text=err_msg,
                    reply_markup=[
                        [{"text": "🔄 Повторить", "callback": self._cb_server_nav, "args": (host, port, 0)}],
                        [{"text": "✖️ Закрыть", "action": "close"}],
                    ],
                    is_media_caption=False,
                )
            else:
                await utils.answer(target, err_msg)
            return

        srv_name = utils.escape_html(info["name"])
        game_name = utils.escape_html(info["game"])
        map_name = utils.escape_html(info["map"])
        ver = utils.escape_html(info["version"])
        bots_part = f" (ботов: <code>{info['bots']}</code>)" if info["bots"] else ""
        vac_str = "🟢 Вкл" if info["vac"] else "🔴 Выкл"
        pwd_str = "🔒 Да" if info["password"] else "🔓 Нет"

        lines = [
            f"🖥️ <b>{srv_name}</b>\n",
            f"🌐 <b>Адрес:</b> <code>{utils.escape_html(info['ip'])}:{info['port']}</code> • 📶 <code>{info['ping']} мс</code>",
            f"🎮 <b>Игра:</b> {game_name} (AppID <code>{info['appid']}</code>)",
            f"🗺 <b>Карта:</b> <code>{map_name}</code>",
            f"👥 <b>Игроки:</b> <code>{info['players']}/{info['max_players']}</code>{bots_part}",
            f"🛡️ <b>VAC:</b> {vac_str} • <b>Пароль:</b> {pwd_str} • 💻 {info['os']}",
        ]
        if ver:
            lines.append(f"🏷 <b>Версия:</b> <code>{ver}</code>")

        plist = info.get("players_list", [])
        kb = []
        if plist:
            per_page = 10
            total_pages = max(1, (len(plist) + per_page - 1) // per_page)
            page = page % total_pages
            chunk = plist[page * per_page : (page + 1) * per_page]

            lines.append(f"\n📋 <b>Список игроков ({len(plist)} • стр. {page + 1}/{total_pages}):</b>")
            for idx, pl in enumerate(chunk, page * per_page + 1):
                mins, secs = divmod(pl["duration"], 60)
                hrs, mins = divmod(mins, 60)
                dur_str = f"{hrs}ч {mins}м" if hrs else f"{mins}м {secs}с"
                lines.append(
                    f"{idx}. <b>{utils.escape_html(pl['name'])}</b> — счёт <code>{pl['score']}</code> • <code>{dur_str}</code>"
                )

            if total_pages > 1:
                kb.extend(self._build_page_nav(self._cb_server_nav, (host, port), page, total_pages))
        else:
            lines.append("\n<i>Список игроков пуст или скрыт настройками сервера (A2S_PLAYER).</i>")

        kb.append(
            [
                {"text": "🔄 Обновить", "callback": self._cb_server_refresh, "args": (host, port)},
                {"text": "✖️ Закрыть", "action": "close"},
            ]
        )

        text = "\n".join(lines)
        if is_edit:
            await self._safe_edit(target, text=text, reply_markup=kb, is_media_caption=False)
        else:
            await self._safe_form(text=text, message=target, reply_markup=kb)

    async def _cb_server_nav(self, call: InlineCall, host: str, port: int, page: int):
        await self._send_server_card(call, host, port, page=page, is_edit=True)

    async def _cb_server_refresh(self, call: InlineCall, host: str, port: int):
        resolved_ip, _ = await self._validate_a2s_target(host, port)
        if resolved_ip:
            self.cache.pop(f"a2s_{resolved_ip}_{port}", None)
        await self._send_server_card(call, host, port, page=0, is_edit=True)

    @loader.command(ru_doc="Карточка группы Steam: .steamgroup <название/ссылка>")
    async def steamgroup(self, m):
        """Get Steam Community group details"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        query = await self._get_query_text(m)
        if not query:
            await utils.answer(m, "⚠️ <b>Укажите название, тег или ссылку на группу Steam.</b>")
            return

        await utils.answer(m, self.strings["wait"])
        grp = await self._get_group_data(query)
        if not grp:
            await utils.answer(m, "❌ <b>Группа Steam не найдена или недоступна.</b>")
            return

        name = utils.escape_html(grp.get("name", "Группа Steam"))
        tag_part = f" [<code>{utils.escape_html(grp['tag'])}</code>]" if grp.get("tag") else ""
        lines = [f"👥 <b>Группа Steam:</b> {name}{tag_part}"]

        if grp.get("gid"):
            lines.append(f"🆔 <b>GroupID64:</b> <code>{grp['gid']}</code>")
        if grp.get("founded"):
            lines.append(f"📅 <b>Дата создания:</b> {utils.escape_html(grp['founded'])}")

        m_tot = grp.get("member_count")
        m_on = grp.get("members_online")
        m_game = grp.get("members_in_game")
        m_chat = grp.get("members_in_chat")

        if m_tot is not None:
            lines.append(f"👤 <b>Участников:</b> <code>{m_tot:,}</code>")
        status_parts = []
        if m_on is not None:
            status_parts.append(f"🟢 В сети: <code>{m_on:,}</code>")
        if m_game is not None:
            status_parts.append(f"🎮 В игре: <code>{m_game:,}</code>")
        if m_chat is not None:
            status_parts.append(f"💬 В чате: <code>{m_chat:,}</code>")
        if status_parts:
            lines.append(" • ".join(status_parts))

        founders = grp.get("founders", [])
        if founders:
            f_links = [
                f"<a href='{f['url']}'>{utils.escape_html(f['name'])}</a>" if f.get("url") else utils.escape_html(f["name"])
                for f in founders
            ]
            lines.append(f"👑 <b>Основатели / Админы:</b> {', '.join(f_links)}")

        desc_raw = grp.get("headline") or grp.get("summary") or ""
        if desc_raw:
            bio_block = self._format_expandable(desc_raw, max_len=240)
            if bio_block:
                lines.append(f"\n{bio_block}")

        kb = [
            [
                {"text": "🌐 Открыть группу в Steam", "url": grp["url"]},
                {"text": "✖️ Закрыть", "action": "close"},
            ]
        ]
        await self._safe_form(
            text="\n".join(lines),
            message=m,
            photo=self._validate_url(grp.get("avatar", "")) or None,
            reply_markup=kb,
        )

    async def _build_worth_view(self, steamid: str, with_back_to_profile: bool = False) -> tuple[str, list]:
        """Рассчитывает стоимость библиотеки профиля по актуальным ценам региона."""
        prof, games = await asyncio.gather(
            self._get_profile_data(steamid),
            self._get_owned_games_dynamic(steamid),
        )
        name = utils.escape_html((prof or {}).get("name", steamid))
        kb = []
        if with_back_to_profile:
            kb.append([{"text": "◀️ Вернуться к профилю", "callback": self._cb_prof_main, "args": (steamid,)}])
        kb.append([{"text": "✖️ Закрыть", "action": "close"}])

        if not games:
            text = (
                f"💰 <b>Оценка библиотеки — {name}</b>\n\n"
                "<i>🔒 Список игр скрыт настройками приватности или библиотека пуста.</i>"
            )
            return text, kb

        cc = self._get_cc()
        total_games = len(games)
        unplayed = [g for g in games if g["playtime"] == 0]
        unplayed_pct = (len(unplayed) / total_games * 100) if total_games else 0.0
        total_hours = sum(g["playtime"] for g in games) / 60.0

        # Запрашиваем актуальные цены пакетами через store.steampowered.com/api/appdetails
        appids = [str(g["appid"]) for g in games]
        prices_map: dict[str, dict] = {}
        currency_code = ""

        # Steam appdetails поддерживает пакетный запрос нескольких appid через запятую с фильтром price_overview
        batch_size = 45
        batches = [appids[i : i + batch_size] for i in range(0, len(appids), batch_size)]
        sem = asyncio.Semaphore(3)

        async def _fetch_batch(batch: list[str]):
            joined = ",".join(batch)
            b_cache = f"worth_batch_{cc}_{hash(joined)}"
            c_val = self._get_cache(b_cache, custom_ttl=1800)
            if c_val is not None:
                return c_val
            async with sem:
                res = await self._fetch(
                    f"https://store.steampowered.com/api/appdetails?appids={joined}&cc={cc}&filters=price_overview",
                    as_json=True,
                    retry_429=True,
                )
            if isinstance(res, dict) and any(
                isinstance(v, dict) and v.get("success") for v in res.values()
            ):
                self._set_cache(b_cache, res, ttl=1800)
                return res
            return {}

        max_batches = 15
        evaluated_cap = batch_size * max_batches
        batch_results = await asyncio.gather(*[_fetch_batch(b) for b in batches[:max_batches]])
        for b_res in batch_results:
            for aid, node in b_res.items():
                if not isinstance(node, dict) or not node.get("success"):
                    continue
                data_node = node.get("data")
                if isinstance(data_node, dict) and data_node.get("price_overview"):
                    po = data_node["price_overview"]
                    prices_map[str(aid)] = po
                    if not currency_code and po.get("currency"):
                        currency_code = po["currency"]

        total_final = 0.0
        total_initial = 0.0
        paid_count = 0
        most_expensive: list[tuple[str, float, str]] = []

        for g in games:
            po = prices_map.get(str(g["appid"]))
            if not po:
                continue
            final_val = (po.get("final", 0) or 0) / 100.0
            init_val = (po.get("initial", 0) or final_val * 100) / 100.0
            if final_val > 0 or init_val > 0:
                paid_count += 1
                total_final += final_val
                total_initial += init_val
                most_expensive.append((g["name"], final_val, po.get("final_formatted", f"{final_val:.2f}")))

        most_expensive.sort(key=lambda x: x[1], reverse=True)
        cur_label = utils.escape_html(currency_code or cc.upper())
        cost_per_hour = (total_final / total_hours) if total_hours > 0 else 0.0

        lines = [
            f"💰 <b>Оценка библиотеки — {name}</b> (регион <code>{cc.upper()}</code>)\n",
            f"💳 <b>Текущая стоимость:</b> <code>{total_final:,.2f} {cur_label}</code>".replace(",", " "),
            f"🏷 <b>Без учёта скидок:</b> <code>{total_initial:,.2f} {cur_label}</code>".replace(",", " "),
            f"📚 <b>Игр в библиотеке:</b> <code>{total_games}</code> (платных оценено: <code>{paid_count}</code>)",
            f"⏱ <b>Наиграно всего:</b> <code>{total_hours:,.1f} ч.</code>".replace(",", " "),
            f"📉 <b>Цена за 1 час игры:</b> <code>{cost_per_hour:,.2f} {cur_label}/ч</code>".replace(",", " "),
            f"📦 <b>Без игрового времени (0 ч.):</b> <code>{len(unplayed)}</code> из <code>{total_games}</code> (<b>{unplayed_pct:.1f}%</b>)",
        ]

        if total_games > evaluated_cap:
            lines.append(
                f"ℹ️ <i>Проверены цены первых {evaluated_cap} из {total_games} игр (лимит запросов Steam Store).</i>"
            )

        if most_expensive:
            lines.append("\n💎 <b>Самые дорогие позиции:</b>")
            for idx, (gname, _, fmt_p) in enumerate(most_expensive[:5], 1):
                lines.append(f"{idx}. <b>{utils.escape_html(gname)}</b> — <code>{utils.escape_html(fmt_p)}</code>")

        return "\n".join(lines), kb

    @loader.command(ru_doc="Оценка стоимости библиотеки профиля и цена 1 часа игры: .steamworth [профиль]")
    async def steamworth(self, m):
        """Estimate Steam library value, cost per hour and unplayed backlog ratio"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        query = await self._get_query_text(m)
        await utils.answer(m, self.strings["wait"])

        sid = await self._resolve_steamid(query or None)
        if not sid:
            await utils.answer(
                m,
                self.strings["no_steamid"] if not query else self.strings["invalid_steamid"],
            )
            return

        text, kb = await self._build_worth_view(sid, with_back_to_profile=False)
        await self._safe_form(text=text, message=m, reply_markup=kb)

    async def _find_coop_common_games(self, sid1: str, sid2: str) -> list[dict]:
        """Находит общие игры двух профилей и динамически фильтрует их по категориям Кооператив/Мультиплеер в Steam."""
        cache_key = f"coop_{min(sid1, sid2)}_{max(sid1, sid2)}"
        cached = self._get_cache(cache_key, custom_ttl=1800)
        if cached is not None:
            return cached

        g1_list, g2_list = await asyncio.gather(
            self._get_owned_games_dynamic(sid1),
            self._get_owned_games_dynamic(sid2),
        )
        if not g1_list or not g2_list:
            return []

        m1 = {g["appid"]: g for g in g1_list}
        m2 = {g["appid"]: g for g in g2_list}
        common_ids = list(set(m1.keys()) & set(m2.keys()))
        if not common_ids:
            return []

        # Приоритизируем общие игры по суммарному времени
        common_ids.sort(key=lambda aid: m1[aid]["playtime"] + m2[aid]["playtime"], reverse=True)
        candidates = common_ids[:45]

        cc = self._get_cc()
        coop_keywords = (
            "кооператив", "co-op", "coop", "совместн", "мультиплеер",
            "multi-player", "multiplayer", "сетевая игра", "online pvp", "shared/split screen",
        )

        meta_by_aid: dict[int, dict] = {}
        uncached_aids: list[int] = []
        for aid in candidates:
            c_meta = self._get_cache(f"coop_meta_{aid}_{cc}", custom_ttl=86400)
            if c_meta is not None:
                meta_by_aid[aid] = c_meta
            else:
                uncached_aids.append(aid)

        if uncached_aids:
            sem = asyncio.Semaphore(4)

            async def _fetch_coop_single(aid: int, idx: int):
                await asyncio.sleep((idx % 4) * 0.12)
                async with sem:
                    res = await self._fetch(
                        f"https://store.steampowered.com/api/appdetails?appids={aid}&cc={cc}&l=russian&filters=basic,categories",
                        as_json=True,
                        retry_429=True,
                    )
                if isinstance(res, dict):
                    node = res.get(str(aid)) or {}
                    if node.get("success") and isinstance(node.get("data"), dict):
                        c_data = node["data"]
                        meta_by_aid[aid] = c_data
                        self._set_cache(f"coop_meta_{aid}_{cc}", c_data, ttl=86400)

            await asyncio.gather(*[_fetch_coop_single(a, i) for i, a in enumerate(uncached_aids)])

        coop_games = []
        for aid in candidates:
            c_meta = meta_by_aid.get(aid)
            if not c_meta:
                continue
            cats = [c.get("description", "") for c in c_meta.get("categories", []) if c.get("description")]
            matched_cats = [c for c in cats if any(kw in c.lower() for kw in coop_keywords)]
            if matched_cats:
                coop_games.append(
                    {
                        "appid": str(aid),
                        "name": m1[aid]["name"],
                        "h1": round(m1[aid]["playtime"] / 60, 1),
                        "h2": round(m2[aid]["playtime"] / 60, 1),
                        "categories": matched_cats[:3],
                    }
                )
        self._set_cache(cache_key, coop_games, ttl=1800)
        return coop_games

    async def _send_coop_page(self, target, sid1: str, sid2: str, page: int = 0, is_edit: bool = False):
        p1, p2, coop_games = await asyncio.gather(
            self._get_profile_data(sid1),
            self._get_profile_data(sid2),
            self._find_coop_common_games(sid1, sid2),
        )
        n1 = utils.escape_html((p1 or {}).get("name", sid1))
        n2 = utils.escape_html((p2 or {}).get("name", sid2))

        if not coop_games:
            is_priv1 = (p1 or {}).get("is_private", False)
            is_priv2 = (p2 or {}).get("is_private", False)
            if is_priv1 or is_priv2:
                reason = "Доступ к игровой библиотеке одного или обоих профилей ограничен настройками приватности."
            else:
                reason = "Совпадающие продукты с категориями кооператива или мультиплеера не обнаружены."
            text = (
                f"🤝 <b>Совместные игры (Кооператив / Мультиплеер)</b>\n"
                f"👤 {n1} + {n2}\n\n"
                f"<i>{reason}</i>"
            )
            kb = [[{"text": "✖️ Закрыть", "action": "close"}]]
            if is_edit:
                await self._safe_edit(target, text=text, reply_markup=kb, is_media_caption=False)
            else:
                await self._safe_form(text=text, message=target, reply_markup=kb)
            return

        per_page = 6
        total_pages = max(1, (len(coop_games) + per_page - 1) // per_page)
        page = page % total_pages
        chunk = coop_games[page * per_page : (page + 1) * per_page]

        lines = [
            f"🤝 <b>Общие игры для совместной игры ({len(coop_games)} • стр. {page + 1}/{total_pages})</b>",
            f"👤 <b>{n1}</b> & <b>{n2}</b>\n",
        ]
        btn_row = []
        for idx, g in enumerate(chunk, page * per_page + 1):
            gname = utils.escape_html(g["name"])
            cats = utils.escape_html(", ".join(g["categories"]))
            lines.append(
                f"{idx}. <b>{gname}</b> (<code>{g['h1']} ч.</code> / <code>{g['h2']} ч.</code>)\n"
                f"   🏷 <i>{cats}</i>"
            )
            btn_row.append({"text": f"🎮 {idx}", "callback": self._cb_game_main, "args": (g["appid"],)})

        kb = [btn_row] if btn_row else []
        if total_pages > 1:
            kb.extend(self._build_page_nav(self._cb_coop_run, (sid1, sid2), page, total_pages))
        kb.append([{"text": "✖️ Закрыть", "action": "close"}])

        text = "\n".join(lines)
        if is_edit:
            await self._safe_edit(target, text=text, reply_markup=kb, is_media_caption=False)
        else:
            await self._safe_form(text=text, message=target, reply_markup=kb)

    async def _cb_coop_run(self, call: InlineCall, sid1: str, sid2: str, page: int = 0):
        await self._send_coop_page(call, sid1, sid2, page=page, is_edit=True)

    @loader.command(ru_doc="Общие кооперативные игры двух профилей (2 в команде, 1 + ответ или 2 из ответа): .steamcoop [id1] [id2]")
    async def steamcoop(self, m):
        """Find common co-op and multiplayer games between two Steam profiles"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        await utils.answer(m, self.strings["wait"])
        sid1, sid2, err_msg = await self._resolve_two_profiles(m, cmd_name="steamcoop")
        if err_msg or not sid1 or not sid2:
            await utils.answer(m, err_msg or self.strings["invalid_steamid"])
            return

        await self._send_coop_page(m, sid1, sid2, page=0, is_edit=False)

    async def _build_badges_view(self, steamid: str, page: int = 0, with_back_to_profile: bool = False) -> tuple[str, list]:
        prof, bdata = await asyncio.gather(
            self._get_profile_data(steamid),
            self._get_badges_data(steamid),
        )
        name = utils.escape_html((prof or {}).get("name", steamid))
        lvl = bdata.get("player_level")
        xp = bdata.get("player_xp")
        rem_xp = bdata.get("xp_needed_next")
        html_badges = bdata.get("html_badges", [])
        api_badges = bdata.get("api_badges", [])
        near_sets = bdata.get("near_sets", [])

        lines = [f"🏅 <b>Значки и опыт Steam — {name}</b>\n"]
        if lvl is not None:
            lines.append(f"🎖 <b>Текущий уровень:</b> <code>{lvl}</code>")
        if xp is not None:
            lines.append(f"✨ <b>Накоплено опыта:</b> <code>{xp:,} XP</code>")
        if rem_xp is not None:
            sets_needed = math.ceil(rem_xp / 100)
            lines.append(f"📈 <b>До следующего уровня:</b> <code>{rem_xp:,} XP</code> (~{sets_needed} сет. карточек)")

        if near_sets:
            lines.append("\n🃏 <b>Почти собранные наборы карточек:</b>")
            for ns in near_sets[:5]:
                lines.append(
                    f"• <b>{utils.escape_html(ns['title'])}</b> — <code>{ns['have']}/{ns['need']}</code> "
                    f"(не хватает <code>{ns['missing']}</code> шт.)"
                )

        kb = []
        if html_badges:
            per_page = 6
            total_pages = max(1, (len(html_badges) + per_page - 1) // per_page)
            page = page % total_pages
            chunk = html_badges[page * per_page : (page + 1) * per_page]

            lines.append(f"\n🏆 <b>Значки аккаунта ({len(html_badges)} • стр. {page + 1}/{total_pages}):</b>")
            for idx, b in enumerate(chunk, page * per_page + 1):
                btitle = utils.escape_html(b["title"] or "Значок")
                binfo = f" — <i>{utils.escape_html(b['info'])}</i>" if b.get("info") else ""
                lines.append(f"{idx}. <b>{btitle}</b>{binfo}")

            if total_pages > 1:
                kb.extend(self._build_page_nav(self._cb_prof_badges, (steamid,), page, total_pages))
        elif api_badges:
            lines.append(f"\n🏆 <b>Всего значков (API):</b> <code>{len(api_badges)}</code>")
        else:
            lines.append("\n<i>🔒 Витрина значков скрыта настройками приватности профиля.</i>")

        kb.append([{"text": "🌐 Значки в Steam", "url": f"https://steamcommunity.com/profiles/{steamid}/badges/"}])
        if with_back_to_profile:
            kb.append([{"text": "◀️ Вернуться к профилю", "callback": self._cb_prof_main, "args": (steamid,)}])
        kb.append([{"text": "✖️ Закрыть", "action": "close"}])
        return "\n".join(lines), kb

    @loader.command(ru_doc="Значки аккаунта, текущий XP и почти собранные наборы карточек: .steambadges [профиль]")
    async def steambadges(self, m):
        """Show account badges, XP progress and nearly completed trading card sets"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        query = await self._get_query_text(m)
        await utils.answer(m, self.strings["wait"])

        sid = await self._resolve_steamid(query or None)
        if not sid:
            await utils.answer(
                m,
                self.strings["no_steamid"] if not query else self.strings["invalid_steamid"],
            )
            return

        text, kb = await self._build_badges_view(sid, page=0, with_back_to_profile=False)
        await self._safe_form(text=text, message=m, reply_markup=kb)

    async def _send_random_game_page(self, target, steamid: str, backlog_only: bool, is_edit: bool):
        games = await self._get_owned_games_dynamic(steamid)
        if not games:
            msg = "<i>🔒 Библиотека профиля скрыта или пуста.</i>"
            if is_edit:
                await self._safe_edit(target, text=msg, reply_markup=[[{"text": "✖️ Закрыть", "action": "close"}]])
            else:
                await utils.answer(target, msg)
            return

        pool = [g for g in games if g["playtime"] == 0] if backlog_only else games
        if not pool:
            msg = "ℹ️ <b>В библиотеке отсутствуют продукты с нулевым временем запуска (0 ч.).</b>"
            kb = [
                [{"text": "🎲 Выбрать из всей библиотеки", "callback": self._cb_rand_reroll, "args": (steamid, False)}],
                [{"text": "✖️ Закрыть", "action": "close"}],
            ]
            if is_edit:
                await self._safe_edit(target, text=msg, reply_markup=kb)
            else:
                await self._safe_form(text=msg, message=target, reply_markup=kb)
            return

        chosen = random.choice(pool)
        aid = str(chosen["appid"])
        gname = utils.escape_html(chosen["name"])
        hrs = round(chosen["playtime"] / 60, 1)
        cc = self._get_cc()
        game_details = self._get_cache(f"game_{aid}_{cc}", custom_ttl=900)
        if not game_details:
            lite = await self._fetch(
                f"https://store.steampowered.com/api/appdetails?appids={aid}&l=russian&cc={cc}&filters=basic,genres",
                as_json=True,
            )
            node = (lite or {}).get(aid) or {}
            if node.get("success") and isinstance(node.get("data"), dict):
                game_details = node["data"]
        header_img = (
            game_details.get("header_image")
            if isinstance(game_details, dict) and game_details.get("header_image")
            else f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{aid}/header.jpg"
        )

        mode_label = "Незапущенные (0 ч.)" if backlog_only else "Вся библиотека"
        lines = [
            f"🎲 <b>Случайный выбор из библиотеки</b> ({mode_label})\n",
            f"🎮 <b>Выбранный продукт:</b> <b>{gname}</b> (<code>{aid}</code>)",
            f"⏱ <b>Наиграно в профиле:</b> <code>{hrs} ч.</code>",
            f"📚 <b>Выборка:</b> <code>{len(pool)}</code> из <code>{len(games)}</code> продуктов",
        ]
        if game_details:
            genres = [g["description"] for g in game_details.get("genres", [])[:4]]
            if genres:
                lines.append(f"🗂 <b>Жанры:</b> {utils.escape_html(', '.join(genres))}")

        toggle_mode = not backlog_only
        toggle_txt = "📦 Только незапущенные (0 ч.)" if toggle_mode else "📚 Вся библиотека"
        kb = [
            [
                {"text": "🎲 Следующий выбор", "callback": self._cb_rand_reroll, "args": (steamid, backlog_only)},
                {"text": "🎮 Карточка игры", "callback": self._cb_game_main, "args": (aid,)},
            ],
            [
                {"text": toggle_txt, "callback": self._cb_rand_reroll, "args": (steamid, toggle_mode)},
                {"text": "✖️ Закрыть", "action": "close"},
            ],
        ]

        text = "\n".join(lines)
        if is_edit:
            await self._safe_edit(target, text=text, photo=header_img, reply_markup=kb)
        else:
            await self._safe_form(text=text, message=target, photo=header_img, reply_markup=kb)

    async def _cb_rand_reroll(self, call: InlineCall, steamid: str, backlog_only: bool):
        await self._send_random_game_page(call, steamid, backlog_only=backlog_only, is_edit=True)

    @loader.command(ru_doc="Случайный выбор продукта из библиотеки: .steamrand [профиль] [backlog]")
    async def steamrand(self, m):
        """Pick a random game from Steam library (supports backlog flag for 0-hour games)"""
        if not self._check_rate_limit(getattr(m, "sender_id", None)):
            await utils.answer(m, self.strings["rate_limited"])
            return

        raw = await self._get_query_text(m)
        tokens = raw.split() if raw else []
        backlog_only = False
        prof_tokens = []

        for tok in tokens:
            if tok.lower() in ("backlog", "0", "zero", "unplayed"):
                backlog_only = True
            else:
                prof_tokens.append(tok)

        prof_query = " ".join(prof_tokens).strip()
        await utils.answer(m, self.strings["wait"])

        sid = await self._resolve_steamid(prof_query or None)
        if not sid:
            await utils.answer(
                m,
                self.strings["no_steamid"] if not prof_query else self.strings["invalid_steamid"],
            )
            return

        await self._send_random_game_page(m, sid, backlog_only=backlog_only, is_edit=False)

    @loader.command(ru_doc="Калькулятор комиссии Торговой площадки Steam (5% + 10%): .steamcalc <сумма>")
    async def steamcalc(self, m):
        """Calculate Steam Community Market fees (5% Steam + 10% Game)"""
        raw = utils.get_args_raw(m).strip().replace(",", ".")
        m_num = re.search(r"(\d+(?:\.\d+)?)", raw)
        if not m_num:
            await utils.answer(
                m,
                "⚠️ <b>Укажите сумму в формате числа.</b>\n"
                "Пример: <code>.steamcalc 1000</code> или <code>.steamcalc 249.50</code>",
            )
            return

        amount = float(m_num.group(1))
        if amount < 0.03 or amount > 10_000_000:
            await utils.answer(m, "❌ <b>Сумма должна быть от 0.03 до 10 000 000</b> (минимальная цена лота в Steam — 0.03).")
            return

        # Точная целочисленная арифметика Steam Market в копейках/центах (floor(x * 0.05), min 1; floor(x * 0.10), min 1)
        cents = round(amount * 100)

        def _calc_received(buyer_cents: int) -> tuple[int, int, int]:
            lo, hi = 1, buyer_cents
            best = (1, 1, 1)
            while lo <= hi:
                mid = (lo + hi) // 2
                s_fee = max(1, (mid * 5) // 100)
                g_fee = max(1, (mid * 10) // 100)
                if mid + s_fee + g_fee <= buyer_cents:
                    best = (mid, s_fee, g_fee)
                    lo = mid + 1
                else:
                    hi = mid - 1
            return best

        def _calc_buyer_price(target_seller_cents: int) -> tuple[int, int, int]:
            s_fee = max(1, (target_seller_cents * 5) // 100)
            g_fee = max(1, (target_seller_cents * 10) // 100)
            return target_seller_cents + s_fee + g_fee, s_fee, g_fee

        recv_cents, fee_s1, fee_g1 = _calc_received(cents)
        actual_buyer_cents = recv_cents + fee_s1 + fee_g1
        list_cents, fee_s2, fee_g2 = _calc_buyer_price(cents)

        _, base_sym = await self._get_currency_meta(self._get_base_currency())
        sym = utils.escape_html(base_sym)

        gap_note = ""
        if actual_buyer_cents < cents:
            next_buyer, _, _ = _calc_buyer_price(recv_cents + 1)
            gap_note = (
                f"\n• <i>ℹ️ Цена {cents / 100:,.2f} {sym} недостижима из-за округления комиссий Steam "
                f"(ближайшие: {actual_buyer_cents / 100:,.2f} или {next_buyer / 100:,.2f} {sym})</i>"
            )

        text = (
            f"🧮 <b>Калькулятор комиссии Торговой площадки Steam</b>\n"
            f"<i>Стандартная ставка: 5% Steam + 10% издателю (минимум 0.01 на каждую комиссию)</i>\n\n"
            f"📤 <b>1. Если покупатель платит <code>{amount:,.2f} {sym}</code>:</b>\n"
            f"• Вы получите чистыми: <b><code>{recv_cents / 100:,.2f} {sym}</code></b>\n"
            f"• Комиссия Steam (5%): <code>{fee_s1 / 100:,.2f} {sym}</code>\n"
            f"• Комиссия игры (10%): <code>{fee_g1 / 100:,.2f} {sym}</code>{gap_note}\n\n"
            f"📥 <b>2. Чтобы получить чистыми <code>{amount:,.2f} {sym}</code>:</b>\n"
            f"• Цена для покупателя: <b><code>{list_cents / 100:,.2f} {sym}</code></b>\n"
            f"• Комиссия Steam (5%): <code>{fee_s2 / 100:,.2f} {sym}</code>\n"
            f"• Комиссия игры (10%): <code>{fee_g2 / 100:,.2f} {sym}</code>"
        ).replace(",", " ")

        await utils.answer(m, text)
