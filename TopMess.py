# meta developer: @Scp079Modules
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/TopMess_banner.jpeg
# requires: matplotlib numpy
# scope: hikka_min 1.6.2
# License: MIT - You can modify this file but must keep author credit
__version__ = (2, 0, 0)

import matplotlib
matplotlib.use("Agg")

from hikkatl.types import (
    Message,
    PeerUser,
    PeerChat,
    PeerChannel,
    InputMessagesFilterEmpty,
    InputMessagesFilterVoice,
    InputMessagesFilterRoundVideo,
    InputMessagesFilterVideo,
    InputMessagesFilterPhotos,
    InputMessagesFilterGif,
    InputMessagesFilterDocument,
    InputMessagesFilterMusic,
    InputMessagesFilterUrl,
)
from hikkatl.tl.functions.messages import SearchRequest
from hikkatl.errors import FloodWaitError
from .. import loader, utils
from ..inline.types import InlineCall

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from matplotlib import font_manager
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
import numpy as np
import unicodedata
import asyncio
import warnings
import io
import gc
import re

plt.style.use("dark_background")

FILTER_TYPES = {
    "all": ("💬 Все сообщения", InputMessagesFilterEmpty),
    "photo": ("🖼 Фото", InputMessagesFilterPhotos),
    "video": ("🎬 Видео", InputMessagesFilterVideo),
    "voice": ("🎤 Голосовые", InputMessagesFilterVoice),
    "round": ("⏺ Кружочки", InputMessagesFilterRoundVideo),
    "gif": ("👾 GIF", InputMessagesFilterGif),
    "document": ("📄 Файлы", InputMessagesFilterDocument),
    "music": ("🎵 Аудио", InputMessagesFilterMusic),
    "url": ("🔗 Ссылки", InputMessagesFilterUrl),
}

NAME_MODES = {
    "username": "Только username",
    "fullname": "Только фулл имя",
    "both": "Оба сразу",
}

TIME_RE = re.compile(r"^(\d+)([hdwmyчднмг])$", re.IGNORECASE)


@loader.tds
class Top(loader.Module):
    """Module for viewing the top list in chat with inline config, filters, time range and name display modes"""

    strings = {
        "name": "Top",
        "top": "Top users by message count",
        "topchat": "<emoji document_id=5323538339062628165>💬</emoji><b>Top users in</b>",
        "msgcount": "Message count",
        "loading": "<emoji document_id=5780543148782522693>🕒</emoji><b>Counting messages, please wait...</b>",
        "loading_progress": "<emoji document_id=5780543148782522693>🕒</emoji><b>Counting messages... ({done}/{total})</b>",
        "private_chat": "<emoji document_id=5323538339062628165>💬</emoji><b>Message count in private chat with</b>",
        "user_blocked": "🚫 <b>User</b> <code>{uid}</code> <b>added to blocklist.</b>",
        "already_blocked": "⚠️ <b>User</b> <code>{uid}</code> <b>is already in blocklist.</b>",
        "user_unblocked": "✅ <b>User</b> <code>{uid}</code> <b>removed from blocklist.</b>",
        "not_blocked": "ℹ️ <b>User</b> <code>{uid}</code> <b>was not in blocklist.</b>",
        "blocklist_cleared": "🧹 <b>Blocklist cleared.</b>",
        "no_user": "❌ <b>Reply to a message or specify a username/ID.</b>",
        "bad_time": "❌ <b>Invalid time format.</b> Use: <code>12h</code>, <code>1d</code>, <code>7d</code>, <code>2w</code>, <code>1m</code>, <code>1y</code> (or no args for all time).",
        "chat_cfg_title": (
            "⚙️ <b>Chat Top Settings</b>\n"
            "<i>Select message types to count in this chat.\n"
            "Mode: {mode}\n"
            "Name format: {name_mode}</i>"
        ),
        "global_cfg_title": (
            "🌐 <b>Global Top Settings</b>\n"
            "<i>Default settings for all chats without custom config:\n"
            "Name format: {name_mode}</i>"
        ),
        "name_cfg_title": (
            "🏷 <b>Name Display Format ({scope})</b>\n"
            "<i>Choose how user names are displayed in the top list and chart:</i>"
        ),
    }

    strings_ru = {
        "top": "Топ пользователей по количеству сообщений",
        "topchat": "<emoji document_id=5323538339062628165>💬</emoji><b>Топ пользователей в</b>",
        "msgcount": "Количество сообщений",
        "loading": "<emoji document_id=5780543148782522693>🕒</emoji><b>Подсчет сообщений начался, пожалуйста подождите...</b>",
        "loading_progress": "<emoji document_id=5780543148782522693>🕒</emoji><b>Подсчет сообщений... ({done}/{total})</b>",
        "private_chat": "<emoji document_id=5323538339062628165>💬</emoji><b>Количество сообщений в личном чате с</b>",
        "user_blocked": "🚫 <b>Пользователь</b> <code>{uid}</code> <b>добавлен в чёрный список.</b>",
        "already_blocked": "⚠️ <b>Пользователь</b> <code>{uid}</code> <b>уже в чёрном списке.</b>",
        "user_unblocked": "✅ <b>Пользователь</b> <code>{uid}</code> <b>убран из чёрного списка.</b>",
        "not_blocked": "ℹ️ <b>Пользователя</b> <code>{uid}</code> <b>нет в чёрном списке.</b>",
        "blocklist_cleared": "🧹 <b>Чёрный список очищен.</b>",
        "no_user": "❌ <b>Ответьте на сообщение или укажите username / ID.</b>",
        "bad_time": "❌ <b>Неверный формат периода.</b> Примеры: <code>12h</code>, <code>1d</code>, <code>7d</code>, <code>2w</code>, <code>1m</code>, <code>1y</code> (или без аргументов — за всё время).",
        "chat_cfg_title": (
            "⚙️ <b>Настройки топа для этого чата</b>\n"
            "<i>Нажимайте на кнопки, чтобы включать или выключать типы сообщений.\n"
            "Режим конфига: {mode}\n"
            "Отображение имени: <b>{name_mode}</b></i>"
        ),
        "global_cfg_title": (
            "🌐 <b>Глобальные настройки топа</b>\n"
            "<i>Используются по умолчанию во всех чатах, где не задан свой конфиг:\n"
            "Отображение имени: <b>{name_mode}</b></i>"
        ),
        "name_cfg_title": (
            "🏷 <b>Отображение имени ({scope})</b>\n"
            "<i>Выберите, как показывать пользователей в списке и на графике:</i>"
        ),
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "active_filters",
                ["all"],
                "Global list of enabled message filters",
                validator=loader.validators.Series(
                    loader.validators.Choice(list(FILTER_TYPES.keys()))
                ),
            ),
            loader.ConfigValue(
                "name_display",
                "username",
                "Global user name display mode (username, fullname, both)",
                validator=loader.validators.Choice(list(NAME_MODES.keys())),
            ),
            loader.ConfigValue(
                "top_limit",
                20,
                "Maximum number of users shown in Top (1–50)",
                validator=loader.validators.Integer(minimum=1, maximum=50),
            ),
            loader.ConfigValue(
                "blocked_users",
                [],
                "Global list of user IDs excluded from Top",
                validator=loader.validators.Series(loader.validators.Integer()),
            ),
        )

    @staticmethod
    def _parse_time_filter(raw_arg: str) -> tuple[datetime | None, str | None]:
        """Парсит период вроде 12h, 7d, 2w, 1m, 1y (и русские ч/д/н/м/г).
        Возвращает (min_date, label) или (None, None) при ошибке."""
        match = TIME_RE.match(raw_arg.strip())
        if not match:
            return None, None

        amount = int(match.group(1))
        unit = match.group(2).lower()
        if amount <= 0:
            return None, None

        unit_map = {
            "h": (timedelta(hours=amount), f"{amount}ч"),
            "ч": (timedelta(hours=amount), f"{amount}ч"),
            "d": (timedelta(days=amount), f"{amount}д"),
            "д": (timedelta(days=amount), f"{amount}д"),
            "w": (timedelta(weeks=amount), f"{amount}н"),
            "н": (timedelta(weeks=amount), f"{amount}н"),
            "m": (timedelta(days=amount * 30), f"{amount}м"),
            "м": (timedelta(days=amount * 30), f"{amount}м"),
            "y": (timedelta(days=amount * 365), f"{amount}г"),
            "г": (timedelta(days=amount * 365), f"{amount}г"),
        }
        delta, label = unit_map[unit]
        return datetime.now(timezone.utc) - delta, label

    def _get_chat_settings(self, chat_id: int) -> dict:
        all_chats = self.db.get("Top", "chat_configs", {})
        return all_chats.get(str(chat_id), {})

    def _save_chat_settings(self, chat_id: int, settings: dict):
        all_chats = self.db.get("Top", "chat_configs", {})
        if not settings:
            all_chats.pop(str(chat_id), None)
        else:
            all_chats[str(chat_id)] = settings
        self.db.set("Top", "chat_configs", all_chats)

    def _get_effective_config(self, chat_id: int):
        chat_cfg = self._get_chat_settings(chat_id)
        is_custom = "active_filters" in chat_cfg or "name_display" in chat_cfg

        eff_filters = chat_cfg.get("active_filters", self.config["active_filters"])
        if not eff_filters:
            eff_filters = ["all"]

        eff_name_mode = chat_cfg.get("name_display", self.config["name_display"])
        if eff_name_mode not in NAME_MODES:
            eff_name_mode = "username"

        global_blocked = set(self.config["blocked_users"] or [])
        chat_blocked = set(chat_cfg.get("blocked_users", []))
        return eff_filters, eff_name_mode, global_blocked.union(chat_blocked), is_custom

    def _format_user_names(self, user, mode: str) -> tuple[str, str]:
        first = getattr(user, "first_name", "") or ""
        last = getattr(user, "last_name", "") or ""
        full_name = f"{first} {last}".strip()
        username = getattr(user, "username", None)
        uname_str = f"@{username}" if username else ""
        fallback = full_name or uname_str or f"User_{user.id}"

        if mode == "username":
            val = uname_str if uname_str else fallback
            return val, val
        elif mode == "fullname":
            val = full_name if full_name else fallback
            return val, val
        elif mode == "both":
            if full_name and uname_str:
                caption_name = f"{full_name} ({uname_str})"
                chart_name = f"{full_name}\n{uname_str}"
                return caption_name, chart_name
            return fallback, fallback
        return fallback, fallback

    def _get_supported_chars(self) -> set[int]:
        font_path = font_manager.findfont(font_manager.FontProperties())
        ft_font = font_manager.get_font(font_path)
        return set(ft_font.get_charmap().keys())

    def _sanitize_chart_line(self, text: str, supported_chars: set[int]) -> str:
        normalized = unicodedata.normalize("NFKC", text)
        filtered = "".join(
            ch
            for ch in normalized
            if ord(ch) in supported_chars and unicodedata.category(ch)[0] != "C"
        )
        return re.sub(r"\s+", " ", filtered).strip()

    async def _resolve_target_user(self, m: Message, raw_arg: str | None) -> int | None:
        """Извлекает user_id из реплая, @username или числового ID"""
        reply = await m.get_reply_message()
        if reply and reply.sender_id:
            return reply.sender_id

        if raw_arg:
            try:
                clean_target = raw_arg.lstrip("@")
                if clean_target.lstrip("-").isdigit():
                    return int(clean_target)
                entity = await self.client.get_entity(raw_arg)
                return entity.id
            except Exception:
                return None
        return None

    def _build_main_keyboard(self, active_list: list, target_chat_id: int | None):
        buttons = []
        row = []
        is_all = "all" in active_list

        for key, (label, _) in FILTER_TYPES.items():
            enabled = is_all if key == "all" else (not is_all and key in active_list)
            status_icon = "✅" if enabled else "❌"
            row.append(
                {
                    "text": f"{status_icon} {label}",
                    "callback": self._inline_toggle_filter,
                    "args": (key, target_chat_id),
                }
            )
            if len(row) == 2:
                buttons.append(row)
                row = []

        if row:
            buttons.append(row)

        buttons.append(
            [
                {
                    "text": "🏷 Отображение имени",
                    "callback": self._inline_open_name_menu,
                    "args": (target_chat_id,),
                }
            ]
        )

        control_row = []
        if target_chat_id is not None:
            control_row.append(
                {
                    "text": "🔄 Сбросить на глобальный",
                    "callback": self._inline_reset_chat,
                    "args": (target_chat_id,),
                }
            )
        control_row.append({"text": "🗑 Закрыть", "action": "close"})
        buttons.append(control_row)
        return buttons

    def _build_name_keyboard(self, current_mode: str, target_chat_id: int | None):
        buttons = []
        for mode_key, label in NAME_MODES.items():
            icon = "✅" if current_mode == mode_key else "❌"
            buttons.append(
                [
                    {
                        "text": f"{icon} {label}",
                        "callback": self._inline_set_name_mode,
                        "args": (mode_key, target_chat_id),
                    }
                ]
            )

        buttons.append(
            [
                {
                    "text": "🔙 Назад",
                    "callback": self._inline_back_to_main,
                    "args": (target_chat_id,),
                }
            ]
        )
        return buttons

    def _get_main_menu_text(self, target_chat_id: int | None) -> tuple[str, list]:
        if target_chat_id is None:
            filters = list(self.config["active_filters"] or ["all"])
            name_mode = self.config["name_display"]
            text = self.strings["global_cfg_title"].format(
                name_mode=NAME_MODES.get(name_mode, name_mode)
            )
            return text, filters
        else:
            filters, name_mode, _, is_custom = self._get_effective_config(target_chat_id)
            mode_str = "индивидуальный (чат)" if is_custom else "глобальный (по умолчанию)"
            text = self.strings["chat_cfg_title"].format(
                mode=mode_str,
                name_mode=NAME_MODES.get(name_mode, name_mode),
            )
            return text, filters

    async def _inline_toggle_filter(self, call: InlineCall, key: str, target_chat_id: int | None):
        if target_chat_id is None:
            current = list(self.config["active_filters"] or ["all"])
        else:
            chat_cfg = self._get_chat_settings(target_chat_id)
            current = list(chat_cfg.get("active_filters", self.config["active_filters"] or ["all"]))

        if key == "all":
            current = ["all"]
        else:
            if "all" in current:
                current.remove("all")
            if key in current:
                current.remove(key)
            else:
                current.append(key)

            subtypes_count = len(FILTER_TYPES) - 1
            if not current or len(current) >= subtypes_count:
                current = ["all"]

        if target_chat_id is None:
            self.config["active_filters"] = current
        else:
            chat_cfg = self._get_chat_settings(target_chat_id)
            chat_cfg["active_filters"] = current
            self._save_chat_settings(target_chat_id, chat_cfg)

        text, filters = self._get_main_menu_text(target_chat_id)
        await call.edit(
            text=text,
            reply_markup=self._build_main_keyboard(filters, target_chat_id),
        )

    async def _inline_open_name_menu(self, call: InlineCall, target_chat_id: int | None):
        if target_chat_id is None:
            current_mode = self.config["name_display"]
            scope = "Глобально"
        else:
            _, current_mode, _, _ = self._get_effective_config(target_chat_id)
            scope = "Этот чат"

        await call.edit(
            text=self.strings["name_cfg_title"].format(scope=scope),
            reply_markup=self._build_name_keyboard(current_mode, target_chat_id),
        )

    async def _inline_set_name_mode(self, call: InlineCall, mode_key: str, target_chat_id: int | None):
        if target_chat_id is None:
            self.config["name_display"] = mode_key
            scope = "Глобально"
        else:
            chat_cfg = self._get_chat_settings(target_chat_id)
            chat_cfg["name_display"] = mode_key
            self._save_chat_settings(target_chat_id, chat_cfg)
            scope = "Этот чат"

        await call.edit(
            text=self.strings["name_cfg_title"].format(scope=scope),
            reply_markup=self._build_name_keyboard(mode_key, target_chat_id),
        )

    async def _inline_back_to_main(self, call: InlineCall, target_chat_id: int | None):
        text, filters = self._get_main_menu_text(target_chat_id)
        await call.edit(
            text=text,
            reply_markup=self._build_main_keyboard(filters, target_chat_id),
        )

    async def _inline_reset_chat(self, call: InlineCall, target_chat_id: int):
        chat_cfg = self._get_chat_settings(target_chat_id)
        chat_cfg.pop("active_filters", None)
        chat_cfg.pop("name_display", None)
        self._save_chat_settings(target_chat_id, chat_cfg)

        text, filters = self._get_main_menu_text(target_chat_id)
        await call.edit(
            text=text,
            reply_markup=self._build_main_keyboard(filters, target_chat_id),
        )

    @loader.command(ru_doc="Открыть инлайн-меню настроек топа для текущего чата")
    async def chatcfg(self, m: Message):
        """Open inline settings menu for current chat"""
        chat_id = utils.get_chat_id(m)
        text, filters = self._get_main_menu_text(chat_id)
        await self.inline.form(
            text=text,
            message=m,
            reply_markup=self._build_main_keyboard(filters, chat_id),
        )

    @loader.command(ru_doc="Открыть глобальное инлайн-меню настроек топа")
    async def topcfg(self, m: Message):
        """Open global inline settings menu"""
        text, filters = self._get_main_menu_text(None)
        await self.inline.form(
            text=text,
            message=m,
            reply_markup=self._build_main_keyboard(filters, None),
        )

    @loader.command(ru_doc="Добавить пользователя в чёрный список топа (реплай, username или ID, флаг -c для чата)")
    async def blockuser(self, m: Message):
        """Add user to top blocklist"""
        args = utils.get_args(m)
        is_local = False

        if args and args[-1].lower() in ("-c", "chat", "local"):
            is_local = True
            args.pop()

        raw_target = args[0] if args else None
        target_id = await self._resolve_target_user(m, raw_target)

        if not target_id:
            await utils.answer(m, self.strings["no_user"])
            return

        if is_local:
            chat_id = utils.get_chat_id(m)
            chat_cfg = self._get_chat_settings(chat_id)
            blocked = list(chat_cfg.get("blocked_users", []))
            if target_id in blocked:
                await utils.answer(m, self.strings["already_blocked"].format(uid=target_id) + " (в этом чате)")
                return
            blocked.append(target_id)
            chat_cfg["blocked_users"] = blocked
            self._save_chat_settings(chat_id, chat_cfg)
            await utils.answer(m, self.strings["user_blocked"].format(uid=target_id) + " (в этом чате)")
        else:
            blocked = list(self.config["blocked_users"] or [])
            if target_id in blocked:
                await utils.answer(m, self.strings["already_blocked"].format(uid=target_id))
                return
            blocked.append(target_id)
            self.config["blocked_users"] = blocked
            await utils.answer(m, self.strings["user_blocked"].format(uid=target_id))

    @loader.command(ru_doc="Убрать пользователя из чёрного списка топа (реплай, username, ID или all)")
    async def unblockuser(self, m: Message):
        """Remove user from top blocklist"""
        args = utils.get_args(m)
        is_local = False

        if args and args[-1].lower() in ("-c", "chat", "local"):
            is_local = True
            args.pop()

        raw_target = args[0] if args else None

        if raw_target and raw_target.lower() == "all":
            if is_local:
                chat_id = utils.get_chat_id(m)
                chat_cfg = self._get_chat_settings(chat_id)
                chat_cfg.pop("blocked_users", None)
                self._save_chat_settings(chat_id, chat_cfg)
                await utils.answer(m, self.strings["blocklist_cleared"] + " (для этого чата)")
            else:
                self.config["blocked_users"] = []
                await utils.answer(m, self.strings["blocklist_cleared"] + " (глобально)")
            return

        target_id = await self._resolve_target_user(m, raw_target)
        if not target_id:
            await utils.answer(m, self.strings["no_user"])
            return

        if is_local:
            chat_id = utils.get_chat_id(m)
            chat_cfg = self._get_chat_settings(chat_id)
            blocked = list(chat_cfg.get("blocked_users", []))
            if target_id not in blocked:
                await utils.answer(m, self.strings["not_blocked"].format(uid=target_id) + " (в этом чате)")
                return
            blocked.remove(target_id)
            if blocked:
                chat_cfg["blocked_users"] = blocked
            else:
                chat_cfg.pop("blocked_users", None)
            self._save_chat_settings(chat_id, chat_cfg)
            await utils.answer(m, self.strings["user_unblocked"].format(uid=target_id) + " (в этом чате)")
        else:
            chat_id = utils.get_chat_id(m)
            global_blocked = list(self.config["blocked_users"] or [])
            chat_cfg = self._get_chat_settings(chat_id)
            local_blocked = list(chat_cfg.get("blocked_users", []))

            removed = False
            if target_id in global_blocked:
                global_blocked.remove(target_id)
                self.config["blocked_users"] = global_blocked
                removed = True

            if target_id in local_blocked:
                local_blocked.remove(target_id)
                if local_blocked:
                    chat_cfg["blocked_users"] = local_blocked
                else:
                    chat_cfg.pop("blocked_users", None)
                self._save_chat_settings(chat_id, chat_cfg)
                removed = True

            if removed:
                await utils.answer(m, self.strings["user_unblocked"].format(uid=target_id))
            else:
                await utils.answer(m, self.strings["not_blocked"].format(uid=target_id))

    @loader.command(ru_doc="Посмотреть чёрный список топа")
    async def blocklist(self, m: Message):
        """Show blocked user IDs"""
        chat_id = utils.get_chat_id(m)
        global_blocked = self.config["blocked_users"] or []
        chat_blocked = self._get_chat_settings(chat_id).get("blocked_users", [])

        g_str = ", ".join(f"<code>{uid}</code>" for uid in global_blocked) or "пусто"
        c_str = ", ".join(f"<code>{uid}</code>" for uid in chat_blocked) or "пусто"

        await utils.answer(
            m,
            f"🚫 <b>Чёрный список топа:</b>\n"
            f"• <b>Глобальный:</b> {g_str}\n"
            f"• <b>В этом чате:</b> {c_str}",
        )

    async def _count_user_messages(
        self,
        peer,
        user_id: int,
        filter_keys: list,
        min_date: datetime | None = None,
    ) -> int:
        keys_to_query = ["all"] if "all" in filter_keys else filter_keys
        total = 0

        for key in keys_to_query:
            filter_cls = FILTER_TYPES.get(key, (None, InputMessagesFilterEmpty))[1]
            while True:
                try:
                    res = await self.client(
                        SearchRequest(
                            peer=peer,
                            q="",
                            filter=filter_cls(),
                            from_id=user_id,
                            limit=0,
                            min_date=min_date,
                            max_date=None,
                            offset_id=0,
                            add_offset=0,
                            max_id=0,
                            min_id=0,
                            hash=0,
                        )
                    )
                    total += res.count
                    break
                except FloodWaitError as e:
                    await asyncio.sleep(e.seconds + 1)
                except Exception:
                    break
        return total

    @loader.command(ru_doc="[12h|1d|7d|2w|1m|1y] — посмотреть топ в чате (без аргументов — за всё время)")
    async def top(self, m: Message):
        """[12h|1d|7d|2w|1m|1y] — view top in the chat (no args = all time)"""
        raw_arg = utils.get_args_raw(m).strip()
        min_date = None
        time_label = None

        if raw_arg:
            min_date, time_label = self._parse_time_filter(raw_arg)
            if min_date is None:
                await utils.answer(m, self.strings["bad_time"])
                return

        status_msg = await utils.answer(m, self.strings["loading"])
        client = self.client

        if isinstance(m.peer_id, PeerUser):
            chat_type = "private"
            chat_id = m.peer_id.user_id
        elif isinstance(m.peer_id, (PeerChat, PeerChannel)):
            chat_type = "chat"
            chat_id = utils.get_chat_id(m)
        else:
            await utils.answer(status_msg, "Unsupported chat type.")
            return

        eff_filters, eff_name_mode, blocked_ids, _ = self._get_effective_config(chat_id)
        badge_parts = []
        if "all" not in eff_filters:
            badge_parts.append(", ".join(eff_filters))
        if time_label:
            badge_parts.append(f"за {time_label}")
        filter_badge = f" [{'; '.join(badge_parts)}]" if badge_parts else ""

        top_limit = self.config["top_limit"]

        if chat_type == "chat":
            users = await client.get_participants(chat_id)
            users_dict = {
                user.id: self._format_user_names(user, eff_name_mode)
                for user in users
                if user.id not in blocked_ids and not user.bot
            }
            message_count = defaultdict(int)
            total_users = len(users_dict)

            for idx, user_id in enumerate(users_dict, 1):
                cnt = await self._count_user_messages(chat_id, user_id, eff_filters, min_date)
                if cnt > 0:
                    message_count[user_id] = cnt
                if total_users > 25 and idx % 20 == 0:
                    try:
                        await utils.answer(
                            status_msg,
                            self.strings["loading_progress"].format(done=idx, total=total_users),
                        )
                    except Exception:
                        pass

            sorted_message_count = sorted(
                message_count.items(), key=lambda item: item[1], reverse=True
            )
            top_users = sorted_message_count[:top_limit]

            caption_names = [users_dict[uid][0] for uid, _ in top_users]
            chart_names = [users_dict[uid][1] for uid, _ in top_users]
            counts = [count for _, count in top_users]

            chat_title = utils.escape_html(getattr(m.chat, "title", "Chat"))
            caption = f"{self.strings['topchat']} <b>{chat_title}{filter_badge}:</b>\n"
            caption += "\n".join(
                [
                    f"{i + 1}. {utils.escape_html(user)} - {count}"
                    for i, (user, count) in enumerate(zip(caption_names, counts))
                ]
            )

            await self._send_chart(status_msg, chart_names, counts, caption, filter_badge, eff_name_mode)

        else:
            me = await client.get_me()
            target = await client.get_entity(chat_id)
            participants = [p for p in (me, target) if p.id not in blocked_ids]

            message_counts = []
            for p in participants:
                cnt = await self._count_user_messages(chat_id, p.id, eff_filters, min_date)
                cap_name, ch_name = self._format_user_names(p, eff_name_mode)
                message_counts.append((cap_name, ch_name, cnt))

            sorted_message_counts = sorted(
                message_counts, key=lambda item: item[2], reverse=True
            )
            caption_names = [item[0] for item in sorted_message_counts]
            chart_names = [item[1] for item in sorted_message_counts]
            counts = [item[2] for item in sorted_message_counts]

            target_display = utils.escape_html(self._format_user_names(target, eff_name_mode)[0])
            caption = f"{self.strings['private_chat']} <b>{target_display}{filter_badge}:</b>\n"
            caption += "\n".join(
                [
                    f'"{utils.escape_html(user)}" - {count}'
                    for user, count in zip(caption_names, counts)
                ]
            )

            await self._send_chart(status_msg, chart_names, counts, caption, filter_badge, eff_name_mode)

    async def _send_chart(
        self,
        m: Message,
        chart_names: list,
        counts: list,
        caption: str,
        filter_badge: str,
        name_mode: str,
    ):
        if not chart_names:
            await utils.answer(m, caption + "\n<i>Нет данных для отображения</i>")
            return

        supported_chars = self._get_supported_chars()
        safe_labels = []
        for raw_label in chart_names:
            lines = raw_label.split("\n")
            cleaned_lines = []
            for line in lines:
                clean = self._sanitize_chart_line(line, supported_chars)
                if len(clean) > 22:
                    clean = clean[:19] + "..."
                if clean:
                    cleaned_lines.append(clean)
            safe_labels.append("\n".join(cleaned_lines) if cleaned_lines else "Unknown")

        fig = None
        buf = io.BytesIO()
        try:
            row_height = 0.65 if name_mode == "both" else 0.45
            fig, ax = plt.subplots(figsize=(10, max(4, len(safe_labels) * row_height)))

            colors = self._generate_gradient("#8A2BE2", "#4B0082", len(safe_labels))
            y_pos = np.arange(len(safe_labels))
            bars = ax.barh(
                y_pos,
                counts,
                height=0.68,
                color=colors,
                edgecolor="black",
                linewidth=0.5,
                alpha=0.85,
            )
            ax.set_yticks(y_pos)
            ax.set_yticklabels(safe_labels)

            for bar in bars:
                bar.set_hatch("///")

            ax.tick_params(axis="y", labelsize=9 if name_mode == "both" else 10)
            ax.set_xlabel(self.strings["msgcount"], fontsize=12, color="white")
            ax.set_title(self.strings["top"] + filter_badge, fontsize=14, color="white", pad=20)
            ax.invert_yaxis()

            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.spines["left"].set_color("#8A2BE2")
            ax.spines["bottom"].set_color("#8A2BE2")
            ax.grid(True, linestyle="--", alpha=0.6, color="gray")

            max_count = max(counts) if counts else 1
            offset = max(max_count * 0.015, 0.5)
            ax.set_xlim(0, max_count * 1.12)

            for i, bar in enumerate(bars):
                if i < 3:
                    bar.set_color("#FFD700")
                    ax.text(
                        bar.get_width() + offset,
                        bar.get_y() + bar.get_height() / 2,
                        f"#{i + 1}",
                        va="center",
                        ha="left",
                        color="#FFD700",
                        fontsize=12,
                        fontweight="bold",
                    )

            with warnings.catch_warnings():
                warnings.filterwarnings("ignore")
                fig.savefig(buf, format="png", bbox_inches="tight", dpi=100)

            buf.seek(0)
            buf.name = "top.png"
            await utils.answer_file(m, buf, caption, force_document=False)

        finally:
            if fig is not None:
                fig.clear()
                plt.close(fig)
            buf.close()
            gc.collect()

    def _generate_gradient(self, start_color: str, end_color: str, n: int):
        if n <= 1:
            return [start_color]
        cmap = LinearSegmentedColormap.from_list(
            "custom_gradient", [start_color, end_color], N=max(n, 2)
        )
        return [cmap(i) for i in np.linspace(0, 1, n)]
