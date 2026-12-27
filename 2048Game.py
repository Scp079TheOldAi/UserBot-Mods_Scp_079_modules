__version__ = (1, 1, 0)
# meta developer: @Scp079Modules
# License: MIT - You can modify this file but must keep author credit
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/game2048_banner.jpg

import copy
import random
import uuid
from typing import Any, Dict, List, Optional, Tuple

from .. import loader, utils
from ..inline.types import InlineCall


class _Board2048:
    def __init__(self, size: int = 4, target: int = 2048, endless: bool = False):
        self.size = size
        self.target = target
        self.endless = endless or target <= 0
        self.player_id: Optional[int] = None
        self.player_name: str = ""
        self.score = 0
        self.moves = 0
        self.won = False
        self.won_prompt = False
        self.game_over = False
        self.history: List[Tuple[List[List[int]], int, int]] = []
        self.grid: List[List[int]] = [[0] * size for _ in range(size)]
        self._spawn()
        self._spawn()

    def _spawn(self) -> bool:
        empty = [
            (r, c)
            for r in range(self.size)
            for c in range(self.size)
            if self.grid[r][c] == 0
        ]
        if not empty:
            return False
        r, c = random.choice(empty)
        self.grid[r][c] = 4 if random.random() < 0.1 else 2
        return True

    @staticmethod
    def _compress_and_merge(row: List[int]) -> Tuple[List[int], int]:
        vals = [x for x in row if x != 0]
        merged: List[int] = []
        gained = 0
        i = 0
        while i < len(vals):
            if i + 1 < len(vals) and vals[i] == vals[i + 1]:
                new_val = vals[i] * 2
                merged.append(new_val)
                gained += new_val
                i += 2
            else:
                merged.append(vals[i])
                i += 1
        merged.extend([0] * (len(row) - len(merged)))
        return merged, gained

    def _has_moves(self) -> bool:
        n = self.size
        for r in range(n):
            for c in range(n):
                v = self.grid[r][c]
                if v == 0:
                    return True
                if c + 1 < n and self.grid[r][c + 1] == v:
                    return True
                if r + 1 < n and self.grid[r + 1][c] == v:
                    return True
        return False

    def max_tile(self) -> int:
        return max(max(row) for row in self.grid)

    def move(self, direction: str) -> bool:
        if self.game_over or self.won_prompt:
            return False

        old_grid = copy.deepcopy(self.grid)
        old_score = self.score
        old_moves = self.moves

        n = self.size
        new_grid = [[0] * n for _ in range(n)]
        gained_total = 0

        if direction == "left":
            for r in range(n):
                new_grid[r], g = self._compress_and_merge(self.grid[r])
                gained_total += g
        elif direction == "right":
            for r in range(n):
                rev, g = self._compress_and_merge(self.grid[r][::-1])
                new_grid[r] = rev[::-1]
                gained_total += g
        elif direction == "up":
            for c in range(n):
                col = [self.grid[r][c] for r in range(n)]
                merged, g = self._compress_and_merge(col)
                gained_total += g
                for r in range(n):
                    new_grid[r][c] = merged[r]
        elif direction == "down":
            for c in range(n):
                col = [self.grid[r][c] for r in range(n)][::-1]
                merged, g = self._compress_and_merge(col)
                merged = merged[::-1]
                gained_total += g
                for r in range(n):
                    new_grid[r][c] = merged[r]
        else:
            return False

        if new_grid == old_grid:
            return False

        self.history.append((old_grid, old_score, old_moves))
        if len(self.history) > 5:
            self.history.pop(0)

        self.grid = new_grid
        self.score += gained_total
        self.moves += 1
        self._spawn()

        if not self.endless and not self.won and self.max_tile() >= self.target:
            self.won = True
            self.won_prompt = True

        if not self._has_moves():
            self.game_over = True

        return True

    def undo(self) -> bool:
        if not self.history:
            return False
        self.grid, self.score, self.moves = self.history.pop()
        self.game_over = False
        self.won_prompt = False
        return True


@loader.tds
class Game2048Mod(loader.Module):
    """Игра 2026 game"""

    __version__ = (1, 1, 0)

    strings = {
        "name": "Game2048",
        "cfg_size": "Размер поля по умолчанию (от 3 до 6 клеток)",
        "cfg_target": "Число для победы (0 = вечный режим)",
        "cfg_endless": "Вечный режим по умолчанию (игра не останавливается при достижении цели)",
        "cfg_public": "Разрешить другим участникам чата нажимать «Играть» и занимать сессию",
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "grid_size",
                4,
                lambda: self.strings("cfg_size"),
                validator=loader.validators.Integer(minimum=3, maximum=6),
            ),
            loader.ConfigValue(
                "win_target",
                2048,
                lambda: self.strings("cfg_target"),
                validator=loader.validators.Integer(minimum=0, maximum=131072),
            ),
            loader.ConfigValue(
                "endless_mode",
                False,
                lambda: self.strings("cfg_endless"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "allow_others",
                True,
                lambda: self.strings("cfg_public"),
                validator=loader.validators.Boolean(),
            ),
        )
        self._games: Dict[str, _Board2048] = {}
        self._name_cache: Dict[int, str] = {}
        self._owner_id: int = 0

    async def client_ready(self, client, db):
        self._client = client
        self._db = db
        me = await client.get_me()
        self._owner_id = me.id
        owner_name = self._extract_name(me, me.id)
        if owner_name:
            self._name_cache[me.id] = owner_name

    @staticmethod
    def _is_valid_name(name: str, uid_str: str) -> bool:
        clean = (name or "").strip()
        return bool(clean and clean != uid_str and clean != "Игрок")

    @staticmethod
    def _get_caller_obj(call: InlineCall) -> Any:
        user = getattr(call, "from_user", None)
        if user is not None:
            return user
        for attr in ("_call", "_query", "callback_query"):
            raw = getattr(call, attr, None)
            if raw is not None:
                user = getattr(raw, "from_user", None)
                if user is not None:
                    return user
        return None

    @classmethod
    def _caller_id(cls, call: InlineCall) -> int:
        user = cls._get_caller_obj(call)
        if isinstance(user, int):
            return user
        if isinstance(user, dict):
            return int(user.get("id", 0) or 0)
        uid = getattr(user, "id", None) if user is not None else None
        if uid is None:
            uid = getattr(call, "user_id", 0)
        return int(uid or 0)

    @staticmethod
    def _extract_name(user_obj: Any, uid: int) -> str:
        if not user_obj or isinstance(user_obj, int):
            return ""
        if isinstance(user_obj, dict):
            first = (user_obj.get("first_name") or "").strip()
            last = (user_obj.get("last_name") or "").strip()
            full = (user_obj.get("full_name") or user_obj.get("title") or "").strip()
            username = (user_obj.get("username") or "").strip()
        else:
            first = (getattr(user_obj, "first_name", None) or "").strip()
            last = (getattr(user_obj, "last_name", None) or "").strip()
            full = (
                getattr(user_obj, "full_name", None)
                or getattr(user_obj, "title", None)
                or ""
            ).strip()
            username = (getattr(user_obj, "username", None) or "").strip()

        name = " ".join(p for p in (first, last) if p).strip()
        if not name:
            name = full
        if not name and username:
            name = f"@{username.lstrip('@')}"
        if not name or name == str(uid):
            return ""
        return name[:32]

    async def _resolve_user_name(
        self, uid: int, user_obj: Any = None, saved_name: str = ""
    ) -> str:
        uid_str = str(uid)
        name = self._extract_name(user_obj, uid)
        if name:
            self._name_cache[uid] = name
            return name

        cached = self._name_cache.get(uid, "")
        if self._is_valid_name(cached, uid_str):
            return cached

        if uid:
            try:
                entity = await self._client.get_entity(uid)
                resolved = self._extract_name(entity, uid)
                if resolved:
                    self._name_cache[uid] = resolved
                    return resolved
            except Exception:
                pass

        if self._is_valid_name(saved_name, uid_str):
            return saved_name.strip()[:32]

        return "Игрок"

    async def _caller_info(self, call: InlineCall) -> Tuple[int, str]:
        uid = self._caller_id(call)
        user_obj = self._get_caller_obj(call)
        saved_name = (self._get_leaderboard().get(str(uid)) or {}).get("name", "")
        name = await self._resolve_user_name(uid, user_obj=user_obj, saved_name=saved_name)
        return uid, name

    def _get_leaderboard(self) -> Dict[str, Dict[str, Any]]:
        return self._db.get(self.strings["name"], "leaderboard", {})

    def _save_leaderboard(self, lb: Dict[str, Dict[str, Any]]):
        self._db.set(self.strings["name"], "leaderboard", lb)

    def _record_game_start(self, uid: int, name: str):
        lb = self._get_leaderboard()
        key = str(uid)
        entry = lb.get(
            key,
            {
                "name": "",
                "best_score": 0,
                "best_tile": 0,
                "best_size": 4,
                "games": 0,
                "by_size": {},
            },
        )
        if self._is_valid_name(name, key):
            entry["name"] = name
        entry["games"] = int(entry.get("games", 0)) + 1
        lb[key] = entry
        self._save_leaderboard(lb)

    def _update_player_score(self, board: _Board2048) -> int:
        if not board.player_id:
            return board.score
        lb = self._get_leaderboard()
        key = str(board.player_id)
        skey = str(board.size)
        tile = board.max_tile()

        entry = lb.get(
            key,
            {
                "name": "",
                "best_score": 0,
                "best_tile": 0,
                "best_size": board.size,
                "games": 1,
                "by_size": {},
            },
        )

        changed = False
        if self._is_valid_name(board.player_name, key) and entry.get("name") != board.player_name:
            entry["name"] = board.player_name
            changed = True

        by_size = entry.setdefault("by_size", {})
        sz_rec = by_size.get(skey, {"score": 0, "tile": 0})
        if board.score > int(sz_rec.get("score", 0)):
            sz_rec["score"] = board.score
            changed = True
        if tile > int(sz_rec.get("tile", 0)):
            sz_rec["tile"] = tile
            changed = True
        by_size[skey] = sz_rec

        if board.score > int(entry.get("best_score", 0)):
            entry["best_score"] = board.score
            entry["best_size"] = board.size
            changed = True
        if tile > int(entry.get("best_tile", 0)):
            entry["best_tile"] = tile
            changed = True

        if changed or key not in lb:
            lb[key] = entry
            self._save_leaderboard(lb)

        return int(sz_rec["score"])

    def _register_game(self, board: _Board2048) -> str:
        if len(self._games) >= 30:
            self._games.pop(next(iter(self._games)))
        gid = uuid.uuid4().hex[:8]
        self._games[gid] = board
        return gid

    def _render_lobby(self, board: _Board2048) -> str:
        goal_str = "♾ Вечный" if board.endless else f"<code>{board.target}</code>"
        return (
            f"🎮 <b>2048</b>\n"
            f"📐 <b>Поле:</b> <code>{board.size}×{board.size}</code>  |  🎯 <b>Цель:</b> {goal_str}\n\n"
            f"Нажми <b>«▶️ Играть»</b>, чтобы начать партию.\n"
            f"<i>Управлять полем сможет только тот, кто занял сессию.</i>"
        )

    def _lobby_markup(self, gid: str) -> List[List[Dict[str, Any]]]:
        return [
            [{"text": "▶️ Играть", "callback": self._cb_join, "args": (gid,)}],
            [
                {"text": "🏆 Топ игроков", "callback": self._cb_lobby_top, "args": (gid, 0)},
                {"text": "🗑 Удалить", "callback": self._cb_close, "args": (gid,)},
            ],
        ]

    def _render_header(self, board: _Board2048) -> str:
        best = self._update_player_score(board)
        goal_str = "♾ Вечный" if board.endless else f"<code>{board.target}</code>"
        player = utils.escape_html(board.player_name)

        lines = [
            f"🎮 <b>2048</b>  |  👤 <b>{player}</b>  |  <code>{board.size}×{board.size}</code>",
            f"🏆 <b>Счёт:</b> <code>{board.score}</code>  |  <b>Личный рекорд:</b> <code>{best}</code>",
            f"🎯 <b>Цель:</b> {goal_str}  |  <b>Ходов:</b> <code>{board.moves}</code>",
        ]
        if board.won_prompt:
            lines.append(
                f"\n🎉 <b>Победа!</b> Собрана плитка <code>{board.target}</code>. Продолжить в вечном режиме?"
            )
        elif board.game_over:
            lines.append(f"\n💀 <b>Игра окончена.</b> Макс. плитка: <code>{board.max_tile()}</code>")
        return "\n".join(lines)

    def _build_markup(self, gid: str, board: _Board2048) -> List[List[Dict[str, Any]]]:
        rows: List[List[Dict[str, Any]]] = []

        for r in range(board.size):
            row_btns = []
            for c in range(board.size):
                val = board.grid[r][c]
                label = str(val) if val else "·"
                row_btns.append({"text": label, "callback": self._cb_noop, "args": (gid,)})
            rows.append(row_btns)

        if board.won_prompt:
            rows.append(
                [
                    {"text": "♾ Продолжить", "callback": self._cb_continue, "args": (gid,)},
                    {"text": "🔄 Заново", "callback": self._cb_restart, "args": (gid,)},
                ]
            )
            rows.append(
                [
                    {"text": "⚙️ Настройки", "callback": self._cb_settings, "args": (gid,)},
                    {"text": "🗑 Удалить", "callback": self._cb_close, "args": (gid,)},
                ]
            )
            return rows

        rows.append(
            [
                {"text": "↩️", "callback": self._cb_undo, "args": (gid,)},
                {"text": "⬆️", "callback": self._cb_move, "args": (gid, "up")},
                {"text": "⚙️", "callback": self._cb_settings, "args": (gid,)},
            ]
        )
        rows.append(
            [
                {"text": "⬅️", "callback": self._cb_move, "args": (gid, "left")},
                {"text": "⬇️", "callback": self._cb_move, "args": (gid, "down")},
                {"text": "➡️", "callback": self._cb_move, "args": (gid, "right")},
            ]
        )
        rows.append(
            [
                {"text": "🔄 Заново", "callback": self._cb_restart, "args": (gid,)},
                {"text": "🗑 Удалить", "callback": self._cb_close, "args": (gid,)},
            ]
        )
        return rows

    def _build_settings_markup(self, gid: str, board: _Board2048) -> List[List[Dict[str, Any]]]:
        size_row = [
            {
                "text": f"{'✅ ' if board.size == s else ''}{s}×{s}",
                "callback": self._cb_set_size,
                "args": (gid, s),
            }
            for s in (3, 4, 5, 6)
        ]

        def _t_btn(t: int) -> Dict[str, Any]:
            active = (board.endless and t == 0) or (not board.endless and board.target == t)
            lbl = "♾ Вечный" if t == 0 else str(t)
            return {
                "text": f"{'✅ ' if active else ''}{lbl}",
                "callback": self._cb_set_target,
                "args": (gid, t),
            }

        return [
            size_row,
            [_t_btn(t) for t in (512, 1024, 2048)],
            [_t_btn(t) for t in (4096, 8192, 0)],
            [{"text": "« Вернуться к игре", "callback": self._cb_back, "args": (gid,)}],
        ]

    async def _render_top_text(self, size_filter: int = 0) -> str:
        lb = self._get_leaderboard()
        title = (
            "🏆 <b>Топ игроков 2048 (Общий)</b>"
            if size_filter == 0
            else f"🏆 <b>Топ игроков 2048 ({size_filter}×{size_filter})</b>"
        )

        rows: List[Tuple[int, int, int, str, int]] = []
        for uid_str, data in lb.items():
            games = int(data.get("games", 0))
            if size_filter == 0:
                score = int(data.get("best_score", 0))
                tile = int(data.get("best_tile", 0))
                sz = int(data.get("best_size", 4))
            else:
                sz_data = (data.get("by_size") or {}).get(str(size_filter))
                if not sz_data:
                    continue
                score = int(sz_data.get("score", 0))
                tile = int(sz_data.get("tile", 0))
                sz = size_filter
            if score > 0 or games > 0:
                rows.append((score, tile, games, uid_str, sz))

        if not rows:
            return f"{title}\n\n<i>Пока никто не играл в этом режиме.</i>"

        rows.sort(key=lambda x: (x[0], x[1]), reverse=True)
        medals = ("🥇", "🥈", "🥉")
        lines = [title, ""]
        changed = False

        for i, (score, tile, games, uid_str, sz) in enumerate(rows[:10]):
            entry = lb[uid_str]
            saved = (entry.get("name") or "").strip()
            if self._is_valid_name(saved, uid_str):
                name = saved[:32]
            else:
                uid_int = int(uid_str) if uid_str.lstrip("-").isdigit() else 0
                name = await self._resolve_user_name(uid_int, saved_name=saved)
                if self._is_valid_name(name, uid_str):
                    entry["name"] = name
                    changed = True

            pos = medals[i] if i < 3 else f"<b>{i + 1}.</b>"
            sz_tag = f" • {sz}×{sz}" if size_filter == 0 else ""
            lines.append(
                f"{pos} <b>{utils.escape_html(name)}</b> — <code>{score}</code> "
                f"(плитка <code>{tile}</code> • игр: <code>{games}</code>{sz_tag})"
            )

        if changed:
            self._save_leaderboard(lb)

        return "\n".join(lines)

    def _top_markup(self, size_filter: int, gid: Optional[str] = None) -> List[List[Dict[str, Any]]]:
        cb = self._cb_lobby_top if gid else self._cb_top_filter

        def _args(s: int):
            return (gid, s) if gid else (s,)

        row1 = [
            {"text": f"{'✅ ' if size_filter == 0 else ''}Все", "callback": cb, "args": _args(0)},
            {"text": f"{'✅ ' if size_filter == 3 else ''}3×3", "callback": cb, "args": _args(3)},
            {"text": f"{'✅ ' if size_filter == 4 else ''}4×4", "callback": cb, "args": _args(4)},
            {"text": f"{'✅ ' if size_filter == 5 else ''}5×5", "callback": cb, "args": _args(5)},
            {"text": f"{'✅ ' if size_filter == 6 else ''}6×6", "callback": cb, "args": _args(6)},
        ]
        if gid:
            row2 = [{"text": "« Назад в лобби", "callback": self._cb_lobby_back, "args": (gid,)}]
        else:
            row2 = [{"text": "🗑 Удалить", "callback": self._cb_top_close}]
        return [row1, row2]

    async def _require_player(self, call: InlineCall, gid: str) -> Optional[_Board2048]:
        board = self._games.get(gid)
        if not board:
            await call.answer("Сессия игры устарела. Запусти новую: .g2048", show_alert=True)
            return None
        uid = self._caller_id(call)
        if board.player_id != uid:
            await call.answer(
                f"Эту партию играет {board.player_name}. Остальные нажимать не могут.",
                show_alert=True,
            )
            return None
        return board

    # ---------- Callbacks ----------

    async def _cb_join(self, call: InlineCall, gid: str):
        board = self._games.get(gid)
        if not board:
            return await call.answer("Сессия устарела.", show_alert=True)

        uid = self._caller_id(call)
        if not self.config["allow_others"] and uid != self._owner_id:
            return await call.answer("Владелец бота ограничил запуск игры только для себя.", show_alert=True)

        if board.player_id is not None:
            return await call.answer(f"Сессию уже занял {board.player_name}.", show_alert=True)

        board.player_id = uid
        board.player_name = self._extract_name(self._get_caller_obj(call), uid) or "Игрок"
        _, name = await self._caller_info(call)
        board.player_name = name
        self._record_game_start(uid, name)
        await call.edit(self._render_header(board), reply_markup=self._build_markup(gid, board))

    async def _cb_lobby_top(self, call: InlineCall, gid: str, size_filter: int):
        if gid not in self._games:
            return await call.answer("Сессия устарела.", show_alert=True)
        text = await self._render_top_text(size_filter)
        await call.edit(
            text,
            reply_markup=self._top_markup(size_filter, gid=gid),
        )

    async def _cb_lobby_back(self, call: InlineCall, gid: str):
        board = self._games.get(gid)
        if not board:
            return await call.answer("Сессия устарела.", show_alert=True)
        if board.player_id is not None:
            return await call.edit(self._render_header(board), reply_markup=self._build_markup(gid, board))
        await call.edit(self._render_lobby(board), reply_markup=self._lobby_markup(gid))

    async def _cb_noop(self, call: InlineCall, gid: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        await call.answer(f"Макс. плитка: {board.max_tile()} | Ходов: {board.moves}")

    async def _cb_move(self, call: InlineCall, gid: str, direction: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        if board.game_over:
            return await call.answer("Ходов больше нет. Нажми «Заново».", show_alert=False)
        if not board.move(direction):
            return await call.answer("Нет хода в эту сторону", show_alert=False)
        await call.edit(self._render_header(board), reply_markup=self._build_markup(gid, board))

    async def _cb_undo(self, call: InlineCall, gid: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        if not board.undo():
            return await call.answer("Нечего отменять", show_alert=False)
        await call.edit(self._render_header(board), reply_markup=self._build_markup(gid, board))

    async def _cb_continue(self, call: InlineCall, gid: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        board.endless = True
        board.won_prompt = False
        await call.edit(self._render_header(board), reply_markup=self._build_markup(gid, board))

    async def _cb_restart(self, call: InlineCall, gid: str):
        old = await self._require_player(call, gid)
        if not old:
            return
        board = _Board2048(size=old.size, target=old.target, endless=old.endless)
        board.player_id = old.player_id
        board.player_name = old.player_name
        self._games[gid] = board
        self._record_game_start(board.player_id, board.player_name)
        await call.edit(self._render_header(board), reply_markup=self._build_markup(gid, board))

    async def _cb_settings(self, call: InlineCall, gid: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        text = (
            "⚙️ <b>Настройки текущей партии</b>\n\n"
            "• Смена размера поля начнёт новую игру.\n"
            "• Дефолты и произвольное число для победы задаются в <code>.config Game2048</code>."
        )
        await call.edit(text, reply_markup=self._build_settings_markup(gid, board))

    async def _cb_set_size(self, call: InlineCall, gid: str, size: int):
        old = await self._require_player(call, gid)
        if not old:
            return
        board = _Board2048(size=size, target=old.target, endless=old.endless)
        board.player_id = old.player_id
        board.player_name = old.player_name
        self._games[gid] = board
        self._record_game_start(board.player_id, board.player_name)
        await call.edit(self._render_header(board), reply_markup=self._build_markup(gid, board))

    async def _cb_set_target(self, call: InlineCall, gid: str, target: int):
        board = await self._require_player(call, gid)
        if not board:
            return
        if target == 0:
            board.endless = True
            board.won_prompt = False
        else:
            board.endless = False
            board.target = target
            board.won = board.max_tile() >= target
            board.won_prompt = False
        await call.edit(self._render_header(board), reply_markup=self._build_markup(gid, board))

    async def _cb_back(self, call: InlineCall, gid: str):
        board = await self._require_player(call, gid)
        if not board:
            return
        await call.edit(self._render_header(board), reply_markup=self._build_markup(gid, board))

    async def _cb_close(self, call: InlineCall, gid: str):
        uid = self._caller_id(call)
        if uid != self._owner_id:
            return await call.answer("Удалить сообщение может только владелец бота.", show_alert=True)
        self._games.pop(gid, None)
        try:
            await call.delete()
        except Exception:
            await call.edit("🗑 <b>Игра удалена владельцем.</b>")

    async def _cb_top_filter(self, call: InlineCall, size_filter: int):
        text = await self._render_top_text(size_filter)
        await call.edit(
            text,
            reply_markup=self._top_markup(size_filter),
        )

    async def _cb_top_close(self, call: InlineCall):
        uid = self._caller_id(call)
        if uid != self._owner_id:
            return await call.answer("Удалить сообщение может только владелец бота.", show_alert=True)
        try:
            await call.delete()
        except Exception:
            await call.edit("🗑 <b>Закрыто.</b>")

    # ---------- Commands ----------

    @loader.command(ru_doc="[размер 3-6] [цель | 0=вечный] — Открыть лобби 2048")
    async def g2048(self, message):
        """[size 3-6] [target | 0=endless] — Start 2048 lobby"""
        args = utils.get_args(message)

        size = self.config["grid_size"]
        target = self.config["win_target"]
        endless = self.config["endless_mode"] or target == 0

        if len(args) >= 1 and args[0].isdigit():
            val = int(args[0])
            if 3 <= val <= 6:
                size = val
            elif val == 0 or val >= 16:
                target = val
                endless = val == 0

        if len(args) >= 2 and args[1].isdigit():
            val = int(args[1])
            target = val
            endless = val == 0

        board = _Board2048(size=size, target=target, endless=endless)
        gid = self._register_game(board)

        await self.inline.form(
            text=self._render_lobby(board),
            message=message,
            reply_markup=self._lobby_markup(gid),
            disable_security=True,
        )

    @loader.command(ru_doc="[reset] — Таблица лидеров 2048")
    async def g2048top(self, message):
        """[reset] — Show or reset 2048 player leaderboard"""
        if utils.get_args_raw(message).strip().lower() == "reset":
            self._save_leaderboard({})
            return await utils.answer(message, "🗑 <b>Таблица лидеров 2048 сброшена.</b>")

        text = await self._render_top_text(0)
        await self.inline.form(
            text=text,
            message=message,
            reply_markup=self._top_markup(0),
            disable_security=True,
        )
