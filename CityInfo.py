# meta developer: @Scp079Modules
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/cityinfo_banner.jpg
# meta desc: Подробная информация о городах, сёлах, регионах + погода
# License: MIT - You can modify this file but must keep author credit

import asyncio
import math
import re
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None  # type: ignore

import aiohttp
from hikkatl.types import Message

from .. import loader, utils
from ..inline.types import InlineCall


USER_AGENT = "CityInfoHikka/3.0 (https://t.me/Scp079Modules; aiohttp)"
CACHE_MAX_SIZE = 50
WEATHER_TTL = 900  # 15 минут
NOMINATIM_MIN_INTERVAL = 1.05  # уважаем лимит OSM (1 req/sec)

WMO_RU: Dict[int, str] = {
    0: "☀️ Ясно",
    1: "🌤 Преим. ясно",
    2: "⛅ Перем. облачность",
    3: "☁️ Пасмурно",
    45: "🌫 Туман",
    48: "🌫 Инейный туман",
    51: "🌦 Слабая морось",
    53: "🌦 Морось",
    55: "🌧 Сильная морось",
    56: "🌧 Ледяная морось",
    57: "🌧 Сильн. лед. морось",
    61: "🌧 Слабый дождь",
    63: "🌧 Дождь",
    65: "🌧 Сильный дождь",
    66: "🌧 Ледяной дождь",
    67: "🌧 Сильн. лед. дождь",
    71: "🌨 Слабый снег",
    73: "🌨 Снег",
    75: "❄️ Сильный снег",
    77: "🌨 Снежные зёрна",
    80: "🌦 Слабый ливень",
    81: "🌧 Ливень",
    82: "⛈ Сильный ливень",
    85: "🌨 Слабый снегопад",
    86: "❄️ Сильный снегопад",
    95: "⛈ Гроза",
    96: "⛈ Гроза с градом",
    99: "⛈ Гроза с сильным градом",
}

WMO_EN: Dict[int, str] = {
    0: "☀️ Clear",
    1: "🌤 Mostly clear",
    2: "⛅ Partly cloudy",
    3: "☁️ Overcast",
    45: "🌫 Fog",
    48: "🌫 Rime fog",
    51: "🌦 Light drizzle",
    53: "🌦 Drizzle",
    55: "🌧 Heavy drizzle",
    56: "🌧 Freezing drizzle",
    57: "🌧 Heavy freezing drizzle",
    61: "🌧 Light rain",
    63: "🌧 Rain",
    65: "🌧 Heavy rain",
    66: "🌧 Freezing rain",
    67: "🌧 Heavy freezing rain",
    71: "🌨 Light snow",
    73: "🌨 Snow",
    75: "❄️ Heavy snow",
    77: "🌨 Snow grains",
    80: "🌦 Light showers",
    81: "🌧 Showers",
    82: "⛈ Heavy showers",
    85: "🌨 Light snow showers",
    86: "❄️ Heavy snow showers",
    95: "⛈ Thunderstorm",
    96: "⛈ Thunderstorm + hail",
    99: "⛈ Severe thunderstorm + hail",
}

PLACE_TYPES_RU: Dict[str, str] = {
    # GeoNames feature codes
    "PPLC": "Столица государства",
    "PPLA": "Адм. центр 1-го уровня",
    "PPLA2": "Адм. центр 2-го уровня",
    "PPLA3": "Адм. центр 3-го уровня",
    "PPLA4": "Адм. центр 4-го уровня",
    "PPL": "Населённый пункт",
    "PPLG": "Резиденция правительства",
    "PPLS": "Населённые пункты",
    "PPLX": "Район / квартал",
    "PPLL": "Посёлок / местность",
    "ADM1": "Регион / штат",
    "ADM2": "Район / округ",
    # OSM Nominatim types / addresstypes
    "country": "Государство",
    "state": "Штат / регион",
    "province": "Провинция / область",
    "region": "Регион",
    "county": "Округ / район",
    "district": "Район",
    "municipality": "Муниципалитет",
    "city": "Город",
    "town": "Небольшой город / посёлок",
    "village": "Село / деревня",
    "hamlet": "Деревня / хутор",
    "suburb": "Район города",
    "quarter": "Квартал",
    "neighbourhood": "Микрорайон",
    "isolated_dwelling": "Хутор / заимка",
    "locality": "Местность / урочище",
    "island": "Остров",
    "administrative": "Административная единица",
}

PLACE_TYPES_EN: Dict[str, str] = {
    "PPLC": "Capital city",
    "PPLA": "1st-order admin center",
    "PPLA2": "2nd-order admin center",
    "PPLA3": "3rd-order admin center",
    "PPLA4": "4th-order admin center",
    "PPL": "Populated place",
    "PPLG": "Seat of government",
    "PPLS": "Populated places",
    "PPLX": "City district",
    "PPLL": "Populated locality",
    "ADM1": "State / Region",
    "ADM2": "County / District",
    "country": "Country",
    "state": "State / Region",
    "province": "Province",
    "region": "Region",
    "county": "County / District",
    "district": "District",
    "municipality": "Municipality",
    "city": "City",
    "town": "Town",
    "village": "Village",
    "hamlet": "Hamlet",
    "suburb": "Suburb",
    "quarter": "Quarter",
    "neighbourhood": "Neighbourhood",
    "isolated_dwelling": "Isolated dwelling",
    "locality": "Locality",
    "island": "Island",
    "administrative": "Administrative division",
}

ALLOWED_OSM_CATEGORIES = {"place", "boundary"}
ALLOWED_OSM_TYPES = {
    "country",
    "state",
    "province",
    "region",
    "county",
    "district",
    "municipality",
    "city",
    "town",
    "village",
    "hamlet",
    "suburb",
    "quarter",
    "isolated_dwelling",
    "locality",
    "island",
    "administrative",
}

# Wikidata area unit QIDs -> multiplier to km²
AREA_UNIT_TO_KM2: Dict[str, float] = {
    "Q712226": 1.0,          # square kilometre
    "Q25343": 1e-6,          # square metre
    "Q35852": 0.01,          # hectare
    "Q232291": 2.58998811,   # square mile
    "Q81292": 0.0040468564,  # acre
}

# Ключи инфобокса Википедии (в нижнем регистре)
INFOBOX_FOUNDED_KEYS = (
    "основан",
    "основана",
    "основано",
    "дата основания",
    "год основания",
    "образован",
    "образована",
    "образовано",
    "дата образования",
    "заложен",
    "заложена",
    "заложено",
    "дата вхождения",
    "founded",
    "established_date",
    "established_date1",
    "established",
    "settled",
    "admissiondate",
    "date_founded",
)

INFOBOX_MENTION_KEYS = (
    "первое упоминание",
    "известен с",
    "известна с",
    "известно с",
    "упоминается с",
    "first_mention",
    "first mentioned",
)

INFOBOX_AREA_KEYS = (
    "площадь",
    "area_total_km2",
    "totalareakm2",
    "area_km2",
)

INFOBOX_ELEV_KEYS = (
    "высота центра",
    "высота нп",
    "высота над уровнем моря",
    "elevation_m",
    "elevation_max_m",
)

INFOBOX_POP_KEYS = (
    "население",
    "population_total",
    "population",
    "2020pop",
)

_WIKIDATA_TIME_RE = re.compile(r"^([+-])(\d+)-(\d{2})-(\d{2})")
_ROMAN_CENTURY_RE = re.compile(
    r"(?:(начал[ое]|середин[ае]|кон[ец]ц[ае]?|конец|первая\s+половина|"
    r"вторая\s+половина|первой\s+половине|второй\s+половине)\s+)?"
    r"([IVX]{1,5})\s*(?:[—–−-]\s*[IVX]{1,5}\s*)?(?:век[аеу]?|вв?\.?)"
    r"(?:\s*(до\s*н\.?\s*э\.?))?",
    re.I,
)
_EN_CENTURY_RE = re.compile(
    r"(?:(early|mid|late)\s+)?(\d{1,2})(?:st|nd|rd|th)\s+century"
    r"(?:\s*(B\.?C\.?E?\.?))?",
    re.I,
)
_DECADE_RU_RE = re.compile(r"(?<!\d)(\d{3}0)\s*[-—–]?(?:е|х)\s*(?:год(?:ы|ах|ов)|гг\.?)?", re.I)
_DECADE_EN_RE = re.compile(r"(?<!\d)(\d{3}0)s\b", re.I)
_EXACT_YEAR_RE = re.compile(
    r"(?<!\d)(\d{1,4})(?!\d)\s*(?:год[ауе]?|г\.?)?\s*(до\s*н\.?\s*э\.?|B\.?C\.?E?\.?)?",
    re.I,
)

# Регулярки для поиска года/века в тексте статьи (вводная часть + раздел История)
_TEXT_EXACT_PATTERNS = (
    # основан / заложен / учреждён / возник / появился
    (
        "founded",
        re.compile(
            r"(?:основан[аоы]?|основание|заложен[аоы]?|учрежд[её]н[аоы]?|"
            r"возник(?:ла|ло|ли)?|появил(?:ся|ась|ось|ись))\s*"
            r"(?:в\s+|около\s+|примерно\s+|ориентировочно\s+в\s+)?"
            r"(?:\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|"
            r"июля|августа|сентября|октября|ноября|декабря)\s+)?"
            r"(\d{1,4})(?!\d)(?!\s*[-—–]?(?:х|е)\b)\s*(?:год[ауе]?|г\.?)?\s*(до\s*н\.?\s*э\.?)?",
            re.I | re.S,
        ),
    ),
    # село/деревня/посёлок/город образован(о/а) в YYYY
    (
        "founded",
        re.compile(
            r"(?:село|деревня|пос[её]лок|город|хутор|станица|аул|поселение|"
            r"насел[её]нный\s+пункт|штат|республика|область)[^.]{0,60}?"
            r"(?:образован[ао]?|основан[ао]?|создан[ао]?)\s*"
            r"(?:в\s+|около\s+)?"
            r"(?:\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|"
            r"июля|августа|сентября|октября|ноября|декабря)\s+)?"
            r"(\d{1,4})(?!\d)(?!\s*[-—–]?(?:х|е)\b)\s*(?:год[ауе]?|г\.?)?\s*(до\s*н\.?\s*э\.?)?",
            re.I | re.S,
        ),
    ),
    # впервые упомянут / упоминается / известен с / на карте YYYY
    (
        "mention",
        re.compile(
            r"(?:(?:впервые\s+упомянут[аоы]?|впервые\s+упоминается|"
            r"первое\s+упоминание)[^.\d]{0,45}?|"
            r"извест(?:ен|на|но|ны)\s+с\s*|"
            r"упоминается\s+(?:с|в\s+документах|в\s+писцовых\s+книгах|"
            r"в\s+летописи|в\s+переписи|в\s+ревизии)[^.\d]{0,25}?|"
            r"нанесен[ао]?\s+на\s+карту\s+в\s+|обозначен[ао]?\s+на\s+карте\s+)"
            r"(?:в\s+|около\s+|с\s+|за\s+)?"
            r"(\d{1,4})(?!\d)(?!\s*[-—–]?(?:х|е)\b)\s*(?:год[ауе]?|г\.?)?\s*(до\s*н\.?\s*э\.?)?",
            re.I | re.S,
        ),
    ),
    # YYYY год — основан / первое упоминание
    (
        "founded",
        re.compile(
            r"(?<!\d)(\d{1,4})(?!\d)(?!\s*[-—–]?(?:х|е)\b)\s*(?:год[ауе]?|г\.?)\s*(до\s*н\.?\s*э\.?)?\s*"
            r"(?:[—–−-]?\s*)?(?:основан[ао]?|основание|заложен[ао]?|учрежд|"
            r"дата\s+основания|founded|established)",
            re.I | re.S,
        ),
    ),
    # EN: founded / established / settled / first mentioned
    (
        "founded",
        re.compile(
            r"(?:founded|established|settled|admitted\s+to\s+the\s+union)\s+"
            r"(?:in\s+|on\s+|around\s+|c\.\s*)?"
            r"(?:(?:[A-Za-z]+\s+\d{1,2},?\s+)|(?:\d{1,2}\s+[A-Za-z]+\s+))?"
            r"(?<!\d)(\d{1,4})(?!\d)(?!s\b)\s*(B\.?C\.?E?\.?)?",
            re.I | re.S,
        ),
    ),
    (
        "mention",
        re.compile(
            r"(?:first\s+mentioned|earliest\s+mention)\s+(?:in\s+|around\s+)?"
            r"(?<!\d)(\d{1,4})(?!\d)(?!s\b)\s*(B\.?C\.?E?\.?)?",
            re.I | re.S,
        ),
    ),
)

_TEXT_APPROX_PATTERNS = (
    # основано в 1920-х годах
    (
        "founded",
        "decade",
        re.compile(
            r"(?:основан[аоы]?|возник(?:ла|ло)?|появил(?:ся|ась|ось)|образован[ао]?)\s*"
            r"(?:в\s+)(\d{3}0)\s*[-—–]?х\s*(?:годах|гг\.?)",
            re.I,
        ),
    ),
    # основано в [начале/середине/конце] XVII века
    (
        "founded",
        "century_ru",
        re.compile(
            r"(?:основан[аоы]?|возник(?:ла|ло)?|появил(?:ся|ась|ось)|"
            r"образован[ао]?|заселял(?:ся|ась|ось))\s*"
            r"(?:в\s+|во\s+)?"
            r"(?:(начале|середине|конце|первой\s+половине|второй\s+половине)\s+)?"
            r"([IVX]{1,5})\s*(?:век[ае]|в\.)",
            re.I,
        ),
    ),
    # впервые упоминается в [начале/середине/конце] XVII века
    (
        "mention",
        "century_ru",
        re.compile(
            r"(?:впервые\s+упомянут[ао]?|впервые\s+упоминается|извест(?:ен|на|но)\s+с)\s*"
            r"(?:в\s+|во\s+|с\s+)?"
            r"(?:(начале|середине|конце|начала|середины|конца)\s+)?"
            r"([IVX]{1,5})\s*(?:век[ае]|в\.)",
            re.I,
        ),
    ),
    # в конце XIX века было основано село
    (
        "founded",
        "century_ru",
        re.compile(
            r"(?:в\s+|во\s+)"
            r"(?:(начале|середине|конце|первой\s+половине|второй\s+половине)\s+)?"
            r"([IVX]{1,5})\s*(?:век[ае]|в\.)[^.]{0,45}?"
            r"(?:основан[ао]?|возник(?:ла|ло)?|появил(?:ся|ась|ось))",
            re.I,
        ),
    ),
)

_ROMAN_MAP = (
    (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"),
    (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
    (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
)


def _to_roman(num: int) -> str:
    if num <= 0 or num > 3999:
        return str(num)
    out = []
    for val, sym in _ROMAN_MAP:
        while num >= val:
            out.append(sym)
            num -= val
    return "".join(out)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Расстояние между двумя точками на Земле в километрах."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = (
        math.sin(dp / 2.0) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    )
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def _country_flag(country_code: str) -> str:
    """ISO 3166-1 alpha-2 код страны -> флаг-эмодзи."""
    cc = (country_code or "").strip().upper()
    if len(cc) != 2 or not cc.isalpha():
        return "🏙"
    return "".join(chr(0x1F1E6 + ord(ch) - ord("A")) for ch in cc)


def _fmt_int(value: Optional[int]) -> str:
    if value is None:
        return "—"
    return f"{value:,}".replace(",", " ")


def _fmt_temp(value: Any, decimals: int = 0) -> str:
    if value is None:
        return "—"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    if decimals == 0:
        return f"{round(num)}°"
    return f"{num:.{decimals}f}°"


def _fmt_val(value: Any, suffix: str = "", decimals: Optional[int] = None) -> str:
    if value is None:
        return "—"
    if decimals is not None:
        try:
            num = float(value)
            s = str(round(num)) if decimals == 0 else f"{num:.{decimals}f}"
            return f"{s}{suffix}"
        except (TypeError, ValueError):
            return "—"
    return f"{value}{suffix}"


def _join_lines_safe(lines: List[str], limit: int = 4000, suffix: str = "…") -> str:
    """Безопасная склейка HTML-строк без разрезания тегов."""
    out: List[str] = []
    total = 0
    max_len = limit - len(suffix) - 1
    for line in lines:
        add = len(line) + (1 if out else 0)
        if total + add > max_len:
            if out:
                out.append(suffix)
            break
        out.append(line)
        total += add
    return "\n".join(out)


def _normalize_period_prefix_ru(prefix: Optional[str]) -> str:
    if not prefix:
        return ""
    low = prefix.strip().lower()
    if low.startswith("начал"):
        return "начало "
    if low.startswith("середин"):
        return "середина "
    if low.startswith("кон"):
        return "конец "
    if "перв" in low:
        return "1-я пол. "
    if "втор" in low:
        return "2-я пол. "
    return ""


def _clean_wikitext_value(raw: str) -> str:
    """Очищает значение параметра инфобокса Wikipedia от разметки и сносок."""
    if not raw:
        return ""
    text = re.sub(r"<!--.*?-->", " ", raw, flags=re.S)
    text = re.sub(r"<ref\b[^>]*>.*?</ref>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<ref\b[^>]*/>", " ", text, flags=re.I)

    # Раскрываем популярные шаблоны дат перед удалением прочих шаблонов
    def _date_tpl_repl(m: re.Match) -> str:
        body = m.group(1)
        nums = re.findall(r"(?<!\d)(\d{3,4})(?!\d)", body)
        for n in nums:
            y = int(n)
            if 100 <= y <= datetime.now().year + 1:
                return f" {y} "
        return " "

    text = re.sub(
        r"\{\{\s*(?:дата|date|start\s+date(?:\s+and\s+age)?|год|сс|oldstyledate|"
        r"дата\s+основания|дд|гг)\s*\|([^{}]*)\}\}",
        _date_tpl_repl,
        text,
        flags=re.I,
    )

    # Раскрываем [[ссылка|текст]] -> текст и [[текст]] -> текст
    text = re.sub(r"\[\[[^\]|]+\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)

    # Убираем оставшиеся вложенные шаблоны {{...}}
    for _ in range(4):
        new_text = re.sub(r"\{\{[^{}]*\}\}", " ", text)
        if new_text == text:
            break
        text = new_text

    # Убираем HTML-теги и вики-выделение
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"'{2,3}", "", text)
    text = text.replace("&nbsp;", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_infobox_params(wikitext: str) -> Dict[str, str]:
    """
    Извлекает словарь {ключ_в_нижнем_регистре: очищенное_значение}
    из первого инфобокса (карточки) в шапке статьи Wikipedia.
    """
    if not wikitext:
        return {}

    start_m = re.search(
        r"\{\{\s*(?:НП|Город|Административная|Штат|Регион|Страна|Государство|"
        r"Округ|Район|Муниципальное|Поселение|Субъект|Infobox)",
        wikitext,
        re.I,
    )
    if not start_m:
        start_m = re.search(r"\{\{[^{}\n]+\n\s*\|", wikitext)
        if not start_m:
            return {}

    pos = start_m.start()
    depth = 0
    end_pos = len(wikitext)
    i = pos
    while i < len(wikitext) - 1:
        pair = wikitext[i : i + 2]
        if pair == "{{":
            depth += 1
            i += 2
            continue
        if pair == "}}":
            depth -= 1
            i += 2
            if depth <= 0:
                end_pos = i - 2
                break
            continue
        i += 1

    block = wikitext[pos + 2 : end_pos]

    params: Dict[str, str] = {}
    parts: List[str] = []
    cur: List[str] = []
    b_depth = 0
    l_depth = 0
    j = 0
    while j < len(block):
        pair = block[j : j + 2]
        if pair == "{{":
            b_depth += 1
            cur.append(pair)
            j += 2
            continue
        if pair == "}}" and b_depth > 0:
            b_depth -= 1
            cur.append(pair)
            j += 2
            continue
        if pair == "[[":
            l_depth += 1
            cur.append(pair)
            j += 2
            continue
        if pair == "]]" and l_depth > 0:
            l_depth -= 1
            cur.append(pair)
            j += 2
            continue
        ch = block[j]
        if ch == "|" and b_depth == 0 and l_depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        j += 1
    if cur:
        parts.append("".join(cur))

    for part in parts[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = re.sub(r"\s+", " ", k).strip().lower()
        if not key:
            continue
        val = _clean_wikitext_value(v)
        if val and key not in params:
            params[key] = val

    return params


@loader.tds
class CityInfoMod(loader.Module):
    """Detailed city, village & region info + weather forecast (24h / 7 days)"""

    strings = {
        "name": "CityInfo",
        "lang": "en",
        "usage": (
            "ℹ️ <b>Usage:</b>\n"
            "<code>{}cityinfo &lt;place&gt;</code>\n"
            "<code>{}cityinfo Paris, Texas</code>\n\n"
            "Shows detailed info about a city, village or region "
            "(population, area, density, elevation, founded year, local time, "
            "coordinates, summary) and 24-hour / 7-day weather forecast."
        ),
        "searching": "🔎 Searching for <b>{}</b>…",
        "not_found": "❌ Place <b>{}</b> not found.",
        "corrected": "✏️ Corrected: <i>{}</i> → <b>{}</b>",
        "btn_day": "🌤 24 hours",
        "btn_week": "📅 7 days",
        "btn_switch": "🔀 Other ({})",
        "btn_back": "⬅️ Info",
        "btn_refresh": "🔄 Refresh",
        "btn_delete": "🗑 Delete",
        "loading_weather": "⏳ Loading weather…",
        "loading_place": "⏳ Loading place info…",
        "session_expired": "❌ Session expired. Run the command again.",
        "no_coords": "❌ Coordinates unavailable for this place.",
        "weather_error": "⚠️ Failed to fetch weather. Try again later.",
        "no_hourly": "❌ Hourly weather data is unavailable.",
        "no_daily": "❌ Weekly weather data is unavailable.",
        "weather_refreshed": "Weather updated",
        "choose_place": "🔀 <b>Choose another match:</b>",
        "lbl_region": "Region",
        "lbl_type": "Type",
        "lbl_pop": "Population",
        "lbl_area": "Area",
        "lbl_density": "Density",
        "lbl_elev": "Elevation",
        "lbl_founded": "Founded",
        "lbl_mention": "1st mention",
        "lbl_age": "Age",
        "lbl_time": "Local time",
        "lbl_coords": "Coords",
        "lbl_postcodes": "Postcodes",
        "lbl_wiki": "Wikipedia",
        "lbl_now": "Now",
        "lbl_feels": "feels",
        "lbl_next_24h": "Next 24 hours",
        "lbl_week_title": "7-day forecast",
        "lbl_updated": "Updated",
        "lbl_no_current": "Current weather unavailable",
        "unit_m": "m",
        "unit_km2": "km²",
        "unit_density": "ppl/km²",
        "unit_kmh": "km/h",
        "unit_mm": "mm",
        "unit_h": "h",
        "unit_min": "m",
        "bc_suffix": "BC",
        "age_years": "{} yrs",
        "century_fmt": "{} century",
        "decade_fmt": "{}s",
    }

    strings_ru = {
        "name": "CityInfo",
        "lang": "ru",
        "usage": (
            "ℹ️ <b>Использование:</b>\n"
            "<code>{}cityinfo &lt;город / село / регион&gt;</code>\n"
            "<code>{}cityinfo Ростов, Ярославская</code>\n\n"
            "Показывает подробную информацию о городе, селе или регионе "
            "(население, площадь, плотность, высота, год основания, местное время, "
            "координаты, описание) и прогноз погоды на 24 часа / неделю."
        ),
        "searching": "🔎 Ищу информацию о <b>{}</b>…",
        "not_found": "❌ Место <b>{}</b> не найдено.",
        "corrected": "✏️ Исправлено: <i>{}</i> → <b>{}</b>",
        "btn_day": "🌤 24 часа",
        "btn_week": "📅 Неделя",
        "btn_switch": "🔀 Другие ({})",
        "btn_back": "⬅️ Карточка",
        "btn_refresh": "🔄 Обновить",
        "btn_delete": "🗑 Удалить",
        "loading_weather": "⏳ Загружаю погоду…",
        "loading_place": "⏳ Загружаю данные…",
        "session_expired": "❌ Сессия устарела. Вызови команду снова.",
        "no_coords": "❌ У этого места нет координат для прогноза.",
        "weather_error": "⚠️ Не удалось загрузить погоду. Попробуй позже.",
        "no_hourly": "❌ Нет почасовых данных о погоде.",
        "no_daily": "❌ Нет прогноза на неделю.",
        "weather_refreshed": "Погода обновлена",
        "choose_place": "🔀 <b>Выберите нужный вариант:</b>",
        "lbl_region": "Регион",
        "lbl_type": "Тип",
        "lbl_pop": "Население",
        "lbl_area": "Площадь",
        "lbl_density": "Плотность",
        "lbl_elev": "Высота",
        "lbl_founded": "Основан",
        "lbl_mention": "Первое упом.",
        "lbl_age": "Возраст",
        "lbl_time": "Время",
        "lbl_coords": "Координаты",
        "lbl_postcodes": "Индекс(ы)",
        "lbl_wiki": "Википедия",
        "lbl_now": "Сейчас",
        "lbl_feels": "ощущ.",
        "lbl_next_24h": "Следующие 24 часа",
        "lbl_week_title": "Погода на неделю",
        "lbl_updated": "Обновлено",
        "lbl_no_current": "Нет данных о текущей погоде",
        "unit_m": "м",
        "unit_km2": "км²",
        "unit_density": "чел./км²",
        "unit_kmh": "км/ч",
        "unit_mm": "мм",
        "unit_h": "ч",
        "unit_min": "м",
        "bc_suffix": "г. до н. э.",
        "age_years": "{} лет",
        "century_fmt": "{} век",
        "decade_fmt": "{}-е гг.",
    }

    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None
        self._city_cache: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._nominatim_lock = asyncio.Lock()
        self._nominatim_last: float = 0.0

    async def on_unload(self):
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    def _is_ru(self) -> bool:
        return self.strings("lang") == "ru"

    # ─── HTTP (единая сессия с keep-alive) ──────────────────

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(limit=20, ttl_dns_cache=300)
            self._session = aiohttp.ClientSession(
                connector=connector,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                },
            )
        return self._session

    async def _get_json(
        self,
        url: str,
        params: Optional[dict] = None,
        *,
        headers: Optional[dict] = None,
        timeout: float = 8.0,
        retries: int = 2,
    ) -> Optional[Any]:
        session = await self._get_session()
        client_timeout = aiohttp.ClientTimeout(total=timeout)
        for attempt in range(max(1, retries)):
            try:
                async with session.get(
                    url, params=params, headers=headers, timeout=client_timeout
                ) as resp:
                    if resp.status == 429:
                        if attempt + 1 < retries:
                            await asyncio.sleep(0.6 * (attempt + 1))
                            continue
                        return None
                    if resp.status != 200:
                        return None
                    return await resp.json(content_type=None)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                if attempt + 1 < retries:
                    await asyncio.sleep(0.25)
                    continue
                return None
        return None

    # ─── Геокодинг: Nominatim (OSM) + Open-Meteo ────────────

    async def _geocode_nominatim(self, query: str) -> List[Dict[str, Any]]:
        """Поиск через OpenStreetMap Nominatim (возвращает wikidata/wikipedia и importance)."""
        async with self._nominatim_lock:
            now = time.monotonic()
            wait = NOMINATIM_MIN_INTERVAL - (now - self._nominatim_last)
            if wait > 0:
                await asyncio.sleep(wait)
            self._nominatim_last = time.monotonic()

            accept_lang = "ru,en" if self._is_ru() else "en,ru"
            data = await self._get_json(
                "https://nominatim.openstreetmap.org/search",
                {
                    "q": query,
                    "format": "jsonv2",
                    "addressdetails": 1,
                    "extratags": 1,
                    "namedetails": 1,
                    "limit": 8,
                },
                headers={"Accept-Language": accept_lang},
                timeout=7.0,
                retries=1,
            )

        if not isinstance(data, list):
            return []

        places: List[Dict[str, Any]] = []
        target_lang = "ru" if self._is_ru() else "en"

        for item in data:
            if not isinstance(item, dict):
                continue
            category = (item.get("category") or "").lower()
            otype = (item.get("type") or "").lower()
            addr_type = (item.get("addresstype") or "").lower()

            if (
                category not in ALLOWED_OSM_CATEGORIES
                and addr_type not in ALLOWED_OSM_TYPES
                and otype not in ALLOWED_OSM_TYPES
            ):
                continue

            try:
                lat = float(item["lat"])
                lon = float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue

            addr = item.get("address") or {}
            ext = item.get("extratags") or {}
            nd = item.get("namedetails") or {}

            name = (
                nd.get(f"name:{target_lang}")
                or item.get("name")
                or nd.get("name")
                or (item.get("display_name") or "").split(",")[0].strip()
            )
            if not name:
                continue

            country = addr.get("country") or ""
            cc = (addr.get("country_code") or "").upper()

            region_parts: List[str] = []
            for k in ("state", "region", "province", "county", "district", "municipality"):
                v = addr.get(k)
                if v and v != name and v != country and v not in region_parts:
                    region_parts.append(v)

            pop: Optional[int] = None
            raw_pop = ext.get("population")
            if raw_pop:
                m_pop = re.search(r"\d+", str(raw_pop).replace(" ", "").replace(",", ""))
                if m_pop:
                    try:
                        p = int(m_pop.group(0))
                        if p > 0:
                            pop = p
                    except ValueError:
                        pass

            elev: Optional[float] = None
            raw_ele = ext.get("ele")
            if raw_ele:
                m_ele = re.search(r"-?\d+(?:[.,]\d+)?", str(raw_ele))
                if m_ele:
                    try:
                        elev = float(m_ele.group(0).replace(",", "."))
                    except ValueError:
                        pass

            postcodes: List[str] = []
            if addr.get("postcode"):
                postcodes = [p.strip() for p in str(addr["postcode"]).split(";") if p.strip()]

            place_type = addr_type if addr_type in PLACE_TYPES_RU else (
                otype if otype in PLACE_TYPES_RU else category
            )

            qid = ext.get("wikidata")
            if qid and not str(qid).startswith("Q"):
                qid = None

            places.append(
                {
                    "id": f"osm_{item.get('place_id')}",
                    "name": name.strip(),
                    "country": country,
                    "country_code": cc,
                    "region_parts": region_parts,
                    "place_type": place_type,
                    "latitude": lat,
                    "longitude": lon,
                    "population": pop,
                    "elevation": elev,
                    "timezone": None,
                    "postcodes": postcodes,
                    "wikidata": qid,
                    "wikipedia": ext.get("wikipedia"),
                    "importance": float(item.get("importance") or 0.0),
                    "source": "osm",
                }
            )

        return places

    async def _geocode_openmeteo(self, query: str, count: int = 10) -> List[Dict[str, Any]]:
        """Поиск через Open-Meteo Geocoding (даёт timezone, elevation, postcodes, population)."""
        use_lang = "ru" if self._is_ru() else "en"
        data = await self._get_json(
            "https://geocoding-api.open-meteo.com/v1/search",
            {
                "name": query,
                "count": count,
                "language": use_lang,
                "format": "json",
            },
            timeout=6.0,
            retries=1,
        )
        if not isinstance(data, dict) or not data.get("results"):
            return []

        places: List[Dict[str, Any]] = []
        for item in data["results"]:
            if not isinstance(item, dict):
                continue
            lat, lon = item.get("latitude"), item.get("longitude")
            name = (item.get("name") or "").strip()
            if not name or lat is None or lon is None:
                continue

            country = item.get("country") or ""
            region_parts: List[str] = []
            for k in ("admin1", "admin2", "admin3"):
                v = item.get(k)
                if v and v != name and v != country and v not in region_parts:
                    region_parts.append(v)

            pop = item.get("population")
            pop_int = int(pop) if isinstance(pop, (int, float)) and pop > 0 else None
            est_imp = 0.28 + (math.log10(pop_int + 10) * 0.06 if pop_int else 0.0)
            fcode = item.get("feature_code") or ""
            if fcode == "PPLC":
                est_imp += 0.18
            elif fcode in ("PPLA", "ADM1"):
                est_imp += 0.10

            places.append(
                {
                    "id": f"om_{item.get('id')}",
                    "name": name,
                    "country": country,
                    "country_code": (item.get("country_code") or "").upper(),
                    "region_parts": region_parts,
                    "place_type": fcode or "PPL",
                    "latitude": float(lat),
                    "longitude": float(lon),
                    "population": pop_int,
                    "elevation": item.get("elevation"),
                    "timezone": item.get("timezone"),
                    "postcodes": item.get("postcodes") or [],
                    "wikidata": None,
                    "wikipedia": None,
                    "importance": est_imp,
                    "source": "om",
                }
            )
        return places

    def _merge_and_rank_places(
        self,
        osm_places: List[Dict[str, Any]],
        om_places: List[Dict[str, Any]],
        query: str,
        hint: str = "",
    ) -> List[Dict[str, Any]]:
        """Объединяет результаты OSM и Open-Meteo, удаляет дубли и сортирует по значимости."""
        merged: List[Dict[str, Any]] = []

        def _find_duplicate(cand: Dict[str, Any]) -> Optional[Dict[str, Any]]:
            for existing in merged:
                if (
                    cand.get("wikidata")
                    and existing.get("wikidata")
                    and cand["wikidata"] == existing["wikidata"]
                ):
                    return existing
                dist = _haversine_km(
                    cand["latitude"],
                    cand["longitude"],
                    existing["latitude"],
                    existing["longitude"],
                )
                same_cc = (
                    cand.get("country_code") == existing.get("country_code")
                    or not cand.get("country_code")
                    or not existing.get("country_code")
                )
                same_name = cand["name"].lower() == existing["name"].lower()
                if same_cc and ((dist <= 30.0 and same_name) or dist <= 8.0):
                    return existing
            return None

        for item in osm_places + om_places:
            dup = _find_duplicate(item)
            if dup is None:
                merged.append(dict(item))
                continue

            if not dup.get("wikidata") and item.get("wikidata"):
                dup["wikidata"] = item["wikidata"]
            if not dup.get("wikipedia") and item.get("wikipedia"):
                dup["wikipedia"] = item["wikipedia"]
            if not dup.get("timezone") and item.get("timezone"):
                dup["timezone"] = item["timezone"]
            if dup.get("elevation") is None and item.get("elevation") is not None:
                dup["elevation"] = item["elevation"]
            if not dup.get("postcodes") and item.get("postcodes"):
                dup["postcodes"] = item["postcodes"]
            if (item.get("population") or 0) > (dup.get("population") or 0):
                dup["population"] = item["population"]
            if not dup.get("country") and item.get("country"):
                dup["country"] = item["country"]
            if not dup.get("country_code") and item.get("country_code"):
                dup["country_code"] = item["country_code"]
            if len(item.get("region_parts") or []) > len(dup.get("region_parts") or []):
                dup["region_parts"] = item["region_parts"]
            dup["importance"] = max(
                dup.get("importance", 0.0), item.get("importance", 0.0)
            )
            if dup.get("place_type") in ("PPL", "administrative", "") and item.get("place_type"):
                dup["place_type"] = item["place_type"]
            dup["source"] = "both"

        q_low = query.strip().lower()
        h_low = hint.strip().lower()

        def _score(p: Dict[str, Any]) -> Tuple[int, int, float]:
            name_low = p["name"].lower()
            exact = 1 if name_low == q_low else 0

            hint_match = 0
            if h_low:
                haystack = " ".join(
                    [p.get("country") or "", p.get("country_code") or ""]
                    + (p.get("region_parts") or [])
                ).lower()
                if h_low in haystack:
                    hint_match = 1

            pop = p.get("population") or 0
            imp = float(p.get("importance") or 0.0)
            pop_boost = math.log10(pop + 1) * 0.07 if pop > 0 else 0.0
            wiki_boost = 0.08 if p.get("wikidata") else 0.0
            type_boost = 0.0
            pt = p.get("place_type") or ""
            if pt in ("country", "PPLC"):
                type_boost = 0.15
            elif pt in ("state", "province", "ADM1", "PPLA", "city"):
                type_boost = 0.10

            return (hint_match, exact, imp + pop_boost + wiki_boost + type_boost)

        merged.sort(key=_score, reverse=True)
        return merged[:5]

    async def _opensearch(self, query: str, lang: str) -> List[str]:
        data = await self._get_json(
            f"https://{lang}.wikipedia.org/w/api.php",
            {
                "action": "opensearch",
                "search": query,
                "limit": 5,
                "namespace": 0,
                "format": "json",
            },
            timeout=5.0,
            retries=1,
        )
        if isinstance(data, list) and len(data) >= 2 and isinstance(data[1], list):
            return [t for t in data[1] if isinstance(t, str) and t.strip()]
        return []

    async def _suggest_names(self, query: str) -> List[str]:
        langs = ("ru", "en") if self._is_ru() else ("en", "ru")
        res = await asyncio.gather(
            self._opensearch(query, langs[0]),
            self._opensearch(query, langs[1]),
        )
        candidates: List[str] = []
        seen = {query.strip().lower()}
        for titles in res:
            for t in titles:
                low = t.lower()
                if "значения" in low or "disambiguation" in low:
                    continue
                clean = re.sub(r"\s*\([^)]*\)\s*$", "", t).strip()
                if clean and clean.lower() not in seen:
                    seen.add(clean.lower())
                    candidates.append(clean)
        return candidates[:3]

    async def _resolve_places(
        self, query: str
    ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
        """
        Мульти-геокодинг (Nominatim + Open-Meteo) с поддержкой «Город, Регион»
        и автоисправлением опечаток. Возвращает (список_кандидатов, corrected_name).
        """
        q = (query or "").strip()
        if not q:
            return [], None

        city_part, hint_part = q, ""
        if "," in q:
            parts = [p.strip() for p in q.split(",", 1)]
            if parts[0]:
                city_part, hint_part = parts[0], parts[1]

        osm_res, om_res = await asyncio.gather(
            self._geocode_nominatim(q),
            self._geocode_openmeteo(city_part),
        )
        ranked = self._merge_and_rank_places(osm_res, om_res, city_part, hint_part)
        if ranked:
            return ranked, None

        suggestions = await self._suggest_names(city_part)
        for suggestion in suggestions:
            osm_s, om_s = await asyncio.gather(
                self._geocode_nominatim(suggestion),
                self._geocode_openmeteo(suggestion),
            )
            ranked = self._merge_and_rank_places(osm_s, om_s, suggestion, hint_part)
            if ranked:
                return ranked, suggestion

        return [], None

    # ─── Парсинг дат (Инфобокс + Wikidata + Текст/История) ──

    def _parse_date_string(
        self, text: str, kind: str = "founded"
    ) -> Optional[Dict[str, Any]]:
        """
        Извлекает из строки инфобокса точную дату (year) или примерный период (approx: век/десятилетие).
        """
        if not text:
            return None
        max_year = datetime.now().year + 1

        # 1) Десятилетие («1920-е гг.», «1930s»)
        m_dec = _DECADE_RU_RE.search(text) or _DECADE_EN_RE.search(text)
        if m_dec:
            dec_year = int(m_dec.group(1))
            if 1000 <= dec_year <= max_year:
                return {
                    "year": None,
                    "approx": self.strings("decade_fmt").format(dec_year),
                    "kind": kind,
                }

        # 2) Точный год (включая до н. э. / BC)
        for m in _EXACT_YEAR_RE.finditer(text):
            year = int(m.group(1))
            is_bc = bool(m.group(2))
            if is_bc:
                if 1 <= year <= 6000:
                    return {"year": -year, "approx": None, "kind": kind}
            else:
                full_match = m.group(0).lower()
                if (100 <= year <= max_year) or (
                    1 <= year <= max_year and ("год" in full_match or "г." in full_match)
                ):
                    return {"year": year, "approx": None, "kind": kind}

        # 3) Век на русском («конец XIX века», «XVII век»)
        m_ru_c = _ROMAN_CENTURY_RE.search(text)
        if m_ru_c:
            prefix = _normalize_period_prefix_ru(m_ru_c.group(1))
            roman = m_ru_c.group(2).upper()
            is_bc = bool(m_ru_c.group(3))
            bc_s = f" {self.strings('bc_suffix')}" if is_bc else ""
            if self._is_ru():
                approx = f"{prefix}{roman} век{bc_s}" if not prefix else f"{prefix}{roman} века{bc_s}"
            else:
                approx = f"{roman} century{bc_s}"
            return {"year": None, "approx": approx, "kind": kind}

        # 4) Век на английском («17th century»)
        m_en_c = _EN_CENTURY_RE.search(text)
        if m_en_c:
            c_num = int(m_en_c.group(2))
            if 1 <= c_num <= 21:
                is_bc = bool(m_en_c.group(3))
                bc_s = f" {self.strings('bc_suffix')}" if is_bc else ""
                if self._is_ru():
                    approx = f"{_to_roman(c_num)} век{bc_s}"
                else:
                    approx = f"{m_en_c.group(0).strip()}"
                return {"year": None, "approx": approx, "kind": kind}

        return None

    def _parse_infobox_data(self, wikitext: str) -> Dict[str, Any]:
        """Извлекает дату основания/упоминания, площадь, высоту и население из инфобокса."""
        params = _extract_infobox_params(wikitext)
        out: Dict[str, Any] = {
            "date": None,
            "area_km2": None,
            "elevation": None,
            "population": None,
        }
        if not params:
            return out

        for key in INFOBOX_FOUNDED_KEYS:
            if key in params:
                parsed = self._parse_date_string(params[key], kind="founded")
                if parsed:
                    out["date"] = parsed
                    break

        if not out["date"]:
            for key in INFOBOX_MENTION_KEYS:
                if key in params:
                    parsed = self._parse_date_string(params[key], kind="mention")
                    if parsed:
                        out["date"] = parsed
                        break

        for key in INFOBOX_AREA_KEYS:
            if key in params:
                val = params[key].replace("\xa0", " ")
                m = re.search(
                    r"(?<!\d)(\d{1,3}(?:[\s,]\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?)",
                    val,
                )
                if m:
                    raw_num = m.group(1).replace(" ", "")
                    # Различаем разделитель тысяч (423,970) и десятичную запятую (12,5)
                    if "," in raw_num and "." in raw_num:
                        num_s = raw_num.replace(",", "")
                    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+", raw_num):
                        num_s = raw_num.replace(",", "")
                    else:
                        num_s = raw_num.replace(",", ".")
                    try:
                        area = float(num_s)
                        if 0.01 <= area <= 20_000_000:
                            out["area_km2"] = area
                            break
                    except ValueError:
                        pass

        for key in INFOBOX_ELEV_KEYS:
            if key in params:
                m = re.search(r"(-?\d+(?:[.,]\d+)?)", params[key])
                if m:
                    try:
                        elev = float(m.group(1).replace(",", "."))
                        if -500 <= elev <= 9000:
                            out["elevation"] = elev
                            break
                    except ValueError:
                        pass

        for key in INFOBOX_POP_KEYS:
            if key in params:
                val = params[key].replace("\xa0", " ")
                m = re.search(r"(?<!\d)(\d[\d\s,]{1,12})(?!\d)", val)
                if m:
                    digits = re.sub(r"[\s,]", "", m.group(1))
                    try:
                        p = int(digits)
                        if 1 <= p <= 2_000_000_000:
                            out["population"] = p
                            break
                    except ValueError:
                        pass

        return out

    def _parse_wikidata_time_obj(
        self, val: dict, has_refs: bool
    ) -> Optional[Dict[str, Any]]:
        """
        Парсит datavalue времени из Wikidata с учётом precision и защитой
        от мусорного Unix epoch 0 (+1970-01-01 без источников).
        """
        if not isinstance(val, dict):
            return None
        time_str = str(val.get("time") or "").strip()
        precision = val.get("precision")
        if precision is None:
            precision = 9

        m = _WIKIDATA_TIME_RE.match(time_str)
        if not m:
            return None

        sign, y_str, mo_str, d_str = m.group(1), m.group(2), m.group(3), m.group(4)
        year = int(y_str)
        if year == 0:
            return None
        if sign == "-":
            year = -year

        max_year = datetime.now().year + 1
        if not (-10000 <= year <= max_year):
            return None

        # Защита от мусорной даты 1970-01-01 (Unix timestamp 0) без источника
        if year == 1970 and mo_str == "01" and d_str == "01" and not has_refs:
            return None

        if precision >= 9:
            return {"year": year, "approx": None}

        if precision == 8:
            dec = (abs(year) // 10) * 10
            bc_s = f" {self.strings('bc_suffix')}" if year < 0 else ""
            return {
                "year": None,
                "approx": self.strings("decade_fmt").format(dec) + bc_s,
            }

        if precision == 7:
            abs_y = abs(year)
            century = (abs_y - 1) // 100 + 1
            bc_s = f" {self.strings('bc_suffix')}" if year < 0 else ""
            if self._is_ru():
                c_str = self.strings("century_fmt").format(_to_roman(century))
            else:
                c_str = self.strings("century_fmt").format(f"{century}th")
            return {"year": None, "approx": f"{c_str}{bc_s}"}

        return None

    def _parse_wikidata_date(self, claims: dict) -> Optional[Dict[str, Any]]:
        """
        Извлекает дату из Wikidata: P571 (основан) -> P1249 (первое упоминание).
        Приоритет: наличие источников (references) -> preferred -> точность.
        """
        for prop, kind in (("P571", "founded"), ("P1249", "mention")):
            items = [
                c
                for c in (claims.get(prop) or [])
                if c.get("rank") != "deprecated"
            ]
            if not items:
                continue

            items.sort(
                key=lambda c: (
                    1 if c.get("references") else 0,
                    1 if c.get("rank") == "preferred" else 0,
                ),
                reverse=True,
            )

            for claim in items:
                has_refs = bool(claim.get("references"))
                mainsnak = claim.get("mainsnak") or {}
                snaktype = mainsnak.get("snaktype")
                if snaktype == "value":
                    val = (mainsnak.get("datavalue") or {}).get("value")
                    parsed = self._parse_wikidata_time_obj(val, has_refs)
                    if parsed:
                        parsed["kind"] = kind
                        return parsed
                elif snaktype == "somevalue":
                    quals = claim.get("qualifiers") or {}
                    for qprop in ("P1326", "P580", "P585"):
                        for q in quals.get(qprop) or []:
                            if q.get("snaktype") == "value":
                                val = (q.get("datavalue") or {}).get("value")
                                parsed = self._parse_wikidata_time_obj(val, has_refs)
                                if parsed:
                                    parsed["kind"] = kind
                                    return parsed
        return None

    def _parse_wikidata_coords(
        self, claims: dict
    ) -> Optional[Tuple[float, float]]:
        for claim in claims.get("P625") or []:
            if claim.get("rank") == "deprecated":
                continue
            mainsnak = claim.get("mainsnak") or {}
            if mainsnak.get("snaktype") != "value":
                continue
            val = (mainsnak.get("datavalue") or {}).get("value")
            if isinstance(val, dict):
                lat, lon = val.get("latitude"), val.get("longitude")
                if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
                    return float(lat), float(lon)
        return None

    def _extract_p585_time(self, claim: dict) -> str:
        for q in (claim.get("qualifiers") or {}).get("P585") or []:
            if q.get("snaktype") == "value":
                return (
                    (q.get("datavalue") or {})
                    .get("value", {})
                    .get("time", "")
                )
        return ""

    def _parse_wikidata_population(
        self, claims: dict
    ) -> Tuple[Optional[int], Optional[int]]:
        """Возвращает (население, год_оценки) — приоритет свежим и подтверждённым данным."""
        best_key: Optional[Tuple[str, int, int]] = None
        best_pop: Optional[int] = None
        best_year: Optional[int] = None

        for claim in claims.get("P1082") or []:
            if claim.get("rank") == "deprecated":
                continue
            mainsnak = claim.get("mainsnak") or {}
            if mainsnak.get("snaktype") != "value":
                continue
            val = (mainsnak.get("datavalue") or {}).get("value")
            try:
                if isinstance(val, dict):
                    amount = str(val.get("amount", "0")).lstrip("+")
                    pop = int(round(float(amount)))
                else:
                    pop = int(val)
            except (TypeError, ValueError):
                continue
            if pop <= 0:
                continue

            time_str = self._extract_p585_time(claim)
            rank_prio = 1 if claim.get("rank") == "preferred" else 0
            ref_prio = 1 if claim.get("references") else 0
            key = (time_str, rank_prio, ref_prio)
            if best_key is None or key > best_key:
                best_key = key
                best_pop = pop
                m = _WIKIDATA_TIME_RE.match(time_str) if time_str else None
                best_year = int(m.group(2)) if m and int(m.group(2)) > 0 else None

        return best_pop, best_year

    def _parse_wikidata_area(self, claims: dict) -> Optional[float]:
        """P2046 (площадь) -> км²."""
        best_key: Optional[Tuple[int, str]] = None
        best_area: Optional[float] = None

        for claim in claims.get("P2046") or []:
            if claim.get("rank") == "deprecated":
                continue
            mainsnak = claim.get("mainsnak") or {}
            if mainsnak.get("snaktype") != "value":
                continue
            val = (mainsnak.get("datavalue") or {}).get("value")
            if not isinstance(val, dict):
                continue
            try:
                amount = float(str(val.get("amount", "0")).lstrip("+"))
            except (TypeError, ValueError):
                continue
            if amount <= 0:
                continue

            unit_qid = str(val.get("unit") or "").rsplit("/", 1)[-1]
            mult = AREA_UNIT_TO_KM2.get(unit_qid)
            if mult is None:
                continue

            area_km2 = amount * mult
            if not (0.01 <= area_km2 <= 20_000_000):
                continue

            time_str = self._extract_p585_time(claim)
            rank_prio = 1 if claim.get("rank") == "preferred" else 0
            key = (rank_prio, time_str)
            if best_key is None or key > best_key:
                best_key = key
                best_area = area_km2

        return best_area

    def _parse_wikidata_elevation(self, claims: dict) -> Optional[float]:
        """P2044 (высота над уровнем моря) в метрах."""
        for claim in claims.get("P2044") or []:
            if claim.get("rank") == "deprecated":
                continue
            mainsnak = claim.get("mainsnak") or {}
            if mainsnak.get("snaktype") != "value":
                continue
            val = (mainsnak.get("datavalue") or {}).get("value")
            if isinstance(val, dict):
                try:
                    amount = float(str(val.get("amount", "0")).lstrip("+"))
                    if -500 <= amount <= 9000:
                        return amount
                except (TypeError, ValueError):
                    continue
        return None

    def _date_from_text(self, text: str) -> Optional[Dict[str, Any]]:
        """
        Fallback-поиск года, десятилетия или века основания в тексте статьи
        (проверяет вводный абзац и раздел «История» — критично для сёл и деревень).
        """
        if not text:
            return None
        max_year = datetime.now().year

        for kind, pat in _TEXT_EXACT_PATTERNS:
            m = pat.search(text)
            if not m:
                continue
            year = int(m.group(1))
            is_bc = bool(m.group(2)) if m.lastindex and m.lastindex >= 2 else False
            if is_bc:
                if 1 <= year <= 6000:
                    return {"year": -year, "approx": None, "kind": kind}
            else:
                if 100 <= year <= max_year:
                    return {"year": year, "approx": None, "kind": kind}

        for kind, mode, pat in _TEXT_APPROX_PATTERNS:
            m = pat.search(text)
            if not m:
                continue
            if mode == "decade":
                dec = int(m.group(1))
                if 1000 <= dec <= max_year:
                    return {
                        "year": None,
                        "approx": self.strings("decade_fmt").format(dec),
                        "kind": kind,
                    }
            elif mode == "century_ru":
                prefix = _normalize_period_prefix_ru(m.group(1))
                roman = m.group(2).upper()
                if self._is_ru():
                    approx = (
                        f"{prefix}{roman} век"
                        if not prefix
                        else f"{prefix}{roman} века"
                    )
                else:
                    approx = f"{roman} century"
                return {"year": None, "approx": approx, "kind": kind}

        return None

    def _split_extract_intro_and_history(
        self, full_extract: str
    ) -> Tuple[Optional[str], str]:
        """
        Отделяет чистый вводный абзац (для карточки) и собирает
        релевантный текст (введение + раздел «История») для поиска года основания.
        """
        if not full_extract:
            return None, ""

        sec_split = re.split(r"\n==\s*", full_extract, maxsplit=1)
        intro_raw = sec_split[0].strip()
        intro_clean = re.sub(r"\s+", " ", intro_raw).strip() if intro_raw else None

        history_text = ""
        hist_m = re.search(
            r"==\s*(?:История|History|Историческая\s+справка|Возникновение)\s*==\s*(.*?)(?:\n==|\Z)",
            full_extract,
            re.I | re.S,
        )
        if hist_m:
            history_text = re.sub(r"\s+", " ", hist_m.group(1)).strip()

        search_corpus = " ".join(p for p in (intro_clean or "", history_text) if p)
        return intro_clean, search_corpus

    # ─── Запросы к Wikipedia и Wikidata ─────────────────────

    async def _wiki_fetch_single(
        self, title: str, lang: str
    ) -> Optional[dict]:
        """
        Один запрос к конкретной статье Wikipedia:
        забирает текст (intro + История), вики-разметку шапки (инфобокс!), QID и URL.
        """
        data = await self._get_json(
            f"https://{lang}.wikipedia.org/w/api.php",
            {
                "action": "query",
                "prop": "extracts|revisions|pageprops|coordinates|info",
                "inprop": "url",
                "explaintext": 1,
                "exchars": 3500,
                "rvprop": "content",
                "rvslots": "main",
                "rvsection": 0,
                "titles": title,
                "redirects": 1,
                "format": "json",
            },
            timeout=6.5,
            retries=1,
        )
        if not isinstance(data, dict):
            return None
        pages = data.get("query", {}).get("pages") or {}
        for page in pages.values():
            if not isinstance(page, dict) or "missing" in page:
                continue
            if "disambiguation" in (page.get("pageprops") or {}):
                continue
            return page
        return None

    async def _wiki_fetch_infobox_only(
        self, title: str, lang: str
    ) -> Optional[str]:
        """Отдельный быстрый запрос только секции 0 (инфобокса) для выбранной статьи."""
        data = await self._get_json(
            f"https://{lang}.wikipedia.org/w/api.php",
            {
                "action": "query",
                "prop": "revisions",
                "rvprop": "content",
                "rvslots": "main",
                "rvsection": 0,
                "titles": title,
                "redirects": 1,
                "format": "json",
            },
            timeout=5.5,
            retries=1,
        )
        if not isinstance(data, dict):
            return None
        pages = data.get("query", {}).get("pages") or {}
        for page in pages.values():
            if isinstance(page, dict) and "missing" not in page:
                return self._extract_wikitext_from_page(page)
        return None

    def _extract_wikitext_from_page(self, page: dict) -> str:
        revs = page.get("revisions") or []
        if not revs or not isinstance(revs[0], dict):
            return ""
        slots = revs[0].get("slots") or {}
        main = slots.get("main") or {}
        if isinstance(main, dict) and "*" in main:
            return str(main["*"])
        return str(revs[0].get("*") or "")

    def _pick_best_wiki_page(
        self,
        pages: Dict[str, dict],
        city_name: str,
        lat: Optional[float],
        lon: Optional[float],
        *,
        allow_no_coords: bool = False,
    ) -> Optional[dict]:
        city_low = city_name.strip().lower()
        scored: List[Tuple[Tuple[int, int, float], dict]] = []

        for page in pages.values():
            if not isinstance(page, dict) or "missing" in page:
                continue
            if "disambiguation" in (page.get("pageprops") or {}):
                continue

            title = (page.get("title") or "").strip()
            t_low = title.lower()
            clean_low = re.sub(r"\s*\([^)]*\)\s*$", "", t_low).strip()
            name_exact = 2 if clean_low == city_low else (
                1 if city_low in t_low else 0
            )

            coords_list = page.get("coordinates") or []
            has_coords = False
            dist = 99999.0
            if coords_list and lat is not None and lon is not None:
                c0 = coords_list[0]
                if "lat" in c0 and "lon" in c0:
                    has_coords = True
                    dist = _haversine_km(lat, lon, float(c0["lat"]), float(c0["lon"]))

            if has_coords:
                if dist > 80.0:
                    continue
                if dist > 25.0 and name_exact == 0:
                    continue
                scored.append(((2, name_exact, -dist), page))
            elif allow_no_coords and name_exact >= 1:
                scored.append(((1, name_exact, 0.0), page))

        if not scored:
            return None
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[0][1]

    async def _wiki_search_fallback(
        self,
        place: Dict[str, Any],
        lang: str,
    ) -> Optional[dict]:
        """
        Резервный поиск статьи Wikipedia по вариантам названий (включая сёла/деревни)
        + geosearch по координатам. Используется, если OSM не дал wikidata/wikipedia.
        """
        name = place["name"]
        lat, lon = place.get("latitude"), place.get("longitude")
        regions = place.get("region_parts") or []
        country = place.get("country") or ""

        variants = [name]
        if lang == "ru":
            variants.extend(
                [
                    f"{name} (город)",
                    f"{name} (село)",
                    f"{name} (деревня)",
                    f"{name} (посёлок)",
                ]
            )
        else:
            variants.extend([f"{name} (city)", f"{name} (village)"])
        if regions:
            variants.append(f"{name} ({regions[0]})")
            if len(regions) > 1:
                variants.append(f"{name} ({regions[1]})")
        if country and country.lower() != name.lower():
            variants.append(f"{name} ({country})")

        uniq_titles = list(dict.fromkeys(v for v in variants if v))
        base_url = f"https://{lang}.wikipedia.org/w/api.php"

        tasks = [
            self._get_json(
                base_url,
                {
                    "action": "query",
                    "prop": "extracts|pageprops|coordinates|info",
                    "inprop": "url",
                    "explaintext": 1,
                    "exchars": 3500,
                    "titles": "|".join(uniq_titles),
                    "redirects": 1,
                    "format": "json",
                },
                timeout=6.0,
                retries=1,
            )
        ]
        if lat is not None and lon is not None:
            tasks.append(
                self._get_json(
                    base_url,
                    {
                        "action": "query",
                        "generator": "geosearch",
                        "ggscoord": f"{lat}|{lon}",
                        "ggsradius": 10000,
                        "ggslimit": 8,
                        "prop": "extracts|pageprops|coordinates|info",
                        "inprop": "url",
                        "explaintext": 1,
                        "exchars": 3500,
                        "format": "json",
                    },
                    timeout=6.0,
                    retries=1,
                )
            )

        responses = await asyncio.gather(*tasks)
        merged_pages: Dict[str, dict] = {}
        for resp in responses:
            if not isinstance(resp, dict):
                continue
            pages = resp.get("query", {}).get("pages") or {}
            for pid, page in pages.items():
                if pid not in merged_pages or "coordinates" in page:
                    merged_pages[pid] = page

        if not merged_pages:
            return None

        best = self._pick_best_wiki_page(
            merged_pages, name, lat, lon, allow_no_coords=False
        )
        if not best:
            best = self._pick_best_wiki_page(
                merged_pages, name, lat, lon, allow_no_coords=True
            )
        return best

    async def _wikidata_entity(
        self, qid: str, with_sitelinks: bool = True
    ) -> Tuple[Optional[dict], Dict[str, str]]:
        """Возвращает (claims, {site: title}) для QID."""
        if not qid:
            return None, {}
        props = "claims|sitelinks" if with_sitelinks else "claims"
        data = await self._get_json(
            "https://www.wikidata.org/w/api.php",
            {
                "action": "wbgetentities",
                "ids": qid,
                "props": props,
                "format": "json",
            },
            timeout=6.0,
            retries=1,
        )
        if not isinstance(data, dict):
            return None, {}
        entity = (data.get("entities") or {}).get(qid) or {}
        claims = entity.get("claims") or {}
        sitelinks: Dict[str, str] = {}
        for site, info in (entity.get("sitelinks") or {}).items():
            if isinstance(info, dict) and info.get("title"):
                sitelinks[site] = str(info["title"])
        return claims, sitelinks

    async def _get_place_extra(self, place: Dict[str, Any]) -> Dict[str, Any]:
        """
        Мульти-метод сбора достоверных данных о городе / селе / регионе:
        1) Точная привязка через Wikidata QID / Wikipedia из OSM (идеально для сёл и штатов).
        2) Параллельное чтение инфобокса Wikipedia + текста («История») + Wikidata claims.
        3) Приоритет: Инфобокс Википедии -> подтверждённая Wikidata -> текст и «История».
        """
        primary_lang = "ru" if self._is_ru() else "en"
        secondary_lang = "en" if primary_lang == "ru" else "ru"
        lat, lon = place.get("latitude"), place.get("longitude")

        result: Dict[str, Any] = {
            "date": None,
            "population": None,
            "pop_year": None,
            "area_km2": None,
            "elevation": None,
            "snippet": None,
            "wiki_url": None,
        }

        qid: Optional[str] = place.get("wikidata")
        osm_wiki = place.get("wikipedia") or ""
        osm_wiki_lang, osm_wiki_title = "", ""
        if ":" in osm_wiki:
            osm_wiki_lang, osm_wiki_title = osm_wiki.split(":", 1)
            osm_wiki_lang = osm_wiki_lang.strip().lower()
            osm_wiki_title = osm_wiki_title.strip()

        claims: Optional[dict] = None
        sitelinks: Dict[str, str] = {}
        page: Optional[dict] = None
        page_lang = primary_lang
        wikitext = ""

        # Быстрый путь: OSM уже дал точный QID
        if qid:
            if osm_wiki_lang == primary_lang and osm_wiki_title:
                (claims, sitelinks), page = await asyncio.gather(
                    self._wikidata_entity(qid, with_sitelinks=True),
                    self._wiki_fetch_single(osm_wiki_title, primary_lang),
                )
                page_lang = primary_lang
            else:
                claims, sitelinks = await self._wikidata_entity(qid, with_sitelinks=True)
                target_title = sitelinks.get(f"{primary_lang}wiki")
                if target_title:
                    page = await self._wiki_fetch_single(target_title, primary_lang)
                    page_lang = primary_lang
                else:
                    sec_title = sitelinks.get(f"{secondary_lang}wiki") or (
                        osm_wiki_title if osm_wiki_lang == secondary_lang else None
                    )
                    if sec_title:
                        page = await self._wiki_fetch_single(sec_title, secondary_lang)
                        page_lang = secondary_lang
        else:
            if osm_wiki_lang and osm_wiki_title:
                page = await self._wiki_fetch_single(osm_wiki_title, osm_wiki_lang)
                page_lang = osm_wiki_lang

            if not page:
                page = await self._wiki_search_fallback(place, primary_lang)
                page_lang = primary_lang
            if not page:
                page = await self._wiki_search_fallback(place, secondary_lang)
                page_lang = secondary_lang

            if page:
                qid = (page.get("pageprops") or {}).get("wikibase_item")
                wikitext = self._extract_wikitext_from_page(page)
                title = page.get("title") or ""
                need_ib = not wikitext and bool(title)
                ib_coro = (
                    self._wiki_fetch_infobox_only(title, page_lang)
                    if need_ib
                    else asyncio.sleep(0, result=wikitext)
                )
                wd_coro = (
                    self._wikidata_entity(qid, with_sitelinks=True)
                    if qid
                    else asyncio.sleep(0, result=(None, {}))
                )
                wikitext, (claims, sitelinks) = await asyncio.gather(ib_coro, wd_coro)
                wikitext = wikitext or ""

                if claims and lat is not None and lon is not None:
                    wcoords = self._parse_wikidata_coords(claims)
                    if wcoords and _haversine_km(lat, lon, wcoords[0], wcoords[1]) > 120.0:
                        claims = None
                        page = None
                        wikitext = ""

        if page and not wikitext:
            wikitext = self._extract_wikitext_from_page(page)

        ib_data = self._parse_infobox_data(wikitext)
        full_extract = (page.get("extract") or "") if page else ""
        intro, search_corpus = self._split_extract_intro_and_history(full_extract)

        if intro:
            result["snippet"] = intro[:600]
        if page and page.get("fullurl"):
            result["wiki_url"] = page["fullurl"]

        wd_date = self._parse_wikidata_date(claims) if claims else None
        if claims:
            pop, pop_year = self._parse_wikidata_population(claims)
            result["population"] = pop
            result["pop_year"] = pop_year
            result["area_km2"] = self._parse_wikidata_area(claims)
            result["elevation"] = self._parse_wikidata_elevation(claims)

        if result["area_km2"] is None and ib_data["area_km2"] is not None:
            result["area_km2"] = ib_data["area_km2"]
        if result["elevation"] is None and ib_data["elevation"] is not None:
            result["elevation"] = ib_data["elevation"]
        if result["population"] is None and ib_data["population"] is not None:
            result["population"] = ib_data["population"]

        text_date = self._date_from_text(search_corpus)

        # Если на основном языке точный год не найден, проверяем второй язык по sitelink
        if (
            not (ib_data["date"] and ib_data["date"].get("year"))
            and not (wd_date and wd_date.get("year"))
            and not (text_date and text_date.get("year"))
            and page_lang != secondary_lang
        ):
            sec_title = sitelinks.get(f"{secondary_lang}wiki")
            if sec_title:
                sec_page = await self._wiki_fetch_single(sec_title, secondary_lang)
                if sec_page:
                    sec_wt = self._extract_wikitext_from_page(sec_page)
                    sec_ib = self._parse_infobox_data(sec_wt)
                    if sec_ib["date"]:
                        ib_data["date"] = sec_ib["date"]
                    if not (ib_data["date"] and ib_data["date"].get("year")):
                        _, sec_corpus = self._split_extract_intro_and_history(
                            sec_page.get("extract") or ""
                        )
                        sec_td = self._date_from_text(sec_corpus)
                        if sec_td and (not text_date or sec_td.get("year")):
                            text_date = sec_td

        candidates_dates = [ib_data["date"], wd_date, text_date]
        chosen = next((d for d in candidates_dates if d and d.get("year") is not None), None)
        if not chosen:
            chosen = next((d for d in candidates_dates if d and d.get("approx")), None)

        result["date"] = chosen
        return result

    # ─── Погода ─────────────────────────────────────────────

    async def _fetch_weather(
        self,
        lat: float,
        lon: float,
        tz: str = "auto",
    ) -> Optional[dict]:
        return await self._get_json(
            "https://api.open-meteo.com/v1/forecast",
            {
                "latitude": lat,
                "longitude": lon,
                "current": (
                    "temperature_2m,apparent_temperature,relative_humidity_2m,"
                    "precipitation_probability,weather_code,wind_speed_10m,is_day"
                ),
                "hourly": (
                    "temperature_2m,apparent_temperature,relative_humidity_2m,"
                    "precipitation_probability,weather_code,wind_speed_10m"
                ),
                "daily": (
                    "weather_code,temperature_2m_max,temperature_2m_min,"
                    "apparent_temperature_max,apparent_temperature_min,"
                    "precipitation_sum,precipitation_hours,"
                    "precipitation_probability_max,"
                    "wind_speed_10m_max,sunrise,sunset"
                ),
                "timezone": tz or "auto",
                "forecast_days": 7,
            },
            timeout=8.0,
            retries=2,
        )

    def _wmo(self, code: Any) -> str:
        table = WMO_RU if self._is_ru() else WMO_EN
        try:
            return table.get(int(code), f"❔ {code}")
        except (TypeError, ValueError):
            return "❔"

    def _local_time_str(
        self, tz_name: Optional[str], weather: Optional[dict] = None
    ) -> Tuple[Optional[str], str]:
        """Возвращает (локальное_время_с_UTC, IANA_timezone)."""
        effective_tz = tz_name or (
            weather.get("timezone") if isinstance(weather, dict) else None
        ) or "—"

        if ZoneInfo and effective_tz != "—":
            try:
                now = datetime.now(ZoneInfo(effective_tz))
                offset = now.utcoffset()
                if offset is not None:
                    total_min = int(offset.total_seconds() // 60)
                    sign = "+" if total_min >= 0 else "-"
                    hh, mm = divmod(abs(total_min), 60)
                    utc_s = f"UTC{sign}{hh}" + (f":{mm:02d}" if mm else "")
                    return f"{now.strftime('%H:%M')} ({utc_s})", effective_tz
            except Exception:
                pass

        if isinstance(weather, dict):
            sec = weather.get("utc_offset_seconds")
            if isinstance(sec, (int, float)):
                tz_obj = timezone(timedelta(seconds=int(sec)))
                now = datetime.now(tz_obj)
                total_min = int(sec // 60)
                sign = "+" if total_min >= 0 else "-"
                hh, mm = divmod(abs(total_min), 60)
                utc_s = f"UTC{sign}{hh}" + (f":{mm:02d}" if mm else "")
                return f"{now.strftime('%H:%M')} ({utc_s})", effective_tz

        return None, effective_tz

    def _fmt_date_line(self, date_info: Optional[Dict[str, Any]]) -> str:
        """Форматирует строку даты основания/первого упоминания и возраста."""
        lbl_founded = self.strings("lbl_founded")
        lbl_age = self.strings("lbl_age")

        if not date_info:
            return f"📅 <b>{lbl_founded}:</b> —  ·  <b>{lbl_age}:</b> —"

        kind = date_info.get("kind") or "founded"
        lbl = self.strings("lbl_mention") if kind == "mention" else lbl_founded
        year = date_info.get("year")
        approx = date_info.get("approx")

        if year is not None:
            cur_year = datetime.now().year
            if year < 0:
                founded_s = f"{abs(year)} {self.strings('bc_suffix')}"
                age_num = cur_year + abs(year) - 1
            else:
                founded_s = str(year)
                age_num = cur_year - year

            age_s = "—"
            if age_num >= 0:
                if self._is_ru():
                    if age_num % 10 == 1 and age_num % 100 != 11:
                        age_s = f"{age_num} год"
                    elif 2 <= age_num % 10 <= 4 and not (12 <= age_num % 100 <= 14):
                        age_s = f"{age_num} года"
                    else:
                        age_s = f"{age_num} лет"
                else:
                    age_s = self.strings("age_years").format(age_num)

            return f"📅 <b>{lbl}:</b> {founded_s}  ·  <b>{lbl_age}:</b> {age_s}"

        if approx:
            return f"📅 <b>{lbl}:</b> {utils.escape_html(approx)}"

        return f"📅 <b>{lbl_founded}:</b> —  ·  <b>{lbl_age}:</b> —"

    def _fmt_area(self, area_km2: float) -> str:
        unit = self.strings("unit_km2")
        if area_km2 < 10:
            return f"{area_km2:.2f} {unit}"
        if area_km2 < 100:
            return f"{area_km2:.1f} {unit}"
        return f"{_fmt_int(round(area_km2))} {unit}"

    def _fmt_current_weather_line(self, weather: Optional[dict]) -> Optional[str]:
        if not isinstance(weather, dict):
            return None
        cur = weather.get("current") or {}
        if cur.get("temperature_2m") is None:
            return None
        temp = _fmt_temp(cur.get("temperature_2m"), decimals=1)
        feel = _fmt_temp(cur.get("apparent_temperature"), decimals=1)
        hum = _fmt_val(cur.get("relative_humidity_2m"), "%", decimals=0)
        wind = _fmt_val(
            cur.get("wind_speed_10m"),
            f" {self.strings('unit_kmh')}",
            decimals=0,
        )
        desc = self._wmo(cur.get("weather_code"))
        return (
            f"🌡 <b>{temp}</b> ({self.strings('lbl_feels')} {feel}) · {desc}\n"
            f"💧 {hum}  ·  💨 {wind}"
        )

    def _fmt_day_hourly(
        self, w: dict, city: str, flag: str, updated_ts: float
    ) -> str:
        current = w.get("current") or {}
        hourly = w.get("hourly") or {}
        times = hourly.get("time") or []
        temps = hourly.get("temperature_2m") or []
        feels = hourly.get("apparent_temperature") or []
        hums = hourly.get("relative_humidity_2m") or []
        pops = hourly.get("precipitation_probability") or []
        codes = hourly.get("weather_code") or []
        winds = hourly.get("wind_speed_10m") or []

        if not times:
            return self.strings("no_hourly")

        lines = [
            f"{flag} <b>{utils.escape_html(city)}</b> · {self.strings('lbl_now')}"
        ]

        if current.get("temperature_2m") is not None:
            cur_temp = _fmt_temp(current.get("temperature_2m"), decimals=1)
            cur_feel = _fmt_temp(current.get("apparent_temperature"), decimals=1)
            cur_hum = _fmt_val(current.get("relative_humidity_2m"), "%", decimals=0)
            cur_pop = _fmt_val(
                current.get("precipitation_probability"), "%", decimals=0
            )
            cur_wind = _fmt_val(
                current.get("wind_speed_10m"),
                f" {self.strings('unit_kmh')}",
                decimals=0,
            )
            desc = self._wmo(current.get("weather_code"))
            lines.append(
                f"<b>{cur_temp}</b> ({self.strings('lbl_feels')} {cur_feel}) · {desc}\n"
                f"💧 {cur_hum}  ·  🌧 {cur_pop}  ·  💨 {cur_wind}"
            )
        else:
            lines.append(f"<i>{self.strings('lbl_no_current')}</i>")

        lines.append(
            f"\n<b>🕒 {self.strings('lbl_next_24h')}</b> "
            f"<i>(💨 {self.strings('unit_kmh')})</i>"
        )

        cur_time = current.get("time") or ""
        start_idx = 0
        if cur_time:
            for i, t in enumerate(times):
                if t >= cur_time:
                    start_idx = i
                    break

        end_idx = min(start_idx + 24, len(times))
        prev_day = None

        for i in range(start_idx, end_idx):
            t = times[i]
            try:
                dt_obj = datetime.fromisoformat(t)
                day_label = dt_obj.strftime("%d.%m")
                hh = dt_obj.strftime("%H:%M")
            except ValueError:
                day_label, hh = "??.??", "??:??"

            if day_label != prev_day:
                lines.append(f"\n📆 <b>{day_label}</b>")
                prev_day = day_label

            temp = _fmt_temp(temps[i] if i < len(temps) else None, decimals=0)
            feel = _fmt_temp(feels[i] if i < len(feels) else None, decimals=0)
            hum = _fmt_val(hums[i] if i < len(hums) else None, "%", decimals=0)
            pop = _fmt_val(pops[i] if i < len(pops) else None, "%", decimals=0)
            wind = _fmt_val(winds[i] if i < len(winds) else None, "", decimals=0)
            desc = self._wmo(codes[i] if i < len(codes) else None)

            lines.append(
                f"<code>{hh}</code> <b>{temp}</b> <i>({feel})</i> · {desc} · "
                f"💧{hum} 🌧{pop} 💨{wind}"
            )

        upd = datetime.fromtimestamp(updated_ts).strftime("%H:%M")
        lines.append(f"\n<i>{self.strings('lbl_updated')}: {upd}</i>")

        return _join_lines_safe(lines, limit=4000)

    def _fmt_week(
        self, w: dict, city: str, flag: str, updated_ts: float
    ) -> str:
        daily = w.get("daily") or {}
        times = daily.get("time") or []
        tmax = daily.get("temperature_2m_max") or []
        tmin = daily.get("temperature_2m_min") or []
        amax = daily.get("apparent_temperature_max") or []
        amin = daily.get("apparent_temperature_min") or []
        codes = daily.get("weather_code") or []
        rain = daily.get("precipitation_sum") or []
        phours = daily.get("precipitation_hours") or []
        pprob = daily.get("precipitation_probability_max") or []
        wind = daily.get("wind_speed_10m_max") or []
        sunrise = daily.get("sunrise") or []
        sunset = daily.get("sunset") or []

        if not times:
            return self.strings("no_daily")

        wd = (
            ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
            if self._is_ru()
            else ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        )
        lines = [
            f"{flag} <b>{utils.escape_html(city)}</b> · "
            f"{self.strings('lbl_week_title')}"
        ]

        for i, day in enumerate(times[:7]):
            try:
                d = datetime.fromisoformat(day)
                label = f"{wd[d.weekday()]}, {d.strftime('%d.%m')}"
            except ValueError:
                label = day

            mx = _fmt_temp(tmax[i] if i < len(tmax) else None, decimals=0)
            mn = _fmt_temp(tmin[i] if i < len(tmin) else None, decimals=0)
            amx = _fmt_temp(amax[i] if i < len(amax) else None, decimals=0)
            amn = _fmt_temp(amin[i] if i < len(amin) else None, decimals=0)
            desc = self._wmo(codes[i] if i < len(codes) else None)
            pr = _fmt_val(
                rain[i] if i < len(rain) else None,
                f" {self.strings('unit_mm')}",
                decimals=1,
            )
            ph = _fmt_val(
                phours[i] if i < len(phours) else None,
                f" {self.strings('unit_h')}",
                decimals=0,
            )
            pp = _fmt_val(pprob[i] if i < len(pprob) else None, "%", decimals=0)
            wn = _fmt_val(
                wind[i] if i < len(wind) else None,
                f" {self.strings('unit_kmh')}",
                decimals=0,
            )

            sun_line = ""
            try:
                sr_raw = sunrise[i] if i < len(sunrise) else None
                ss_raw = sunset[i] if i < len(sunset) else None
                if sr_raw and ss_raw:
                    dt_sr = datetime.fromisoformat(sr_raw)
                    dt_ss = datetime.fromisoformat(ss_raw)
                    sr_s = dt_sr.strftime("%H:%M")
                    ss_s = dt_ss.strftime("%H:%M")
                    mins = max(0, int((dt_ss - dt_sr).total_seconds() // 60))
                    dh, dm = divmod(mins, 60)
                    dur = f"{dh}{self.strings('unit_h')} {dm:02d}{self.strings('unit_min')}"
                    sun_line = f"\n🌅 {sr_s} · 🌇 {ss_s} <i>({dur})</i>"
            except Exception:
                pass

            lines.append(
                f"\n<b>{label}</b> · {desc}\n"
                f"🌡 <b>{mn} … {mx}</b> "
                f"<i>({self.strings('lbl_feels')} {amn} … {amx})</i>\n"
                f"🌧 {pr} ({pp}, {ph})  ·  💨 {wn}"
                f"{sun_line}"
            )

        upd = datetime.fromtimestamp(updated_ts).strftime("%H:%M")
        lines.append(f"\n<i>{self.strings('lbl_updated')}: {upd}</i>")

        return _join_lines_safe(lines, limit=4000)

    # ─── Карточка места ─────────────────────────────────────

    def _fmt_place_type(self, ptype: str) -> str:
        table = PLACE_TYPES_RU if self._is_ru() else PLACE_TYPES_EN
        return table.get(ptype, ptype) if ptype else "—"

    def _fmt_city_card(
        self,
        place: Dict[str, Any],
        extra: Dict[str, Any],
        weather: Optional[dict] = None,
    ) -> str:
        name = place.get("name") or "?"
        country = place.get("country") or "—"
        cc = (place.get("country_code") or "").upper()
        flag = _country_flag(cc)
        region_parts = place.get("region_parts") or []
        region = " → ".join(region_parts) if region_parts else "—"
        ftype = self._fmt_place_type(place.get("place_type") or "")
        lat = place.get("latitude")
        lon = place.get("longitude")
        postcodes = place.get("postcodes") or []

        wiki_pop = extra.get("population")
        pop_year = extra.get("pop_year")
        geo_pop = place.get("population")
        pop = (
            wiki_pop
            if isinstance(wiki_pop, int) and wiki_pop > 0
            else (geo_pop if isinstance(geo_pop, int) and geo_pop > 0 else None)
        )
        pop_s = _fmt_int(pop)
        if pop and pop_year and wiki_pop:
            pop_s += f" ({pop_year})"

        area_km2 = extra.get("area_km2")
        area_s = self._fmt_area(area_km2) if isinstance(area_km2, float) else None
        density_s = None
        if pop and isinstance(area_km2, float) and area_km2 > 0:
            dens = round(pop / area_km2)
            density_s = f"{_fmt_int(dens)} {self.strings('unit_density')}"

        elevation = place.get("elevation")
        if elevation is None:
            elevation = extra.get("elevation")
        if elevation is None and isinstance(weather, dict):
            elevation = weather.get("elevation")
        elev_s = (
            f"{round(float(elevation))} {self.strings('unit_m')}"
            if isinstance(elevation, (int, float))
            else "—"
        )

        local_time, tz_s = self._local_time_str(place.get("timezone"), weather)

        lines = [
            f"{flag} <b>{utils.escape_html(name)}</b>",
            f"{utils.escape_html(country)}"
            + (f" · <code>{utils.escape_html(cc)}</code>" if cc else ""),
        ]

        cur_w = self._fmt_current_weather_line(weather)
        if cur_w:
            lines.append("")
            lines.append(cur_w)

        lines.append("")
        if region != "—":
            lines.append(
                f"📍 <b>{self.strings('lbl_region')}:</b> {utils.escape_html(region)}"
            )
        lines.append(
            f"🏛 <b>{self.strings('lbl_type')}:</b> {utils.escape_html(ftype)}"
        )
        lines.append(
            f"👥 <b>{self.strings('lbl_pop')}:</b> <code>{pop_s}</code>"
        )
        if area_s:
            area_line = f"📐 <b>{self.strings('lbl_area')}:</b> <code>{area_s}</code>"
            if density_s:
                area_line += f"  ·  <code>{density_s}</code>"
            lines.append(area_line)

        lines.append(
            f"⛰ <b>{self.strings('lbl_elev')}:</b> <code>{elev_s}</code>"
        )
        lines.append(self._fmt_date_line(extra.get("date")))

        if local_time:
            lines.append(
                f"🕐 <b>{self.strings('lbl_time')}:</b> <code>{local_time}</code> "
                f"· <code>{utils.escape_html(tz_s)}</code>"
            )
        else:
            lines.append(
                f"🕐 <b>{self.strings('lbl_time')}:</b> <code>{utils.escape_html(tz_s)}</code>"
            )

        if lat is not None and lon is not None:
            map_url = (
                f"https://www.openstreetmap.org/?mlat={lat:.4f}&mlon={lon:.4f}"
                f"#map=11/{lat:.4f}/{lon:.4f}"
            )
            lines.append(
                f"🗺 <b>{self.strings('lbl_coords')}:</b> "
                f'<a href="{map_url}">{lat:.4f}, {lon:.4f}</a>'
            )

        if postcodes:
            pc_s = ", ".join(str(p) for p in postcodes[:5])
            if len(postcodes) > 5:
                pc_s += "…"
            lines.append(
                f"📮 <b>{self.strings('lbl_postcodes')}:</b> "
                f"<code>{utils.escape_html(pc_s)}</code>"
            )

        snippet = extra.get("snippet")
        wiki_url = extra.get("wiki_url")
        if snippet:
            snip = snippet.strip()
            if len(snip) > 400:
                snip = snip[:400].rsplit(" ", 1)[0] + "…"
            lines.append(
                f"\n<blockquote expandable>"
                f"📝 {utils.escape_html(snip)}"
                f"</blockquote>"
            )

        if wiki_url:
            safe_url = quote(wiki_url, safe=":/?#[]@!$&'()*+,;=%")
            lines.append(f'🔗 <a href="{safe_url}">{self.strings("lbl_wiki")}</a>')

        return "\n".join(lines)

    # ─── Клавиатуры ─────────────────────────────────────────

    def _main_markup(self, session_key: str, total_candidates: int = 1) -> List[List[dict]]:
        rows: List[List[dict]] = [
            [
                {
                    "text": self.strings("btn_day"),
                    "callback": self._cb_weather_day,
                    "args": (session_key,),
                },
                {
                    "text": self.strings("btn_week"),
                    "callback": self._cb_weather_week,
                    "args": (session_key,),
                },
            ]
        ]
        bottom_row: List[dict] = []
        if total_candidates > 1:
            bottom_row.append(
                {
                    "text": self.strings("btn_switch").format(total_candidates),
                    "callback": self._cb_switch_menu,
                    "args": (session_key,),
                }
            )
        bottom_row.append(
            {"text": self.strings("btn_delete"), "callback": self._cb_delete}
        )
        rows.append(bottom_row)
        return rows

    def _weather_markup(self, session_key: str, mode: str) -> List[List[dict]]:
        toggle_text = (
            self.strings("btn_week") if mode == "day" else self.strings("btn_day")
        )
        toggle_cb = (
            self._cb_weather_week if mode == "day" else self._cb_weather_day
        )
        return [
            [
                {
                    "text": self.strings("btn_back"),
                    "callback": self._cb_back,
                    "args": (session_key,),
                },
                {
                    "text": toggle_text,
                    "callback": toggle_cb,
                    "args": (session_key,),
                },
            ],
            [
                {
                    "text": self.strings("btn_refresh"),
                    "callback": self._cb_refresh_weather,
                    "args": (session_key, mode),
                },
                {"text": self.strings("btn_delete"), "callback": self._cb_delete},
            ],
        ]

    def _switch_markup(
        self, session_key: str, candidates: List[Dict[str, Any]], active_idx: int
    ) -> List[List[dict]]:
        rows: List[List[dict]] = []
        for idx, cand in enumerate(candidates):
            flag = _country_flag(cand.get("country_code") or "")
            name = cand.get("name") or "?"
            region = (cand.get("region_parts") or [None])[0]
            country = cand.get("country") or ""
            suffix = ", ".join(p for p in (region, country) if p)
            mark = "✅ " if idx == active_idx else ""
            label = f"{mark}{flag} {name}" + (f" ({suffix})" if suffix else "")
            if len(label) > 58:
                label = label[:57] + "…"
            rows.append(
                [
                    {
                        "text": label,
                        "callback": self._cb_select_candidate,
                        "args": (session_key, idx),
                    }
                ]
            )
        rows.append(
            [
                {
                    "text": self.strings("btn_back"),
                    "callback": self._cb_back,
                    "args": (session_key,),
                },
                {"text": self.strings("btn_delete"), "callback": self._cb_delete},
            ]
        )
        return rows

    # ─── Ограниченный LRU-кэш с поддержкой вариантов ────────

    def _store_session(
        self,
        candidates: List[Dict[str, Any]],
        extra: Dict[str, Any],
        weather: Optional[dict],
        corrected_note: Optional[str] = None,
    ) -> str:
        first = candidates[0]
        key = f"{first.get('id')}_{int(time.time() * 1000) % 1000000}"
        self._city_cache[key] = {
            "candidates": candidates,
            "active_idx": 0,
            "corrected_note": corrected_note,
            "data": {
                0: {
                    "extra": extra,
                    "weather": weather,
                    "weather_ts": time.time() if weather else 0.0,
                }
            },
        }
        self._city_cache.move_to_end(key)
        while len(self._city_cache) > CACHE_MAX_SIZE:
            self._city_cache.popitem(last=False)
        return key

    def _get_session_entry(self, key: str) -> Optional[Dict[str, Any]]:
        entry = self._city_cache.get(key)
        if entry is not None:
            self._city_cache.move_to_end(key)
        return entry

    def _active_place_and_data(
        self, entry: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        idx = entry["active_idx"]
        return entry["candidates"][idx], entry["data"][idx]

    def _has_fresh_weather(self, pdata: Dict[str, Any]) -> bool:
        return bool(
            pdata.get("weather")
            and (time.time() - pdata.get("weather_ts", 0.0)) < WEATHER_TTL
        )

    def _build_card_for_entry(self, entry: Dict[str, Any]) -> str:
        place, pdata = self._active_place_and_data(entry)
        card = self._fmt_city_card(place, pdata["extra"], pdata.get("weather"))
        if entry.get("corrected_note") and entry["active_idx"] == 0:
            card = entry["corrected_note"] + "\n\n" + card
        return card

    async def _load_place_bundle(
        self, place: Dict[str, Any]
    ) -> Tuple[Dict[str, Any], Optional[dict]]:
        lat, lon = place.get("latitude"), place.get("longitude")
        weather_coro = (
            self._fetch_weather(lat, lon, place.get("timezone") or "auto")
            if lat is not None and lon is not None
            else asyncio.sleep(0, result=None)
        )
        return await asyncio.gather(
            self._get_place_extra(place),
            weather_coro,
        )

    async def _ensure_weather(
        self, session_key: str, *, force: bool = False
    ) -> Tuple[Optional[dict], Optional[str]]:
        entry = self._get_session_entry(session_key)
        if not entry:
            return None, "session_expired"

        place, pdata = self._active_place_and_data(entry)
        if not force and self._has_fresh_weather(pdata):
            return pdata["weather"], None

        lat, lon = place.get("latitude"), place.get("longitude")
        if lat is None or lon is None:
            return None, "no_coords"

        w = await self._fetch_weather(lat, lon, place.get("timezone") or "auto")
        if not w:
            if pdata.get("weather"):
                return pdata["weather"], None
            return None, "weather_error"

        pdata["weather"] = w
        pdata["weather_ts"] = time.time()
        return w, None

    # ─── Команда ────────────────────────────────────────────

    @loader.command(
        ru_doc="<город / село / регион> — подробная информация и погода",
    )
    async def cityinfocmd(self, message: Message):
        """<place> — detailed city, village or region info + weather (24h / 7 days)"""
        args = utils.get_args_raw(message).strip()
        if not args:
            prefix = self.get_prefix()
            await utils.answer(
                message, self.strings("usage").format(prefix, prefix)
            )
            return

        await utils.answer(
            message, self.strings("searching").format(utils.escape_html(args))
        )

        candidates, corrected = await self._resolve_places(args)
        if not candidates:
            await utils.answer(
                message,
                self.strings("not_found").format(utils.escape_html(args)),
            )
            return

        extra, weather = await self._load_place_bundle(candidates[0])

        corrected_note = None
        if corrected:
            corrected_note = self.strings("corrected").format(
                utils.escape_html(args),
                utils.escape_html(corrected),
            )

        session_key = self._store_session(
            candidates, extra, weather, corrected_note
        )
        entry = self._city_cache[session_key]
        card = self._build_card_for_entry(entry)

        await self.inline.form(
            text=card,
            message=message,
            reply_markup=self._main_markup(session_key, len(candidates)),
            silent=True,
        )

    # ─── Callbacks ──────────────────────────────────────────

    async def _render_weather(
        self, call: InlineCall, session_key: str, mode: str, *, force: bool = False
    ):
        entry = self._get_session_entry(session_key)
        if not entry:
            await call.edit(text=self.strings("session_expired"))
            return

        place, pdata = self._active_place_and_data(entry)
        if force or not self._has_fresh_weather(pdata):
            await call.edit(text=self.strings("loading_weather"))

        w, err = await self._ensure_weather(session_key, force=force)
        if err or not w:
            await call.edit(
                text=self.strings(err or "weather_error"),
                reply_markup=self._main_markup(
                    session_key, len(entry["candidates"])
                ),
            )
            return

        city = place.get("name") or "?"
        flag = _country_flag(place.get("country_code") or "")
        ts = pdata.get("weather_ts") or time.time()

        text = (
            self._fmt_day_hourly(w, city, flag, ts)
            if mode == "day"
            else self._fmt_week(w, city, flag, ts)
        )
        await call.edit(
            text=text,
            reply_markup=self._weather_markup(session_key, mode),
        )

    async def _cb_weather_day(self, call: InlineCall, session_key: str):
        await self._render_weather(call, session_key, "day", force=False)

    async def _cb_weather_week(self, call: InlineCall, session_key: str):
        await self._render_weather(call, session_key, "week", force=False)

    async def _cb_refresh_weather(
        self, call: InlineCall, session_key: str, mode: str
    ):
        await self._render_weather(call, session_key, mode, force=True)
        try:
            await call.answer(self.strings("weather_refreshed"))
        except Exception:
            pass

    async def _cb_switch_menu(self, call: InlineCall, session_key: str):
        entry = self._get_session_entry(session_key)
        if not entry:
            await call.edit(text=self.strings("session_expired"))
            return
        candidates = entry["candidates"]
        active_idx = entry["active_idx"]

        lines = [self.strings("choose_place"), ""]
        for i, cand in enumerate(candidates, 1):
            flag = _country_flag(cand.get("country_code") or "")
            name = utils.escape_html(cand.get("name") or "?")
            ptype = utils.escape_html(self._fmt_place_type(cand.get("place_type") or ""))
            loc_parts = (cand.get("region_parts") or [])[:1] + [cand.get("country") or ""]
            loc = utils.escape_html(", ".join(p for p in loc_parts if p))
            pop = cand.get("population")
            pop_part = f" · 👥 {_fmt_int(pop)}" if pop else ""
            lines.append(
                f"<b>{i}.</b> {flag} <b>{name}</b>"
                + (f" — {loc}" if loc else "")
                + f"\n<i>{ptype}{pop_part}</i>"
            )

        await call.edit(
            text="\n".join(lines),
            reply_markup=self._switch_markup(session_key, candidates, active_idx),
        )

    async def _cb_select_candidate(
        self, call: InlineCall, session_key: str, idx: int
    ):
        entry = self._get_session_entry(session_key)
        if not entry or not (0 <= idx < len(entry["candidates"])):
            await call.edit(text=self.strings("session_expired"))
            return

        entry["active_idx"] = idx
        if idx not in entry["data"]:
            await call.edit(text=self.strings("loading_place"))
            extra, weather = await self._load_place_bundle(entry["candidates"][idx])
            entry["data"][idx] = {
                "extra": extra,
                "weather": weather,
                "weather_ts": time.time() if weather else 0.0,
            }

        card = self._build_card_for_entry(entry)
        await call.edit(
            text=card,
            reply_markup=self._main_markup(session_key, len(entry["candidates"])),
        )

    async def _cb_back(self, call: InlineCall, session_key: str):
        entry = self._get_session_entry(session_key)
        if not entry:
            await call.edit(text=self.strings("session_expired"))
            return
        card = self._build_card_for_entry(entry)
        await call.edit(
            text=card,
            reply_markup=self._main_markup(session_key, len(entry["candidates"])),
        )

    async def _cb_delete(self, call: InlineCall):
        await call.delete()
