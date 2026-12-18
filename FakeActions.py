# License: MIT - You can modify this file but must keep author credit
# meta developer: @Scp079Modules
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/FakeActions.jpeg
# scope: hikka_min 1.6.2
__version__ = (1, 0, 0)

import asyncio
import random
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Set, Tuple

from telethon import events
from telethon.errors import FloodWaitError, RPCError
from telethon.tl import functions, types
from telethon.tl.types import Message

from .. import loader, utils

ACTION_REFRESH_INTERVAL = 4.5


def _build_action_factory() -> Dict[str, Tuple[str, Callable[[int], types.TypeSendMessageAction]]]:
    """Map action keys to (human label, factory(progress) -> SendMessageAction)."""
    return {
        "typing": ("⌨️ typing", lambda _: types.SendMessageTypingAction()),
        "voice": ("🎙️ record-voice", lambda _: types.SendMessageRecordAudioAction()),
        "audio": ("🎵 upload-audio", lambda p: types.SendMessageUploadAudioAction(progress=p)),
        "video": ("🎬 upload-video", lambda p: types.SendMessageUploadVideoAction(progress=p)),
        "rvideo": ("📹 record-video", lambda _: types.SendMessageRecordVideoAction()),
        "round": ("⚪ upload-round", lambda p: types.SendMessageUploadRoundAction(progress=p)),
        "rround": ("🔴 record-round", lambda _: types.SendMessageRecordRoundAction()),
        "photo": ("🖼️ upload-photo", lambda p: types.SendMessageUploadPhotoAction(progress=p)),
        "doc": ("📄 upload-doc", lambda p: types.SendMessageUploadDocumentAction(progress=p)),
        "sticker": ("🎭 choose-sticker", lambda _: types.SendMessageChooseStickerAction()),
        "game": ("🎮 playing-game", lambda _: types.SendMessageGamePlayAction()),
        "geo": ("📍 choose-geo", lambda _: types.SendMessageGeoLocationAction()),
        "contact": ("👤 choose-contact", lambda _: types.SendMessageChooseContactAction()),
    }


ACTIONS = _build_action_factory()
UPLOAD_ACTIONS = ("doc", "video", "photo", "audio", "round")
CHAOS_POOL = ("typing", "voice", "sticker", "rround", "game", "photo", "doc")


@dataclass
class ActiveTask:
    task: asyncio.Task
    label: str
    chat_title: str
    end_time: Optional[float]
    top_msg_id: Optional[int]


@loader.tds
class FakeActionsMod(loader.Module):
    """Имитация действий в Telegram."""

    strings = {
        "name": "FakeActions",
        "cfg_default_time": "Default duration in seconds when time is not specified",
        "cfg_max_time": "Max allowed duration in seconds (0 = unlimited)",
        "cfg_max_scrn": "Max screenshot notifications per .scrn call",
        "cfg_scrn_delay": "Delay between screenshot notifications in seconds",
        "cfg_chaos_step": "Interval between action switches in .fachaos (seconds)",
        "unknown_action": (
            "❌ Unknown action <code>{action}</code>.\n"
            "Available: <code>{available}</code>"
        ),
        "invalid_time": "❌ Invalid duration. Use a non-negative integer (seconds), e.g. <code>30</code> or <code>0</code> for infinite.",
        "fa_usage": (
            "🎭 <b>FakeActions</b>\n\n"
            "• <code>{prefix}fa &lt;action&gt; [sec]</code> — start action (0 = infinite)\n"
            "• <code>{prefix}fachaos [sec]</code> — cycle random actions\n"
            "• <code>{prefix}faupload [type] [sec]</code> — fake upload 0%→100%\n"
            "• <code>{prefix}famirror</code> — mirror peer's actions in this chat\n"
            "• <code>{prefix}fastop [all]</code> — stop active action(s)\n"
            "• <code>{prefix}falist</code> — list running actions\n"
            "• <code>{prefix}scrn [count]</code> — screenshot alert (PM only)\n\n"
            "<b>Actions:</b> <code>{available}</code>"
        ),
        "stopped_chat": "🛑 Stopped fake action in this chat.",
        "stopped_all": "🛑 Stopped {count} active fake action(s).",
        "nothing_to_stop": "ℹ️ No active fake actions to stop.",
        "list_empty": "ℹ️ No active fake actions right now.",
        "list_header": "🎭 <b>Active FakeActions ({count}):</b>\n\n",
        "list_row": "• <b>{chat}</b> — {label} ({left})",
        "left_inf": "∞",
        "left_sec": "{sec}s left",
        "mirror_on": "🪞 Mirror mode <b>enabled</b> for this chat.",
        "mirror_off": "🪞 Mirror mode <b>disabled</b> for this chat.",
        "scrn_pm_only": "❌ <code>.scrn</code> works only in private chats (PM).",
        "scrn_bad_count": "❌ Invalid count. Specify a number from 1 to {max_scrn}.",
    }

    strings_ru = {
        "cfg_default_time": "Длительность по умолчанию в секундах, если время не указано",
        "cfg_max_time": "Максимальная длительность в секундах (0 = без лимита)",
        "cfg_max_scrn": "Максимум уведомлений о скриншоте за один вызов .scrn",
        "cfg_scrn_delay": "Задержка между уведомлениями о скриншоте (в секундах)",
        "cfg_chaos_step": "Интервал смены статуса в .fachaos (в секундах)",
        "unknown_action": (
            "❌ Неизвестное действие <code>{action}</code>.\n"
            "Доступные: <code>{available}</code>"
        ),
        "invalid_time": "❌ Некорректное время. Укажи целое число >= 0 (в секундах), например <code>30</code> или <code>0</code> для бесконечного режима.",
        "fa_usage": (
            "🎭 <b>FakeActions</b>\n\n"
            "• <code>{prefix}fa &lt;действие&gt; [сек]</code> — запустить статус (0 = бесконечно)\n"
            "• <code>{prefix}fachaos [сек]</code> — режим хаоса (смена статусов)\n"
            "• <code>{prefix}faupload [тип] [сек]</code> — фейк-загрузка 0%→100%\n"
            "• <code>{prefix}famirror</code> — зеркалить статусы собеседника в этом чате\n"
            "• <code>{prefix}fastop [all]</code> — остановить статус(ы)\n"
            "• <code>{prefix}falist</code> — список активных статусов\n"
            "• <code>{prefix}scrn [кол-во]</code> — уведомление о скриншоте (только ЛС)\n\n"
            "<b>Действия:</b> <code>{available}</code>"
        ),
        "stopped_chat": "🛑 Фейк-статус в этом чате остановлен.",
        "stopped_all": "🛑 Остановлено активных статусов: {count}.",
        "nothing_to_stop": "ℹ️ Активных фейк-статусов сейчас нет.",
        "list_empty": "ℹ️ Сейчас нет запущенных фейк-статусов.",
        "list_header": "🎭 <b>Активные FakeActions ({count}):</b>\n\n",
        "list_row": "• <b>{chat}</b> — {label} ({left})",
        "left_inf": "∞",
        "left_sec": "осталось {sec}с",
        "mirror_on": "🪞 Режим зеркала <b>включён</b> для этого чата.",
        "mirror_off": "🪞 Режим зеркала <b>выключен</b> для этого чата.",
        "scrn_pm_only": "❌ <code>.scrn</code> работает только в личных сообщениях (ЛС).",
        "scrn_bad_count": "❌ Некорректное количество. Укажи число от 1 до {max_scrn}.",
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "default_time",
                30,
                doc=lambda: self.strings("cfg_default_time"),
                validator=loader.validators.Integer(minimum=5, maximum=3600),
            ),
            loader.ConfigValue(
                "max_time",
                3600,
                doc=lambda: self.strings("cfg_max_time"),
                validator=loader.validators.Integer(minimum=0, maximum=86400),
            ),
            loader.ConfigValue(
                "max_scrn",
                5,
                doc=lambda: self.strings("cfg_max_scrn"),
                validator=loader.validators.Integer(minimum=1, maximum=20),
            ),
            loader.ConfigValue(
                "scrn_delay",
                1.0,
                doc=lambda: self.strings("cfg_scrn_delay"),
                validator=loader.validators.Float(minimum=0.3, maximum=10.0),
            ),
            loader.ConfigValue(
                "chaos_step",
                3.5,
                doc=lambda: self.strings("cfg_chaos_step"),
                validator=loader.validators.Float(minimum=1.5, maximum=10.0),
            ),
        )
        self._tasks: Dict[int, ActiveTask] = {}
        self._mirror_chats: Set[int] = set()
        self._mirror_cooldown: Dict[int, float] = {}
        self._owner_id: Optional[int] = None
        self._raw_handler_added = False

    async def client_ready(self, client, db):
        self._client = client
        self._owner_id = (await client.get_me()).id
        saved_mirrors = self.get("mirror_chats", [])
        if isinstance(saved_mirrors, list):
            self._mirror_chats = {int(c) for c in saved_mirrors}

        if not self._raw_handler_added:
            self._client.add_event_handler(self._on_raw_typing, events.Raw())
            self._raw_handler_added = True

    async def on_unload(self):
        if self._raw_handler_added:
            self._client.remove_event_handler(self._on_raw_typing, events.Raw())
            self._raw_handler_added = False

        for chat_id in list(self._tasks.keys()):
            await self._stop_chat(chat_id)

    # --- Helpers ---

    @staticmethod
    def _extract_top_msg_id(message: Message) -> Optional[int]:
        reply_to = getattr(message, "reply_to", None)
        if reply_to and getattr(reply_to, "forum_topic", False):
            return getattr(reply_to, "reply_to_top_id", None) or getattr(
                reply_to, "reply_to_msg_id", None
            )
        return None

    async def _get_chat_title(self, message: Message) -> str:
        try:
            chat = await message.get_chat()
            title = (
                getattr(chat, "title", None)
                or getattr(chat, "first_name", None)
                or str(message.chat_id)
            )
            return utils.escape_html(title)
        except Exception:
            return str(message.chat_id)

    def _parse_duration(self, raw: Optional[str]) -> Optional[int]:
        if raw is None:
            return self.config["default_time"]
        if not raw.isdigit():
            return None
        val = int(raw)
        max_time = self.config["max_time"]
        if val > 0 and max_time > 0:
            val = min(val, max_time)
        return val

    async def _send_action(
        self,
        chat_id: int,
        action: types.TypeSendMessageAction,
        top_msg_id: Optional[int] = None,
    ) -> bool:
        try:
            await self._client(
                functions.messages.SetTypingRequest(
                    peer=chat_id,
                    action=action,
                    top_msg_id=top_msg_id,
                )
            )
            return True
        except FloodWaitError as e:
            await asyncio.sleep(e.seconds + 1)
            return True
        except RPCError:
            return False

    async def _stop_chat(self, chat_id: int) -> bool:
        entry = self._tasks.pop(chat_id, None)
        if not entry:
            return False
        entry.task.cancel()
        try:
            await entry.task
        except asyncio.CancelledError:
            pass
        await self._send_action(chat_id, types.SendMessageCancelAction(), entry.top_msg_id)
        return True

    async def _launch_task(
        self,
        message: Message,
        label: str,
        duration: int,
        coro,
    ):
        chat_id = message.chat_id
        top_msg_id = self._extract_top_msg_id(message)
        chat_title = await self._get_chat_title(message)

        await self._stop_chat(chat_id)

        end_time = (time.monotonic() + duration) if duration > 0 else None
        task = asyncio.create_task(coro)
        self._tasks[chat_id] = ActiveTask(
            task=task,
            label=label,
            chat_title=chat_title,
            end_time=end_time,
            top_msg_id=top_msg_id,
        )

        def _cleanup(t: asyncio.Task):
            current = self._tasks.get(chat_id)
            if current and current.task is t:
                self._tasks.pop(chat_id, None)

        task.add_done_callback(_cleanup)

    # --- Worker coroutines ---

    async def _action_loop(
        self,
        chat_id: int,
        action_key: str,
        duration: int,
        top_msg_id: Optional[int],
    ):
        _, factory = ACTIONS[action_key]
        end_time = (time.monotonic() + duration) if duration > 0 else None
        try:
            while True:
                if end_time is not None and time.monotonic() >= end_time:
                    break
                ok = await self._send_action(chat_id, factory(0), top_msg_id)
                if not ok:
                    break
                sleep_for = ACTION_REFRESH_INTERVAL
                if end_time is not None:
                    sleep_for = min(sleep_for, max(0.1, end_time - time.monotonic()))
                await asyncio.sleep(sleep_for)
        finally:
            await self._send_action(chat_id, types.SendMessageCancelAction(), top_msg_id)

    async def _chaos_loop(
        self,
        chat_id: int,
        duration: int,
        top_msg_id: Optional[int],
    ):
        end_time = (time.monotonic() + duration) if duration > 0 else None
        step = self.config["chaos_step"]
        last_key = ""
        try:
            while True:
                if end_time is not None and time.monotonic() >= end_time:
                    break
                choices = [k for k in CHAOS_POOL if k != last_key]
                last_key = random.choice(choices)
                _, factory = ACTIONS[last_key]
                ok = await self._send_action(chat_id, factory(random.randint(10, 90)), top_msg_id)
                if not ok:
                    break
                sleep_for = step
                if end_time is not None:
                    sleep_for = min(sleep_for, max(0.1, end_time - time.monotonic()))
                await asyncio.sleep(sleep_for)
        finally:
            await self._send_action(chat_id, types.SendMessageCancelAction(), top_msg_id)

    async def _upload_loop(
        self,
        chat_id: int,
        action_key: str,
        duration: int,
        top_msg_id: Optional[int],
    ):
        _, factory = ACTIONS[action_key]
        total = max(duration, 5)
        start = time.monotonic()
        try:
            while True:
                elapsed = time.monotonic() - start
                if elapsed >= total:
                    break
                progress = min(99, int((elapsed / total) * 100))
                ok = await self._send_action(chat_id, factory(progress), top_msg_id)
                if not ok:
                    break
                await asyncio.sleep(min(2.0, max(0.2, total - elapsed)))
        finally:
            await self._send_action(chat_id, types.SendMessageCancelAction(), top_msg_id)

    # --- Mirror listener ---

    async def _on_raw_typing(self, update):
        if not self._mirror_chats:
            return

        chat_id: Optional[int] = None
        user_id: Optional[int] = None
        action: Optional[types.TypeSendMessageAction] = None
        top_msg_id: Optional[int] = None

        if isinstance(update, types.UpdateUserTyping):
            chat_id = update.user_id
            user_id = update.user_id
            action = update.action
        elif isinstance(update, types.UpdateChatUserTyping):
            chat_id = -update.chat_id
            user_id = getattr(update.from_id, "user_id", None)
            action = update.action
        elif isinstance(update, types.UpdateChannelUserTyping):
            chat_id = int(f"-100{update.channel_id}")
            user_id = getattr(update.from_id, "user_id", None)
            action = update.action
            top_msg_id = getattr(update, "top_msg_id", None)
        else:
            return

        if chat_id not in self._mirror_chats:
            return
        if user_id == self._owner_id or action is None:
            return
        if isinstance(action, types.SendMessageCancelAction):
            return

        now = time.monotonic()
        if now - self._mirror_cooldown.get(chat_id, 0.0) < 3.0:
            return
        self._mirror_cooldown[chat_id] = now

        await self._send_action(chat_id, action, top_msg_id)

    # --- Commands ---

    @loader.command(ru_doc="<действие> [секунды] — запустить имитацию действия (0 = бесконечно)")
    async def fa(self, message: Message):
        """<action> [seconds] — start fake action (0 = infinite)"""
        args = utils.get_args(message)
        available = ", ".join(ACTIONS.keys())

        if not args:
            await utils.answer(
                message,
                self.strings("fa_usage").format(
                    prefix=self.get_prefix(),
                    available=available,
                ),
            )
            return

        action_key = args[0].lower()
        if action_key not in ACTIONS:
            await utils.answer(
                message,
                self.strings("unknown_action").format(
                    action=utils.escape_html(action_key),
                    available=available,
                ),
            )
            return

        duration = self._parse_duration(args[1] if len(args) > 1 else None)
        if duration is None:
            await utils.answer(message, self.strings("invalid_time"))
            return

        label = ACTIONS[action_key][0]
        top_msg_id = self._extract_top_msg_id(message)
        await message.delete()
        await self._launch_task(
            message,
            label=label,
            duration=duration,
            coro=self._action_loop(message.chat_id, action_key, duration, top_msg_id),
        )

    @loader.command(ru_doc="[секунды] — режим хаоса (случайная смена статусов)")
    async def fachaos(self, message: Message):
        """[seconds] — chaos mode (cycles random actions)"""
        args = utils.get_args(message)
        duration = self._parse_duration(args[0] if args else None)
        if duration is None:
            await utils.answer(message, self.strings("invalid_time"))
            return

        top_msg_id = self._extract_top_msg_id(message)
        await message.delete()
        await self._launch_task(
            message,
            label="🌀 chaos",
            duration=duration,
            coro=self._chaos_loop(message.chat_id, duration, top_msg_id),
        )

    @loader.command(ru_doc="[doc|video|photo|audio|round] [секунды] — имитация загрузки 0%→100%")
    async def faupload(self, message: Message):
        """[doc|video|photo|audio|round] [seconds] — fake upload progress 0%→100%"""
        args = utils.get_args(message)
        action_key = "doc"
        time_arg: Optional[str] = None

        if args:
            if args[0].lower() in UPLOAD_ACTIONS:
                action_key = args[0].lower()
                time_arg = args[1] if len(args) > 1 else None
            else:
                time_arg = args[0]

        duration = self._parse_duration(time_arg)
        if duration is None or duration == 0:
            duration = self.config["default_time"]

        label = f"{ACTIONS[action_key][0]} (0%→100%)"
        top_msg_id = self._extract_top_msg_id(message)
        await message.delete()
        await self._launch_task(
            message,
            label=label,
            duration=duration,
            coro=self._upload_loop(message.chat_id, action_key, duration, top_msg_id),
        )

    @loader.command(ru_doc="[all] — остановить фейк-статус в текущем чате или во всех")
    async def fastop(self, message: Message):
        """[all] — stop fake action in current chat or everywhere"""
        args = utils.get_args_raw(message).strip().lower()
        if args == "all":
            count = len(self._tasks)
            if not count:
                await utils.answer(message, self.strings("nothing_to_stop"))
                return
            for chat_id in list(self._tasks.keys()):
                await self._stop_chat(chat_id)
            await utils.answer(message, self.strings("stopped_all").format(count=count))
            return

        stopped = await self._stop_chat(message.chat_id)
        if stopped:
            await utils.answer(message, self.strings("stopped_chat"))
        else:
            await utils.answer(message, self.strings("nothing_to_stop"))

    @loader.command(ru_doc="Показать список всех активных фейк-статусов")
    async def falist(self, message: Message):
        """List all currently running fake actions"""
        if not self._tasks:
            await utils.answer(message, self.strings("list_empty"))
            return

        now = time.monotonic()
        rows = []
        for entry in self._tasks.values():
            if entry.end_time is None:
                left = self.strings("left_inf")
            else:
                sec = max(0, int(entry.end_time - now))
                left = self.strings("left_sec").format(sec=sec)
            rows.append(
                self.strings("list_row").format(
                    chat=entry.chat_title,
                    label=entry.label,
                    left=left,
                )
            )

        text = self.strings("list_header").format(count=len(rows)) + "\n".join(rows)
        await utils.answer(message, text)

    @loader.command(ru_doc="Включить/выключить зеркалирование статусов в текущем чате")
    async def famirror(self, message: Message):
        """Toggle mirroring peer's typing/recording actions in this chat"""
        chat_id = message.chat_id
        if chat_id in self._mirror_chats:
            self._mirror_chats.remove(chat_id)
            self.set("mirror_chats", list(self._mirror_chats))
            await utils.answer(message, self.strings("mirror_off"))
        else:
            self._mirror_chats.add(chat_id)
            self.set("mirror_chats", list(self._mirror_chats))
            await utils.answer(message, self.strings("mirror_on"))

    @loader.command(ru_doc="[кол-во] — отправить уведомление о скриншоте (только ЛС)")
    async def scrn(self, message: Message):
        """[count] — send screenshot notification (PM only)"""
        if not message.is_private:
            await utils.answer(message, self.strings("scrn_pm_only"))
            return

        args = utils.get_args(message)
        max_scrn = self.config["max_scrn"]
        count = 1
        if args:
            if not args[0].isdigit():
                await utils.answer(
                    message,
                    self.strings("scrn_bad_count").format(max_scrn=max_scrn),
                )
                return
            count = int(args[0])
            if not (1 <= count <= max_scrn):
                await utils.answer(
                    message,
                    self.strings("scrn_bad_count").format(max_scrn=max_scrn),
                )
                return

        reply = await message.get_reply_message()
        reply_msg_id = reply.id if reply else message.id
        peer = await self._client.get_input_entity(message.chat_id)
        delay = self.config["scrn_delay"]

        await message.delete()

        for i in range(count):
            try:
                await self._client(
                    functions.messages.SendScreenshotNotificationRequest(
                        peer=peer,
                        reply_to=types.InputReplyToMessage(reply_to_msg_id=reply_msg_id),
                    )
                )
            except FloodWaitError as e:
                await asyncio.sleep(e.seconds + 1)
            except RPCError:
                break

            if i + 1 < count:
                await asyncio.sleep(delay)
