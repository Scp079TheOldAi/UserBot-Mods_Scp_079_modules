# meta developer: @Scp079Modules
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/Compliments_banner.jpeg
# License: MIT - You can modify this file but must keep author credit
# scope: hikka_min 1.6.2
__version__ = (4, 0, 0)

import asyncio
import io
import random
from typing import Dict, List, Optional

from telethon.errors import (
    FloodWaitError,
    MessageIdInvalidError,
    MessageNotModifiedError,
)
from telethon.tl.types import Message

from .. import loader, utils
from ..inline.types import InlineCall

MAX_TEXT_LEN = 3800

INTRO_SINGLE = (
    "Ты...",
    "Ты... прекрасная...",
    "Ты... прекрасная, а ещё...",
)
HEADER_SINGLE = "Ты... прекрасная, а ещё..."

INTRO_ALL = (
    "Каждая девушка в этом чате...",
    "Каждая девушка в этом чате прекрасна...",
    "Каждая девушка в этом чате прекрасна, а ещё каждая из них:",
)
HEADER_ALL = "Каждая девушка в этом чате прекрасна, а ещё каждая из них:"

DEFAULT_FINAL = "И САМАЯ ЛУЧШАЯ НА СВЕТЕ ❤️"

DEFAULT_COMPLIMENTS: List[str] = [
    "🌺 красивая",
    "🪴 заботливая",
    "👐 добрая",
    "🎓 умная",
    "💫 трогательная",
    "✨ изумительная",
    "🌹 прелестная",
    "☁️ мечтательная",
    "🫂 понимающая",
    "🗣 дружелюбная",
    "🤍 искренняя",
    "🌸 безупречная",
    "😊 ласковая",
    "😻 симпатичная",
    "🦄 сказочная",
    "🎨 креативная",
    "☀️ весёлая",
    "🔥 обалденная",
    "⚡ яркая",
    "🕊 ангельская",
    "💘 шикарная",
    "⭐ незабываемая",
    "😎 неповторимая",
    "🧸 очаровательная",
    "🥺 милая",
    "🍬 привлекательная",
]


@loader.tds
class ComplimentsMod(loader.Module):
    """Инлайн-комплименты для девушек с защитой от флуда и управлением списком."""

    strings = {
        "name": "Compliments",
        "cfg_mode": "Animation mode: append (stack lines) or replace (one by one, then all)",
        "cfg_delay": "Delay between frames in seconds (recommended 1.0–1.5)",
        "cfg_shuffle": "Shuffle compliments order on each run",
        "cfg_max_items": "Max lines per animation (0 = all lines)",
        "cfg_allow_skip": "Show a skip button (⏩) during animation",
        "cfg_final": "Final line at the end of the animation",
        "user_not_found": "❌ Could not find the specified user.",
        "not_for_you": "This button is not for you 👀",
        "no_close_perm": "Only the sender or recipient can close this.",
        "already_running": "Animation is already running ⏳",
        "skipped": "Skipped to the end ⏩",
        "prompt_all": "Я должен кое-что сказать...",
        "prompt_user": '<a href="tg://user?id={uid}">{name}</a>, я должен кое-что сказать...',
        "list_updated": "✅ Custom list updated ({count} lines).",
        "list_added": "✅ Added {added} line(s). Total in custom list: {total}.",
        "list_deleted": "🗑️ Removed line #{index}: <code>{line}</code>",
        "list_reset": "♻️ Custom list cleared. Switched back to default ({count} lines).",
        "list_empty": "❌ No valid lines found.",
        "list_no_custom": "ℹ️ Custom list is empty. Use <code>{prefix}cmp set</code> (reply to text/.txt) or <code>{prefix}cmp add &lt;text&gt;</code>.",
        "invalid_index": "❌ Invalid line number. Valid range: 1–{total}.",
        "not_txt": "❌ Only <code>.txt</code> files are supported.",
        "source_custom": "custom",
        "source_default": "default",
        "cmp_panel": (
            "💌 <b>Compliments — List Manager</b>\n\n"
            "• Active list: <code>{source}</code> (<b>{count}</b> lines)\n"
            "• Mode: <code>{mode}</code> | Delay: <code>{delay}s</code>\n\n"
            "<b>Commands:</b>\n"
            "• <code>{prefix}cmp set</code> — reply to text or .txt\n"
            "• <code>{prefix}cmp add &lt;text&gt;</code> — add line(s)\n"
            "• <code>{prefix}cmp del &lt;num&gt;</code> — delete line by number\n"
            "• <code>{prefix}cmp list</code> — show numbered list\n"
            "• <code>{prefix}cmp export</code> — export active list to .txt\n"
            "• <code>{prefix}cmp reset</code> — restore default list"
        ),
        "export_caption": "📄 Active compliments list (<code>{source}</code>, {count} lines)",
        "list_header": "📋 <b>Compliments ({source}, {count}):</b>\n\n",
        "btn_export": "📄 Export .txt",
        "btn_reset": "♻️ Reset to default",
        "btn_close": "🚫 Close",
        "owner_only": "Only the bot owner can use this.",
    }

    strings_ru = {
        "cfg_mode": "Режим анимации: append (накопление строк) или replace (по одной, в конце всё)",
        "cfg_delay": "Задержка между кадрами в секундах (рекомендуется 1.0–1.5)",
        "cfg_shuffle": "Перемешивать порядок комплиментов при каждом запуске",
        "cfg_max_items": "Максимум строк за одну анимацию (0 = все строки)",
        "cfg_allow_skip": "Показывать кнопку пропуска (⏩) во время анимации",
        "cfg_final": "Финальная строка в конце анимации",
        "user_not_found": "❌ Не удалось найти указанного пользователя.",
        "not_for_you": "Эта кнопка не для тебя 👀",
        "no_close_perm": "Закрыть может только отправитель или получатель.",
        "already_running": "Анимация уже идёт ⏳",
        "skipped": "Пропущено до конца ⏩",
        "prompt_all": "Я должен кое-что сказать...",
        "prompt_user": '<a href="tg://user?id={uid}">{name}</a>, я должен кое-что сказать...',
        "list_updated": "✅ Свой список обновлён ({count} строк).",
        "list_added": "✅ Добавлено строк: {added}. Всего в своём списке: {total}.",
        "list_deleted": "🗑️ Удалена строка #{index}: <code>{line}</code>",
        "list_reset": "♻️ Свой список очищен. Возвращён стандартный ({count} строк).",
        "list_empty": "❌ Не найдено ни одной непустой строки.",
        "list_no_custom": "ℹ️ Свой список пуст. Используй <code>{prefix}cmp set</code> (реплай на текст/.txt) или <code>{prefix}cmp add &lt;текст&gt;</code>.",
        "invalid_index": "❌ Неверный номер строки. Допустимо: 1–{total}.",
        "not_txt": "❌ Поддерживаются только текстовые файлы <code>.txt</code>.",
        "source_custom": "свой",
        "source_default": "стандартный",
        "cmp_panel": (
            "💌 <b>Compliments — управление списком</b>\n\n"
            "• Активный список: <code>{source}</code> (<b>{count}</b> строк)\n"
            "• Режим: <code>{mode}</code> | Задержка: <code>{delay}s</code>\n\n"
            "<b>Команды:</b>\n"
            "• <code>{prefix}cmp set</code> — реплай на текст или .txt\n"
            "• <code>{prefix}cmp add &lt;текст&gt;</code> — добавить строки\n"
            "• <code>{prefix}cmp del &lt;номер&gt;</code> — удалить строку\n"
            "• <code>{prefix}cmp list</code> — показать список с номерами\n"
            "• <code>{prefix}cmp export</code> — выгрузить список в .txt\n"
            "• <code>{prefix}cmp reset</code> — вернуть стандартный список"
        ),
        "export_caption": "📄 Активный список комплиментов (<code>{source}</code>, {count} строк)",
        "list_header": "📋 <b>Комплименты ({source}, {count}):</b>\n\n",
        "btn_export": "📄 Экспорт .txt",
        "btn_reset": "♻️ Сбросить",
        "btn_close": "🚫 Закрыть",
        "owner_only": "Доступно только владельцу бота.",
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "mode",
                "append",
                doc=lambda: self.strings("cfg_mode"),
                validator=loader.validators.Choice(["append", "replace"]),
            ),
            loader.ConfigValue(
                "delay",
                1.2,
                doc=lambda: self.strings("cfg_delay"),
                validator=loader.validators.Float(minimum=0.5, maximum=5.0),
            ),
            loader.ConfigValue(
                "shuffle",
                False,
                doc=lambda: self.strings("cfg_shuffle"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "max_items",
                0,
                doc=lambda: self.strings("cfg_max_items"),
                validator=loader.validators.Integer(minimum=0, maximum=100),
            ),
            loader.ConfigValue(
                "allow_skip",
                True,
                doc=lambda: self.strings("cfg_allow_skip"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "final_line",
                DEFAULT_FINAL,
                doc=lambda: self.strings("cfg_final"),
                validator=loader.validators.String(),
            ),
        )
        self._owner_id: Optional[int] = None
        self._active_sessions: Dict[str, asyncio.Event] = {}

    async def client_ready(self, client, db):
        self._client = client
        self._owner_id = (await client.get_me()).id

    # --- Data helpers ---

    def _get_custom_list(self) -> List[str]:
        data = self.get("custom_list", [])
        return data if isinstance(data, list) else []

    def _get_active_list(self) -> tuple[str, List[str]]:
        custom = self._get_custom_list()
        if custom:
            return self.strings("source_custom"), list(custom)
        return self.strings("source_default"), list(DEFAULT_COMPLIMENTS)

    @staticmethod
    def _fit_block(header: str, lines: List[str], final_line: str = "") -> str:
        """Assemble escaped HTML text without exceeding Telegram message limits."""
        parts = [utils.escape_html(header)]
        current_len = len(parts[0])
        reserve = len(utils.escape_html(final_line)) + 32 if final_line else 32

        for line in lines:
            escaped = utils.escape_html(line)
            if current_len + len(escaped) + 1 + reserve > MAX_TEXT_LEN:
                break
            parts.append(escaped)
            current_len += len(escaped) + 1

        if final_line:
            parts.append(utils.escape_html(final_line))

        return "\n".join(parts)

    async def _safe_edit(
        self,
        call: InlineCall,
        text: str,
        reply_markup=None,
    ) -> bool:
        try:
            await call.edit(text, reply_markup=reply_markup)
            return True
        except MessageNotModifiedError:
            return True
        except FloodWaitError as e:
            await asyncio.sleep(e.seconds + 1)
            try:
                await call.edit(text, reply_markup=reply_markup)
                return True
            except Exception:
                return False
        except (MessageIdInvalidError, Exception):
            return False

    async def _sleep_or_skip(self, delay: float, skip_event: asyncio.Event) -> bool:
        """Sleep for `delay` seconds or return True immediately if skipped."""
        try:
            await asyncio.wait_for(skip_event.wait(), timeout=delay)
            return True
        except asyncio.TimeoutError:
            return False

    # --- Animation engine ---

    async def _play_animation(
        self,
        call: InlineCall,
        target_id: Optional[int],
        session_id: str,
        skip_event: asyncio.Event,
    ):
        _, items = self._get_active_list()

        if self.config["shuffle"]:
            random.shuffle(items)

        max_items = self.config["max_items"]
        if max_items > 0:
            items = items[:max_items]

        mode = self.config["mode"]
        delay = self.config["delay"]
        final_line = self.config["final_line"].strip() or DEFAULT_FINAL

        is_all = target_id is None
        intro = INTRO_ALL if is_all else INTRO_SINGLE
        header = HEADER_ALL if is_all else HEADER_SINGLE

        skip_markup = (
            [[{"text": "⏩", "callback": self._on_skip, "args": (target_id, session_id)}]]
            if self.config["allow_skip"]
            else None
        )

        if mode == "append":
            shown: List[str] = []
            for line in items:
                if skip_event.is_set():
                    break
                shown.append(line)
                body = self._fit_block(header, shown)
                if not await self._safe_edit(call, f"<i>{body}</i>", reply_markup=skip_markup):
                    return
                if await self._sleep_or_skip(delay, skip_event):
                    break
        else:
            for step in intro:
                if skip_event.is_set():
                    break
                if not await self._safe_edit(
                    call,
                    f"<i>{utils.escape_html(step)}</i>",
                    reply_markup=skip_markup,
                ):
                    return
                if await self._sleep_or_skip(delay, skip_event):
                    break

            for line in items:
                if skip_event.is_set():
                    break
                frame = f"<i>{utils.escape_html(header)}\n{utils.escape_html(line)}</i>"
                if not await self._safe_edit(call, frame, reply_markup=skip_markup):
                    return
                if await self._sleep_or_skip(delay, skip_event):
                    break

        final_body = self._fit_block(header, items, final_line)
        await self._safe_edit(call, f"<b><i>{final_body}</i></b>", reply_markup=None)

    # --- Inline callbacks ---

    async def _on_open(
        self,
        call: InlineCall,
        target_id: Optional[int],
        session_id: str,
    ):
        if target_id is not None and call.from_user.id != target_id:
            await call.answer(self.strings("not_for_you"), show_alert=True)
            return

        if session_id in self._active_sessions:
            await call.answer(self.strings("already_running"))
            return

        skip_event = asyncio.Event()
        self._active_sessions[session_id] = skip_event
        try:
            await self._play_animation(call, target_id, session_id, skip_event)
        finally:
            self._active_sessions.pop(session_id, None)

    async def _on_skip(
        self,
        call: InlineCall,
        target_id: Optional[int],
        session_id: str,
    ):
        allowed = {self._owner_id}
        if target_id is not None:
            allowed.add(target_id)
        if target_id is not None and call.from_user.id not in allowed:
            await call.answer(self.strings("not_for_you"), show_alert=True)
            return

        event = self._active_sessions.get(session_id)
        if event:
            event.set()
            await call.answer(self.strings("skipped"))

    async def _on_close(self, call: InlineCall, target_id: Optional[int]):
        allowed = {self._owner_id}
        if target_id is not None:
            allowed.add(target_id)
        if call.from_user.id not in allowed:
            await call.answer(self.strings("no_close_perm"), show_alert=True)
            return

        await call.delete()

    async def _on_panel_export(self, call: InlineCall, chat_id: int):
        if call.from_user.id != self._owner_id:
            await call.answer(self.strings("owner_only"), show_alert=True)
            return

        source, items = self._get_active_list()
        buf = io.BytesIO("\n".join(items).encode("utf-8"))
        buf.name = "compliments.txt"
        await self._client.send_file(
            chat_id,
            buf,
            caption=self.strings("export_caption").format(
                source=source,
                count=len(items),
            ),
        )
        await call.answer("✅")

    async def _on_panel_reset(self, call: InlineCall):
        if call.from_user.id != self._owner_id:
            await call.answer(self.strings("owner_only"), show_alert=True)
            return

        self.set("custom_list", [])
        await call.edit(
            self.strings("list_reset").format(count=len(DEFAULT_COMPLIMENTS)),
            reply_markup=None,
        )

    async def _send_panel(self, message: Message):
        source, items = self._get_active_list()
        text = self.strings("cmp_panel").format(
            source=source,
            count=len(items),
            mode=self.config["mode"],
            delay=self.config["delay"],
            prefix=self.get_prefix(),
        )
        await self.inline.form(
            text=text,
            reply_markup=[
                [
                    {
                        "text": self.strings("btn_export"),
                        "callback": self._on_panel_export,
                        "args": (message.chat_id,),
                    },
                    {
                        "text": self.strings("btn_reset"),
                        "callback": self._on_panel_reset,
                    },
                ],
                [
                    {
                        "text": self.strings("btn_close"),
                        "callback": self._on_close,
                        "args": (self._owner_id,),
                    }
                ],
            ],
            message=message,
        )

    # --- Commands ---

    @loader.command(ru_doc="[all | @username | id | реплай] — отправить инлайн-комплимент")
    async def ilike(self, message: Message):
        """[all | @username | id | reply] — send inline compliment"""
        args = utils.get_args_raw(message).strip()
        reply = await message.get_reply_message()

        target_id: Optional[int] = None
        is_all = False
        name = "ты"

        if args.lower() == "all":
            is_all = True
        elif args:
            target_arg = args.split()[0]
            try:
                lookup = int(target_arg) if target_arg.lstrip("-").isdigit() else target_arg
                entity = await self._client.get_entity(lookup)
                target_id = entity.id
                name = utils.escape_html(
                    getattr(entity, "first_name", None)
                    or getattr(entity, "title", None)
                    or "ты"
                )
            except Exception:
                await utils.answer(message, self.strings("user_not_found"))
                return
        elif reply and reply.sender_id:
            sender = await reply.get_sender()
            target_id = sender.id
            name = utils.escape_html(getattr(sender, "first_name", None) or "ты")
        elif message.is_private:
            chat = await message.get_chat()
            target_id = chat.id
            name = utils.escape_html(getattr(chat, "first_name", None) or "ты")
        else:
            is_all = True

        text = (
            self.strings("prompt_all")
            if is_all
            else self.strings("prompt_user").format(uid=target_id, name=name)
        )
        session_id = utils.rand(8)

        await self.inline.form(
            text=text,
            reply_markup=[
                [
                    {
                        "text": "🥺",
                        "callback": self._on_open,
                        "args": (target_id, session_id),
                    }
                ],
                [
                    {
                        "text": "🚫",
                        "callback": self._on_close,
                        "args": (target_id,),
                    }
                ],
            ],
            message=message,
            disable_security=True,
        )

    @loader.command(ru_doc="[set|add|del|list|export|reset] — управление списком комплиментов")
    async def cmp(self, message: Message):
        """[set|add|del|list|export|reset] — manage compliments list"""
        raw = utils.get_args_raw(message).strip()
        parts = raw.split(maxsplit=1)
        sub = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        prefix = self.get_prefix()

        if not sub:
            await self._send_panel(message)
            return

        if sub in ("reset", "default"):
            self.set("custom_list", [])
            await utils.answer(
                message,
                self.strings("list_reset").format(count=len(DEFAULT_COMPLIMENTS)),
            )
            return

        if sub == "set":
            reply = await message.get_reply_message()
            raw_text = ""
            if rest:
                raw_text = rest
            elif reply and reply.document:
                file_name = (reply.file.name or "").lower()
                if not file_name.endswith(".txt"):
                    await utils.answer(message, self.strings("not_txt"))
                    return
                data = await reply.download_media(bytes)
                raw_text = data.decode("utf-8", errors="ignore")
            elif reply and reply.text:
                raw_text = reply.text

            lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
            if not lines:
                await utils.answer(message, self.strings("list_empty"))
                return

            self.set("custom_list", lines)
            await utils.answer(
                message,
                self.strings("list_updated").format(count=len(lines)),
            )
            return

        if sub == "add":
            reply = await message.get_reply_message()
            source = rest or (reply.text if reply and reply.text else "")
            new_lines = [line.strip() for line in source.splitlines() if line.strip()]
            if not new_lines:
                await utils.answer(message, self.strings("list_empty"))
                return

            current = self._get_custom_list()
            current.extend(new_lines)
            self.set("custom_list", current)
            await utils.answer(
                message,
                self.strings("list_added").format(
                    added=len(new_lines),
                    total=len(current),
                ),
            )
            return

        if sub == "del":
            current = self._get_custom_list()
            if not current:
                await utils.answer(
                    message,
                    self.strings("list_no_custom").format(prefix=prefix),
                )
                return

            if not rest.isdigit():
                await utils.answer(
                    message,
                    self.strings("invalid_index").format(total=len(current)),
                )
                return

            idx = int(rest)
            if not (1 <= idx <= len(current)):
                await utils.answer(
                    message,
                    self.strings("invalid_index").format(total=len(current)),
                )
                return

            removed = current.pop(idx - 1)
            self.set("custom_list", current)
            await utils.answer(
                message,
                self.strings("list_deleted").format(
                    index=idx,
                    line=utils.escape_html(removed),
                ),
            )
            return

        if sub == "list":
            source, items = self._get_active_list()
            header = self.strings("list_header").format(
                source=source,
                count=len(items),
            )
            numbered = [f"{i}. {utils.escape_html(line)}" for i, line in enumerate(items, 1)]
            full_text = header + "\n".join(numbered)
            if len(full_text) <= MAX_TEXT_LEN:
                await utils.answer(message, full_text)
            else:
                buf = io.BytesIO("\n".join(items).encode("utf-8"))
                buf.name = "compliments.txt"
                await self._client.send_file(
                    message.chat_id,
                    buf,
                    caption=self.strings("export_caption").format(
                        source=source,
                        count=len(items),
                    ),
                )
                await message.delete()
            return

        if sub == "export":
            source, items = self._get_active_list()
            buf = io.BytesIO("\n".join(items).encode("utf-8"))
            buf.name = "compliments.txt"
            await self._client.send_file(
                message.chat_id,
                buf,
                caption=self.strings("export_caption").format(
                    source=source,
                    count=len(items),
                ),
            )
            await message.delete()
            return

        await self._send_panel(message)
