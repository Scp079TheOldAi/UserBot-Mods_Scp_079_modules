# meta developer: @Scp079TheOldAi
# scope: hikka_min 1.6.2

import random
from typing import Any, Dict, List, Optional, Tuple

from hikkatl.types import Message

from .. import loader, utils


@loader.tds
class DabstepModule(loader.Module):
    """Appends «Дабстеп» (or custom words) to the end of your outgoing messages"""

    strings = {
        "name": "Dabstep",
        "status_on": "✅ <b>Dabstep enabled</b> in this chat (chance: <code>{}%</code>)",
        "status_off": "🛑 <b>Dabstep disabled</b> in this chat",
        "chance_set_on": "✅ Chance in this chat set to <code>{}%</code> (module is <b>enabled</b>)",
        "chance_set_off": (
            "✅ Chance in this chat set to <code>{}%</code>\n"
            "ℹ️ <i>Module is currently disabled in this chat — use "
            "<code>{}dabstep</code> to enable it.</i>"
        ),
        "invalid_chance": "⚠️ Please specify a number from <code>1</code> to <code>100</code>.",
        "status_info": (
            "🎛 <b>Dabstep status</b>\n\n"
            "• <b>This chat:</b> {state}\n"
            "• <b>Chance:</b> <code>{chance}%</code>\n"
            "• <b>Global mode:</b> {global_state}\n"
            "• <b>Words:</b> {words}\n"
            "• <b>Active chats:</b> <code>{active_count}</code>"
        ),
        "state_on": "✅ enabled",
        "state_off": "🛑 disabled",
        "state_on_global": "✅ enabled (global)",
        "help": (
            "📚 <b>Dabstep commands:</b>\n"
            "• <code>{prefix}dabstep</code> — toggle in current chat\n"
            "• <code>{prefix}dabstep &lt;1-100&gt;</code> — set chance in current chat\n"
            "• <code>{prefix}dabstep status</code> — show status &amp; settings\n"
            "• <code>{prefix}config Dabstep</code> — change words, default chance &amp; global mode"
        ),
        "_cfg_default_chance": "Default trigger chance (1-100%) for newly enabled chats and global mode",
        "_cfg_words": "Word(s) appended to messages (picked randomly if multiple)",
        "_cfg_global_enabled": "Enable in all chats by default (can still be disabled per chat)",
        "_cfg_ignore_bot_commands": "Ignore messages starting with / (bot commands)",
    }

    strings_ru = {
        "name": "Dabstep",
        "status_on": "✅ <b>Дабстеп включён</b> в этом чате (шанс: <code>{}%</code>)",
        "status_off": "🛑 <b>Дабстеп выключен</b> в этом чате",
        "chance_set_on": "✅ Шанс в этом чате установлен на <code>{}%</code> (модуль <b>включён</b>)",
        "chance_set_off": (
            "✅ Шанс в этом чате установлен на <code>{}%</code>\n"
            "ℹ️ <i>Сейчас модуль в этом чате выключен — включи командой "
            "<code>{}дабстеп</code>.</i>"
        ),
        "invalid_chance": "⚠️ Укажи число от <code>1</code> до <code>100</code>.",
        "status_info": (
            "🎛 <b>Статус модуля Дабстеп</b>\n\n"
            "• <b>Текущий чат:</b> {state}\n"
            "• <b>Шанс:</b> <code>{chance}%</code>\n"
            "• <b>Глобальный режим:</b> {global_state}\n"
            "• <b>Слова:</b> {words}\n"
            "• <b>Активных чатов:</b> <code>{active_count}</code>"
        ),
        "state_on": "✅ включён",
        "state_off": "🛑 выключен",
        "state_on_global": "✅ включён (глобально)",
        "help": (
            "📚 <b>Команды модуля Дабстеп:</b>\n"
            "• <code>{prefix}дабстеп</code> — вкл/выкл в текущем чате\n"
            "• <code>{prefix}дабстеп &lt;1-100&gt;</code> — задать шанс в текущем чате\n"
            "• <code>{prefix}дабстеп статус</code> — показать статус и настройки\n"
            "• <code>{prefix}config Dabstep</code> — настроить слова, шанс по умолчанию и глобальный режим"
        ),
        "_cfg_default_chance": "Шанс срабатывания по умолчанию (1-100%) для новых чатов и глобального режима",
        "_cfg_words": "Слово или список слов для добавления в конец сообщения (выбирается случайно)",
        "_cfg_global_enabled": "Включить во всех чатах по умолчанию (можно отдельно выключать в конкретных чатах)",
        "_cfg_ignore_bot_commands": "Игнорировать команды ботов, начинающиеся с /",
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "default_chance",
                50,
                lambda: self.strings("_cfg_default_chance"),
                validator=loader.validators.Integer(minimum=1, maximum=100),
            ),
            loader.ConfigValue(
                "words",
                ["Дабстеп"],
                lambda: self.strings("_cfg_words"),
                validator=loader.validators.Series(
                    validator=loader.validators.String()
                ),
            ),
            loader.ConfigValue(
                "global_enabled",
                False,
                lambda: self.strings("_cfg_global_enabled"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "ignore_bot_commands",
                True,
                lambda: self.strings("_cfg_ignore_bot_commands"),
                validator=loader.validators.Boolean(),
            ),
        )
        # Ключи всегда строки (JSON в БД Hikka сериализует ключи словарей в str)
        self._settings: Dict[str, Dict[str, Any]] = {}

    async def client_ready(self):
        """Загружаем сохранённые настройки и мигрируем старые int-ключи в str."""
        raw = self.get("chat_settings", {})
        cleaned: Dict[str, Dict[str, Any]] = {}
        if isinstance(raw, dict):
            for k, v in raw.items():
                if not isinstance(v, dict):
                    continue
                chat_key = str(k)
                chance = v.get("chance", self.config["default_chance"])
                try:
                    chance = max(1, min(100, int(chance)))
                except (TypeError, ValueError):
                    chance = self.config["default_chance"]
                cleaned[chat_key] = {
                    "enabled": bool(v.get("enabled", False)),
                    "chance": chance,
                }
        self._settings = cleaned
        if cleaned != raw:
            self._save_settings()

    def _save_settings(self):
        self.set("chat_settings", self._settings)

    def _chat_key(self, message: Message) -> str:
        return str(utils.get_chat_id(message))

    def _get_effective_state(self, chat_key: str) -> Tuple[bool, int, bool]:
        """Возвращает (enabled, chance, is_via_global)."""
        entry = self._settings.get(chat_key)
        if entry is not None:
            return bool(entry["enabled"]), int(entry["chance"]), False
        if self.config["global_enabled"]:
            return True, int(self.config["default_chance"]), True
        return False, int(self.config["default_chance"]), False

    def _get_words(self) -> List[str]:
        raw = self.config["words"]
        if isinstance(raw, str):
            words = [raw.strip()] if raw.strip() else []
        elif isinstance(raw, (list, tuple, set)):
            words = [str(w).strip() for w in raw if str(w).strip()]
        else:
            words = []
        return words or ["Дабстеп"]

    def _is_command_message(self, raw_text: str) -> bool:
        """Отличает реальные команды юзербота и ботов от обычных сообщений вроде «...» или «.да»."""
        stripped = raw_text.lstrip()
        if not stripped:
            return False

        # Команды Telegram-ботов (/start, /help@bot)
        if (
            self.config["ignore_bot_commands"]
            and stripped.startswith("/")
            and len(stripped) > 1
            and stripped[1].isalnum()
        ):
            return True

        prefix = self.get_prefix()
        if not prefix or not stripped.startswith(prefix):
            return False

        after = stripped[len(prefix) :]
        if not after or after[0].isspace():
            return False
        # Многоточие «...» или повторяющийся символ префикса — не команда
        if after[0] == prefix[0]:
            return False

        cmd_token = after.split(maxsplit=1)[0].lower()
        allmodules = getattr(self, "allmodules", None)
        commands = getattr(allmodules, "commands", None)
        if isinstance(commands, dict) and commands:
            if cmd_token in commands:
                return True
            aliases = getattr(allmodules, "aliases", None)
            if isinstance(aliases, dict) and cmd_token in aliases:
                return True
            return False

        # Безопасный fallback, если список команд недоступен
        return after[0].isalnum()

    async def _set_chance(self, message: Message, raw_value: str):
        try:
            chance = int(raw_value.strip())
            if not 1 <= chance <= 100:
                raise ValueError
        except ValueError:
            await utils.answer(message, self.strings("invalid_chance"))
            return

        chat_key = self._chat_key(message)
        if chat_key not in self._settings:
            # Новый чат: сразу включаем с заданным шансом
            self._settings[chat_key] = {"enabled": True, "chance": chance}
        else:
            self._settings[chat_key]["chance"] = chance

        self._save_settings()
        if self._settings[chat_key]["enabled"]:
            await utils.answer(message, self.strings("chance_set_on").format(chance))
        else:
            await utils.answer(
                message,
                self.strings("chance_set_off").format(chance, self.get_prefix()),
            )

    @loader.command(
        ru_doc="[1-100 | статус | хелп] — вкл/выкл, задать шанс или посмотреть статус",
        alias="dabstep",
    )
    async def дабстеп(self, message: Message):
        """[1-100 | status | help] — toggle, set chance or view status in current chat"""
        args = utils.get_args_raw(message).strip()
        low = args.lower()

        if low in ("статус", "status", "info", "инфо"):
            chat_key = self._chat_key(message)
            enabled, chance, via_global = self._get_effective_state(chat_key)
            if enabled:
                state_s = self.strings("state_on_global" if via_global else "state_on")
            else:
                state_s = self.strings("state_off")
            global_s = self.strings(
                "state_on" if self.config["global_enabled"] else "state_off"
            )
            words_s = ", ".join(
                f"<code>{utils.escape_html(w)}</code>" for w in self._get_words()
            )
            active_count = sum(
                1 for cfg in self._settings.values() if cfg.get("enabled")
            )
            await utils.answer(
                message,
                self.strings("status_info").format(
                    state=state_s,
                    chance=chance,
                    global_state=global_s,
                    words=words_s,
                    active_count=active_count,
                ),
            )
            return

        if low in ("хелп", "help", "?"):
            await utils.answer(
                message, self.strings("help").format(prefix=self.get_prefix())
            )
            return

        if args:
            await self._set_chance(message, args)
            return

        # Без аргументов — переключаем состояние в текущем чате
        chat_key = self._chat_key(message)
        currently_enabled, chance, _ = self._get_effective_state(chat_key)
        new_enabled = not currently_enabled
        self._settings[chat_key] = {"enabled": new_enabled, "chance": chance}
        self._save_settings()

        if new_enabled:
            await utils.answer(message, self.strings("status_on").format(chance))
        else:
            await utils.answer(message, self.strings("status_off"))

    @loader.command(
        ru_doc="<1-100> — установить шанс добавления слова в текущем чате",
        alias="dabstepchance",
    )
    async def дабстеппроц(self, message: Message):
        """<1-100> — set trigger chance in current chat"""
        await self._set_chance(message, utils.get_args_raw(message))

    @loader.watcher("out", only_messages=True)
    async def watcher(self, message: Message):
        """Добавляет выбранное слово в конец исходящих сообщений с заданным шансом."""
        # Пересланные, инлайн-ботовые и сервисные сообщения редактировать нельзя
        if (
            getattr(message, "fwd_from", None)
            or getattr(message, "via_bot_id", None)
            or getattr(message, "action", None)
        ):
            return

        raw_text = getattr(message, "raw_text", None) or ""
        formatted_text = getattr(message, "text", None) or raw_text
        if not raw_text.strip() or not formatted_text.strip():
            return

        if self._is_command_message(raw_text):
            return

        chat_key = self._chat_key(message)
        enabled, chance, _ = self._get_effective_state(chat_key)
        if not enabled:
            return

        words = self._get_words()
        # Не дописываем повторно, если сообщение уже заканчивается на одно из слов
        raw_clean = raw_text.rstrip()
        raw_low = raw_clean.lower()
        if any(raw_low.endswith(w.lower()) for w in words):
            return

        word = random.choice(words)

        # Проверяем лимит Telegram по длине чистого текста (подпись к медиа = 1024, текст/превью ссылки = 4096)
        has_caption_media = bool(getattr(message, "media", None)) and not getattr(
            message, "web_preview", None
        )
        max_len = 1024 if has_caption_media else 4096
        if len(raw_clean) + 1 + len(word) > max_len:
            return

        if random.randint(1, 100) > chance:
            return

        new_text = f"{formatted_text.rstrip()} {utils.escape_html(word)}"
        try:
            await message.edit(new_text)
        except Exception:
            pass
