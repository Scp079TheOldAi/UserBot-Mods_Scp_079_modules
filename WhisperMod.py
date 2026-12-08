# meta developer: @nercymods & @Scp079Modules
# scope: hikka_min 1.6.2
# License: MIT - You can modify this file but must keep author credit

import asyncio
import html
import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from hikkatl.errors import (
    ChannelPrivateError,
    ChatGuestSendForbiddenError,
    ChatWriteForbiddenError,
)
from hikkatl.tl.types import Message
from openai import AsyncOpenAI, AuthenticationError

from .. import loader, utils


@loader.tds
class WhisperMod(loader.Module):
    """Speech recognition through OpenAI Whisper and Groq."""

    strings = {
        "name": "WhisperMod",
        "audio_not_found": "<b>Не найдено аудио для распознавания.</b>",
        "recognized": "<b>Распознано:</b>\n{transcription}",
        "error": "<b>Ошибка при транскрипции.</b>",
        "recognition": "<b>Распознавание...</b>",
        "downloading": "<b>Скачивание, подождите...</b>",
        "file_too_large": (
            "<b>Файл слишком большой.</b>\n"
            "Максимальный размер для Whisper API — 25 МБ."
        ),
        "autowhisper_enabled": "<b>Автораспознавание включено.</b>",
        "autowhisper_disabled": "<b>Автораспознавание отключено.</b>",
        "no_api": (
            "<b>Укажите API-ключ в конфиге</b> "
            "(<code>.cfg whispermod</code>)"
        ),
        "invalid_key": "<b>Неверный API-ключ.</b>",
        "ffmpeg_missing": (
            "<b>Не найден FFmpeg.</b>\n"
            "Установите системный FFmpeg и убедитесь, "
            "что команда <code>ffmpeg</code> доступна в PATH."
        ),
        "conversion_error": (
            "<b>Не удалось преобразовать аудио.</b>\n"
            "Проверьте наличие FFmpeg и целостность аудиофайла."
        ),
        "groq_instructions": (
            "<b>Как получить API-токен Groq:</b>\n"
            "&gt; Откройте "
            '<a href="https://console.groq.com/home">'
            "console.groq.com</a> и авторизуйтесь.\n"
            "&gt; Перейдите в "
            '<a href="https://console.groq.com/keys">'
            "API Keys</a>, создайте и скопируйте ключ.\n"
            "&gt; Вставьте его в конфиг модуля."
        ),
    }

    strings_ru = strings.copy()

    OGG_FORMATS = {".oga", ".ogg"}

    SUPPORTED_FORMATS = {
        ".mp3",
        ".m4a",
        ".wav",
        ".mpeg",
        ".mp4",
        ".mpga",
        ".webm",
        ".flac",
    }

    MAX_FILE_SIZE = 25 * 1024 * 1024  # 25 MB limit for Whisper API

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "api_key",
                "",
                doc="OpenAI API key",
                validator=loader.validators.Hidden(),
            ),
            loader.ConfigValue(
                "groq_api_key",
                "",
                doc="Groq API key",
                validator=loader.validators.Hidden(),
            ),
            loader.ConfigValue(
                "temperature",
                "0.2",
                doc="Sampling temperature (0-1).",
                validator=loader.validators.String(),
            ),
            loader.ConfigValue(
                "prompt",
                "",
                doc="Optional transcription guidance.",
                validator=loader.validators.String(),
            ),
            loader.ConfigValue(
                "auto_voice",
                True,
                doc="Enable auto-recognition for voice messages.",
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "auto_video",
                True,
                doc="Enable auto-recognition for round video messages.",
                validator=loader.validators.Boolean(),
            ),
        )

        self.logger = logging.getLogger(__name__)

    @staticmethod
    def _cleanup_files(*files):
        """Remove temporary files safely."""
        for file_path in files:
            if not file_path:
                continue

            try:
                Path(file_path).unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).warning(
                    "Could not remove temporary file: %s",
                    file_path,
                    exc_info=True,
                )

    def _disable_chat_auto_modes(self, chat_id: str):
        """Remove chat_id from all auto-transcription states."""
        for key in ("autowhspr", "gautowhspr", "gautowhisper"):
            state = self.get(key, {})
            if isinstance(state, dict) and chat_id in state:
                state.pop(chat_id, None)
                self.set(key, state)

    async def _prepare_audio_file(
        self,
        file_path: str,
    ) -> Optional[str]:
        """Convert OGG/OGA using system FFmpeg."""
        if not file_path or not os.path.isfile(file_path):
            raise FileNotFoundError("Downloaded audio file does not exist")

        extension = Path(file_path).suffix.lower()

        if extension in self.SUPPORTED_FORMATS:
            return file_path

        if extension not in self.OGG_FORMATS:
            return None

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("FFMPEG_NOT_FOUND")

        fd, output_path = tempfile.mkstemp(
            prefix="hikka_whisper_",
            suffix=".mp3",
        )
        os.close(fd)

        try:
            process = await asyncio.create_subprocess_exec(
                ffmpeg,
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                file_path,
                "-vn",
                "-acodec",
                "libmp3lame",
                "-q:a",
                "4",
                output_path,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )

            _, stderr = await process.communicate()

            if process.returncode != 0:
                error_text = (
                    stderr.decode("utf-8", errors="replace")[-1000:]
                    if stderr
                    else "Unknown FFmpeg error"
                )
                raise RuntimeError(error_text)

            if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
                raise RuntimeError("FFmpeg produced an empty audio file")

            return output_path

        except Exception:
            self._cleanup_files(output_path)
            raise

    async def _transcribe_audio(
        self,
        audio_file_path: str,
        use_groq: bool = False,
    ) -> str:
        """Transcribe audio through OpenAI or Groq via unified SDK."""
        if use_groq:
            api_key = self.config["groq_api_key"]
            if not api_key:
                raise ValueError("GROQ_API_KEY_MISSING")
            base_url = "https://api.groq.com/openai/v1"
            model = "whisper-large-v3"
        else:
            api_key = self.config["api_key"]
            if not api_key:
                raise ValueError("OPENAI_API_KEY_MISSING")
            base_url = None
            model = "whisper-1"

        try:
            temperature = float(self.config["temperature"] or 0.2)
        except (TypeError, ValueError):
            temperature = 0.2

        temperature = max(0.0, min(1.0, temperature))

        client = AsyncOpenAI(api_key=api_key, base_url=base_url)

        try:
            with open(audio_file_path, "rb") as audio_file:
                response = await client.audio.transcriptions.create(
                    model=model,
                    file=audio_file,
                    prompt=self.config["prompt"] or None,
                    temperature=temperature,
                )

            return response.text

        finally:
            await client.close()

    async def _edit_status(
        self,
        message: Message,
        status_message,
        text: str,
    ):
        """Edit status message with a fallback."""
        try:
            await self.client.edit_message(
                message.chat_id,
                status_message.id,
                text,
            )
        except Exception:
            self.logger.debug(
                "Could not edit Whisper status message",
                exc_info=True,
            )
            try:
                await utils.answer(message, text)
            except Exception:
                self.logger.exception("Could not send Whisper result")

    async def _process_transcription(
        self,
        message: Message,
        use_groq: bool = False,
        reply_to: Optional[int] = None,
    ):
        """Download, prepare and transcribe media."""
        if reply_to is not None:
            media_message = message
            try:
                status_message = await self.client.send_message(
                    message.chat_id,
                    self.strings["downloading"],
                    reply_to=reply_to,
                )
            except (
                ChatGuestSendForbiddenError,
                ChatWriteForbiddenError,
                ChannelPrivateError,
            ):
                self._disable_chat_auto_modes(str(message.chat_id))
                return
        else:
            media_message = await message.get_reply_message()
            if not media_message:
                await utils.answer(
                    message,
                    self.strings["audio_not_found"],
                )
                return

            status_message = await utils.answer(
                message,
                self.strings["downloading"],
            )

        temporary_files = []

        try:
            file_obj = getattr(media_message, "file", None)
            file_size = getattr(file_obj, "size", 0) or 0
            if file_size > self.MAX_FILE_SIZE:
                await self._edit_status(
                    message,
                    status_message,
                    self.strings["file_too_large"],
                )
                return

            downloaded_path = await media_message.download_media()
            if not downloaded_path:
                raise RuntimeError("Telegram did not return a downloaded file path")

            temporary_files.append(downloaded_path)

            audio_path = await self._prepare_audio_file(downloaded_path)
            if not audio_path:
                await self._edit_status(
                    message,
                    status_message,
                    self.strings["audio_not_found"],
                )
                return

            if audio_path != downloaded_path:
                temporary_files.append(audio_path)

            await self._edit_status(
                message,
                status_message,
                self.strings["recognition"],
            )

            transcription = await self._transcribe_audio(
                audio_path,
                use_groq=use_groq,
            )

            safe_text = html.escape(transcription or "")

            await self._edit_status(
                message,
                status_message,
                self.strings["recognized"].format(transcription=safe_text),
            )

        except AuthenticationError:
            await self._edit_status(
                message,
                status_message,
                self.strings["invalid_key"],
            )

        except ValueError as exc:
            if str(exc) in {
                "OPENAI_API_KEY_MISSING",
                "GROQ_API_KEY_MISSING",
            }:
                await self._edit_status(
                    message,
                    status_message,
                    self.strings["no_api"],
                )
            else:
                self.logger.exception("Invalid transcription configuration")
                await self._edit_status(
                    message,
                    status_message,
                    self.strings["error"],
                )

        except RuntimeError as exc:
            if str(exc) == "FFMPEG_NOT_FOUND":
                error_text = self.strings["ffmpeg_missing"]
            elif "ffmpeg" in str(exc).lower():
                error_text = self.strings["conversion_error"]
                self.logger.error("Audio conversion failed: %s", exc)
            else:
                error_text = (
                    "<b>Ошибка распознавания:</b>\n"
                    "<code>{}</code>".format(html.escape(str(exc)[:1200]))
                )
                self.logger.error("Transcription error: %s", exc)

            await self._edit_status(
                message,
                status_message,
                error_text,
            )

        except Exception as exc:
            self.logger.exception("Transcription error")
            error_text = (
                "<b>❌ Ошибка:</b>\n"
                "<code>{}</code>".format(html.escape(str(exc)[:1200]))
            )
            await self._edit_status(
                message,
                status_message,
                error_text,
            )

        finally:
            self._cleanup_files(*temporary_files)

    def _toggle_auto_mode(
        self,
        setting_name: str,
        opposite_setting_name: str,
        chat_id: str,
    ) -> bool:
        """Toggle auto-transcription for one chat and disable the opposite provider."""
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

    def _should_auto_transcribe(
        self,
        message: Message,
    ) -> bool:
        """Check whether media should be transcribed."""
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

    @loader.command(
        ru_doc="Распознать речь из голосового/видео сообщения через OpenAI"
    )
    async def whisper(self, message: Message):
        """Transcribe speech using OpenAI."""
        await self._process_transcription(
            message,
            use_groq=False,
        )

    @loader.command(
        ru_doc="Распознать речь из голосового/видео сообщения через Groq"
    )
    async def gwhisper(self, message: Message):
        """Transcribe speech using Groq."""
        await self._process_transcription(
            message,
            use_groq=True,
        )

    @loader.command(
        ru_doc="Включить/выключить автораспознавание через OpenAI"
    )
    async def autowhspr(self, message: Message):
        chat_id = str(message.chat_id)
        enabled = self._toggle_auto_mode(
            "autowhspr",
            "gautowhspr",
            chat_id,
        )
        key = "autowhisper_enabled" if enabled else "autowhisper_disabled"
        await utils.answer(message, self.strings[key])

    @loader.command(
        ru_doc="Включить/выключить автораспознавание через Groq"
    )
    async def gautowhspr(self, message: Message):
        chat_id = str(message.chat_id)
        enabled = self._toggle_auto_mode(
            "gautowhspr",
            "autowhspr",
            chat_id,
        )
        key = "autowhisper_enabled" if enabled else "autowhisper_disabled"
        await utils.answer(message, self.strings[key])

    @loader.command(
        ru_doc="Инструкция по получению Groq API-токена"
    )
    async def gguide(self, message: Message):
        await utils.answer(
            message,
            self.strings["groq_instructions"],
        )

    @loader.watcher(only_media=True)
    async def autowhisper_watcher(
        self,
        message: Message,
    ):
        """Automatic OpenAI transcription."""
        chat_id = str(message.chat_id)
        current_state = self.get("autowhspr", {})

        if (
            isinstance(current_state, dict)
            and current_state.get(chat_id, False)
            and self._should_auto_transcribe(message)
        ):
            await self._process_transcription(
                message,
                use_groq=False,
                reply_to=message.id,
            )

    @loader.watcher(only_media=True)
    async def gautowhisper_watcher(
        self,
        message: Message,
    ):
        """Automatic Groq transcription."""
        chat_id = str(message.chat_id)
        current_state = self.get("gautowhspr", {})

        if (
            isinstance(current_state, dict)
            and current_state.get(chat_id, False)
            and self._should_auto_transcribe(message)
        ):
            await self._process_transcription(
                message,
                use_groq=True,
                reply_to=message.id,
            )
