# License: MIT - You can modify this file but must keep author credit
# meta developer: @Scp079Modules
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/ReactionStats_banner.jpeg
# scope: hikka_min 1.6.2
# requires: Pillow
__version__ = (1, 4, 0)

import asyncio
import io
import logging
import os
import re
import shutil
import tempfile
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

import aiohttp
from PIL import Image, ImageDraw, ImageFont
from telethon.errors import FloodWaitError, RPCError
from telethon.tl import functions, types
from telethon.tl.types import Message

from .. import loader, utils

logger = logging.getLogger(__name__)

PERIOD_RE = re.compile(r"^(\d+)([hdmw])$", re.IGNORECASE)

FONT_REGULAR_PATHS = (
    # Linux (Debian / Ubuntu / Alpine / Arch / Fedora)
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    # Android / Termux
    "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/system/fonts/Roboto-Regular.ttf",
    "/system/fonts/NotoSans-Regular.ttf",
    # Windows
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    # macOS
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/System/Library/Fonts/SFNS.ttf",
)

FONT_BOLD_PATHS = (
    # Linux
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    # Android / Termux
    "/data/data/com.termux/files/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/system/fonts/Roboto-Bold.ttf",
    "/system/fonts/NotoSans-Bold.ttf",
    # Windows
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    # macOS
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
)

FONT_SEARCH_DIRS = (
    "/usr/share/fonts",
    "/usr/local/share/fonts",
    "/system/fonts",
    "/data/data/com.termux/files/usr/share/fonts",
    "C:/Windows/Fonts",
    "/System/Library/Fonts",
    "/Library/Fonts",
)

TWEMOJI_BASES = (
    "https://cdn.jsdelivr.net/gh/jdecked/twemoji@latest/assets/72x72",
    "https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72",
)

TEXT_MAIN_RGB = (241, 245, 249)
_FONT_CACHE: Dict[str, Optional[str]] = {}
_INVISIBLE_CHARS = frozenset(("\ufe0f", "\ufe0e", "\u200d", "\u200b", "\u200c", "\u2060", "\ufeff"))


@dataclass
class TopMessage:
    msg_id: int
    count: int
    author_id: Optional[int]
    preview: str
    emojis: List[Tuple[str, int]] = field(default_factory=list)


@dataclass
class StatsResult:
    chat_title: str
    period_label: str
    scanned_messages: int = 0
    reacted_messages: int = 0
    total_reactions: int = 0
    receivers: Counter = field(default_factory=Counter)
    reactors: Counter = field(default_factory=Counter)
    emojis: Counter = field(default_factory=Counter)
    top_messages: List[TopMessage] = field(default_factory=list)

    @property
    def top_msg_count(self) -> int:
        return self.top_messages[0].count if self.top_messages else 0


def _find_font(paths: Tuple[str, ...], bold: bool = False) -> Optional[str]:
    cache_key = "bold" if bold else "regular"
    if cache_key in _FONT_CACHE:
        return _FONT_CACHE[cache_key]

    for path in paths:
        if os.path.isfile(path):
            _FONT_CACHE[cache_key] = path
            return path

    preferred = (
        "dejavusans",
        "notosans",
        "roboto",
        "liberationsans",
        "ubuntu",
        "arial",
        "segoeui",
        "sans",
    )
    fallback: Optional[str] = None
    for base_dir in FONT_SEARCH_DIRS:
        if not os.path.isdir(base_dir):
            continue
        for root, _, files in os.walk(base_dir):
            for fname in files:
                low = fname.lower()
                if not low.endswith((".ttf", ".otf")):
                    continue
                is_bold = "bold" in low or low.endswith(("bd.ttf", "-b.ttf"))
                if bold != is_bold:
                    continue
                full_path = os.path.join(root, fname)
                if any(p in low for p in preferred):
                    _FONT_CACHE[cache_key] = full_path
                    return full_path
                if fallback is None:
                    fallback = full_path

    _FONT_CACHE[cache_key] = fallback
    return fallback


def _load_font(path: Optional[str], size: int) -> ImageFont.ImageFont:
    if path:
        try:
            return ImageFont.truetype(path, size=size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _get_notdef_sig(font: ImageFont.ImageFont) -> Optional[Tuple[Tuple[int, int], bytes]]:
    try:
        mask = font.getmask("\uffff")
        return (mask.size, bytes(mask))
    except Exception:
        return None


def _sanitize_for_font(text: str, font: ImageFont.ImageFont) -> str:
    """Убирает символы без глифа в текущем шрифте, чтобы не было квадратов."""
    if not text:
        return ""
    notdef_sig = _get_notdef_sig(font)
    out_chars: List[str] = []
    for ch in text:
        if ch in _INVISIBLE_CHARS:
            continue
        if ch.isspace():
            out_chars.append(" ")
            continue
        if notdef_sig is not None:
            try:
                mask = font.getmask(ch)
                if mask.size == (0, 0) or (mask.size, bytes(mask)) == notdef_sig:
                    continue
            except Exception:
                continue
        out_chars.append(ch)
    cleaned = re.sub(r"\s+", " ", "".join(out_chars)).strip()
    return cleaned or text.strip()


def _truncate_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    max_width: int,
) -> str:
    text = _sanitize_for_font(text, font)
    if not text or max_width <= 0:
        return ""
    if draw.textlength(text, font=font) <= max_width:
        return text
    ellipsis = "…"
    trimmed = text
    while trimmed and draw.textlength(trimmed + ellipsis, font=font) > max_width:
        trimmed = trimmed[:-1]
    return (trimmed + ellipsis) if trimmed else ellipsis


def _plural_reactions(n: int) -> str:
    n_abs = abs(n) % 100
    n1 = n_abs % 10
    if 11 <= n_abs <= 19:
        return "реакций"
    if n1 == 1:
        return "реакция"
    if 2 <= n1 <= 4:
        return "реакции"
    return "реакций"


def _emoji_to_twemoji_codes(emoji: str) -> List[str]:
    """Генерирует возможные коды Twemoji, включая ZWJ-последовательности."""
    cps = [f"{ord(ch):x}" for ch in emoji]
    candidates: List[str] = []

    def _add(code: str):
        if code and code not in candidates:
            candidates.append(code)

    full = "-".join(cps)
    no_fe0f = "-".join(c for c in cps if c != "fe0f")

    if "200d" in cps:
        _add(full)
        with_fe0f_before_zwj: List[str] = []
        for idx, c in enumerate(cps):
            if c == "200d" and idx > 0 and cps[idx - 1] != "fe0f":
                with_fe0f_before_zwj.append("fe0f")
            with_fe0f_before_zwj.append(c)
        _add("-".join(with_fe0f_before_zwj))
        _add(no_fe0f)
    else:
        _add(no_fe0f)
        _add(full)

    if cps and cps[-1] == "fe0f":
        _add("-".join(cps[:-1]))

    return candidates


def _is_blank_image(img: Image.Image) -> bool:
    """Проверяет, есть ли на изображении непрозрачные пиксели."""
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    alpha_max = rgba.getchannel("A").getextrema()[1]
    return alpha_max <= 16


def _remove_black_border_matte(img: Image.Image, threshold: int = 18) -> Image.Image:
    """Убирает чёрный фон от краёв у непрозрачных превью стикеров/эмодзи."""
    rgba = img.convert("RGBA")
    w, h = rgba.size
    if w < 4 or h < 4:
        return rgba

    px = rgba.load()
    corners = ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))
    if not all(max(px[x, y][0], px[x, y][1], px[x, y][2]) <= threshold for x, y in corners):
        return rgba

    visited = bytearray(w * h)
    q = deque()
    for x, y in corners:
        idx = y * w + x
        visited[idx] = 1
        q.append((x, y))

    while q:
        x, y = q.popleft()
        r, g, b, _ = px[x, y]
        px[x, y] = (r, g, b, 0)
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                nidx = ny * w + nx
                if not visited[nidx]:
                    nr, ng, nb, _ = px[nx, ny]
                    if max(nr, ng, nb) <= threshold:
                        visited[nidx] = 1
                        q.append((nx, ny))
    return rgba


def _apply_rounded_corners(img: Image.Image, radius_ratio: float = 0.22) -> Image.Image:
    rgba = img.convert("RGBA")
    w, h = rgba.size
    radius = max(2, int(min(w, h) * radius_ratio))
    mask = Image.new("L", (w, h), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([(0, 0), (w - 1, h - 1)], radius=radius, fill=255)
    alpha = rgba.getchannel("A")
    combined = Image.new("L", (w, h), 0)
    combined.paste(alpha, (0, 0), mask)
    rgba.putalpha(combined)
    return rgba


def _tint_template_icon(img: Image.Image, rgb: Tuple[int, int, int] = TEXT_MAIN_RGB) -> Image.Image:
    """Перекрашивает адаптивные (text_color=True) премиум-эмодзи под светлый текст карточки."""
    rgba = img.convert("RGBA")
    alpha = rgba.getchannel("A")
    tinted = Image.new("RGBA", rgba.size, rgb + (255,))
    tinted.putalpha(alpha)
    return tinted


def _prepare_custom_icon(
    raw: bytes,
    text_color: bool = False,
    is_fallback_thumb: bool = False,
) -> Optional[Image.Image]:
    """Открывает, чистит фон/альфу и нормализует кастомный эмодзи."""
    try:
        with Image.open(io.BytesIO(raw)) as opened:
            img = opened.convert("RGBA")
    except Exception:
        return None

    if _is_blank_image(img):
        return None

    alpha_min = img.getchannel("A").getextrema()[0]
    if is_fallback_thumb and alpha_min >= 250:
        img = _remove_black_border_matte(img, threshold=18)
        alpha_min = img.getchannel("A").getextrema()[0]

    if text_color and alpha_min < 250:
        img = _tint_template_icon(img, TEXT_MAIN_RGB)

    # Обрезаем лишние прозрачные поля, чтобы иконка не выглядела мелкой
    bbox = img.getchannel("A").getbbox()
    if bbox:
        bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if bw > 0 and bh > 0:
            img = img.crop(bbox)

    # Если иконка всё ещё полностью непрозрачная (квадратный JPEG/PNG), скругляем углы
    if img.getchannel("A").getextrema()[0] >= 250:
        img = _apply_rounded_corners(img, radius_ratio=0.22)

    return img


def _fit_icon(icon: Image.Image, size: int) -> Image.Image:
    """Масштабирует иконку с сохранением пропорций и центрирует в квадрате size×size."""
    rgba = icon if icon.mode == "RGBA" else icon.convert("RGBA")
    copy = rgba.copy()
    copy.thumbnail((size, size), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    offset_x = (size - copy.width) // 2
    offset_y = (size - copy.height) // 2
    canvas.alpha_composite(copy, (offset_x, offset_y))
    return canvas


def _pick_doc_thumbs(doc) -> Tuple[List[object], List[object]]:
    """Возвращает (нормальные растровые превью по убыванию размера, stripped-превью)."""
    thumbs = getattr(doc, "thumbs", None) or []
    good: List[Tuple[int, object]] = []
    stripped: List[object] = []

    for th in thumbs:
        if isinstance(th, (types.PhotoPathSize, types.PhotoSizeEmpty)):
            continue
        if isinstance(th, types.PhotoStrippedSize):
            stripped.append(th)
            continue
        if isinstance(th, types.PhotoCachedSize):
            score = getattr(th, "w", 0) * getattr(th, "h", 0) or len(getattr(th, "bytes", b""))
            good.append((score, th))
        elif isinstance(th, types.PhotoSizeProgressive):
            score = getattr(th, "w", 0) * getattr(th, "h", 0) or max(getattr(th, "sizes", [0]))
            good.append((score, th))
        elif isinstance(th, types.PhotoSize):
            score = getattr(th, "w", 0) * getattr(th, "h", 0) or getattr(th, "size", 0)
            good.append((score, th))

    good.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in good], stripped


async def _extract_webm_frame(webm_bytes: bytes) -> Optional[bytes]:
    """Извлекает непрозрачный PNG-кадр из VP9 WebM (с сохранением альфа-канала)."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or not webm_bytes:
        return None

    with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as tmp:
        tmp.write(webm_bytes)
        tmp_path = tmp.name

    try:
        for decoder_args in (["-c:v", "libvpx-vp9"], []):
            for seek_time in ("0", "0.35", "0.7"):
                cmd = [
                    ffmpeg_bin,
                    "-v",
                    "error",
                ]
                if seek_time != "0":
                    cmd.extend(["-ss", seek_time])
                cmd.extend(decoder_args)
                cmd.extend([
                    "-i",
                    tmp_path,
                    "-frames:v",
                    "1",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    "png",
                    "-",
                ])
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                out, _ = await proc.communicate()
                if proc.returncode != 0 or not out:
                    if seek_time == "0":
                        break
                    continue
                try:
                    with Image.open(io.BytesIO(out)) as check_img:
                        if not _is_blank_image(check_img):
                            return out
                except Exception:
                    continue
    except Exception as exc:
        logger.debug("ffmpeg webm frame extract failed: %s", exc)
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
    return None


def _draw_background(draw: ImageDraw.ImageDraw, width: int, height: int, accent: Tuple[int, int, int]):
    grid_color = (20, 32, 54)
    for x in range(0, width, 40):
        draw.line([(x, 0), (x, height)], fill=grid_color, width=1)
    for y in range(0, height, 40):
        draw.line([(0, y), (width, y)], fill=grid_color, width=1)
    draw.rectangle([(0, 0), (width, 5)], fill=accent)


def _draw_emoji_icon(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    emo_key: str,
    x: int,
    y: int,
    size: int,
    emoji_images: Dict[str, Image.Image],
    font_fallback: ImageFont.ImageFont,
) -> bool:
    if emo_key in emoji_images:
        icon = _fit_icon(emoji_images[emo_key], size)
        img.alpha_composite(icon, (x, y))
        return True
    if emo_key == "paid:star":
        draw.rounded_rectangle([(x, y), (x + size, y + size)], radius=max(4, size // 4), fill=(113, 63, 18))
        draw.text((x + size / 2, y + size / 2), "★", font=font_fallback, fill=(253, 224, 71), anchor="mm")
        return True
    if emo_key.startswith("custom:"):
        draw.rounded_rectangle([(x, y), (x + size, y + size)], radius=max(4, size // 4), fill=(49, 46, 129))
        draw.text((x + size / 2, y + size / 2), "★", font=font_fallback, fill=(199, 210, 254), anchor="mm")
        return True
    return False


def _render_card_sync(
    stats: StatsResult,
    names: Dict[int, str],
    emoji_images: Dict[str, Image.Image],
    top_limit: int,
) -> bytes:
    width = 960
    pad = 36
    gap = 18

    top_receivers = stats.receivers.most_common(top_limit)
    top_messages = stats.top_messages[:5]
    top_emojis = stats.emojis.most_common(6)
    top_reactors = stats.reactors.most_common(min(top_limit, 5))

    receivers_rows = max(1, len(top_receivers))
    receivers_box_h = 68 + receivers_rows * 54 + 14

    msgs_rows = len(top_messages)
    msg_row_h = 58
    msgs_box_h = (64 + msgs_rows * msg_row_h + 12) if msgs_rows else 0

    bottom_rows = max(len(top_emojis), len(top_reactors), 1)
    bottom_box_h = 68 + max(3, min(bottom_rows, 6)) * 42 + 18

    height = 114 + 98 + 22 + receivers_box_h + 22 + bottom_box_h + 52
    if msgs_box_h:
        height += msgs_box_h + 22

    bg = (11, 18, 32)
    card_bg = (18, 28, 46)
    card_border = (34, 52, 82)
    text_main = TEXT_MAIN_RGB
    text_muted = (148, 163, 184)
    accent_cyan = (56, 189, 248)
    accent_blue = (99, 102, 241)
    bar_bg = (30, 41, 59)

    img = Image.new("RGBA", (width, height), bg + (255,))
    draw = ImageDraw.Draw(img)
    _draw_background(draw, width, height, accent_cyan)

    reg_path = _find_font(FONT_REGULAR_PATHS, bold=False)
    bold_path = _find_font(FONT_BOLD_PATHS, bold=True) or reg_path

    f_title = _load_font(bold_path, 32)
    f_sub = _load_font(reg_path, 16)
    f_kpi_val = _load_font(bold_path, 28)
    f_kpi_lbl = _load_font(reg_path, 14)
    f_sec = _load_font(bold_path, 19)
    f_row = _load_font(bold_path, 16)
    f_row_sub = _load_font(reg_path, 15)
    f_preview = _load_font(reg_path, 14)
    f_small = _load_font(reg_path, 13)

    # Header
    title_text = _truncate_text(draw, stats.chat_title, f_title, width - pad * 2 - 190)
    draw.text((pad, 28), title_text, font=f_title, fill=text_main)
    draw.text(
        (pad, 72),
        f"REACTION STATS  •  {datetime.now().strftime('%d.%m.%Y %H:%M')}",
        font=f_sub,
        fill=text_muted,
    )

    # Period badge
    badge_text = f"Период: {stats.period_label}"
    badge_w = int(draw.textlength(badge_text, font=f_row_sub)) + 28
    bx1 = width - pad - badge_w
    draw.rounded_rectangle(
        [(bx1, 34), (width - pad, 70)],
        radius=10,
        fill=(22, 42, 68),
        outline=accent_cyan,
        width=2,
    )
    draw.text((bx1 + 14, 43), badge_text, font=f_row_sub, fill=accent_cyan)

    # KPI cards row
    y = 114
    kpi_h = 98
    kpi_w = (width - pad * 2 - gap * 2) // 3
    avg = stats.total_reactions / stats.reacted_messages if stats.reacted_messages else 0.0
    kpis = [
        ("ВСЕГО РЕАКЦИЙ", f"{stats.total_reactions:,}".replace(",", " "), accent_cyan),
        (
            "СООБЩЕНИЙ С РЕАКЦ.",
            f"{stats.reacted_messages} / {stats.scanned_messages}",
            (129, 140, 248),
        ),
        ("РЕКОРД / СРЕДНЕЕ", f"{stats.top_msg_count}  ({avg:.1f})", (52, 211, 153)),
    ]
    for idx, (lbl, val, color) in enumerate(kpis):
        x0 = pad + idx * (kpi_w + gap)
        x1 = x0 + kpi_w
        draw.rounded_rectangle(
            [(x0, y), (x1, y + kpi_h)],
            radius=14,
            fill=card_bg,
            outline=card_border,
            width=1,
        )
        draw.rounded_rectangle([(x0, y + 14), (x0 + 4, y + kpi_h - 14)], radius=2, fill=color)
        draw.text((x0 + 18, y + 16), lbl, font=f_kpi_lbl, fill=text_muted)
        val_fit = _truncate_text(draw, val, f_kpi_val, kpi_w - 30)
        draw.text((x0 + 18, y + 44), val_fit, font=f_kpi_val, fill=text_main)

    # Top receivers panel
    y += kpi_h + 22
    draw.rounded_rectangle(
        [(pad, y), (width - pad, y + receivers_box_h)],
        radius=14,
        fill=card_bg,
        outline=card_border,
        width=1,
    )
    draw.text((pad + 20, y + 18), "Топ по полученным реакциям", font=f_sec, fill=text_main)

    if not top_receivers:
        draw.text((pad + 20, y + 66), "Нет данных за выбранный период", font=f_row_sub, fill=text_muted)
    else:
        max_cnt = top_receivers[0][1] or 1
        ry = y + 58
        bar_left = pad + 20
        bar_right = width - pad - 20
        bar_w = bar_right - bar_left

        for rank, (uid, count) in enumerate(top_receivers, start=1):
            name = names.get(uid, f"ID {uid}")
            pct = (count / stats.total_reactions * 100) if stats.total_reactions else 0.0
            right_txt = f"{count}  ({pct:.1f}%)"
            right_w = int(draw.textlength(right_txt, font=f_row_sub))

            rank_str = f"#{rank}  "
            name_fit = _truncate_text(draw, rank_str + name, f_row, bar_w - right_w - 16)
            draw.text((bar_left, ry), name_fit, font=f_row, fill=text_main)
            draw.text((bar_right - right_w, ry + 1), right_txt, font=f_row_sub, fill=accent_cyan)

            by0 = ry + 26
            by1 = by0 + 12
            draw.rounded_rectangle([(bar_left, by0), (bar_right, by1)], radius=6, fill=bar_bg)
            fill_w = max(12, int(bar_w * (count / max_cnt)))
            bar_color = accent_cyan if rank == 1 else (accent_blue if rank <= 3 else (71, 85, 105))
            draw.rounded_rectangle([(bar_left, by0), (bar_left + fill_w, by1)], radius=6, fill=bar_color)
            ry += 54

    # Top messages by reactions panel
    if msgs_box_h:
        y += receivers_box_h + 22
        draw.rounded_rectangle(
            [(pad, y), (width - pad, y + msgs_box_h)],
            radius=14,
            fill=card_bg,
            outline=card_border,
            width=1,
        )
        draw.text((pad + 20, y + 18), "Топ сообщений по реакциям", font=f_sec, fill=text_main)

        my = y + 58
        row_left = pad + 20
        row_right = width - pad - 20
        for rank, tm in enumerate(top_messages, start=1):
            author = names.get(tm.author_id, "Чат") if tm.author_id is not None else "Чат"
            author_clean = _truncate_text(draw, author, f_row, 250)

            right_tag = f"сообщение #{tm.msg_id}"
            right_w = int(draw.textlength(right_tag, font=f_row_sub))
            draw.text((row_right - right_w, my + 1), right_tag, font=f_row_sub, fill=(96, 165, 250))

            # Line 1: #1 Author • 10 реакций (icons)
            cx = row_left
            prefix_txt = f"#{rank}  {author_clean}"
            draw.text((cx, my), prefix_txt, font=f_row, fill=text_main)
            cx += int(draw.textlength(prefix_txt, font=f_row)) + 10

            count_txt = f"•  {tm.count} {_plural_reactions(tm.count)}"
            draw.text((cx, my + 1), count_txt, font=f_row_sub, fill=text_muted)
            cx += int(draw.textlength(count_txt, font=f_row_sub)) + 10

            max_icons_right = row_right - right_w - 16
            if tm.emojis and cx + 40 < max_icons_right:
                draw.text((cx, my + 1), "(", font=f_row_sub, fill=text_muted)
                cx += int(draw.textlength("(", font=f_row_sub)) + 3
                drawn_any = False
                for e_idx, (e_key, e_cnt) in enumerate(tm.emojis[:3]):
                    cnt_s = str(e_cnt)
                    item_w = 20 + 4 + int(draw.textlength(cnt_s, font=f_small)) + (8 if e_idx < min(len(tm.emojis), 3) - 1 else 0)
                    if cx + item_w + 10 > max_icons_right:
                        break
                    ok = _draw_emoji_icon(img, draw, e_key, cx, my + 1, 18, emoji_images, f_small)
                    if ok:
                        cx += 22
                    else:
                        fallback_s = _sanitize_for_font(e_key, f_small) or "*"
                        draw.text((cx, my + 2), fallback_s, font=f_small, fill=text_main)
                        cx += int(draw.textlength(fallback_s, font=f_small)) + 4
                    draw.text((cx, my + 2), cnt_s, font=f_small, fill=text_muted)
                    cx += int(draw.textlength(cnt_s, font=f_small)) + 8
                    drawn_any = True
                if drawn_any:
                    draw.text((cx - 4, my + 1), ")", font=f_row_sub, fill=text_muted)

            # Line 2: preview with attachment type e.g. "(изображение) ..."
            preview_fit = _truncate_text(draw, tm.preview, f_preview, row_right - row_left - 24)
            draw.text((row_left + 26, my + 25), preview_fit, font=f_preview, fill=(148, 163, 184))

            if rank < len(top_messages):
                draw.line([(row_left, my + 49), (row_right, my + 49)], fill=(26, 40, 64), width=1)
            my += msg_row_h

        y += msgs_box_h + 22
    else:
        y += receivers_box_h + 22

    # Bottom 2-column panels
    col_w = (width - pad * 2 - gap) // 2

    # Left: Top Emojis
    lx0, lx1 = pad, pad + col_w
    draw.rounded_rectangle(
        [(lx0, y), (lx1, y + bottom_box_h)],
        radius=14,
        fill=card_bg,
        outline=card_border,
        width=1,
    )
    draw.text((lx0 + 20, y + 18), "Топ реакций", font=f_sec, fill=text_main)

    if not top_emojis:
        draw.text((lx0 + 20, y + 66), "Реакций не найдено", font=f_row_sub, fill=text_muted)
    else:
        ey = y + 58
        max_e = top_emojis[0][1] or 1
        for emo_key, count in top_emojis:
            pct = (count / stats.total_reactions * 100) if stats.total_reactions else 0.0
            icon_x = lx0 + 20
            bar_x = icon_x + 36

            drawn = _draw_emoji_icon(img, draw, emo_key, icon_x, ey - 2, 26, emoji_images, f_row_sub)
            if drawn:
                eb_right = lx1 - 118
                eb_w = max(40, eb_right - bar_x)
                draw.rounded_rectangle([(bar_x, ey + 6), (eb_right, ey + 18)], radius=6, fill=bar_bg)
                fw = max(10, int(eb_w * (count / max_e)))
                draw.rounded_rectangle([(bar_x, ey + 6), (bar_x + fw, ey + 18)], radius=6, fill=accent_cyan)
            else:
                emo_label = _sanitize_for_font(emo_key, f_row_sub) or "Emoji"
                draw.text((icon_x, ey + 2), emo_label, font=f_row_sub, fill=text_main)

            stat_txt = f"{count} ({pct:.0f}%)"
            sw = int(draw.textlength(stat_txt, font=f_row_sub))
            draw.text((lx1 - 20 - sw, ey + 2), stat_txt, font=f_row_sub, fill=text_muted)
            ey += 42

    # Right: Top Reactors compact preview
    rx0, rx1 = lx1 + gap, width - pad
    draw.rounded_rectangle(
        [(rx0, y), (rx1, y + bottom_box_h)],
        radius=14,
        fill=card_bg,
        outline=card_border,
        width=1,
    )
    draw.text((rx0 + 20, y + 18), "Топ по выданным реакциям", font=f_sec, fill=text_main)

    if not top_reactors:
        draw.text((rx0 + 20, y + 66), "Данные недоступны", font=f_row_sub, fill=text_muted)
        draw.text((rx0 + 20, y + 92), "(авторы реакций скрыты)", font=f_small, fill=text_muted)
    else:
        ry = y + 58
        for rank, (uid, count) in enumerate(top_reactors, start=1):
            name = names.get(uid, f"ID {uid}")
            cnt_txt = f"{count}"
            cw = int(draw.textlength(cnt_txt, font=f_row))
            label = _truncate_text(draw, f"{rank}. {name}", f_row_sub, col_w - 40 - cw - 12)
            draw.text((rx0 + 20, ry + 2), label, font=f_row_sub, fill=text_main)
            draw.text((rx1 - 20 - cw, ry + 2), cnt_txt, font=f_row, fill=(129, 140, 248))
            ry += 42

    footer_y = height - 34
    draw.text((pad, footer_y), "@Scp079Modules  •  ReactionStats", font=f_small, fill=text_muted)

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()


def _render_reactors_card_sync(
    stats: StatsResult,
    names: Dict[int, str],
    top_limit: int,
) -> bytes:
    """Отдельная карточка с рейтингом пользователей, выдавших больше всего реакций."""
    width = 960
    pad = 36

    top_reactors = stats.reactors.most_common(top_limit)
    total_tracked = sum(stats.reactors.values())
    unique_reactors = len(stats.reactors)

    rows_count = max(1, len(top_reactors))
    list_box_h = 74 + rows_count * 62 + 16
    height = 114 + 98 + 22 + list_box_h + 52

    bg = (11, 18, 32)
    card_bg = (18, 28, 46)
    card_border = (34, 52, 82)
    text_main = TEXT_MAIN_RGB
    text_muted = (148, 163, 184)
    accent_purple = (129, 140, 248)
    accent_cyan = (56, 189, 248)
    accent_green = (52, 211, 153)
    bar_bg = (30, 41, 59)

    img = Image.new("RGBA", (width, height), bg + (255,))
    draw = ImageDraw.Draw(img)
    _draw_background(draw, width, height, accent_purple)

    reg_path = _find_font(FONT_REGULAR_PATHS, bold=False)
    bold_path = _find_font(FONT_BOLD_PATHS, bold=True) or reg_path

    f_title = _load_font(bold_path, 32)
    f_sub = _load_font(reg_path, 16)
    f_kpi_val = _load_font(bold_path, 28)
    f_kpi_lbl = _load_font(reg_path, 14)
    f_sec = _load_font(bold_path, 20)
    f_row = _load_font(bold_path, 18)
    f_row_sub = _load_font(reg_path, 15)
    f_small = _load_font(reg_path, 13)

    # Header
    title_text = _truncate_text(draw, "Топ по выданным реакциям", f_title, width - pad * 2 - 190)
    draw.text((pad, 28), title_text, font=f_title, fill=text_main)
    sub_text = _truncate_text(
        draw,
        f"{stats.chat_title}  •  {datetime.now().strftime('%d.%m.%Y %H:%M')}",
        f_sub,
        width - pad * 2 - 190,
    )
    draw.text((pad, 72), sub_text, font=f_sub, fill=text_muted)

    badge_text = f"Период: {stats.period_label}"
    badge_w = int(draw.textlength(badge_text, font=f_row_sub)) + 28
    bx1 = width - pad - badge_w
    draw.rounded_rectangle(
        [(bx1, 34), (width - pad, 70)],
        radius=10,
        fill=(30, 32, 68),
        outline=accent_purple,
        width=2,
    )
    draw.text((bx1 + 14, 43), badge_text, font=f_row_sub, fill=accent_purple)

    # KPI row
    y = 114
    kpi_h = 98
    gap = 18
    kpi_w = (width - pad * 2 - gap * 2) // 3
    leader_cnt = top_reactors[0][1] if top_reactors else 0
    kpis = [
        ("УЧТЕННЫХ РЕАКЦИЙ", f"{total_tracked:,}".replace(",", " "), accent_purple),
        ("АКТИВНЫХ УЧАСТНИКОВ", f"{unique_reactors}", accent_cyan),
        ("МАКСИМУМ ОТ ОДНОГО", f"{leader_cnt}", accent_green),
    ]
    for idx, (lbl, val, color) in enumerate(kpis):
        x0 = pad + idx * (kpi_w + gap)
        x1 = x0 + kpi_w
        draw.rounded_rectangle(
            [(x0, y), (x1, y + kpi_h)],
            radius=14,
            fill=card_bg,
            outline=card_border,
            width=1,
        )
        draw.rounded_rectangle([(x0, y + 14), (x0 + 4, y + kpi_h - 14)], radius=2, fill=color)
        draw.text((x0 + 18, y + 16), lbl, font=f_kpi_lbl, fill=text_muted)
        draw.text((x0 + 18, y + 44), val, font=f_kpi_val, fill=text_main)

    # Main list panel
    y += kpi_h + 22
    draw.rounded_rectangle(
        [(pad, y), (width - pad, y + list_box_h)],
        radius=14,
        fill=card_bg,
        outline=card_border,
        width=1,
    )
    draw.text((pad + 22, y + 18), "Кто чаще всего ставил реакции", font=f_sec, fill=text_main)

    if not top_reactors:
        draw.text(
            (pad + 22, y + 70),
            "Telegram не передал список авторов реакций для этого чата.",
            font=f_row_sub,
            fill=text_muted,
        )
    else:
        max_cnt = top_reactors[0][1] or 1
        ry = y + 66
        bar_left = pad + 22
        bar_right = width - pad - 22
        bar_w = bar_right - bar_left

        for rank, (uid, count) in enumerate(top_reactors, start=1):
            name = names.get(uid, f"ID {uid}")
            pct = (count / total_tracked * 100) if total_tracked else 0.0
            right_txt = f"{count}  ({pct:.1f}%)"
            right_w = int(draw.textlength(right_txt, font=f_row_sub))

            rank_color = (
                (250, 204, 21)
                if rank == 1
                else ((203, 213, 225) if rank == 2 else ((251, 146, 60) if rank == 3 else text_muted))
            )
            rank_txt = f"#{rank}"
            draw.text((bar_left, ry), rank_txt, font=f_row, fill=rank_color)
            name_x = bar_left + 46
            name_fit = _truncate_text(draw, name, f_row, bar_right - right_w - name_x - 16)
            draw.text((name_x, ry), name_fit, font=f_row, fill=text_main)
            draw.text((bar_right - right_w, ry + 2), right_txt, font=f_row_sub, fill=accent_purple)

            by0 = ry + 30
            by1 = by0 + 14
            draw.rounded_rectangle([(bar_left, by0), (bar_right, by1)], radius=7, fill=bar_bg)
            fill_w = max(14, int(bar_w * (count / max_cnt)))
            bar_color = accent_purple if rank == 1 else (accent_cyan if rank <= 3 else (71, 85, 105))
            draw.rounded_rectangle([(bar_left, by0), (bar_left + fill_w, by1)], radius=7, fill=bar_color)
            ry += 62

    footer_y = height - 34
    draw.text(
        (pad, footer_y),
        "@Scp079Modules  •  Учитываются доступные recent_reactions из API Telegram",
        font=f_small,
        fill=text_muted,
    )

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()


@loader.tds
class ReactionStatsMod(loader.Module):
    """Статистика реакций в чате."""

    strings = {
        "name": "ReactionStats",
        "cfg_default_period": "Default period when not specified (e.g. 24h, 7d, 30d, all)",
        "cfg_max_messages": "Max messages to scan per run",
        "cfg_top_limit": "How many users to show in top list (3–10)",
        "cfg_top_msgs_limit": "How many top messages to show (1–10)",
        "cfg_fetch_twemoji": "Download Twemoji and custom emoji icons for the card",
        "cfg_custom_emoji_as_alt": "Render custom emojis on the card via their alt Twemoji instead of stickers",
        "bad_period": (
            "❌ Invalid period <code>{period}</code>.\n"
            "Examples: <code>24h</code>, <code>3d</code>, <code>7d</code>, <code>30d</code>, <code>all</code>."
        ),
        "scanning": "📊 <b>Scanning reactions ({period}, up to {limit} msgs)...</b>",
        "empty": "ℹ️ No reactions found in this chat for <code>{period}</code> (scanned {scanned} msgs).",
        "caption_header": "📊 <b>ReactionStats — {chat}</b> (<code>{period}</code>)\n",
        "caption_summary": "💬 Scanned: <b>{scanned}</b> • With reactions: <b>{reacted}</b> • Total: <b>{total}</b>\n",
        "caption_top_emojis": "\n🔥 <b>Top reactions:</b> {emojis}\n",
        "caption_top_msgs": "\n🏆 <b>Top messages by reactions:</b>\n{rows}\n",
        "text_receivers": "\n👥 <b>Top receivers:</b>\n{rows}\n",
        "text_reactors": "\n⚡ <b>Top reactors:</b>\n{rows}\n",
    }

    strings_ru = {
        "cfg_default_period": "Период по умолчанию (например 24h, 7d, 30d, all)",
        "cfg_max_messages": "Максимум сообщений для сканирования за один запуск",
        "cfg_top_limit": "Сколько участников показывать в топе (3–10)",
        "cfg_top_msgs_limit": "Сколько топ-сообщений показывать (1–10)",
        "cfg_fetch_twemoji": "Подгружать иконки Twemoji и кастомных эмодзи для карточки",
        "cfg_custom_emoji_as_alt": "Отображать премиум-эмодзи на карточке через их alt-эмодзи Twemoji",
        "bad_period": (
            "❌ Неверный период <code>{period}</code>.\n"
            "Примеры: <code>24h</code>, <code>3d</code>, <code>7d</code>, <code>30d</code>, <code>all</code>."
        ),
        "scanning": "📊 <b>Сбор статистики ({period}, лимит {limit})...</b>",
        "empty": "ℹ️ За период <code>{period}</code> реакций нет (проверено: {scanned}).",
        "caption_header": "📊 <b>ReactionStats — {chat}</b> (<code>{period}</code>)\n",
        "caption_summary": "💬 Проверено: <b>{scanned}</b> • С реакциями: <b>{reacted}</b> • Всего: <b>{total}</b>\n",
        "caption_top_emojis": "\n🔥 <b>Топ реакций:</b> {emojis}\n",
        "caption_top_msgs": "\n🏆 <b>Топ сообщений по реакциям:</b>\n{rows}\n",
        "text_receivers": "\n👥 <b>Топ по полученным реакциям:</b>\n{rows}\n",
        "text_reactors": "\n⚡ <b>Топ по выданным реакциям:</b>\n{rows}\n",
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "default_period",
                "7d",
                doc=lambda: self.strings("cfg_default_period"),
                validator=loader.validators.String(),
            ),
            loader.ConfigValue(
                "max_messages",
                2000,
                doc=lambda: self.strings("cfg_max_messages"),
                validator=loader.validators.Integer(minimum=100, maximum=10000),
            ),
            loader.ConfigValue(
                "top_limit",
                5,
                doc=lambda: self.strings("cfg_top_limit"),
                validator=loader.validators.Integer(minimum=3, maximum=10),
            ),
            loader.ConfigValue(
                "top_msgs_limit",
                5,
                doc=lambda: self.strings("cfg_top_msgs_limit"),
                validator=loader.validators.Integer(minimum=1, maximum=10),
            ),
            loader.ConfigValue(
                "fetch_twemoji",
                True,
                doc=lambda: self.strings("cfg_fetch_twemoji"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "custom_emoji_as_alt",
                False,
                doc=lambda: self.strings("cfg_custom_emoji_as_alt"),
                validator=loader.validators.Boolean(),
            ),
        )
        self._twemoji_cache: Dict[str, Optional[Image.Image]] = {}
        self._custom_img_cache: Dict[str, Optional[Image.Image]] = {}
        self._custom_meta_cache: Dict[int, Tuple[str, bool]] = {}

    async def client_ready(self, client, db):
        self._client = client

    # --- Helpers ---

    @staticmethod
    def _parse_period(raw: str) -> Tuple[Optional[datetime], Optional[str]]:
        val = raw.strip().lower()
        if val in ("all", "все", "всё", "0"):
            return None, "all"
        match = PERIOD_RE.match(val)
        if not match:
            return None, None
        num = int(match.group(1))
        unit = match.group(2).lower()
        if num <= 0:
            return None, None

        now = datetime.now(timezone.utc)
        if unit == "h":
            return now - timedelta(hours=num), f"{num}h"
        if unit == "d":
            return now - timedelta(days=num), f"{num}d"
        if unit == "w":
            return now - timedelta(weeks=num), f"{num}w"
        if unit == "m":
            return now - timedelta(days=num * 30), f"{num}m"
        return None, None

    @staticmethod
    def _reaction_key(reaction) -> str:
        if isinstance(reaction, types.ReactionEmoji):
            return reaction.emoticon
        if isinstance(reaction, types.ReactionCustomEmoji):
            return f"custom:{reaction.document_id}"
        if isinstance(reaction, types.ReactionPaid):
            return "paid:star"
        return "?"

    def _format_reaction_html(self, key: str) -> str:
        if key.startswith("custom:"):
            doc_id_str = key.split(":", 1)[1]
            alt = "⭐"
            try:
                meta = self._custom_meta_cache.get(int(doc_id_str))
                if meta and meta[0]:
                    alt = meta[0]
            except ValueError:
                pass
            return f'<tg-emoji emoji-id="{doc_id_str}">{utils.escape_html(alt)}</tg-emoji>'
        if key == "paid:star":
            return "⭐"
        return utils.escape_html(key)

    @staticmethod
    def _extract_peer_id(peer) -> Optional[int]:
        if isinstance(peer, types.PeerUser):
            return peer.user_id
        if isinstance(peer, types.PeerChannel):
            return int(f"-100{peer.channel_id}")
        if isinstance(peer, types.PeerChat):
            return -peer.chat_id
        return None

    @staticmethod
    def _get_media_label(msg: Message) -> str:
        if getattr(msg, "photo", None):
            return "(изображение)"
        if getattr(msg, "gif", None):
            return "(GIF)"
        if getattr(msg, "video_note", None):
            return "(кружочек)"
        if getattr(msg, "video", None):
            return "(видео)"
        if getattr(msg, "voice", None):
            return "(голосовое)"
        if getattr(msg, "audio", None):
            return "(аудио)"
        if getattr(msg, "sticker", None):
            return "(стикер)"
        if getattr(msg, "poll", None):
            return "(опрос)"
        if getattr(msg, "geo", None) or getattr(msg, "venue", None):
            return "(геолокация)"
        if getattr(msg, "contact", None):
            return "(контакт)"
        if getattr(msg, "document", None):
            mime = getattr(msg.document, "mime_type", "") or ""
            if mime.startswith("image/"):
                return "(изображение)"
            if mime.startswith("video/"):
                return "(видео)"
            if mime.startswith("audio/"):
                return "(аудио)"
            return "(файл)"
        if getattr(msg, "media", None):
            if isinstance(msg.media, types.MessageMediaWebPage):
                return ""
            return "(медиа)"
        return ""

    @classmethod
    def _build_preview(cls, msg: Message, max_len: int = 70) -> str:
        text = (msg.raw_text or "").replace("\n", " ").strip()
        media_label = cls._get_media_label(msg)
        if media_label and text:
            combined = f"{media_label} {text}"
        elif media_label:
            combined = media_label
        else:
            combined = text or "(пустое сообщение)"
        if len(combined) > max_len:
            return combined[: max_len - 1] + "…"
        return combined

    async def _resolve_names(self, ids: List[int]) -> Dict[int, str]:
        names: Dict[int, str] = {}
        for uid in set(ids):
            try:
                ent = await self._client.get_entity(uid)
                if getattr(ent, "title", None):
                    names[uid] = ent.title
                else:
                    first = getattr(ent, "first_name", "") or ""
                    last = getattr(ent, "last_name", "") or ""
                    full = f"{first} {last}".strip()
                    names[uid] = full or getattr(ent, "username", None) or f"ID {uid}"
            except Exception:
                names[uid] = f"ID {uid}"
        return names

    @staticmethod
    def _extract_custom_meta(doc) -> Tuple[str, bool]:
        alt_emo = ""
        text_color = False
        attrs = getattr(doc, "attributes", None) or []
        for attr in attrs:
            if isinstance(attr, types.DocumentAttributeCustomEmoji):
                alt_emo = getattr(attr, "alt", "") or ""
                text_color = bool(getattr(attr, "text_color", False))
                return alt_emo, text_color
        for attr in attrs:
            if isinstance(attr, types.DocumentAttributeSticker):
                alt_emo = getattr(attr, "alt", "") or ""
                break
        return alt_emo, text_color

    async def _fetch_custom_docs(self, doc_ids: List[int]) -> Dict[int, types.Document]:
        docs_map: Dict[int, types.Document] = {}
        unique_ids = list(dict.fromkeys(doc_ids))
        for start in range(0, len(unique_ids), 50):
            chunk = unique_ids[start : start + 50]
            try:
                docs = await self._client(
                    functions.messages.GetCustomEmojiDocumentsRequest(document_id=chunk)
                )
                for doc in docs:
                    if isinstance(doc, types.Document):
                        docs_map[doc.id] = doc
                        self._custom_meta_cache[doc.id] = self._extract_custom_meta(doc)
            except Exception as exc:
                logger.debug("GetCustomEmojiDocumentsRequest failed: %s", exc)
        return docs_map

    async def _download_custom_thumb(self, doc, thumb_obj) -> Optional[bytes]:
        if isinstance(thumb_obj, types.PhotoCachedSize):
            return getattr(thumb_obj, "bytes", None) or None
        try:
            raw = await self._client.download_media(doc, file=bytes, thumb=thumb_obj)
            return raw or None
        except Exception as exc:
            logger.debug("download thumb failed for %s: %s", getattr(doc, "id", "?"), exc)
            return None

    async def _render_custom_doc_image(
        self,
        doc: types.Document,
        alt_emo: str,
        text_color: bool,
    ) -> Optional[Image.Image]:
        mime = (getattr(doc, "mime_type", "") or "").lower()
        good_thumbs, stripped_thumbs = _pick_doc_thumbs(doc)

        # 1. Статичные эмодзи: качаем оригинал (полное разрешение + прозрачность)
        if mime in ("image/webp", "image/png", "image/jpeg"):
            try:
                raw = await self._client.download_media(doc, file=bytes, thumb=None)
                if raw:
                    img = await asyncio.to_thread(_prepare_custom_icon, raw, text_color, False)
                    if img is not None:
                        return img
            except Exception as exc:
                logger.debug("download static custom emoji %s failed: %s", doc.id, exc)

        # 2. Видео-эмодзи (.webm): извлекаем кадр с альфой через ffmpeg (libvpx-vp9)
        if mime == "video/webm" and shutil.which("ffmpeg"):
            try:
                raw_webm = await self._client.download_media(doc, file=bytes, thumb=None)
                if raw_webm:
                    frame_png = await _extract_webm_frame(raw_webm)
                    if frame_png:
                        img = await asyncio.to_thread(_prepare_custom_icon, frame_png, text_color, False)
                        if img is not None:
                            return img
            except Exception as exc:
                logger.debug("download/decode webm custom emoji %s failed: %s", doc.id, exc)

        # 3. Обычные растровые превью (PhotoSize / PhotoSizeProgressive / PhotoCachedSize)
        for th in good_thumbs:
            raw_th = await self._download_custom_thumb(doc, th)
            if raw_th:
                img = await asyncio.to_thread(_prepare_custom_icon, raw_th, text_color, True)
                if img is not None:
                    return img

        # 4. PhotoStrippedSize (очень низкое разрешение, JPEG): используем только если нет alt-эмодзи
        if not alt_emo:
            for th in stripped_thumbs:
                raw_st = await self._download_custom_thumb(doc, th)
                if raw_st:
                    img = await asyncio.to_thread(_prepare_custom_icon, raw_st, text_color, True)
                    if img is not None:
                        return img

        return None

    async def _fetch_twemoji_one(
        self,
        session: aiohttp.ClientSession,
        emo: str,
    ) -> Optional[Image.Image]:
        for code in _emoji_to_twemoji_codes(emo):
            for base in TWEMOJI_BASES:
                url = f"{base}/{code}.png"
                try:
                    async with session.get(url) as resp:
                        if resp.status == 200:
                            data = await resp.read()
                            return Image.open(io.BytesIO(data)).convert("RGBA")
                except Exception:
                    continue
        return None

    async def _load_emoji_icons(
        self,
        keys: List[str],
        prefetched_docs: Optional[Dict[int, types.Document]] = None,
    ) -> Dict[str, Image.Image]:
        """Подгружает иконки для стандартных (Twemoji) и кастомных (Telegram) эмодзи."""
        if not self.config["fetch_twemoji"]:
            return {}

        force_alt = bool(self.config["custom_emoji_as_alt"])
        result: Dict[str, Image.Image] = {}
        standard_to_fetch: List[str] = []
        custom_ids_needed: List[int] = []
        custom_alt_map: Dict[str, str] = {}

        for k in dict.fromkeys(keys):
            if k in ("?", "paid:star"):
                continue
            if k.startswith("custom:"):
                try:
                    doc_id = int(k.split(":", 1)[1])
                except ValueError:
                    continue
                if force_alt:
                    meta = self._custom_meta_cache.get(doc_id)
                    if meta and meta[0]:
                        custom_alt_map[k] = meta[0]
                        if meta[0] not in standard_to_fetch:
                            standard_to_fetch.append(meta[0])
                    else:
                        custom_ids_needed.append(doc_id)
                    continue

                if k in self._custom_img_cache:
                    cached = self._custom_img_cache[k]
                    if cached is not None:
                        result[k] = cached
                    else:
                        meta = self._custom_meta_cache.get(doc_id)
                        if meta and meta[0]:
                            custom_alt_map[k] = meta[0]
                            if meta[0] not in standard_to_fetch:
                                standard_to_fetch.append(meta[0])
                    continue

                custom_ids_needed.append(doc_id)
            else:
                if k in self._twemoji_cache:
                    if self._twemoji_cache[k] is not None:
                        result[k] = self._twemoji_cache[k]
                else:
                    standard_to_fetch.append(k)

        if custom_ids_needed:
            docs_map = dict(prefetched_docs) if prefetched_docs else {}
            missing = [did for did in custom_ids_needed if did not in docs_map]
            if missing:
                docs_map.update(await self._fetch_custom_docs(missing))

            for doc_id in custom_ids_needed:
                key = f"custom:{doc_id}"
                doc = docs_map.get(doc_id)
                if doc is None:
                    continue

                alt_emo, text_color = self._custom_meta_cache.get(doc_id, ("", False))
                if force_alt:
                    if alt_emo:
                        custom_alt_map[key] = alt_emo
                        if alt_emo not in standard_to_fetch:
                            standard_to_fetch.append(alt_emo)
                    continue

                loaded = await self._render_custom_doc_image(doc, alt_emo, text_color)
                if loaded is not None:
                    self._custom_img_cache[key] = loaded
                    result[key] = loaded
                else:
                    self._custom_img_cache[key] = None
                    if alt_emo:
                        custom_alt_map[key] = alt_emo
                        if alt_emo not in standard_to_fetch:
                            standard_to_fetch.append(alt_emo)

        if standard_to_fetch:
            timeout = aiohttp.ClientTimeout(total=5)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                for emo in dict.fromkeys(standard_to_fetch):
                    if emo in self._twemoji_cache:
                        img_obj = self._twemoji_cache[emo]
                    else:
                        img_obj = await self._fetch_twemoji_one(session, emo)
                        if img_obj is not None:
                            self._twemoji_cache[emo] = img_obj
                    if img_obj is not None:
                        result[emo] = img_obj

        for custom_key, alt_emo in custom_alt_map.items():
            if alt_emo in result:
                result[custom_key] = result[alt_emo]

        return result

    @staticmethod
    def _build_msg_link(chat, msg_id: int) -> Optional[str]:
        username = getattr(chat, "username", None)
        if username:
            return f"https://t.me/{username}/{msg_id}"
        chat_id = getattr(chat, "id", None)
        if chat_id and isinstance(chat, types.Channel):
            return f"https://t.me/c/{chat_id}/{msg_id}"
        return None

    async def _collect_stats(
        self,
        chat,
        since: Optional[datetime],
        period_label: str,
        limit: int,
        top_msgs_limit: int,
    ) -> StatsResult:
        title = (
            getattr(chat, "title", None)
            or getattr(chat, "first_name", None)
            or str(getattr(chat, "id", "Chat"))
        )
        res = StatsResult(chat_title=title, period_label=period_label)
        msg_candidates: List[TopMessage] = []

        try:
            async for msg in self._client.iter_messages(chat, limit=limit):
                if since is not None and msg.date:
                    msg_dt = msg.date if msg.date.tzinfo else msg.date.replace(tzinfo=timezone.utc)
                    if msg_dt < since:
                        break

                res.scanned_messages += 1
                reactions = getattr(msg, "reactions", None)
                if not reactions or not getattr(reactions, "results", None):
                    continue

                msg_total = 0
                msg_emoji_list: List[Tuple[str, int]] = []
                for rc in reactions.results:
                    cnt = getattr(rc, "count", 0) or 0
                    if cnt <= 0:
                        continue
                    key = self._reaction_key(rc.reaction)
                    res.emojis[key] += cnt
                    msg_total += cnt
                    msg_emoji_list.append((key, cnt))

                if msg_total <= 0:
                    continue

                res.reacted_messages += 1
                res.total_reactions += msg_total

                author_id = msg.sender_id
                if author_id is None and getattr(msg, "post_author", None):
                    author_id = getattr(chat, "id", None)
                if author_id is not None:
                    res.receivers[author_id] += msg_total

                recent = getattr(reactions, "recent_reactions", None) or []
                for rr in recent:
                    reactor_id = self._extract_peer_id(getattr(rr, "peer_id", None))
                    if reactor_id is not None:
                        res.reactors[reactor_id] += 1

                msg_candidates.append(
                    TopMessage(
                        msg_id=msg.id,
                        count=msg_total,
                        author_id=author_id,
                        preview=self._build_preview(msg, max_len=70),
                        emojis=sorted(msg_emoji_list, key=lambda x: x[1], reverse=True)[:5],
                    )
                )
        except FloodWaitError as e:
            await asyncio.sleep(min(e.seconds, 10))
        except RPCError:
            pass

        msg_candidates.sort(key=lambda m: m.count, reverse=True)
        res.top_messages = msg_candidates[:top_msgs_limit]
        return res

    # --- Command ---

    @loader.command(
        ru_doc="[период] [-l лимит] [-t] — статистика реакций (24h/7d/30d/all, -l лимит, -t текстом)",
        alias="reactstats",
    )
    async def rstats(self, message: Message):
        """[period] [-l limit] [-t] — reaction stats (24h/7d/30d/all, -l limit, -t text only)"""
        tokens = utils.get_args(message)
        period_raw = self.config["default_period"]
        limit = self.config["max_messages"]
        text_only = False

        i = 0
        while i < len(tokens):
            tok = tokens[i]
            low = tok.lower()
            if low in ("-t", "--text"):
                text_only = True
                i += 1
            elif low in ("-l", "--limit") and i + 1 < len(tokens) and tokens[i + 1].isdigit():
                limit = max(50, min(int(tokens[i + 1]), 10000))
                i += 2
            else:
                period_raw = tok
                i += 1

        since, period_label = self._parse_period(period_raw)
        if period_label is None:
            await utils.answer(
                message,
                self.strings("bad_period").format(period=utils.escape_html(period_raw)),
            )
            return

        status_msg = await utils.answer(
            message,
            self.strings("scanning").format(period=period_label, limit=limit),
        )

        chat = await message.get_chat()
        top_msgs_limit = self.config["top_msgs_limit"]
        stats = await self._collect_stats(chat, since, period_label, limit, top_msgs_limit)

        if stats.total_reactions == 0:
            await utils.answer(
                status_msg,
                self.strings("empty").format(
                    period=period_label,
                    scanned=stats.scanned_messages,
                ),
            )
            return

        top_limit = self.config["top_limit"]
        recv_ids = [uid for uid, _ in stats.receivers.most_common(top_limit)]
        react_ids = [uid for uid, _ in stats.reactors.most_common(top_limit)]
        msg_author_ids = [
            tm.author_id for tm in stats.top_messages if tm.author_id is not None
        ]
        all_names = await self._resolve_names(recv_ids + react_ids + msg_author_ids)

        emoji_keys = [k for k, _ in stats.emojis.most_common(6)]
        for tm in stats.top_messages[:5]:
            for e_key, _ in tm.emojis[:3]:
                if e_key not in emoji_keys:
                    emoji_keys.append(e_key)

        custom_doc_ids: List[int] = []
        for k in emoji_keys:
            if k.startswith("custom:"):
                try:
                    custom_doc_ids.append(int(k.split(":", 1)[1]))
                except ValueError:
                    pass

        prefetched_docs: Dict[int, types.Document] = {}
        if custom_doc_ids:
            prefetched_docs = await self._fetch_custom_docs(custom_doc_ids)

        top_emojis_html = "  ".join(
            f"{self._format_reaction_html(k)} <b>{c}</b>"
            for k, c in stats.emojis.most_common(6)
        )

        caption = self.strings("caption_header").format(
            chat=utils.escape_html(stats.chat_title),
            period=period_label,
        )
        caption += self.strings("caption_summary").format(
            scanned=stats.scanned_messages,
            reacted=stats.reacted_messages,
            total=stats.total_reactions,
        )
        if top_emojis_html:
            caption += self.strings("caption_top_emojis").format(emojis=top_emojis_html)

        if text_only:
            if recv_ids:
                rows = "\n".join(
                    f"{idx}. <b>{utils.escape_html(all_names.get(uid, str(uid)))}</b> — {cnt}"
                    for idx, (uid, cnt) in enumerate(stats.receivers.most_common(top_limit), 1)
                )
                caption += self.strings("text_receivers").format(rows=rows)
            if react_ids:
                rows = "\n".join(
                    f"{idx}. <b>{utils.escape_html(all_names.get(uid, str(uid)))}</b> — {cnt}"
                    for idx, (uid, cnt) in enumerate(stats.reactors.most_common(top_limit), 1)
                )
                caption += self.strings("text_reactors").format(rows=rows)

        if stats.top_messages:
            msg_rows = []
            for idx, tm in enumerate(stats.top_messages, 1):
                link = self._build_msg_link(chat, tm.msg_id)
                preview_esc = utils.escape_html(tm.preview)
                if link:
                    msg_rows.append(
                        f'{idx}. <b>{tm.count}</b> — <a href="{link}">{preview_esc}</a>'
                    )
                else:
                    msg_rows.append(
                        f"{idx}. <b>{tm.count}</b> — #{tm.msg_id} {preview_esc}"
                    )
            caption += self.strings("caption_top_msgs").format(rows="\n".join(msg_rows))

        if text_only:
            await utils.answer(status_msg, caption)
            return

        emoji_images = await self._load_emoji_icons(emoji_keys, prefetched_docs=prefetched_docs)

        files_to_send: List[io.BytesIO] = []
        if stats.reactors:
            card_main, card_reactors = await asyncio.gather(
                asyncio.to_thread(
                    _render_card_sync,
                    stats,
                    all_names,
                    emoji_images,
                    top_limit,
                ),
                asyncio.to_thread(
                    _render_reactors_card_sync,
                    stats,
                    all_names,
                    top_limit,
                ),
            )
            buf_main = io.BytesIO(card_main)
            buf_main.name = "reaction_stats.png"
            buf_reactors = io.BytesIO(card_reactors)
            buf_reactors.name = "top_reactors.png"
            files_to_send = [buf_main, buf_reactors]
        else:
            card_main = await asyncio.to_thread(
                _render_card_sync,
                stats,
                all_names,
                emoji_images,
                top_limit,
            )
            buf_main = io.BytesIO(card_main)
            buf_main.name = "reaction_stats.png"
            files_to_send = [buf_main]

        if len(caption) > 1020:
            caption = caption[:1017] + "..."

        await self._client.send_file(
            message.chat_id,
            files_to_send if len(files_to_send) > 1 else files_to_send[0],
            caption=caption,
            parse_mode="html",
        )
        await status_msg.delete()
