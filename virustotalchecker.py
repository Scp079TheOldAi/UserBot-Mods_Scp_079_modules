# modules/vtcheck.py
# meta developer: @Scp079Modules
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/virustotal_banner.jpg
# License: MIT - You can modify this file but must keep author credit

import asyncio
import base64
import hashlib
import html
import io
import ipaddress
import json
import math
import os
import re
import shutil
import tarfile
import tempfile
import time
import zipfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import aiohttp

try:
    from .. import loader, utils
except ImportError:
    from hikka import loader, utils

try:
    import py7zr
except ImportError:
    py7zr = None

try:
    import rarfile
except ImportError:
    rarfile = None

VT_API = "https://www.virustotal.com/api/v3"
CACHE_TTL = 60 * 20
PENDING_TTL = 60 * 10
BIG_FILE_THRESHOLD = 32 * 1024 * 1024
MAX_FILE_SIZE_HARD = 650 * 1024 * 1024
MAX_ARCHIVE_TOTAL_SIZE = 512 * 1024 * 1024
MAX_ARCHIVE_MEMBER_SIZE = 128 * 1024 * 1024
MAX_ARCHIVE_RATIO = 200
MAX_ARCHIVE_DEPTH = 3
MAX_BATCH_ITEMS = 5
MAX_CACHE_ITEMS = 400
MAX_INLINE_STATES = 120
MAX_HISTORY_ITEMS = 100
PAGE_SIZE = 12
HISTORY_PAGE_SIZE = 8
TG_SAFE_LIMIT = 3550
TG_REPORT_LIMIT = 3950
HTTP_TOTAL_TIMEOUT = 180
ANALYSIS_POLLS = 20
ANALYSIS_DELAY = 8
HISTORY_DB_KEY = "vtchecker_history"

ARCHIVE_EXTENSIONS = (
    ".tar.gz",
    ".tar.bz2",
    ".tar.xz",
    ".zip",
    ".tar",
    ".tgz",
    ".tbz2",
    ".txz",
    ".7z",
    ".rar",
)

ZIP_CONTAINER_NON_ARCHIVES = {
    ".apk", ".aab", ".docx", ".xlsx", ".pptx", ".jar", ".war", ".ear",
    ".epub", ".odt", ".ods", ".odp", ".whl", ".xpi", ".crx", ".ipa", ".vsix",
}

MAGIC_SIGNATURES = (
    (b"MZ", "PE/COFF Executable (Windows)", {".exe", ".dll", ".sys", ".scr", ".ocx", ".cpl", ".efi", ".drv", ".mui"}),
    (b"\x7fELF", "ELF Binary (Linux/Unix)", {".elf", ".so", ".bin", ".out", ".o", ""}),
    (b"%PDF-", "PDF Document", {".pdf"}),
    (
        b"PK\x03\x04",
        "ZIP Container / OpenXML / JAR / APK",
        {
            ".zip", ".apk", ".aab", ".docx", ".xlsx", ".pptx", ".jar", ".war",
            ".epub", ".odt", ".ods", ".odp", ".whl", ".xpi", ".crx", ".ipa", ".vsix",
        },
    ),
    (b"Rar!\x1a\x07", "RAR Archive", {".rar"}),
    (b"7z\xbc\xaf\x27\x1c", "7-Zip Archive", {".7z"}),
    (b"\x1f\x8b\x08", "GZIP Stream", {".gz", ".tgz"}),
    (b"BZh", "BZIP2 Stream", {".bz2", ".tbz2"}),
    (b"\xfd7zXZ\x00", "XZ Stream", {".xz", ".txz"}),
    (b"\x89PNG\r\n\x1a\n", "PNG Image", {".png"}),
    (b"\xff\xd8\xff", "JPEG Image", {".jpg", ".jpeg", ".jfif"}),
    (b"GIF87a", "GIF Image", {".gif"}),
    (b"GIF89a", "GIF Image", {".gif"}),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "OLE2 Compound Document / MSI", {".doc", ".xls", ".ppt", ".msi", ".msg", ".msp"}),
    (b"#!", "Executable Script (Shebang)", {".sh", ".py", ".pl", ".rb", ".bash", ".zsh", ""}),
)

ENGINE_SEVERITY_ORDER = {
    "malicious": 0,
    "suspicious": 1,
    "failure": 2,
    "timeout": 3,
    "confirmed-timeout": 4,
    "harmless": 5,
    "undetected": 6,
    "type-unsupported": 7,
}


@dataclass
class CachedResult:
    created_at: float
    data: dict


@loader.tds
class VirusTotalChecker(loader.Module):
    """Инструмент анализа файлов, архивов, контрольных сумм, URL, IP-адресов и доменов через VirusTotal API v3."""

    strings = {"name": "VirusTotalChecker"}

    strings_ru = {
        "config_missing": (
            "❌ <b>Ошибка конфигурации</b>\n"
            "Ключ доступа VirusTotal API не настроен. Укажите один или несколько ключей в параметрах модуля."
        ),
        "no_input": (
            "⚠️ <b>Объект для анализа не указан</b>\n"
            "Ответьте на сообщение с файлом либо передайте URL, IP-адрес, домен или контрольную сумму (MD5, SHA-1, SHA-256)."
        ),
        "invalid_hash": (
            "❌ <b>Некорректный формат контрольной суммы</b>\n"
            "Поддерживаемые алгоритмы: MD5 (32 символа), SHA-1 (40 символов), SHA-256 (64 шестнадцатеричных символа)."
        ),
        "downloading": "📥 <b>Статус:</b> выполняется загрузка вложения с серверов Telegram...",
        "uploading": (
            "📤 <b>Статус:</b> выполняется отправка файла на анализ VirusTotal...\n"
            "▪ <b>Имя файла:</b> {filename}\n"
            "▪ <b>Размер файла:</b> {size}"
        ),
        "checking_url": "🔗 <b>Статус:</b> выполняется запрос отчёта по URL...\n<code>{url}</code>",
        "checking_ip": "🌐 <b>Статус:</b> выполняется запрос репутационных данных по IP-адресу...\n<code>{ip}</code>",
        "checking_domain": "🌍 <b>Статус:</b> выполняется запрос репутационных данных по домену...\n<code>{domain}</code>",
        "checking_hash": "🔑 <b>Статус:</b> выполняется поиск объекта по контрольной сумме...\n<code>{sha256}</code>",
        "reanalyzing_file": "🔄 <b>Статус:</b> инициирован повторный анализ объекта...\n<code>{target}</code>",
        "too_big": (
            "❌ <b>Превышено ограничение размера</b>\n"
            "Максимально допустимый размер файла для VirusTotal API составляет 650 МБ.\n"
            "Размер переданного файла: <code>{size}</code>."
        ),
        "download_error": "❌ <b>Ошибка загрузки вложения</b>\n<code>{error}</code>",
        "deleted": "🗑 Сообщение закрыто.",
        "inline_expired": "⌛ Срок действия интерактивной сессии истёк. Выполните команду повторно.",
        "cancelled": "⏹ <b>Статус:</b> операция прервана пользователем.",
        "btn_prev": "◀ Назад",
        "btn_next": "Вперёд ▶",
        "btn_delete": "🗑 Закрыть",
        "btn_cancel": "⏹ Прервать",
        "btn_report": "📄 Отчёт VirusTotal",
        "btn_rescan": "🔄 Повторный анализ",
        "btn_export_txt": "📥 Экспорт TXT",
        "btn_export_json": "📥 Экспорт JSON",
        "btn_filter_det": "🎯 Только срабатывания",
        "btn_filter_all": "🧪 Все движки",
        "btn_details": "📋 Сведения",
        "btn_relations": "🔗 Связи",
        "btn_behavior": "🧪 Поведение",
        "btn_community": "💬 Сообщество",
        "btn_url_domain": "🌐 URL и домен",
        "btn_back_report": "↩️ Вернуться к отчёту",
        "btn_upload_confirm": "📤 Отправить на публичный анализ",
        "btn_archive_as_file": "📄 Анализировать как единый файл",
        "btn_archive_unpack": "📦 Распаковать и проанализировать содержимое",
        "extra_loading": "⏳ <b>Статус:</b> выполняется загрузка расширенных сведений из VirusTotal API...",
        "extra_unavailable": (
            "ℹ️ <b>Дополнительные сведения недоступны</b>\n"
            "Запрошенный раздел не содержит данных для этого объекта либо недоступен на текущем уровне доступа API."
        ),
        "extra_error": "❌ <b>Ошибка получения дополнительных сведений</b>\n<code>{error}</code>",
        "btn_clear_history": "🧹 Очистить журнал",
        "btn_confirm_yes": "✅ Подтвердить",
        "btn_confirm_no": "❌ Отмена",
        "btn_back_history": "↩️ Вернуться в журнал",
        "btn_back_list": "◀ Вернуться к списку",
        "btn_open_full": "📑 Полный отчёт",
        "btn_delete_record": "🗑 Удалить запись",
        "btn_hist_det_only": "🔴 Только с угрозами",
        "btn_hist_all": "📋 Все записи",
        "history_title": "🕘 <b>ЖУРНАЛ ПРОВЕРОК VIRUSTOTAL</b>",
        "history_empty": "🕘 <b>Журнал проверок пуст.</b>",
        "history_empty_filter": "ℹ️ Записи, соответствующие заданным условиям фильтрации, отсутствуют.",
        "history_list_hint": "Выберите запись из списка для просмотра сводной информации.",
        "history_short": (
            "🕘 <b>СВОДНАЯ ЗАПИСЬ ЖУРНАЛА</b>\n\n"
            "<blockquote expandable>"
            "▪ <b>Объект:</b> {filename}\n"
            "▪ <b>Размер:</b> {size}\n"
            "▪ <b>Тип объекта:</b> {filetype}\n"
            "▪ <b>Количество обнаружений:</b> {detections}\n"
            "▪ <b>Время проверки:</b> {checked_at}"
            "</blockquote>"
        ),
        "history_full": "📑 <b>АРХИВНЫЙ ОТЧЁТ ИЗ ЖУРНАЛА</b>",
        "history_delete_confirm": "⚠️ <b>Подтверждение операции</b>\nУдалить выбранную запись из журнала проверок?",
        "history_clear_confirm": "⚠️ <b>Подтверждение операции</b>\nОчистить весь журнал проверок без возможности восстановления?",
        "record_deleted": "🗑 Запись удалена из журнала проверок.",
        "record_not_found": "❌ Запись не найдена в журнале проверок.",
        "results_file": (
            "🛡️ <b>ОТЧЁТ АНАЛИЗА ФАЙЛА</b>\n\n"
            "📄 <b>Имя файла:</b> {filename}\n"
            "📦 <b>Размер:</b> {size} · 📁 <b>Формат:</b> {filetype}\n"
            "🔑 <b>SHA-256:</b> <code>{sha256}</code>\n"
            "{date_line}"
        ),
        "results_url": (
            "🛡️ <b>ОТЧЁТ АНАЛИЗА URL</b>\n\n"
            "🔗 <b>Ресурс:</b> <code>{url}</code>\n"
            "{date_line}"
        ),
        "results_ip": (
            "🛡️ <b>ОТЧЁТ АНАЛИЗА IP-АДРЕСА</b>\n\n"
            "🌐 <b>IP-адрес:</b> <code>{ip}</code>\n"
            "{extra_meta}{date_line}"
        ),
        "results_domain": (
            "🛡️ <b>ОТЧЁТ АНАЛИЗА ДОМЕНА</b>\n\n"
            "🌍 <b>Доменное имя:</b> <code>{domain}</code>\n"
            "{extra_meta}{date_line}"
        ),
        "results_hash": (
            "🛡️ <b>ОТЧЁТ АНАЛИЗА КОНТРОЛЬНОЙ СУММЫ</b>\n\n"
            "📄 <b>Имя файла (по данным VirusTotal):</b> {filename}\n"
            "📦 <b>Размер:</b> {size} · 📁 <b>Формат:</b> {filetype}\n"
            "🔑 <b>SHA-256:</b> <code>{sha256}</code>\n"
            "{date_line}"
        ),
        "stats_line": (
            "📊 <b>Сводка вердиктов антивирусных движков:</b>\n"
            "🔴 Вредоносные: <b>{malicious}</b> · 🟡 Подозрительные: <b>{suspicious}</b>\n"
            "🟢 Безопасные: {harmless} · ⚪ Не обнаружено: {undetected}\n"
            "🟠 Ошибки анализа: {failure} · ⏱ Превышение времени ожидания: {timeout}"
        ),
        "no_detections": "✅ <b>Итоговый вердикт:</b> вредоносные или подозрительные срабатывания не зафиксированы.",
        "upload_prompt": (
            "🔒 <b>ОБЪЕКТ ОТСУТСТВУЕТ В БАЗЕ ДАННЫХ VIRUSTOTAL</b>\n\n"
            "📄 <b>Имя файла:</b> {filename}\n"
            "📦 <b>Размер:</b> {size}\n"
            "🔑 <b>SHA-256:</b> <code>{sha256}</code>"
            "{triage}\n\n"
            "⚠️ <i>Предупреждение о конфиденциальности: отправка файла на серверы VirusTotal делает его доступным "
            "пользователям коммерческих подписок сервиса. Не загружайте конфиденциальные документы и закрытые данные.</i>"
        ),
        "archive_prompt": (
            "📦 <b>ОБНАРУЖЕН АРХИВНЫЙ КОНТЕЙНЕР</b>\n\n"
            "📄 <b>Имя файла:</b> {filename}\n"
            "📦 <b>Размер:</b> {size}\n"
            "🔑 <b>SHA-256:</b> <code>{sha256}</code>"
            "{triage}\n\n"
            "Выберите режим анализа объекта:"
        ),
        "help_text": (
            "🛡️ <b>VIRUSTOTAL CHECKER · СПРАВОЧНОЕ РУКОВОДСТВО</b>\n\n"
            "Модуль статического и репутационного анализа файлов, архивов, контрольных сумм (MD5, SHA-1, SHA-256), "
            "URL, IP-адресов и доменов через VirusTotal API версии 3.\n\n"
            "<blockquote expandable>"
            "▪ <b>{prefix}vtcheck</b> [-f] [-u] [объект | пароль] — анализ файла (в ответе на сообщение), URL, IP-адреса, домена, контрольной суммы либо пакета до 5 индикаторов\n"
            "   Параметры: <code>-f</code> — принудительный повторный анализ; <code>-u</code> — немедленная распаковка архива\n"
            "▪ <b>{prefix}chash</b> [-f] &lt;md5|sha1|sha256&gt; — поиск отчёта по контрольной сумме файла\n"
            "▪ <b>{prefix}vttriage</b> (в ответе на файл) — локальный первичный анализ (MD5, SHA-1, SHA-256, энтропия Шеннона, проверка сигнатуры заголовка) без обращения к API\n"
            "▪ <b>{prefix}vthistory</b> [поисковый запрос] — просмотр, поиск и фильтрация журнала проверок\n"
            "▪ <b>{prefix}vtstatus</b> — диагностика состояния модуля, локального кэша и квот VirusTotal API\n"
            "▪ <b>{prefix}vthelp</b> — вывод данного справочного руководства"
            "</blockquote>"
        ),
    }

    strings_en = {
        "config_missing": (
            "❌ <b>Configuration Error</b>\n"
            "VirusTotal API key is not configured. Specify one or more keys in the module settings."
        ),
        "no_input": (
            "⚠️ <b>No Target Specified</b>\n"
            "Reply to a message containing a file, or provide a URL, IP address, domain, or file digest (MD5, SHA-1, SHA-256)."
        ),
        "invalid_hash": (
            "❌ <b>Invalid Digest Format</b>\n"
            "Supported algorithms: MD5 (32 characters), SHA-1 (40 characters), SHA-256 (64 hexadecimal characters)."
        ),
        "downloading": "📥 <b>Status:</b> retrieving attachment from Telegram servers...",
        "uploading": (
            "📤 <b>Status:</b> submitting file to VirusTotal for analysis...\n"
            "▪ <b>Filename:</b> {filename}\n"
            "▪ <b>File size:</b> {size}"
        ),
        "checking_url": "🔗 <b>Status:</b> querying VirusTotal URL report...\n<code>{url}</code>",
        "checking_ip": "🌐 <b>Status:</b> querying IP address reputation data...\n<code>{ip}</code>",
        "checking_domain": "🌍 <b>Status:</b> querying domain reputation data...\n<code>{domain}</code>",
        "checking_hash": "🔑 <b>Status:</b> looking up object by cryptographic digest...\n<code>{sha256}</code>",
        "reanalyzing_file": "🔄 <b>Status:</b> initiating fresh reanalysis...\n<code>{target}</code>",
        "too_big": (
            "❌ <b>File Size Limit Exceeded</b>\n"
            "Maximum supported payload size for VirusTotal API is 650 MB.\n"
            "Provided file size: <code>{size}</code>."
        ),
        "download_error": "❌ <b>Attachment Download Failed</b>\n<code>{error}</code>",
        "deleted": "🗑 Message closed.",
        "inline_expired": "⌛ Interactive session has expired. Please reissue the command.",
        "cancelled": "⏹ <b>Status:</b> operation terminated by user.",
        "btn_prev": "◀ Back",
        "btn_next": "Next ▶",
        "btn_delete": "🗑 Close",
        "btn_cancel": "⏹ Abort",
        "btn_report": "📄 VirusTotal Report",
        "btn_rescan": "🔄 Reanalyze",
        "btn_export_txt": "📥 Export TXT",
        "btn_export_json": "📥 Export JSON",
        "btn_filter_det": "🎯 Detections Only",
        "btn_filter_all": "🧪 All Engines",
        "btn_details": "📋 Details",
        "btn_relations": "🔗 Relations",
        "btn_behavior": "🧪 Behavior",
        "btn_community": "💬 Community",
        "btn_url_domain": "🌐 URL and Domain",
        "btn_back_report": "↩️ Return to Report",
        "btn_upload_confirm": "📤 Submit for Public Analysis",
        "btn_archive_as_file": "📄 Analyze as Single File",
        "btn_archive_unpack": "📦 Extract and Analyze Contents",
        "extra_loading": "⏳ <b>Status:</b> retrieving extended metadata from VirusTotal API...",
        "extra_unavailable": (
            "ℹ️ <b>Extended Information Unavailable</b>\n"
            "The requested section contains no data for this object or is restricted under your current API tier."
        ),
        "extra_error": "❌ <b>Extended Information Retrieval Error</b>\n<code>{error}</code>",
        "btn_clear_history": "🧹 Clear Audit Log",
        "btn_confirm_yes": "✅ Confirm",
        "btn_confirm_no": "❌ Cancel",
        "btn_back_history": "↩️ Return to Audit Log",
        "btn_back_list": "◀ Return to List",
        "btn_open_full": "📑 Full Report",
        "btn_delete_record": "🗑 Delete Entry",
        "btn_hist_det_only": "🔴 Flagged Only",
        "btn_hist_all": "📋 All Entries",
        "history_title": "🕘 <b>VIRUSTOTAL AUDIT LOG</b>",
        "history_empty": "🕘 <b>Audit log is empty.</b>",
        "history_empty_filter": "ℹ️ No entries match the active filter criteria.",
        "history_list_hint": "Select an entry from the list to inspect summary details.",
        "history_short": (
            "🕘 <b>AUDIT LOG SUMMARY ENTRY</b>\n\n"
            "<blockquote expandable>"
            "▪ <b>Object:</b> {filename}\n"
            "▪ <b>Size:</b> {size}\n"
            "▪ <b>Object type:</b> {filetype}\n"
            "▪ <b>Detections count:</b> {detections}\n"
            "▪ <b>Inspection timestamp:</b> {checked_at}"
            "</blockquote>"
        ),
        "history_full": "📑 <b>ARCHIVED REPORT FROM AUDIT LOG</b>",
        "history_delete_confirm": "⚠️ <b>Confirmation Required</b>\nDelete the selected entry from the audit log?",
        "history_clear_confirm": "⚠️ <b>Confirmation Required</b>\nPermanently purge all entries from the audit log?",
        "record_deleted": "🗑 Entry removed from the audit log.",
        "record_not_found": "❌ Entry not found in the audit log.",
        "results_file": (
            "🛡️ <b>FILE ANALYSIS REPORT</b>\n\n"
            "📄 <b>Filename:</b> {filename}\n"
            "📦 <b>Size:</b> {size} · 📁 <b>Format:</b> {filetype}\n"
            "🔑 <b>SHA-256:</b> <code>{sha256}</code>\n"
            "{date_line}"
        ),
        "results_url": (
            "🛡️ <b>URL ANALYSIS REPORT</b>\n\n"
            "🔗 <b>Resource:</b> <code>{url}</code>\n"
            "{date_line}"
        ),
        "results_ip": (
            "🛡️ <b>IP ADDRESS ANALYSIS REPORT</b>\n\n"
            "🌐 <b>IP Address:</b> <code>{ip}</code>\n"
            "{extra_meta}{date_line}"
        ),
        "results_domain": (
            "🛡️ <b>DOMAIN ANALYSIS REPORT</b>\n\n"
            "🌍 <b>Domain Name:</b> <code>{domain}</code>\n"
            "{extra_meta}{date_line}"
        ),
        "results_hash": (
            "🛡️ <b>DIGEST ANALYSIS REPORT</b>\n\n"
            "📄 <b>Filename (VirusTotal):</b> {filename}\n"
            "📦 <b>Size:</b> {size} · 📁 <b>Format:</b> {filetype}\n"
            "🔑 <b>SHA-256:</b> <code>{sha256}</code>\n"
            "{date_line}"
        ),
        "stats_line": (
            "📊 <b>Antivirus Engine Verdict Summary:</b>\n"
            "🔴 Malicious: <b>{malicious}</b> · 🟡 Suspicious: <b>{suspicious}</b>\n"
            "🟢 Harmless: {harmless} · ⚪ Undetected: {undetected}\n"
            "🟠 Analysis failures: {failure} · ⏱ Timeouts: {timeout}"
        ),
        "no_detections": "✅ <b>Final verdict:</b> no malicious or suspicious detections were reported.",
        "upload_prompt": (
            "🔒 <b>OBJECT NOT INDEXED IN VIRUSTOTAL DATABASE</b>\n\n"
            "📄 <b>Filename:</b> {filename}\n"
            "📦 <b>Size:</b> {size}\n"
            "🔑 <b>SHA-256:</b> <code>{sha256}</code>"
            "{triage}\n\n"
            "⚠️ <i>Privacy notice: files uploaded to VirusTotal become accessible to commercial subscribers. "
            "Do not submit confidential documents or proprietary material.</i>"
        ),
        "archive_prompt": (
            "📦 <b>ARCHIVE CONTAINER DETECTED</b>\n\n"
            "📄 <b>Filename:</b> {filename}\n"
            "📦 <b>Size:</b> {size}\n"
            "🔑 <b>SHA-256:</b> <code>{sha256}</code>"
            "{triage}\n\n"
            "Select analysis mode:"
        ),
        "help_text": (
            "🛡️ <b>VIRUSTOTAL CHECKER · REFERENCE DOCUMENTATION</b>\n\n"
            "Static and reputational analysis of files, archives, cryptographic digests (MD5, SHA-1, SHA-256), "
            "URLs, IP addresses, and domains via VirusTotal API version 3.\n\n"
            "<blockquote expandable>"
            "▪ <b>{prefix}vtcheck</b> [-f] [-u] [target | password] — analyze a file (reply), URL, IP address, domain, digest, or batch of up to 5 indicators\n"
            "   Options: <code>-f</code> — force reanalysis; <code>-u</code> — extract archive immediately\n"
            "▪ <b>{prefix}chash</b> [-f] &lt;md5|sha1|sha256&gt; — query report by file cryptographic digest\n"
            "▪ <b>{prefix}vttriage</b> (reply to file) — local static triage (MD5, SHA-1, SHA-256, Shannon entropy, magic header verification) without API usage\n"
            "▪ <b>{prefix}vthistory</b> [search query] — inspect, search, and filter the audit log\n"
            "▪ <b>{prefix}vtstatus</b> — module diagnostics, local cache state, and VirusTotal API quotas\n"
            "▪ <b>{prefix}vthelp</b> — display this reference documentation"
            "</blockquote>"
        ),
    }

    def __init__(self):
        self.client = None
        self.db = None
        self.cache: Dict[str, CachedResult] = {}
        self.inline_states: Dict[str, CachedResult] = {}
        self.history: List[dict] = []
        self._session: Optional[aiohttp.ClientSession] = None
        self._key_cooldowns: Dict[str, float] = {}
        self._key_backoff: Dict[str, float] = {}
        self._key_index: int = 0
        self._pending_files: Dict[str, dict] = {}
        self._active_tasks: Dict[str, asyncio.Task] = {}
        self._scan_semaphore = asyncio.Semaphore(2)

        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "api_key",
                "",
                lambda: (
                    "Ключ или несколько ключей VirusTotal API (через запятую или пробел). "
                    "При указании нескольких ключей включается автоматическая ротация (round-robin) и переключение при HTTP 429."
                ),
                validator=loader.validators.Hidden(loader.validators.String()),
            ),
            loader.ConfigValue(
                "auto_upload",
                False,
                lambda: (
                    "Автоматическая отправка файлов, отсутствующих в базе данных VirusTotal. "
                    "При значении False перед загрузкой запрашивается подтверждение пользователя."
                ),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "auto_unpack_archives",
                False,
                lambda: (
                    "Автоматическая распаковка поддерживаемых архивов (.zip, .tar, .7z, .rar) без запроса режима. "
                    "Для принудительной распаковки одного архива используйте параметр -u."
                ),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "max_archive_files",
                25,
                lambda: "Максимальное количество файлов, извлекаемых и проверяемых из одного архива (от 1 до 180).",
                validator=loader.validators.Integer(minimum=1, maximum=180),
            ),
            loader.ConfigValue(
                "proxy",
                "",
                lambda: "Необязательный адрес HTTP или HTTPS прокси-сервера для запросов к VirusTotal API (например, http://127.0.0.1:8080).",
                validator=loader.validators.String(),
            ),
        )

    async def client_ready(self, client, db):
        self.client = client
        self.db = db
        raw = self.db.get(self.__class__.__name__, HISTORY_DB_KEY, [])
        if isinstance(raw, list):
            self.history = raw[:MAX_HISTORY_ITEMS]

    async def on_unload(self):
        for task in list(self._active_tasks.values()):
            if not task.done():
                task.cancel()
        self._active_tasks.clear()
        for key in list(self._pending_files.keys()):
            self._cleanup_pending(key)
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    # ------------------------------------------------------------------
    # Configuration, Localization & HTTP Session
    # ------------------------------------------------------------------

    @property
    def lang(self) -> str:
        if self.db:
            for owner in ("hikka.loader", "heroku.loader", "hikka.translations"):
                val = self.db.get(owner, "lang", None)
                if isinstance(val, str) and val:
                    return val.lower()[:2]
        return "ru"

    @property
    def prefix(self) -> str:
        if hasattr(self, "get_prefix"):
            try:
                p = self.get_prefix()
                if p:
                    return p
            except Exception:
                pass
        if self.db:
            for owner in ("hikka.loader", "heroku.loader"):
                val = self.db.get(owner, "prefix", None)
                if val:
                    return val
        return "."

    def _(self, key: str, **kwargs) -> str:
        strings = self.strings_ru if self.lang == "ru" else self.strings_en
        text = strings.get(key, key)
        return text.format(**kwargs) if kwargs else text

    def _api_keys(self) -> List[str]:
        raw = (self.config["api_key"] or "").strip()
        if not raw:
            return []
        return list(dict.fromkeys(k.strip() for k in re.split(r"[\s,;]+", raw) if k.strip()))

    @property
    def api_key(self) -> str:
        keys = self._api_keys()
        return keys[0] if keys else ""

    def _proxy(self) -> Optional[str]:
        val = (self.config["proxy"] or "").strip()
        return val or None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=HTTP_TOTAL_TIMEOUT, connect=30, sock_read=90)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def _pick_api_key(self, wait_if_busy: bool = True) -> Optional[str]:
        """Round-robin key selector across all configured API keys."""
        keys = self._api_keys()
        if not keys:
            return None
        now = time.time()
        count = len(keys)
        for offset in range(count):
            idx = (self._key_index + offset) % count
            key = keys[idx]
            if self._key_cooldowns.get(key, 0.0) <= now:
                self._key_index = (idx + 1) % count
                return key

        soonest_idx = min(range(count), key=lambda i: self._key_cooldowns.get(keys[i], 0.0))
        soonest_key = keys[soonest_idx]
        self._key_index = (soonest_idx + 1) % count
        if not wait_if_busy:
            return None
        wait = max(0.0, self._key_cooldowns.get(soonest_key, 0.0) - now)
        if wait > 0:
            await asyncio.sleep(min(wait, 60.0))
        return soonest_key

    def _has_ready_api_key(self) -> bool:
        now = time.time()
        return any(self._key_cooldowns.get(k, 0.0) <= now for k in self._api_keys())

    # ------------------------------------------------------------------
    # Expandable Blockquote & Zero-Truncation Pagination Engine
    # ------------------------------------------------------------------

    def _q(self, content: str, expandable: bool = True) -> str:
        body = (content or "").strip()
        if not body:
            return ""
        tag = "blockquote expandable" if expandable else "blockquote"
        return f"<{tag}>{body}</blockquote>"

    def _paginate_sections(
        self,
        header: str,
        sections: List[Tuple[str, List[str], bool]],
        limit: int = TG_SAFE_LIMIT,
    ) -> List[str]:
        """Split structured sections into valid Telegram HTML pages wrapped in expandable blockquotes."""
        header_clean = (header or "").strip()
        body_budget = max(800, limit - len(header_clean) - 120)
        rendered_blocks: List[str] = []

        for title, raw_lines, expandable in sections:
            lines = [str(x) for x in raw_lines if str(x).strip()]
            if not lines:
                continue
            title_prefix = f"{title}\n" if title else ""
            chunk_budget = max(500, body_budget - len(title_prefix) - 48)
            chunks: List[List[str]] = []
            current_chunk: List[str] = []
            current_len = 0

            for line in lines:
                piece = line if len(line) <= chunk_budget else line[: chunk_budget - 1] + "…"
                added = len(piece) + (1 if current_chunk else 0)
                if current_chunk and current_len + added > chunk_budget:
                    chunks.append(current_chunk)
                    current_chunk = [piece]
                    current_len = len(piece)
                else:
                    current_chunk.append(piece)
                    current_len += added
            if current_chunk:
                chunks.append(current_chunk)

            total_chunks = len(chunks)
            for idx, chunk in enumerate(chunks, 1):
                part_title = f"{title} ({idx}/{total_chunks})" if title and total_chunks > 1 else title
                inner = "\n".join(chunk)
                body = self._q(inner, expandable=True) if expandable else inner
                rendered_blocks.append((f"{part_title}\n" if part_title else "") + body)

        if not rendered_blocks:
            return [header_clean] if header_clean else [""]

        pages: List[str] = []
        current_blocks: List[str] = []
        current_len = 0
        for block in rendered_blocks:
            added = len(block) + (2 if current_blocks else 0)
            if current_blocks and current_len + added > body_budget:
                pages.append("\n\n".join(current_blocks))
                current_blocks = [block]
                current_len = len(block)
            else:
                current_blocks.append(block)
                current_len += added
        if current_blocks:
            pages.append("\n\n".join(current_blocks))

        ru = self.lang == "ru"
        total_pages = len(pages)
        final_pages: List[str] = []
        for idx, body in enumerate(pages, 1):
            parts = ([header_clean] if header_clean else []) + [body]
            if total_pages > 1:
                parts.append(f"<i>📄 {'Страница' if ru else 'Page'} {idx} / {total_pages}</i>")
            final_pages.append("\n\n".join(parts))
        return final_pages

    # ------------------------------------------------------------------
    # Cache, Pending Files (Isolated Temp Dirs) & Value Formatting
    # ------------------------------------------------------------------

    def _cache_get(self, key: str):
        item = self.cache.get(key)
        if not item or time.time() - item.created_at > CACHE_TTL:
            self.cache.pop(key, None)
            return None
        return item.data

    def _cache_set(self, key: str, data: dict):
        self.cache[key] = CachedResult(time.time(), data)
        if len(self.cache) > MAX_CACHE_ITEMS:
            oldest = sorted(self.cache, key=lambda k: self.cache[k].created_at)[: len(self.cache) - MAX_CACHE_ITEMS]
            for old_key in oldest:
                self.cache.pop(old_key, None)

    def _inline_get(self, key: str):
        item = self.inline_states.get(key)
        if not item or time.time() - item.created_at > CACHE_TTL:
            self.inline_states.pop(key, None)
            return None
        return item.data

    def _inline_set(self, key: str, data: dict):
        self.inline_states[key] = CachedResult(time.time(), data)
        if len(self.inline_states) > MAX_INLINE_STATES:
            oldest = sorted(self.inline_states, key=lambda k: self.inline_states[k].created_at)[
                : len(self.inline_states) - MAX_INLINE_STATES
            ]
            for old_key in oldest:
                self.inline_states.pop(old_key, None)

    def _cleanup_temp_path(self, tmpfile: Optional[str] = None, tmpdir: Optional[str] = None):
        if tmpdir and os.path.isdir(tmpdir):
            shutil.rmtree(tmpdir, ignore_errors=True)
        elif tmpfile and os.path.exists(tmpfile):
            try:
                os.remove(tmpfile)
            except OSError:
                pass

    def _cleanup_expired_pending(self):
        now = time.time()
        expired = [k for k, v in self._pending_files.items() if now - v.get("created_at", 0) > PENDING_TTL]
        for key in expired:
            self._cleanup_pending(key)

    def _cleanup_pending(self, key: str):
        entry = self._pending_files.pop(key, None)
        if entry:
            self._cleanup_temp_path(entry.get("tmpfile"), entry.get("tmpdir"))

    def _format_size(self, size: int) -> str:
        ru = self.lang == "ru"
        try:
            size = int(size)
        except (TypeError, ValueError):
            return "Нет данных" if ru else "Not available"
        if size < 1024:
            return f"{size} байт" if ru else f"{size} bytes"
        if size < 1024 * 1024:
            return f"{size / 1024:.1f} КБ" if ru else f"{size / 1024:.1f} KB"
        return f"{size / (1024 * 1024):.2f} МБ" if ru else f"{size / (1024 * 1024):.2f} MB"

    def _get_file_type(self, filename: str) -> str:
        ext = os.path.splitext(filename or "")[1].lower()
        return ext[1:].upper() if ext else ("Не определён" if self.lang == "ru" else "Unknown")

    def _display_value(self, value, limit: int = 450) -> str:
        if value is None or value == "":
            return "—"
        if isinstance(value, bool):
            return ("Да" if value else "Нет") if self.lang == "ru" else ("Yes" if value else "No")
        if isinstance(value, (dict, list, tuple)):
            if isinstance(value, (list, tuple)):
                value = ", ".join(str(x) for x in value)
            else:
                value = "; ".join(f"{k}: {v}" for k, v in value.items())
        value = str(value).replace("\x00", "")
        if len(value) > limit:
            value = value[: limit - 1] + "…"
        return html.escape(value, quote=False)

    def _format_trid(self, trid_data) -> Optional[str]:
        if not trid_data:
            return None
        if isinstance(trid_data, list):
            parts = []
            for item in trid_data[:5]:
                if isinstance(item, dict):
                    ftype = item.get("file_type") or item.get("name") or ""
                    prob = item.get("probability")
                    if ftype and prob is not None:
                        parts.append(f"{ftype} ({prob}%)")
                    elif ftype:
                        parts.append(str(ftype))
                else:
                    parts.append(str(item))
            return "; ".join(parts) if parts else None
        return str(trid_data)

    def _format_die(self, die_data) -> Optional[str]:
        if not die_data:
            return None
        if isinstance(die_data, dict):
            parts = []
            if die_data.get("filetype"):
                parts.append(str(die_data["filetype"]))
            vals = die_data.get("values")
            if isinstance(vals, list):
                names = []
                for entry in vals[:5]:
                    if isinstance(entry, dict):
                        label = entry.get("name") or entry.get("info") or entry.get("type")
                        ver = entry.get("version")
                        if label and ver:
                            names.append(f"{label} {ver}")
                        elif label:
                            names.append(str(label))
                    else:
                        names.append(str(entry))
                if names:
                    parts.append(", ".join(names))
            return " — ".join(parts) if parts else str(die_data)
        return str(die_data)

    def _unix_date(self, value) -> str:
        try:
            return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(int(value)))
        except (TypeError, ValueError, OverflowError):
            return self._display_value(value)

    # ------------------------------------------------------------------
    # Target Detection & Local Static Triage
    # ------------------------------------------------------------------

    def _is_hash(self, text: str) -> bool:
        return bool(re.fullmatch(r"(?:[A-Fa-f0-9]{32}|[A-Fa-f0-9]{40}|[A-Fa-f0-9]{64})", (text or "").strip()))

    def _is_ip(self, text: str) -> bool:
        try:
            ipaddress.ip_address((text or "").strip())
            return True
        except ValueError:
            return False

    def _normalize_domain(self, text: str) -> Optional[str]:
        """Validate & normalize ASCII, single-char label, punycode and IDN domains."""
        raw = (text or "").strip().lower().rstrip(".")
        if not raw or "/" in raw or ":" in raw or " " in raw or self._is_ip(raw):
            return None
        try:
            ascii_dom = raw.encode("idna").decode("ascii").lower()
        except UnicodeError:
            return None
        if not ascii_dom or len(ascii_dom) > 253 or "." not in ascii_dom:
            return None
        if re.fullmatch(
            r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})",
            ascii_dom,
        ):
            return ascii_dom
        return None

    def _is_domain(self, text: str) -> bool:
        return self._normalize_domain(text) is not None

    def _extract_targets(self, text: Optional[str]) -> List[Tuple[str, str]]:
        if not text:
            return []
        targets: List[Tuple[str, str]] = []
        seen = set()

        def add(kind: str, val: str):
            norm = val.lower() if kind in ("hash", "domain") else val
            key = (kind, norm)
            if key not in seen and len(targets) < MAX_BATCH_ITEMS:
                seen.add(key)
                targets.append((kind, val))

        for token in re.split(r"[\s,;]+", text):
            cleaned = token.strip().strip("<>()[]\"'")
            if not cleaned:
                continue
            if cleaned.startswith(("http://", "https://")):
                add("url", cleaned)
            elif self._is_hash(cleaned):
                add("hash", cleaned.lower())
            elif self._is_ip(cleaned):
                add("ip", cleaned)
            elif (norm_dom := self._normalize_domain(cleaned)) is not None:
                add("domain", norm_dom)
            elif "." in cleaned and "/" in cleaned and not cleaned.startswith("."):
                candidate = "https://" + cleaned
                parsed = urlsplit(candidate)
                if parsed.hostname and self._is_domain(parsed.hostname):
                    add("url", candidate)
        return targets

    def _detect_archive_kind(self, path: str, filename: str) -> Optional[str]:
        low = (filename or "").lower()
        if os.path.splitext(low)[1] in ZIP_CONTAINER_NON_ARCHIVES:
            return None
        if not any(low.endswith(suffix) for suffix in ARCHIVE_EXTENSIONS):
            return None
        if zipfile.is_zipfile(path):
            return "ZIP"
        if tarfile.is_tarfile(path):
            return "TAR"
        if low.endswith(".7z"):
            return "7Z"
        if low.endswith(".rar"):
            return "RAR"
        return None

    def _compute_sha256(self, path: str) -> str:
        """Synchronous SHA-256 digest computation; invoke through asyncio.to_thread."""
        digest = hashlib.sha256()
        with open(path, "rb") as file_obj:
            while chunk := file_obj.read(1024 * 1024):
                digest.update(chunk)
        return digest.hexdigest()

    def _local_triage(self, path: str, filename: str) -> dict:
        """Synchronous static file triage: MD5/SHA-1/SHA-256, fast C-level Shannon entropy, magic header check."""
        h_md5 = hashlib.md5()
        h_sha1 = hashlib.sha1()
        h_sha256 = hashlib.sha256()
        counts = [0] * 256
        total_bytes = 0
        header = b""

        with open(path, "rb") as file_obj:
            while chunk := file_obj.read(1024 * 1024):
                if not header:
                    header = chunk[:32]
                h_md5.update(chunk)
                h_sha1.update(chunk)
                h_sha256.update(chunk)
                total_bytes += len(chunk)
                for byte_val in range(256):
                    c = chunk.count(byte_val)
                    if c:
                        counts[byte_val] += c

        entropy = 0.0
        if total_bytes > 0:
            for count in counts:
                if count:
                    probability = count / total_bytes
                    entropy -= probability * math.log2(probability)

        magic_label, expected_exts = None, None
        for sig, label, exts in MAGIC_SIGNATURES:
            if header.startswith(sig):
                magic_label, expected_exts = label, exts
                break

        ext = os.path.splitext(filename or "")[1].lower()
        return {
            "size": total_bytes,
            "md5": h_md5.hexdigest(),
            "sha1": h_sha1.hexdigest(),
            "sha256": h_sha256.hexdigest(),
            "entropy": round(entropy, 2),
            "packed_suspicion": entropy >= 7.2,
            "magic": magic_label or ("Не определена" if self.lang == "ru" else "Unidentified"),
            "ext": ext or ("отсутствует" if self.lang == "ru" else "none"),
            "mismatch": bool(magic_label and expected_exts and ext and ext not in expected_exts),
        }

    def _render_triage_block(self, triage: Optional[dict], include_hashes: bool = False) -> str:
        if not triage:
            return ""
        ru = self.lang == "ru"
        ent = triage.get("entropy", 0.0)
        ent_note = (
            " ⚠️ <i>повышенная (возможны упаковка или шифрование)</i>"
            if triage.get("packed_suspicion") and ru
            else " ⚠️ <i>elevated (possible packing or encryption)</i>"
            if triage.get("packed_suspicion")
            else ""
        )
        inner = [
            f"▪ <b>{'Сигнатура заголовка' if ru else 'Header signature'}:</b> {html.escape(str(triage.get('magic', '—')))}",
            f"▪ <b>{'Энтропия Шеннона' if ru else 'Shannon entropy'}:</b> <code>{ent:.2f} / 8.00</code>{ent_note}",
        ]
        if include_hashes:
            inner.extend([
                f"▪ <b>MD5:</b> <code>{triage['md5']}</code>",
                f"▪ <b>SHA-1:</b> <code>{triage['sha1']}</code>",
                f"▪ <b>SHA-256:</b> <code>{triage['sha256']}</code>",
            ])

        out = []
        if triage.get("mismatch"):
            out.append(
                f"⚠️ <b>Несоответствие формата:</b> фактическая сигнатура <code>{html.escape(str(triage['magic']))}</code> "
                f"не соответствует расширению файла <code>{html.escape(str(triage['ext']))}</code>."
                if ru
                else f"⚠️ <b>Format mismatch:</b> detected signature <code>{html.escape(str(triage['magic']))}</code> "
                f"does not match file extension <code>{html.escape(str(triage['ext']))}</code>."
            )
        out.append(f"🔬 <b>{'Локальный первичный анализ' if ru else 'Local Static Triage'}:</b>")
        out.append(self._q("\n".join(inner), expandable=True))
        return "\n\n" + "\n".join(out)

    # ------------------------------------------------------------------
    # VirusTotal API Layer
    # ------------------------------------------------------------------

    def _url_id(self, url: str) -> str:
        return base64.urlsafe_b64encode(url.encode()).decode().strip("=")

    def _report_url(self, result: dict) -> str:
        rtype = result.get("type")
        if rtype in ("file", "hash"):
            return f"https://www.virustotal.com/gui/file/{result.get('sha256', '')}/detection"
        if rtype == "ip":
            return f"https://www.virustotal.com/gui/ip-address/{result.get('ip', '')}/detection"
        if rtype == "domain":
            return f"https://www.virustotal.com/gui/domain/{result.get('domain', '')}/detection"
        if rtype == "url":
            return f"https://www.virustotal.com/gui/url/{result.get('id', '')}/detection"
        return "https://www.virustotal.com/"

    def _state_key(self, result: dict) -> str:
        base = (
            result.get("sha256")
            or result.get("ip")
            or result.get("domain")
            or result.get("id")
            or str(time.time())
        )
        return hashlib.md5(f"{result.get('type', 'object')}:{base}".encode()).hexdigest()[:16]

    def _parse_api_error(self, payload, status: int, raw: str = "") -> dict:
        root = payload if isinstance(payload, dict) else {}
        err = root.get("error") or root.get("errors") or {}
        if isinstance(err, list):
            err = err[0] if err else {}
        if not isinstance(err, dict):
            err = {"message": str(err)}
        return {
            "http_status": int(status),
            "api_code": str(err.get("code") or root.get("code") or "")[:120],
            "api_message": str(err.get("message") or root.get("message") or raw or "")[:500],
        }

    async def _request(
        self,
        method: str,
        url: str,
        *,
        retry: int = 4,
        api_key_override: Optional[str] = None,
        wait_on_ratelimit: bool = True,
        **kwargs,
    ):
        if not self._api_keys() and not api_key_override:
            return {
                "error": "auth",
                "http_status": 401,
                "api_code": "AuthenticationRequiredError",
                "api_message": "API key is not configured",
            }

        extra_headers = dict(kwargs.pop("headers", None) or {})
        timeout = kwargs.pop("timeout", aiohttp.ClientTimeout(total=HTTP_TOTAL_TIMEOUT))
        session = await self._get_session()
        codes = {
            400: "bad_request",
            401: "auth",
            403: "forbidden",
            404: "not_found",
            405: "method_not_allowed",
            408: "timeout",
            409: "conflict",
            413: "payload_too_large",
            415: "unsupported_media",
            422: "unprocessable",
            429: "ratelimit",
        }

        max_attempts = max(0, int(retry)) + 1
        last_error: dict = {"error": "internal", "http_status": 0, "api_code": "Unknown", "api_message": ""}

        for attempt in range(max_attempts):
            if api_key_override:
                active_key = api_key_override
            else:
                active_key = await self._pick_api_key(wait_if_busy=wait_on_ratelimit)
                if not active_key:
                    return {
                        "error": "ratelimit",
                        "http_status": 429,
                        "api_code": "QuotaExceededError",
                        "api_message": "All configured API keys are currently cooling down",
                    }

            headers = {"x-apikey": active_key}
            headers.update(extra_headers)

            try:
                async with session.request(
                    method, url, headers=headers, timeout=timeout, proxy=self._proxy(), **kwargs
                ) as resp:
                    status = resp.status
                    payload, raw = None, ""
                    try:
                        if "json" in resp.headers.get("Content-Type", "").lower():
                            payload = await resp.json(content_type=None)
                        else:
                            raw = (await resp.text())[:2000]
                            if raw:
                                try:
                                    payload = json.loads(raw)
                                except Exception:
                                    pass
                    except (aiohttp.ClientError, ValueError, TypeError):
                        raw = "Response body could not be decoded"

                    if status in (200, 201):
                        self._key_backoff[active_key] = 2.0
                        if isinstance(payload, dict):
                            return payload
                        return {
                            "error": "invalid_response",
                            "http_status": status,
                            "api_code": "InvalidResponse",
                            "api_message": "Expected JSON object from VirusTotal",
                        }
                    if status == 204:
                        self._key_backoff[active_key] = 2.0
                        return {"ok": True, "status": 204}

                    result = self._parse_api_error(payload, status, raw)
                    result["error"] = codes.get(status, "server" if status >= 500 else "http_error")
                    last_error = result

                    if status == 429:
                        retry_after = resp.headers.get("Retry-After")
                        cur_backoff = self._key_backoff.get(active_key, 2.0)
                        wait = (
                            max(1, int(retry_after))
                            if retry_after and retry_after.isdigit()
                            else int(min(cur_backoff, 60))
                        )
                        self._key_backoff[active_key] = min(cur_backoff * 2, 60.0)
                        self._key_cooldowns[active_key] = time.time() + wait
                        if attempt + 1 < max_attempts and not api_key_override:
                            if self._has_ready_api_key() or wait_on_ratelimit:
                                continue
                        return result

                    if status >= 500:
                        cur_backoff = self._key_backoff.get(active_key, 2.0)
                        wait = int(min(cur_backoff, 30))
                        self._key_backoff[active_key] = min(cur_backoff * 2, 30.0)
                        if attempt + 1 < max_attempts:
                            await asyncio.sleep(wait)
                            continue
                        return result

                    return result

            except asyncio.CancelledError:
                raise
            except asyncio.TimeoutError:
                last_error = {"error": "timeout", "http_status": 0, "api_code": "ClientTimeout", "api_message": "Request timed out"}
                if attempt + 1 < max_attempts:
                    await asyncio.sleep(2)
                    continue
                return last_error
            except aiohttp.ClientConnectorCertificateError as exc:
                return {"error": "tls_error", "http_status": 0, "api_code": type(exc).__name__, "api_message": str(exc)[:400]}
            except aiohttp.ClientConnectorError as exc:
                return {"error": "connection_error", "http_status": 0, "api_code": type(exc).__name__, "api_message": str(exc)[:400]}
            except aiohttp.ClientError as exc:
                return {"error": "network", "http_status": 0, "api_code": type(exc).__name__, "api_message": str(exc)[:400]}
            except (ValueError, TypeError, OSError) as exc:
                return {"error": "request_data", "http_status": 0, "api_code": type(exc).__name__, "api_message": str(exc)[:400]}
            except Exception as exc:
                return {"error": "internal", "http_status": 0, "api_code": type(exc).__name__, "api_message": str(exc)[:400]}

        return last_error

    async def _analysis_wait(self, analysis_id: str):
        for _ in range(ANALYSIS_POLLS):
            data = await self._request("GET", f"{VT_API}/analyses/{analysis_id}")
            if not isinstance(data, dict) or data.get("error"):
                return data
            try:
                if data["data"]["attributes"]["status"] == "completed":
                    return data
            except (KeyError, TypeError):
                return {"error": "parse"}
            await asyncio.sleep(ANALYSIS_DELAY)
        return {"error": "timeout"}

    def _collect_threats(self, results: dict) -> List[Tuple[str, str]]:
        threats = []
        for engine, val in (results or {}).items():
            if not isinstance(val, dict):
                continue
            category = val.get("category")
            verdict = str(val.get("result") or "").strip()
            if category in ("malicious", "suspicious") and verdict and verdict.lower() not in {"clean", "undetected"}:
                threats.append((engine, verdict))
        threats.sort(key=lambda x: x[0].lower())
        return threats

    def _collect_engines(self, results: dict) -> List[Tuple[str, str, str]]:
        ru = self.lang == "ru"
        defaults = {
            "harmless": "Без угроз" if ru else "Clean",
            "undetected": "Не обнаружено" if ru else "Undetected",
            "timeout": "Превышение времени ожидания" if ru else "Timeout",
            "confirmed-timeout": "Подтверждённое превышение времени" if ru else "Confirmed timeout",
            "failure": "Ошибка анализа" if ru else "Analysis failure",
            "type-unsupported": "Формат не поддерживается" if ru else "Unsupported type",
        }
        engines = []
        for engine, val in (results or {}).items():
            if not isinstance(val, dict):
                continue
            cat = str(val.get("category") or "unknown").lower()
            verdict = str(val.get("result") or "").strip() or defaults.get(cat, cat)
            engines.append((str(engine), cat, verdict))
        engines.sort(key=lambda item: (ENGINE_SEVERITY_ORDER.get(item[1], 8), item[0].lower()))
        return engines

    async def _upload_file(self, filepath: str, filename: str, size: int):
        if size > MAX_FILE_SIZE_HARD:
            return {"error": "too_big"}
        target_url = f"{VT_API}/files"
        if size > BIG_FILE_THRESHOLD:
            data = await self._request("GET", f"{VT_API}/files/upload_url")
            if not isinstance(data, dict) or data.get("error"):
                return data or {"error": "upload_url"}
            target_url = data.get("data")
            if not target_url:
                return {"error": "upload_url", "api_message": "Upload URL was empty"}

        last_result = None
        for attempt in range(3):
            form = aiohttp.FormData()
            try:
                with open(filepath, "rb") as file_handle:
                    form.add_field("file", file_handle, filename=filename)
                    last_result = await self._request("POST", target_url, data=form, retry=0)
            except OSError as exc:
                return {"error": "request_data", "api_message": str(exc)[:300]}
            if not (isinstance(last_result, dict) and last_result.get("error") in {"network", "timeout", "server", "ratelimit"}):
                return last_result
            if attempt < 2:
                await asyncio.sleep(min(2 ** attempt, 8))
        return last_result

    async def _get_file_report(self, file_hash: str, report_type: str = "file"):
        data = await self._request("GET", f"{VT_API}/files/{file_hash}")
        if not isinstance(data, dict):
            return {"error": "not_found", "http_status": 404}
        if data.get("error"):
            return data
        try:
            attrs = data["data"]["attributes"]
            return {
                "type": report_type,
                "sha256": attrs.get("sha256") or file_hash,
                "stats": attrs.get("last_analysis_stats", {}),
                "threats": self._collect_threats(attrs.get("last_analysis_results", {})),
                "engines": self._collect_engines(attrs.get("last_analysis_results", {})),
                "family": self._extract_vt_family(attrs),
                "last_analysis_date": attrs.get("last_analysis_date"),
                "vt_meta": {
                    "filename": attrs.get("meaningful_name") or (attrs.get("names") or ["unknown"])[0],
                    "size": attrs.get("size"),
                    "filetype": attrs.get("type_description") or attrs.get("type_tag") or "Unknown",
                },
            }
        except (KeyError, TypeError):
            return {"error": "parse"}

    async def _reanalyze_file(self, file_hash: str, report_type: str = "file"):
        data = await self._request("POST", f"{VT_API}/files/{file_hash}/analyse")
        if not isinstance(data, dict) or data.get("error"):
            return data
        try:
            analysis_id = data["data"]["id"]
        except (KeyError, TypeError):
            return {"error": "parse"}
        wait = await self._analysis_wait(analysis_id)
        if isinstance(wait, dict) and wait.get("error"):
            return wait
        for attempt in range(6):
            report = await self._get_file_report(file_hash, report_type=report_type)
            if not (isinstance(report, dict) and report.get("error") == "not_found"):
                return report
            if attempt < 5:
                await asyncio.sleep(2 + attempt)
        return {"error": "report_not_ready", "http_status": 404}

    async def _scan_file(
        self,
        file_hash: str,
        filepath: Optional[str] = None,
        filename: str = "file.bin",
        force: bool = False,
        report_type: str = "file",
        allow_upload: bool = True,
    ):
        cache_key = f"{report_type}:{file_hash.lower()}"
        if not force and (cached := self._cache_get(cache_key)):
            return cached

        async with self._scan_semaphore:
            if force:
                res = await self._reanalyze_file(file_hash, report_type=report_type)
                if isinstance(res, dict) and not res.get("error"):
                    self._cache_set(cache_key, res)
                    return res
                # Если объекта ещё нет в базе VT — переходим к сценарию загрузки (или подтверждению), а не падаем с 404
                if not (isinstance(res, dict) and res.get("error") == "not_found"):
                    return res
            else:
                existing = await self._get_file_report(file_hash, report_type=report_type)
                if isinstance(existing, dict) and not existing.get("error"):
                    self._cache_set(cache_key, existing)
                    return existing
                if isinstance(existing, dict) and existing.get("error") != "not_found":
                    return existing

            if not filepath or not allow_upload:
                return {
                    "error": "not_found",
                    "http_status": 404,
                    "api_code": "NotFoundError",
                    "api_message": (
                        "File is not indexed in VirusTotal (auto_upload is disabled)"
                        if filepath
                        else "No report exists for this cryptographic digest"
                    ),
                }

            try:
                size = os.path.getsize(filepath)
            except OSError as exc:
                return {"error": "request_data", "api_message": str(exc)[:300]}

            upload = await self._upload_file(filepath, filename, size)
            if not isinstance(upload, dict) or upload.get("error"):
                return upload or {"error": "upload_empty_response"}
            try:
                analysis_id = upload["data"]["id"]
            except (KeyError, TypeError):
                return {"error": "parse"}

            wait = await self._analysis_wait(analysis_id)
            if isinstance(wait, dict) and wait.get("error"):
                return wait

            for attempt in range(6):
                final = await self._get_file_report(file_hash, report_type=report_type)
                if isinstance(final, dict) and not final.get("error"):
                    self._cache_set(cache_key, final)
                    return final
                if isinstance(final, dict) and final.get("error") != "not_found":
                    return final
                if attempt < 5:
                    await asyncio.sleep(2 + attempt)

            try:
                attrs = wait["data"]["attributes"]
                stats = attrs.get("stats") or attrs.get("last_analysis_stats") or {}
                if stats:
                    fallback = {
                        "type": report_type,
                        "sha256": file_hash,
                        "stats": stats,
                        "threats": self._collect_threats(attrs.get("results") or attrs.get("last_analysis_results") or {}),
                        "engines": self._collect_engines(attrs.get("results") or attrs.get("last_analysis_results") or {}),
                        "family": None,
                        "last_analysis_date": attrs.get("date") or int(time.time()),
                    }
                    self._cache_set(cache_key, fallback)
                    return fallback
            except (KeyError, TypeError):
                pass
            return {"error": "report_not_ready"}

    async def _get_url_report(self, url: str):
        uid = self._url_id(url)
        data = await self._request("GET", f"{VT_API}/urls/{uid}")
        if not isinstance(data, dict) or data.get("error"):
            return data or {"error": "not_found", "http_status": 404}
        try:
            attrs = data["data"]["attributes"]
            return {
                "type": "url",
                "url": url,
                "id": uid,
                "stats": attrs.get("last_analysis_stats", {}),
                "threats": self._collect_threats(attrs.get("last_analysis_results", {})),
                "engines": self._collect_engines(attrs.get("last_analysis_results", {})),
                "last_analysis_date": attrs.get("last_analysis_date"),
            }
        except (KeyError, TypeError):
            return {"error": "parse"}

    async def _scan_url(self, url: str, force: bool = False):
        cache_key = f"url:{self._url_id(url)}"
        if not force:
            if cached := self._cache_get(cache_key):
                return cached
            existing = await self._get_url_report(url)
            if isinstance(existing, dict) and not existing.get("error"):
                self._cache_set(cache_key, existing)
                return existing
            if isinstance(existing, dict) and existing.get("error") not in {"bad_request", "not_found"}:
                return existing

        submit = await self._request("POST", f"{VT_API}/urls", data={"url": url})
        if not isinstance(submit, dict) or submit.get("error"):
            return submit
        try:
            analysis_id = submit["data"]["id"]
        except (KeyError, TypeError):
            return {"error": "parse"}
        wait = await self._analysis_wait(analysis_id)
        if isinstance(wait, dict) and wait.get("error"):
            return wait
        for attempt in range(6):
            report = await self._get_url_report(url)
            if isinstance(report, dict) and not report.get("error"):
                self._cache_set(cache_key, report)
                return report
            if isinstance(report, dict) and report.get("error") != "not_found":
                return report
            if attempt < 5:
                await asyncio.sleep(2 + attempt)
        return {"error": "report_not_ready"}

    async def _scan_ip_or_domain(self, kind: str, target: str, force: bool = False):
        cache_key = f"{kind}:{target}"
        if not force and (cached := self._cache_get(cache_key)):
            return cached
        endpoint = "ip_addresses" if kind == "ip" else "domains"
        data = await self._request("GET", f"{VT_API}/{endpoint}/{target}")
        if not isinstance(data, dict) or data.get("error"):
            return data or {"error": "not_found"}
        try:
            attrs = data["data"]["attributes"]
            res = {
                "type": kind,
                kind: target,
                "id": target,
                "stats": attrs.get("last_analysis_stats", {}),
                "threats": self._collect_threats(attrs.get("last_analysis_results", {})),
                "engines": self._collect_engines(attrs.get("last_analysis_results", {})),
                "last_analysis_date": attrs.get("last_analysis_date"),
                "extra_meta": (
                    {
                        "country": attrs.get("country"),
                        "as_owner": attrs.get("as_owner"),
                        "asn": attrs.get("asn"),
                        "reputation": attrs.get("reputation"),
                    }
                    if kind == "ip"
                    else {
                        "registrar": attrs.get("registrar"),
                        "reputation": attrs.get("reputation"),
                        "creation_date": attrs.get("creation_date"),
                    }
                ),
            }
            self._cache_set(cache_key, res)
            return res
        except (KeyError, TypeError):
            return {"error": "parse"}

    # ------------------------------------------------------------------
    # Threat Classification & Safe Main Report Rendering
    # ------------------------------------------------------------------

    def _extract_vt_family(self, attrs: dict) -> Optional[str]:
        try:
            popular = attrs.get("popular_threat_classification") or {}
            if popular.get("suggested_threat_label"):
                return str(popular["suggested_threat_label"])[:120]
            names = popular.get("popular_threat_name") or []
            if names:
                first = names[0]
                return str(first.get("value") if isinstance(first, dict) else first)[:120] or None
        except (AttributeError, TypeError, IndexError):
            pass
        return None

    def _threat_family(self, result: dict, threats: list) -> Tuple[str, str]:
        if isinstance(result, dict) and result.get("family"):
            return str(result["family"])[:120], "vt"

        known = (
            "Petya", "NotPetya", "WannaCry", "Emotet", "TrickBot", "Ryuk", "LockBit",
            "Conti", "Maze", "REvil", "Zeus", "Agent Tesla", "RedLine", "Vidar",
            "NjRAT", "Mirai", "QakBot", "BazarLoader", "LokiBot", "Lumma", "AsyncRAT",
        )
        counts = {}
        for _, raw in threats or []:
            low = str(raw or "").lower()
            for name in known:
                if name.lower() in low:
                    counts[name] = counts.get(name, 0) + 1
        if counts:
            name, votes = sorted(counts.items(), key=lambda x: (-x[1], x[0].lower()))[0]
            return name, ("high" if votes >= max(3, len(threats) * 0.35) else "moderate")

        generic = {"trojan", "virus", "malware", "generic", "heur", "suspicious", "win32", "w32", "file", "unknown"}
        candidates = {}
        for _, raw in threats or []:
            txt = re.sub(r"(?i)^(?:trojan|virus|malware|worm|ransom|win32|w32)[./:_-]*", "", str(raw or ""))
            for token in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,30}", txt):
                if token.lower() not in generic and not token.lower().startswith(("heur", "variant")):
                    candidates[token] = candidates.get(token, 0) + 1
        if candidates:
            name, votes = sorted(candidates.items(), key=lambda x: (-x[1], x[0].lower()))[0]
            if votes >= 2:
                return name, "low"
        return ("Не определено" if self.lang == "ru" else "Unidentified"), "none"

    def _threat_profile(self, stats: dict, threats: list) -> dict:
        stats = stats if isinstance(stats, dict) else {}

        def _cnt(key: str) -> int:
            try:
                return max(0, int(stats.get(key, 0) or 0))
            except (TypeError, ValueError, OverflowError):
                return 0

        malicious = _cnt("malicious")
        suspicious = _cnt("suspicious")
        harmless = _cnt("harmless")
        undetected = _cnt("undetected")
        timeout = _cnt("timeout") + _cnt("confirmed-timeout")
        failure = _cnt("failure") + _cnt("type-unsupported")
        total = malicious + suspicious + harmless + undetected + timeout + failure
        detections = malicious + suspicious
        det_pct = (detections / total * 100.0) if total else None
        risk_pct = ((malicious + suspicious * 0.5) / total * 100.0) if total else None
        ru = self.lang == "ru"

        patterns = {
            "Ransomware": ("ransom", "cryptor", "cryptolocker"),
            "Spyware": ("spyware", "stealer", "infosteal", "passwordsteal"),
            "Keylogger": ("keylog",),
            "Backdoor": ("backdoor", "rat.", "remoteaccess"),
            "Rootkit": ("rootkit",),
            "Worm": ("worm",),
            "Adware": ("adware", "advert"),
            "Downloader": ("downloader",),
            "Dropper": ("dropper",),
            "Phishing": ("phish",),
            "Exploit": ("exploit",),
            "Trojan": ("trojan", "trj", "troj"),
            "Virus": ("virus", "fileinfector"),
        }
        ru_names = {
            "Trojan": "Троян",
            "Ransomware": "Программа-вымогатель (Ransomware)",
            "Spyware": "Шпионское программное обеспечение (Spyware)",
            "Adware": "Рекламное программное обеспечение (Adware)",
            "Worm": "Сетевой червь (Worm)",
            "Backdoor": "Бэкдор (Backdoor)",
            "Rootkit": "Руткит (Rootkit)",
            "Keylogger": "Кейлоггер (Keylogger)",
            "Downloader": "Загрузчик (Downloader)",
            "Dropper": "Дроппер (Dropper)",
            "Virus": "Вирус (Virus)",
            "Phishing": "Фишинг (Phishing)",
            "Exploit": "Эксплойт (Exploit)",
        }
        hits = {k: 0 for k in patterns}
        for item in threats or []:
            sig = str(item[1]).lower() if len(item) > 1 else ""
            for kind, needles in patterns.items():
                if any(n in sig for n in needles):
                    hits[kind] += 1
        ranked = sorted(((c, k) for k, c in hits.items() if c), reverse=True)
        if ranked:
            top = ranked[0][0]
            threat_type = ", ".join((ru_names[k] if ru else k) for c, k in ranked if c == top)[:160]
        elif detections:
            threat_type = "Не классифицировано" if ru else "Unclassified detection"
        else:
            threat_type = "Не выявлен" if ru else "None detected"

        if risk_pct is None:
            risk_label = "Недостаточно данных" if ru else "Insufficient data"
        elif risk_pct >= 30:
            risk_label = "КРИТИЧЕСКИЙ" if ru else "CRITICAL"
        elif risk_pct >= 15:
            risk_label = "ВЫСОКИЙ" if ru else "HIGH"
        elif risk_pct >= 5:
            risk_label = "УМЕРЕННЫЙ" if ru else "MODERATE"
        elif detections:
            risk_label = "НИЗКИЙ (зафиксированы срабатывания)" if ru else "LOW (detections present)"
        else:
            risk_label = "НИЗКИЙ" if ru else "LOW"

        return {
            "type": threat_type,
            "det_pct": det_pct,
            "risk_pct": risk_pct,
            "risk_label": risk_label,
            "total": total,
            "det": detections,
            "malicious": malicious,
        }

    def _render_risk_summary(
        self,
        stats: dict,
        threats: list,
        result: Optional[dict] = None,
        peak_source: Optional[str] = None,
    ) -> str:
        profile = self._threat_profile(stats, threats)
        ru = self.lang == "ru"
        family, conf = self._threat_family(result or {}, threats)
        note = (" (предварительная оценка)" if ru else " (tentative)") if conf not in ("high", "vt", "none") else ""
        det_str = ("Нет данных" if ru else "Not available") if profile["det_pct"] is None else f"{profile['det_pct']:.1f}%"
        risk_str = ("Нет данных" if ru else "Not available") if profile["risk_pct"] is None else f"{profile['risk_pct']:.1f}%"
        peak_line = ""
        if peak_source:
            peak_line = (
                f"\n📌 <b>Пиковый риск по файлу:</b> <code>{html.escape(str(peak_source)[:80])}</code>"
                if ru
                else f"\n📌 <b>Peak risk file:</b> <code>{html.escape(str(peak_source)[:80])}</code>"
            )
        if ru:
            return (
                f"🧬 <b>Классификация угрозы:</b> {html.escape(profile['type'])}\n"
                f"🏷️ <b>Семейство:</b> {html.escape(family)}{note}\n"
                f"⚠️ <b>Оценка риска:</b> {risk_str} — <b>{profile['risk_label']}</b> "
                f"(срабатываний: {profile['det']} из {profile['total']} · {det_str})"
                f"{peak_line}\n"
                f"<i>Эвристическая метрика: подозрительные вердикты учитываются с весом 0.5; показатель не является вероятностью заражения.</i>"
            )
        return (
            f"🧬 <b>Threat classification:</b> {html.escape(profile['type'])}\n"
            f"🏷️ <b>Family:</b> {html.escape(family)}{note}\n"
            f"⚠️ <b>Risk assessment:</b> {risk_str} — <b>{profile['risk_label']}</b> "
            f"(detections: {profile['det']} of {profile['total']} · {det_str})"
            f"{peak_line}\n"
            f"<i>Heuristic estimate: suspicious verdicts carry 0.5 weight; this is not a probability of infection.</i>"
        )

    def _filtered_engines(self, result: dict, mode: str) -> list:
        engines = result.get("engines", [])
        if mode == "detections":
            if engines:
                return [e for e in engines if e[1] in ("malicious", "suspicious")]
            return [(e, "malicious", t) for e, t in result.get("threats", [])]
        return engines or [(e, "malicious", t) for e, t in result.get("threats", [])]

    def _render_engine_list(
        self,
        engines: list,
        page: int = 1,
        mode: str = "all",
        max_chars: Optional[int] = None,
    ) -> str:
        ru = self.lang == "ru"
        if not engines:
            if mode == "detections":
                return ""
            return (
                f"🧪 <b>{'ВЕРДИКТЫ АНТИВИРУСНЫХ ДВИЖКОВ' if ru else 'ANTIVIRUS ENGINE VERDICTS'}</b>\n"
                + self._q(
                    "Индивидуальные результаты движков отсутствуют в ответе VirusTotal."
                    if ru
                    else "No individual engine verdicts were returned by VirusTotal.",
                    expandable=False,
                )
            )
        pages = max(1, math.ceil(len(engines) / PAGE_SIZE))
        page = max(1, min(int(page or 1), pages))
        start = (page - 1) * PAGE_SIZE
        header_label = (
            ("🎯 СРАБОТАВШИЕ ДВИЖКИ" if ru else "🎯 TRIGGERED ENGINES")
            if mode == "detections"
            else ("🧪 ВЕРДИКТЫ ВСЕХ ДВИЖКОВ" if ru else "🧪 ALL ENGINE VERDICTS")
        )
        icons = {
            "malicious": "🔴",
            "suspicious": "🟡",
            "harmless": "🟢",
            "undetected": "⚪",
            "timeout": "⏱",
            "confirmed-timeout": "⏱",
            "failure": "🟠",
            "type-unsupported": "⚫",
        }
        title = (
            f"<b>{header_label}</b> · {'Страница' if ru else 'Page'} {page}/{pages} · "
            f"{'Всего записей' if ru else 'Total entries'}: {len(engines)}"
        )
        raw_rows = [
            f"▪ {icons.get(cat, 'ℹ️')} <b>{html.escape(str(eng)[:48])}</b>: <code>{html.escape(str(verdict)[:72])}</code>"
            for eng, cat, verdict in engines[start : start + PAGE_SIZE]
        ]

        if max_chars is not None:
            # Безопасно уменьшаем число строк в блоке, чтобы гарантированно уложиться в лимит Telegram
            budget = max_chars - len(title) - 48
            if budget < 60:
                return ""
            fitted_rows: List[str] = []
            used = 0
            for idx, row in enumerate(raw_rows):
                remaining = len(raw_rows) - idx - 1
                more_note = (
                    f"\n<i>… {'и ещё' if ru else 'and'} {remaining} {'на этой странице' if ru else 'more on this page'}</i>"
                    if remaining > 0
                    else ""
                )
                added = len(row) + (1 if fitted_rows else 0)
                if fitted_rows and used + added + len(more_note) > budget:
                    omitted = len(raw_rows) - idx
                    fitted_rows.append(
                        f"<i>… {'скрыто ещё' if ru else 'omitted'} {omitted} {'(лимит Telegram)' if ru else '(Telegram limit)'}</i>"
                    )
                    break
                if not fitted_rows and added > budget:
                    break
                fitted_rows.append(row)
                used += added
            if not fitted_rows:
                return ""
            return title + "\n" + self._q("\n".join(fitted_rows), expandable=True)

        return title + "\n" + self._q("\n".join(raw_rows), expandable=True)

    def _assemble_report_with_engines(
        self,
        blocks: List[str],
        engines: list,
        page: int,
        mode: str,
        limit: int = TG_REPORT_LIMIT,
    ) -> str:
        """Assemble main report blocks + engine list without ever exceeding Telegram's 4096-char HTML limit."""
        prefix_text = "\n\n".join(b for b in blocks if b)
        remaining = limit - len(prefix_text) - 2
        if remaining > 120:
            eng_block = self._render_engine_list(engines, page, mode, max_chars=remaining)
            if eng_block:
                return prefix_text + "\n\n" + eng_block
        return prefix_text

    def _render_result_text(self, state: dict) -> str:
        res, meta = state["result"], state["meta"]
        page, mode = state.get("page", 1), state.get("filter_mode", "all")
        ru = self.lang == "ru"
        ts = res.get("last_analysis_date")
        date_line = f"🕒 <b>{'Дата последнего анализа VirusTotal' if ru else 'Last VirusTotal analysis'}:</b> {self._unix_date(ts)}" if ts else ""
        rtype = res.get("type")

        if rtype == "archive":
            formats = ", ".join(html.escape(str(x)) for x in meta.get("formats", [])) or "—"
            header = (
                f"🛡️ <b>{'ОТЧЁТ АНАЛИЗА АРХИВА' if ru else 'ARCHIVE ANALYSIS REPORT'}</b>\n\n"
                f"📦 <b>{'Имя архива' if ru else 'Archive name'}:</b> {html.escape(str(meta.get('filename', 'archive'))[:100])}\n"
                f"📁 <b>{'Файлов в архиве' if ru else 'Files in archive'}:</b> {int(meta.get('file_count', 0))} "
                f"({html.escape(str(meta.get('filetype', 'ARCHIVE')))})\n"
                f"🧾 <b>{'Обнаруженные форматы' if ru else 'Detected formats'}:</b> {formats[:180]}\n"
                f"✅ <b>{'Проверено' if ru else 'Scanned'}:</b> {int(meta.get('scanned_count', 0))} · "
                f"⚠️ <b>{'Ошибок и пропусков' if ru else 'Errors and skipped'}:</b> {int(meta.get('error_count', 0))}"
            )
        elif rtype in ("file", "hash"):
            header = self._(
                "results_file" if rtype == "file" else "results_hash",
                filename=html.escape(str(meta.get("filename", "unknown"))[:120]),
                size=html.escape(str(meta.get("size", "—"))),
                filetype=html.escape(str(meta.get("filetype", "Unknown"))[:60]),
                sha256=html.escape(str(meta.get("sha256", res.get("sha256", "—")))),
                date_line=date_line,
            )
        elif rtype in ("ip", "domain"):
            em = res.get("extra_meta") or {}
            extra = []
            if em.get("country"):
                extra.append(f"🏳️ <b>{'Страна' if ru else 'Country'}:</b> {html.escape(str(em['country']))}")
            if em.get("as_owner"):
                asn_suffix = f" (AS{em['asn']})" if em.get("asn") else ""
                extra.append(f"🏢 <b>{'Автономная система' if ru else 'Autonomous system'}:</b> {html.escape(str(em['as_owner'])[:80])}{asn_suffix}")
            if em.get("registrar"):
                extra.append(f"🏢 <b>{'Регистратор' if ru else 'Registrar'}:</b> {html.escape(str(em['registrar'])[:80])}")
            if em.get("reputation") is not None:
                extra.append(f"⭐ <b>{'Репутация' if ru else 'Reputation'}:</b> {em['reputation']}")
            header = self._(
                "results_ip" if rtype == "ip" else "results_domain",
                **{rtype: html.escape(str(meta.get(rtype, res.get(rtype, "—"))))},
                extra_meta=("\n".join(extra) + "\n") if extra else "",
                date_line=date_line,
            )
        else:
            header = self._("results_url", url=html.escape(str(meta.get("url", res.get("url", "—")))[:220]), date_line=date_line)

        st = res.get("stats", {})
        stats_text = self._(
            "stats_line",
            malicious=st.get("malicious", 0),
            suspicious=st.get("suspicious", 0),
            harmless=st.get("harmless", 0),
            undetected=st.get("undetected", 0),
            failure=int(st.get("failure", 0) or 0) + int(st.get("type-unsupported", 0) or 0),
            timeout=int(st.get("timeout", 0) or 0) + int(st.get("confirmed-timeout", 0) or 0),
        )
        blocks = [header.strip(), stats_text]
        if meta.get("triage"):
            blocks.append(self._render_triage_block(meta["triage"]).strip())

        if rtype == "archive" and res.get("peak_stats"):
            blocks.append(
                self._render_risk_summary(
                    res["peak_stats"],
                    res.get("peak_threats") or res.get("threats", []),
                    {"type": "archive", "family": res.get("peak_family")},
                    peak_source=res.get("peak_file"),
                )
            )
        else:
            blocks.append(self._render_risk_summary(st, res.get("threats", []), res))

        if not res.get("threats"):
            if rtype == "archive" and self._threat_profile(st, []).get("total", 0) == 0:
                blocks.append(
                    "⚠️ <b>Результаты сканирования отсутствуют.</b> Ни один файл не получил подтверждённого отчёта VirusTotal. Это не свидетельствует о безопасности содержимого."
                    if ru
                    else "⚠️ <b>No scan results available.</b> No file received a confirmed VirusTotal report. This does not indicate that the contents are safe."
                )
            else:
                blocks.append(self._("no_detections"))
        return self._assemble_report_with_engines(blocks, self._filtered_engines(res, mode), page, mode)

    # ------------------------------------------------------------------
    # Extended Tabs (Full Field Coverage + Rate-Limit Aware + Pagination)
    # ------------------------------------------------------------------

    def _extra_id_kind(self, result: dict) -> Tuple[str, str]:
        rtype = result.get("type", "")
        if rtype in ("file", "hash"):
            return result.get("sha256") or "", "files"
        if rtype == "ip":
            return result.get("ip") or "", "ip_addresses"
        if rtype == "domain":
            return result.get("domain") or "", "domains"
        return result.get("id") or "", "urls"

    async def _load_extra_tab(self, result: dict, tab: str):
        oid, kind = self._extra_id_kind(result)
        if not oid:
            return {"error": "missing_object_id"}
        cache_key = f"extra:{kind}:{oid}:{tab}"
        if cached := self._cache_get(cache_key):
            return cached

        payload = None
        rate_limited = False
        has_multi_keys = len(self._api_keys()) > 1

        if tab == "details":
            data = await self._request("GET", f"{VT_API}/{kind}/{oid}")
            if not isinstance(data, dict) or data.get("error"):
                return data or {"error": "unavailable"}
            try:
                payload = {"attributes": data["data"]["attributes"]}
            except (KeyError, TypeError):
                return {"error": "parse"}

        elif tab == "relations":
            rel_map = {
                "files": (
                    "contacted_domains", "contacted_ips", "contacted_urls",
                    "dropped_files", "execution_parents", "execution_children",
                ),
                "ip_addresses": ("resolutions", "communicating_files", "downloaded_files", "urls"),
                "domains": ("resolutions", "subdomains", "communicating_files", "urls"),
            }
            if kind not in rel_map:
                return {"error": "unavailable"}
            output = {}
            fetched_any = False
            for idx, name in enumerate(rel_map[kind]):
                # Не вешаем пользователя на 60+ сек при 429 на бесплатном ключе: при наличии частичных данных завершаем мягко
                allow_wait = has_multi_keys or (idx == 0 and not fetched_any)
                sub_retry = 2 if has_multi_keys else (1 if idx == 0 else 0)
                data = await self._request(
                    "GET",
                    f"{VT_API}/{kind}/{oid}/{name}",
                    params={"limit": 15},
                    retry=sub_retry,
                    wait_on_ratelimit=allow_wait,
                )
                if isinstance(data, dict) and not data.get("error"):
                    output[name] = data.get("data", [])
                    fetched_any = True
                elif isinstance(data, dict) and data.get("error") == "ratelimit":
                    rate_limited = True
                    if not fetched_any:
                        return data
                    break
                elif isinstance(data, dict) and data.get("error") not in ("forbidden", "not_found"):
                    output[name] = {"error": data.get("error")}
                else:
                    output[name] = []
            payload = {"relationships": output, "rate_limited": rate_limited}

        elif tab == "behavior":
            if kind != "files":
                return {"error": "unavailable"}
            summary = await self._request("GET", f"{VT_API}/files/{oid}/behaviour_summary")
            s_err = not isinstance(summary, dict) or summary.get("error")
            reports = await self._request(
                "GET",
                f"{VT_API}/files/{oid}/behaviours",
                params={"limit": 15},
                retry=1 if has_multi_keys else 0,
                wait_on_ratelimit=has_multi_keys or bool(s_err),
            )
            r_err = not isinstance(reports, dict) or reports.get("error")
            if isinstance(reports, dict) and reports.get("error") == "ratelimit":
                rate_limited = True
            if s_err and r_err:
                return summary or reports or {"error": "unavailable"}
            payload = {
                "summary": summary.get("data", {}) if not s_err else {},
                "reports": reports.get("data", []) if not r_err else [],
                "rate_limited": rate_limited,
            }

        elif tab == "url_domain":
            if result.get("type") != "url":
                return {"error": "unavailable"}
            url_data = await self._request("GET", f"{VT_API}/urls/{oid}")
            if not isinstance(url_data, dict) or url_data.get("error"):
                return url_data or {"error": "unavailable"}
            url_attrs = (url_data.get("data") or {}).get("attributes") or {}
            host = (urlsplit(result.get("url") or "").hostname or "").lower().rstrip(".")
            domain_attrs = {}
            if host:
                dom_data = await self._request(
                    "GET",
                    f"{VT_API}/domains/{host}",
                    retry=1 if has_multi_keys else 0,
                    wait_on_ratelimit=has_multi_keys,
                )
                if isinstance(dom_data, dict) and not dom_data.get("error"):
                    domain_attrs = (dom_data.get("data") or {}).get("attributes") or {}
                elif isinstance(dom_data, dict) and dom_data.get("error") == "ratelimit":
                    rate_limited = True
            redirects = {}
            if not rate_limited:
                for rel in ("redirecting_to", "redirected_from"):
                    rel_data = await self._request(
                        "GET",
                        f"{VT_API}/urls/{oid}/{rel}",
                        params={"limit": 15},
                        retry=1 if has_multi_keys else 0,
                        wait_on_ratelimit=has_multi_keys,
                    )
                    if isinstance(rel_data, dict) and not rel_data.get("error"):
                        redirects[rel] = rel_data.get("data", [])
                    else:
                        redirects[rel] = []
                        if isinstance(rel_data, dict) and rel_data.get("error") == "ratelimit":
                            rate_limited = True
                            break
            payload = {
                "url_attributes": url_attrs,
                "domain": host,
                "domain_attributes": domain_attrs,
                "redirects": redirects,
                "rate_limited": rate_limited,
            }

        elif tab == "community":
            data = await self._request("GET", f"{VT_API}/{kind}/{oid}/comments", params={"limit": 15})
            if not isinstance(data, dict) or data.get("error"):
                return data or {"error": "unavailable"}
            payload = {"comments": data.get("data", [])}

        else:
            return {"error": "unknown_tab"}

        # Не кэшируем неполный результат после 429, чтобы повторное открытие могло догрузить остаток
        if not rate_limited:
            self._cache_set(cache_key, payload)
        return payload

    def _render_extra_pages(self, tab: str, payload: dict) -> List[str]:
        ru = self.lang == "ru"
        rl_notice = (
            "⏱ <i>Часть дополнительных запросов пропущена из-за лимита VirusTotal API (HTTP 429). Откройте вкладку позже или добавьте дополнительные ключи API.</i>"
            if ru
            else "⏱ <i>Some secondary queries were skipped due to VirusTotal API rate limits (HTTP 429). Retry later or configure additional API keys.</i>"
        )

        if tab == "details":
            attrs = payload.get("attributes", {})
            header = f"📋 <b>{'ПОДРОБНЫЕ СВЕДЕНИЯ ОБ ОБЪЕКТЕ' if ru else 'DETAILED OBJECT METADATA'}</b>\n<i>VirusTotal · Details</i>"
            sections: List[Tuple[str, List[str], bool]] = []

            hashes = [
                f"▪ <b>{label}:</b> <code>{self._display_value(attrs[k], 240)}</code>"
                for k, label in (
                    ("md5", "MD5"), ("sha1", "SHA-1"), ("sha256", "SHA-256"),
                    ("vhash", "Vhash"), ("authentihash", "Authentihash"),
                    ("imphash", "Imphash"), ("ssdeep", "SSDEEP"), ("tlsh", "TLSH"),
                )
                if attrs.get(k)
            ]
            if hashes:
                sections.append((f"🔑 <b>{'Контрольные суммы и отпечатки' if ru else 'Digests and Fingerprints'}</b>", hashes, True))

            meta_lines = []
            meta_fields = (
                ("meaningful_name", "Основное имя" if ru else "Meaningful name"),
                ("type_description", "Тип объекта" if ru else "Object type"),
                ("magic", "Сигнатура Magic" if ru else "Magic signature"),
                ("trid", "Идентификация TrID" if ru else "TrID identification"),
                ("detectiteasy", "Detect It Easy"),
                ("magika", "Классификация Magika" if ru else "Magika classification"),
                ("size", "Размер файла" if ru else "File size"),
                ("country", "Страна" if ru else "Country"),
                ("network", "Подсеть" if ru else "Network"),
                ("as_owner", "Владелец автономной системы" if ru else "AS Owner"),
                ("asn", "Номер автономной системы (ASN)" if ru else "ASN"),
                ("registrar", "Регистратор" if ru else "Registrar"),
                ("reputation", "Репутация сообщества" if ru else "Community reputation"),
                ("times_submitted", "Количество отправок" if ru else "Total submissions"),
                ("first_submission_date", "Первая отправка" if ru else "First submission"),
                ("last_submission_date", "Последняя отправка" if ru else "Last submission"),
                ("last_analysis_date", "Последний анализ" if ru else "Last analysis"),
                ("creation_date", "Дата создания" if ru else "Creation date"),
            )
            for key, label in meta_fields:
                val = attrs.get(key)
                if val is None or val == "":
                    continue
                if key == "trid":
                    val = self._format_trid(val)
                elif key == "detectiteasy":
                    val = self._format_die(val)
                elif key.endswith("_date"):
                    val = self._unix_date(val)
                elif key == "size":
                    val = f"{self._format_size(int(val))} ({val} {'байт' if ru else 'bytes'})"
                if val:
                    meta_lines.append(f"▪ <b>{label}:</b> {self._display_value(val, 280)}")
            if meta_lines:
                sections.append((f"🧾 <b>{'Атрибуты и метаданные' if ru else 'Attributes and Metadata'}</b>", meta_lines, True))

            for key, label in (
                ("names", "Известные имена файла" if ru else "Known filenames"),
                ("tags", "Теги VirusTotal" if ru else "VirusTotal tags"),
                ("type_tags", "Теги формата" if ru else "Format tags"),
                ("categories", "Категории" if ru else "Categories"),
            ):
                vals = attrs.get(key)
                if not vals:
                    continue
                if isinstance(vals, dict):
                    lines = [f"▪ <b>{self._display_value(a, 60)}:</b> {self._display_value(b, 120)}" for a, b in vals.items()]
                elif isinstance(vals, list):
                    lines = [f"▪ {self._display_value(x, 160)}" for x in vals]
                else:
                    lines = [f"▪ {self._display_value(vals, 200)}"]
                sections.append((f"🏷️ <b>{label}</b> ({len(lines)})", lines, True))

            pe = attrs.get("pe_info") or {}
            if isinstance(pe, dict) and pe:
                pe_lines = []
                for key in ("machine_type", "timestamp", "rich_pe_header_hash", "import_list", "export_list"):
                    val = pe.get(key)
                    if not val:
                        continue
                    if key == "timestamp":
                        val = self._unix_date(val)
                    elif isinstance(val, list):
                        val = ", ".join(str(x.get("library_name", x)) if isinstance(x, dict) else str(x) for x in val)
                    pe_lines.append(f"▪ <b>{key}:</b> {self._display_value(val, 350)}")
                if pe_lines:
                    sections.append(("🧩 <b>Структура PE / Windows</b>" if ru else "🧩 <b>PE / Windows Headers</b>", pe_lines, True))

            return self._paginate_sections(
                header,
                sections or [("", ["ℹ️ Подробные метаданные отсутствуют." if ru else "ℹ️ No extended metadata available."], False)],
            )

        if tab == "relations":
            header = f"🔗 <b>{'СВЯЗАННЫЕ ИНДИКАТОРЫ И ОБЪЕКТЫ' if ru else 'RELATED INDICATORS AND OBJECTS'}</b>\n<i>VirusTotal · Relations</i>"
            labels = {
                "contacted_domains": "Контактировавшие домены" if ru else "Contacted domains",
                "contacted_ips": "Контактировавшие IP-адреса" if ru else "Contacted IP addresses",
                "contacted_urls": "Контактировавшие URL" if ru else "Contacted URLs",
                "execution_parents": "Родительские файлы запуска" if ru else "Execution parents",
                "execution_children": "Дочерние файлы запуска" if ru else "Execution children",
                "dropped_files": "Созданные файлы" if ru else "Dropped files",
                "resolutions": "DNS-резолюции" if ru else "DNS resolutions",
                "subdomains": "Поддомены" if ru else "Subdomains",
                "communicating_files": "Связанные исполняемые файлы" if ru else "Communicating files",
                "downloaded_files": "Загруженные файлы" if ru else "Downloaded files",
                "urls": "Связанные URL" if ru else "Related URLs",
            }
            sections = []
            for key, items in (payload.get("relationships") or {}).items():
                label = labels.get(key, key)
                if isinstance(items, dict):
                    sections.append((f"🌐 <b>{label}</b>", [f"⚠️ {self._display_value(items.get('error', 'API error'), 120)}"], False))
                elif items:
                    lines = []
                    for item in items:
                        attrs = item.get("attributes", {}) if isinstance(item, dict) else {}
                        name = (
                            attrs.get("host_name")
                            or attrs.get("ip_address")
                            or attrs.get("meaningful_name")
                            or attrs.get("name")
                            or attrs.get("url")
                            or (item.get("id", "unknown") if isinstance(item, dict) else "unknown")
                        )
                        stats = attrs.get("last_analysis_stats", {})
                        det = (
                            int(stats.get("malicious", 0) or 0) + int(stats.get("suspicious", 0) or 0)
                            if isinstance(stats, dict)
                            else 0
                        )
                        lines.append(f"▪ <code>{self._display_value(name, 160)}</code> · 🔴 {det}")
                    sections.append((f"🌐 <b>{label}</b> ({len(lines)})", lines, True))
            if payload.get("rate_limited"):
                sections.append(("", [rl_notice], False))
            return self._paginate_sections(
                header,
                sections or [("", ["ℹ️ Связанные индикаторы не обнаружены." if ru else "ℹ️ No related indicators found."], False)],
            )

        if tab == "behavior":
            header = f"🧪 <b>{'ПОВЕДЕНЧЕСКИЙ АНАЛИЗ (ПЕСОЧНИЦЫ)' if ru else 'BEHAVIOR ANALYSIS (SANDBOX)'}</b>\n<i>VirusTotal · Behavior Intelligence</i>"
            summary = payload.get("summary") or {}
            reports = payload.get("reports") or []
            fields = (
                ("tags", "Поведенческие теги" if ru else "Behavior tags"),
                ("calls_highlighted", "Ключевые системные вызовы" if ru else "Highlighted API calls"),
                ("command_executions", "Выполненные команды" if ru else "Command executions"),
                ("files_opened", "Открытые файлы" if ru else "Files opened"),
                ("files_written", "Созданные и изменённые файлы" if ru else "Files written"),
                ("files_deleted", "Удалённые файлы" if ru else "Files deleted"),
                ("processes_created", "Созданные процессы" if ru else "Processes created"),
                ("modules_loaded", "Загруженные модули и библиотеки" if ru else "Modules loaded"),
                ("registry_keys_set", "Изменения системного реестра" if ru else "Registry modifications"),
                ("mutexes_created", "Созданные мьютексы" if ru else "Mutexes created"),
                ("dns_lookups", "DNS-запросы" if ru else "DNS lookups"),
                ("ip_traffic", "Сетевые соединения (IP)" if ru else "IP network traffic"),
                ("http_conversations", "HTTP-соединения" if ru else "HTTP conversations"),
                ("mitre_attack_techniques", "Техники MITRE ATT&CK" if ru else "MITRE ATT&CK techniques"),
                ("sigma_analysis_results", "Срабатывания правил Sigma" if ru else "Sigma rule matches"),
                ("ids_alerts", "Предупреждения систем обнаружения вторжений (IDS)" if ru else "IDS alerts"),
            )
            sections = []
            for key, label in fields:
                vals = summary.get(key)
                if not vals:
                    continue
                seq = vals if isinstance(vals, list) else [vals]
                lines = []
                for val in seq:
                    if isinstance(val, dict):
                        val = (
                            val.get("rule_title")
                            or val.get("technique")
                            or val.get("url")
                            or val.get("hostname")
                            or val.get("destination_ip")
                            or val.get("name")
                            or val
                        )
                    lines.append(f"▪ {self._display_value(val, 220)}")
                sections.append((f"🧬 <b>{label}</b> ({len(lines)})", lines, True))

            if reports:
                rep_lines = []
                for report in reports:
                    attrs = report.get("attributes") or {}
                    name = attrs.get("sandbox_name") or report.get("id", "Sandbox")
                    date = self._unix_date(attrs.get("analysis_date")) if attrs.get("analysis_date") else "—"
                    tags = ", ".join(str(t) for t in (attrs.get("tags") or [])[:6])
                    line = f"▪ <b>{self._display_value(name, 80)}</b> · {date}"
                    if tags:
                        line += f" — <i>{self._display_value(tags, 160)}</i>"
                    rep_lines.append(line)
                sections.append((f"📦 <b>{'Отчёты песочниц' if ru else 'Sandbox reports'}</b> ({len(rep_lines)})", rep_lines, True))

            if payload.get("rate_limited"):
                sections.append(("", [rl_notice], False))

            return self._paginate_sections(
                header,
                sections or [("", ["ℹ️ Поведенческие данные для этого объекта отсутствуют." if ru else "ℹ️ No behavioral data available."], False)],
            )

        if tab == "community":
            comments = payload.get("comments") or []
            header = f"💬 <b>{'КОММЕНТАРИИ СООБЩЕСТВА' if ru else 'COMMUNITY COMMENTS'} · {len(comments)}</b>\n<i>VirusTotal · Community</i>"
            sections = []
            for item in comments:
                attrs = item.get("attributes", {}) if isinstance(item, dict) else {}
                auth = attrs.get("author")
                author = auth.get("name") if isinstance(auth, dict) else (auth or "unknown")
                date = self._unix_date(attrs.get("date")) if attrs.get("date") else ""
                text = attrs.get("text") or attrs.get("html") or ""
                sections.append((f"👤 <b>{self._display_value(author, 60)}</b> · {date}", [self._display_value(text, 750)], True))
            return self._paginate_sections(
                header,
                sections or [("", ["ℹ️ Комментарии сообщества отсутствуют." if ru else "ℹ️ No community comments available."], False)],
            )

        if tab == "url_domain":
            ua = payload.get("url_attributes") or {}
            da = payload.get("domain_attributes") or {}
            host = payload.get("domain") or "—"
            header = f"🌐 <b>{'СВЕДЕНИЯ О URL И ДОМЕНЕ' if ru else 'URL AND DOMAIN INTELLIGENCE'}</b>\n<i>VirusTotal · Web Intelligence</i>"
            sections = []

            dom_lines = [f"▪ <b>{'Доменное имя' if ru else 'Hostname'}:</b> <code>{self._display_value(host, 180)}</code>"]
            for label, val in (
                ("Регистратор" if ru else "Registrar", da.get("registrar")),
                ("Страна сервера" if ru else "Server country", da.get("country") or ua.get("country")),
                ("Дата регистрации" if ru else "Registered", self._unix_date(da.get("creation_date")) if da.get("creation_date") else None),
                ("Дата истечения" if ru else "Expiration date", self._unix_date(da.get("expiration_date")) if da.get("expiration_date") else None),
                ("Репутация" if ru else "Reputation", da.get("reputation")),
            ):
                if val is not None and val != "":
                    dom_lines.append(f"▪ <b>{label}:</b> {self._display_value(val, 220)}")
            ips = [
                r["value"]
                for r in (da.get("last_dns_records") or [])
                if isinstance(r, dict) and r.get("type") in ("A", "AAAA") and r.get("value")
            ]
            if ips:
                dom_lines.append(f"▪ <b>{'IP-адреса' if ru else 'IP addresses'}:</b> <code>{self._display_value(', '.join(dict.fromkeys(ips)), 260)}</code>")
            sections.append((f"🌍 <b>{'Домен' if ru else 'Domain'}</b>", dom_lines, True))

            http_lines = []
            for label, val in (
                ("HTTP-статус" if ru else "HTTP status", ua.get("last_http_response_code")),
                ("Финальный URL" if ru else "Final URL", ua.get("last_final_url")),
                ("Категории" if ru else "Categories", ua.get("categories") or da.get("categories")),
            ):
                if val is not None and val != "":
                    http_lines.append(f"▪ <b>{label}:</b> {self._display_value(val, 260)}")
            stats = ua.get("last_analysis_stats") or da.get("last_analysis_stats") or {}
            if isinstance(stats, dict) and stats:
                det = int(stats.get("malicious", 0) or 0) + int(stats.get("suspicious", 0) or 0)
                total = sum(int(v or 0) for v in stats.values() if isinstance(v, (int, float)))
                http_lines.append(f"▪ <b>{'Срабатывания движков' if ru else 'Engine detections'}:</b> {det} / {total}")
            if http_lines:
                sections.append((f"🖥️ <b>{'Веб-ресурс и HTTP' if ru else 'Website and HTTP'}</b>", http_lines, True))

            engine_results = ua.get("last_analysis_results") or da.get("last_analysis_results") or {}
            if isinstance(engine_results, dict):
                flagged = [
                    f"▪ 🔴 <b>{self._display_value(eng, 60)}:</b> <code>{self._display_value(info.get('result') or info.get('category'), 120)}</code>"
                    for eng, info in sorted(engine_results.items(), key=lambda x: x[0].lower())
                    if isinstance(info, dict) and info.get("category") in ("malicious", "suspicious")
                ]
                if flagged:
                    sections.append((f"🎯 <b>{'Срабатывания антивирусов' if ru else 'Antivirus Detections'}</b> ({len(flagged)})", flagged, True))

            cert = da.get("last_https_certificate") or ua.get("last_https_certificate") or {}
            if isinstance(cert, dict) and cert:
                subj = cert.get("subject") or {}
                iss = cert.get("issuer") or {}
                validity = cert.get("validity") or {}
                ssl_lines = []
                for label, val in (
                    ("Владелец (Subject)" if ru else "Subject", subj.get("CN") or subj.get("O") or subj),
                    ("Издатель (Issuer)" if ru else "Issuer", iss.get("CN") or iss.get("O") or iss),
                    ("Действителен с" if ru else "Valid from", validity.get("not_before")),
                    ("Действителен до" if ru else "Valid until", validity.get("not_after")),
                    ("Отпечаток SHA-256" if ru else "SHA-256 fingerprint", cert.get("thumbprint_sha256") or cert.get("thumbprint")),
                ):
                    if val:
                        ssl_lines.append(f"▪ <b>{label}:</b> {self._display_value(val, 200)}")
                if ssl_lines:
                    sections.append((f"🔒 <b>{'SSL-сертификат' if ru else 'SSL Certificate'}</b>", ssl_lines, True))

            redir_lines = []
            for rel, label in (
                ("redirecting_to", "Перенаправляет на" if ru else "Redirects to"),
                ("redirected_from", "Перенаправлен с" if ru else "Redirected from"),
            ):
                for item in (payload.get("redirects") or {}).get(rel) or []:
                    attrs = item.get("attributes", {}) if isinstance(item, dict) else {}
                    target = attrs.get("url") or attrs.get("meaningful_name") or (item.get("id") if isinstance(item, dict) else item)
                    redir_lines.append(f"▪ <b>{label}:</b> <code>{self._display_value(target, 220)}</code>")
            if not redir_lines:
                chain = ua.get("redirection_chain") or ua.get("redirect_chain") or []
                redir_lines = [f"▪ <code>{self._display_value(target, 220)}</code>" for target in chain]
            if redir_lines:
                sections.append((f"↪️ <b>{'Цепочка перенаправлений' if ru else 'Redirection Chain'}</b> ({len(redir_lines)})", redir_lines, True))

            if payload.get("rate_limited"):
                sections.append(("", [rl_notice], False))

            return self._paginate_sections(header, sections)

        return [self._("extra_unavailable")]

    def _extra_tab_markup(self, state_key: str, tab: str, page: int, total: int, archive_mode: bool = False):
        cb_tab = self._cb_archive_extra_tab if archive_mode else self._cb_extra_tab
        cb_back = self._cb_archive_file_back if archive_mode else self._cb_extra_back
        rows = []
        if total > 1:
            rows.append([
                {"text": self._("btn_prev"), "callback": cb_tab, "args": (state_key, tab, (page - 1) % total)},
                {"text": f"{page + 1}/{total}", "callback": self._cb_noop, "args": (state_key,)},
                {"text": self._("btn_next"), "callback": cb_tab, "args": (state_key, tab, (page + 1) % total)},
            ])
        rows.append([{"text": self._("btn_back_report"), "callback": cb_back, "args": (state_key,)}])
        return rows

    # ------------------------------------------------------------------
    # Export (Files, URLs, IPs, Domains, Hashes & Archives) & Audit Log
    # ------------------------------------------------------------------

    def _build_export_payload(self, state: dict, fmt: str) -> Tuple[str, bytes]:
        if state.get("kind") == "archive":
            report = state.get("report", {})
            base = re.sub(r"[^A-Za-z0-9._-]+", "_", str(report.get("archive_name") or "archive_report"))[:40]
            if fmt == "json":
                payload = {
                    "generated_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
                    "archive_name": report.get("archive_name"),
                    "archive_type": report.get("archive_type"),
                    "total_files": report.get("total"),
                    "formats": report.get("formats"),
                    "peak_risk_file": report.get("peak_file"),
                    "peak_risk_stats": report.get("peak_stats"),
                    "aggregate_stats": report.get("stats"),
                    "scanned_files": report.get("scanned"),
                    "errors": report.get("errors"),
                }
                return f"vt_archive_{base}.json", json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")

            lines = [
                "=== VIRUSTOTAL ARCHIVE ANALYSIS REPORT ===",
                f"Generated:     {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}",
                f"Archive:       {report.get('archive_name')}",
                f"Archive Type:  {report.get('archive_type')}",
                f"Total Files:   {report.get('total')}",
                f"Scanned Files: {len(report.get('scanned', []))}",
                f"Errors:        {len(report.get('errors', []))}",
            ]
            if report.get("peak_file"):
                lines.append(f"Peak Risk File: {report.get('peak_file')}")
            lines.append("\n--- AGGREGATE DETECTION STATS ---")
            for key, val in (report.get("stats") or {}).items():
                lines.append(f"{key}: {val}")
            lines.append("\n--- SCANNED FILES ---")
            for item in report.get("scanned", []):
                st = item["result"].get("stats", {})
                lines.append(
                    f"- {item['name']} ({item['size']} bytes) | SHA-256: {item['sha256']} | "
                    f"malicious={st.get('malicious', 0)}, suspicious={st.get('suspicious', 0)}"
                )
            if report.get("errors"):
                lines.append("\n--- ERRORS AND SKIPPED ---")
                for name, err in report["errors"]:
                    lines.append(f"- {name}: {err}")
            lines.append("\n--- TRIGGERED DETECTIONS ---")
            for eng, threat in report.get("threats", []):
                lines.append(f"- {eng}: {threat}")
            return f"vt_archive_{base}.txt", "\n".join(lines).encode("utf-8")

        res, meta = state.get("result", {}), state.get("meta", {})
        base = re.sub(
            r"[^A-Za-z0-9._-]+",
            "_",
            str(meta.get("filename") or meta.get("ip") or meta.get("domain") or meta.get("url") or "vt_report"),
        )[:40]
        if fmt == "json":
            payload = {
                "generated_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
                "report_url": self._report_url(res),
                "meta": meta,
                "result": res,
            }
            return f"vt_{base}.json", json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")

        lines = [
            "=== VIRUSTOTAL ANALYSIS REPORT ===",
            f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())}",
            f"URL:       {self._report_url(res)}",
            f"Type:      {res.get('type')}",
        ]
        for key in ("filename", "size", "filetype", "sha256", "url", "ip", "domain"):
            if meta.get(key):
                lines.append(f"{key.upper()}: {meta[key]}")
        if triage := meta.get("triage"):
            lines.append("\n--- LOCAL STATIC TRIAGE ---")
            for key in ("md5", "sha1", "sha256", "magic", "entropy", "mismatch"):
                lines.append(f"{key.upper()}: {triage.get(key)}")
        lines.append("\n--- DETECTION STATS ---")
        for key, val in res.get("stats", {}).items():
            lines.append(f"{key}: {val}")
        lines.append("\n--- ENGINE VERDICTS ---")
        for eng, cat, verdict in res.get("engines", []):
            lines.append(f"[{cat.upper()}] {eng}: {verdict}")
        return f"vt_{base}.txt", "\n".join(lines).encode("utf-8")

    async def _cb_export(self, call, state_key: str, fmt: str):
        state = self._inline_get(state_key)
        if not state:
            await call.answer(self._("inline_expired"), show_alert=True)
            return
        chat_id = state.get("chat_id")
        if not chat_id or not self.client:
            await call.answer("Идентификатор чата недоступен." if self.lang == "ru" else "Chat ID unavailable.", show_alert=True)
            return
        try:
            await call.answer("📥 Подготовка файла..." if self.lang == "ru" else "📥 Exporting...")
            fname, raw = self._build_export_payload(state, fmt)
            buf = io.BytesIO(raw)
            buf.name = fname
            await self.client.send_file(chat_id, buf, caption=f"📄 VirusTotal Report ({fmt.upper()})")
        except Exception as exc:
            await call.answer(f"Ошибка экспорта: {str(exc)[:100]}", show_alert=True)

    async def _cb_archive_file_export(self, call, state_key: str, fmt: str):
        state = self._inline_get(state_key)
        if not state:
            await call.answer(self._("inline_expired"), show_alert=True)
            return
        scanned = state.get("report", {}).get("scanned", [])
        idx = int(state.get("file_index", -1))
        chat_id = state.get("chat_id")
        if not (0 <= idx < len(scanned)) or not chat_id or not self.client:
            await call.answer("Файл или чат недоступны." if self.lang == "ru" else "File or chat unavailable.", show_alert=True)
            return
        item = scanned[idx]
        file_state = {
            "result": item["result"],
            "meta": {
                "filename": item["name"],
                "size": self._format_size(item["size"]),
                "filetype": self._get_file_type(item["name"]),
                "sha256": item["sha256"],
                "triage": item.get("triage"),
            },
        }
        try:
            await call.answer("📥 Подготовка файла..." if self.lang == "ru" else "📥 Exporting...")
            fname, raw = self._build_export_payload(file_state, fmt)
            buf = io.BytesIO(raw)
            buf.name = fname
            await self.client.send_file(chat_id, buf, caption=f"📄 VirusTotal File Report ({fmt.upper()})")
        except Exception as exc:
            await call.answer(f"Ошибка экспорта: {str(exc)[:100]}", show_alert=True)

    def _history_find_index(self, key: str) -> int:
        return next((i for i, item in enumerate(self.history) if item.get("key") == key), -1)

    def _save_history(self):
        if self.db:
            self.db.set(self.__class__.__name__, HISTORY_DB_KEY, self.history)

    def _history_add(self, state: dict):
        if state.get("kind") == "archive":
            report = state.get("report", {})
            ident = report.get("archive_sha256") or report.get("archive_name") or str(time.time())
            key = f"archive:{ident}"
            item = {
                "key": key,
                "type": "archive",
                "filename": report.get("archive_name", "archive"),
                "size": report.get("archive_size_fmt", "—"),
                "filetype": report.get("archive_type", "ARCHIVE"),
                "threats": report.get("threats", [])[:60],
                "checked_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
                "result": {
                    "type": "archive",
                    "stats": report.get("stats", {}),
                    "threats": report.get("threats", [])[:60],
                    "peak_stats": report.get("peak_stats"),
                    "peak_threats": (report.get("peak_threats") or [])[:40],
                    "peak_file": report.get("peak_file"),
                    "peak_family": report.get("peak_family"),
                },
                "meta": {
                    "filename": report.get("archive_name", "archive"),
                    "filetype": report.get("archive_type", "ARCHIVE"),
                    "file_count": report.get("total", 0),
                    "scanned_count": len(report.get("scanned", [])),
                    "error_count": len(report.get("errors", [])),
                    "formats": report.get("formats", []),
                },
            }
        else:
            res, meta = state.get("result", {}), state.get("meta", {})
            rtype = res.get("type", "file")
            ident = (
                meta.get("sha256")
                or meta.get("ip")
                or meta.get("domain")
                or meta.get("url")
                or res.get("sha256")
                or res.get("id")
                or meta.get("filename", "")
            )
            if not ident:
                return
            key = f"{rtype}:{ident}"
            item = {
                "key": key,
                "type": rtype,
                "filename": meta.get("filename") or meta.get("url") or meta.get("ip") or meta.get("domain") or meta.get("sha256") or "unknown",
                "size": meta.get("size", "—"),
                "filetype": meta.get("filetype", rtype.upper()),
                "threats": res.get("threats", []),
                "checked_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
                "result": {
                    k: res.get(k)
                    for k in ("type", "sha256", "url", "ip", "domain", "id", "stats", "threats", "family", "last_analysis_date", "extra_meta")
                },
                "meta": {k: v for k, v in meta.items() if k != "triage"},
            }

        if (idx := self._history_find_index(item["key"])) != -1:
            self.history.pop(idx)
        self.history.insert(0, item)
        del self.history[MAX_HISTORY_ITEMS:]
        self._save_history()

    def _filtered_history(self, query: str = "", only_det: bool = False) -> List[dict]:
        q = (query or "").strip().lower()
        items = [x for x in self.history if x.get("threats")] if only_det else self.history
        if not q:
            return items
        return [
            x
            for x in items
            if q in str(x.get("filename", "")).lower()
            or q in str(x.get("key", "")).lower()
            or q in str(x.get("filetype", "")).lower()
        ]

    def _history_list_markup(self, page: int, query: str = "", only_det: bool = False):
        filtered = self._filtered_history(query, only_det)
        pages = max(1, math.ceil(len(filtered) / HISTORY_PAGE_SIZE))
        page = max(1, min(page, pages))
        markup = []
        for item in filtered[(page - 1) * HISTORY_PAGE_SIZE : page * HISTORY_PAGE_SIZE]:
            name = str(item.get("filename") or "unknown")
            icon = "🔴 " if item.get("threats") else ("📦 " if item.get("type") == "archive" else "🟢 ")
            label = icon + (name if len(name) <= 34 else name[:31] + "…")
            markup.append([{"text": label, "callback": self._cb_history_open, "args": (item["key"], page, query, only_det)}])
        if pages > 1:
            markup.append([
                {"text": self._("btn_prev"), "callback": self._cb_history_page, "args": (page - 1, query, only_det)},
                {"text": f"{page}/{pages}", "callback": self._cb_noop, "args": ("history",)},
                {"text": self._("btn_next"), "callback": self._cb_history_page, "args": (page + 1, query, only_det)},
            ])
        markup.append([
            {"text": self._("btn_hist_all") if only_det else self._("btn_hist_det_only"), "callback": self._cb_history_page, "args": (1, query, not only_det)},
            {"text": self._("btn_clear_history"), "callback": self._cb_history_clear_confirm, "args": (query, only_det)},
        ])
        markup.append([{"text": self._("btn_delete"), "callback": self._cb_delete_message, "args": ()}])
        return markup

    # ------------------------------------------------------------------
    # Report Markup & Callbacks
    # ------------------------------------------------------------------

    def _build_markup(self, state_key: str):
        state = self._inline_get(state_key)
        if not state:
            return [[{"text": self._("btn_delete"), "callback": self._cb_delete, "args": (state_key,)}]]
        res, mode = state["result"], state.get("filter_mode", "all")
        rtype = res.get("type")
        engines = self._filtered_engines(res, mode)
        pages = max(1, math.ceil(max(1, len(engines)) / PAGE_SIZE))
        page = ((state.get("page", 1) - 1) % pages) + 1

        markup = []
        if engines and pages > 1:
            markup.append([
                {"text": self._("btn_prev"), "callback": self._cb_prev, "args": (state_key,)},
                {"text": f"{page}/{pages}", "callback": self._cb_noop, "args": (state_key,)},
                {"text": self._("btn_next"), "callback": self._cb_next, "args": (state_key,)},
            ])
        if res.get("threats"):
            markup.append([
                {
                    "text": self._("btn_filter_all") if mode == "detections" else self._("btn_filter_det"),
                    "callback": self._cb_toggle_filter,
                    "args": (state_key,),
                }
            ])

        action_row = [{"text": self._("btn_report"), "url": self._report_url(res)}]
        if rtype in ("file", "hash", "url"):
            action_row.append({"text": self._("btn_rescan"), "callback": self._cb_rescan, "args": (state_key,)})
        markup.append(action_row)
        markup.append([
            {"text": self._("btn_export_txt"), "callback": self._cb_export, "args": (state_key, "txt")},
            {"text": self._("btn_export_json"), "callback": self._cb_export, "args": (state_key, "json")},
        ])

        if rtype in ("file", "hash"):
            markup.extend([
                [
                    {"text": self._("btn_details"), "callback": self._cb_extra_tab, "args": (state_key, "details", 0)},
                    {"text": self._("btn_relations"), "callback": self._cb_extra_tab, "args": (state_key, "relations", 0)},
                ],
                [
                    {"text": self._("btn_behavior"), "callback": self._cb_extra_tab, "args": (state_key, "behavior", 0)},
                    {"text": self._("btn_community"), "callback": self._cb_extra_tab, "args": (state_key, "community", 0)},
                ],
            ])
        elif rtype in ("ip", "domain"):
            markup.append([
                {"text": self._("btn_details"), "callback": self._cb_extra_tab, "args": (state_key, "details", 0)},
                {"text": self._("btn_relations"), "callback": self._cb_extra_tab, "args": (state_key, "relations", 0)},
                {"text": self._("btn_community"), "callback": self._cb_extra_tab, "args": (state_key, "community", 0)},
            ])
        else:
            markup.extend([
                [
                    {"text": self._("btn_details"), "callback": self._cb_extra_tab, "args": (state_key, "details", 0)},
                    {"text": self._("btn_community"), "callback": self._cb_extra_tab, "args": (state_key, "community", 0)},
                ],
                [{"text": self._("btn_url_domain"), "callback": self._cb_extra_tab, "args": (state_key, "url_domain", 0)}],
            ])
        markup.append([{"text": self._("btn_delete"), "callback": self._cb_delete, "args": (state_key,)}])
        return markup

    async def _answer_inline(self, msg, state: dict):
        state.setdefault("page", 1)
        state.setdefault("filter_mode", "detections" if state["result"].get("threats") else "all")
        state["chat_id"] = getattr(msg, "chat_id", None)
        skey = self._state_key(state["result"])
        self._inline_set(skey, state)
        self._history_add(state)
        text = self._render_result_text(state)
        if hasattr(self, "inline") and hasattr(self.inline, "form"):
            try:
                await self.inline.form(text=text, message=msg, reply_markup=self._build_markup(skey))
                return
            except Exception:
                pass
        await self._safe_edit_message(None, msg, text)

    async def _edit_inline(self, call, state_key: str):
        state = self._inline_get(state_key)
        if not state:
            await call.answer(self._("inline_expired"), show_alert=True)
            return
        try:
            await call.edit(self._render_result_text(state), reply_markup=self._build_markup(state_key))
        except Exception as exc:
            if "MessageNotModified" not in type(exc).__name__:
                await call.answer(str(exc)[:120], show_alert=True)

    async def _cb_noop(self, call, *_):
        try:
            await call.answer()
        except Exception:
            pass

    async def _cb_prev(self, call, state_key: str):
        state = self._inline_get(state_key)
        if not state:
            await call.answer(self._("inline_expired"), show_alert=True)
            return
        pages = max(1, math.ceil(max(1, len(self._filtered_engines(state["result"], state.get("filter_mode", "all")))) / PAGE_SIZE))
        state["page"] = pages if state.get("page", 1) <= 1 else state["page"] - 1
        self._inline_set(state_key, state)
        await call.answer()
        await self._edit_inline(call, state_key)

    async def _cb_next(self, call, state_key: str):
        state = self._inline_get(state_key)
        if not state:
            await call.answer(self._("inline_expired"), show_alert=True)
            return
        pages = max(1, math.ceil(max(1, len(self._filtered_engines(state["result"], state.get("filter_mode", "all")))) / PAGE_SIZE))
        state["page"] = 1 if state.get("page", 1) >= pages else state["page"] + 1
        self._inline_set(state_key, state)
        await call.answer()
        await self._edit_inline(call, state_key)

    async def _cb_toggle_filter(self, call, state_key: str):
        state = self._inline_get(state_key)
        if not state:
            await call.answer(self._("inline_expired"), show_alert=True)
            return
        state["filter_mode"] = "all" if state.get("filter_mode") == "detections" else "detections"
        state["page"] = 1
        self._inline_set(state_key, state)
        await call.answer()
        await self._edit_inline(call, state_key)

    async def _cb_rescan(self, call, state_key: str):
        state = self._inline_get(state_key)
        if not state:
            await call.answer(self._("inline_expired"), show_alert=True)
            return
        res, rtype = state["result"], state["result"].get("type")
        await call.answer("🔄 Выполняется повторный анализ..." if self.lang == "ru" else "🔄 Reanalyzing...")
        await call.edit(self._("reanalyzing_file", target=html.escape((res.get("sha256") or res.get("url") or "")[:120])), reply_markup=None)
        new_res = await (
            self._scan_file(res["sha256"], force=True, report_type=rtype, allow_upload=False)
            if rtype in ("file", "hash")
            else self._scan_url(res["url"], force=True)
        )
        if isinstance(new_res, dict) and new_res.get("error"):
            await call.edit(
                self._format_api_error(new_res),
                reply_markup=[[{"text": self._("btn_back_report"), "callback": self._cb_extra_back, "args": (state_key,)}]],
            )
            return
        state["result"], state["page"] = new_res, 1
        self._inline_set(state_key, state)
        self._history_add(state)
        await self._edit_inline(call, state_key)

    async def _cb_extra_tab(self, call, state_key: str, tab: str, page: int = 0):
        state = self._inline_get(state_key)
        if not state:
            await call.answer(self._("inline_expired"), show_alert=True)
            return
        back_only = [[{"text": self._("btn_back_report"), "callback": self._cb_extra_back, "args": (state_key,)}]]
        try:
            await call.answer()
            oid, kind = self._extra_id_kind(state["result"])
            if not self._cache_get(f"extra:{kind}:{oid}:{tab}"):
                await call.edit(self._("extra_loading"), reply_markup=back_only)
            payload = await self._load_extra_tab(state["result"], tab)
            if not isinstance(payload, dict) or payload.get("error"):
                err = payload.get("error", "unavailable") if isinstance(payload, dict) else "unavailable"
                txt = (
                    self._("extra_unavailable")
                    if err in ("forbidden", "not_found", "unavailable", "missing_object_id")
                    else self._("extra_error", error=html.escape(str(err)))
                )
                await call.edit(txt, reply_markup=back_only)
                return
            pages = self._render_extra_pages(tab, payload)
            p = max(0, min(int(page), len(pages) - 1))
            await call.edit(pages[p], reply_markup=self._extra_tab_markup(state_key, tab, p, len(pages)))
        except Exception as exc:
            await call.edit(self._("extra_error", error=html.escape(str(exc)[:120])), reply_markup=back_only)

    async def _cb_extra_back(self, call, state_key: str):
        await call.answer()
        await self._edit_inline(call, state_key)

    async def _cb_delete(self, call, state_key: str):
        self.inline_states.pop(state_key, None)
        self._cleanup_pending(state_key)
        await self._cb_delete_message(call)

    async def _cb_delete_message(self, call, *_):
        try:
            await call.delete()
        except Exception:
            try:
                await call.edit(self._("deleted"), reply_markup=None)
            except Exception:
                pass

    async def _cb_cancel_task(self, call, task_key: str):
        task = self._active_tasks.get(task_key)
        if task and not task.done():
            task.cancel()
            await call.answer("⏹ Прерывание операции..." if self.lang == "ru" else "⏹ Aborting operation...")
        else:
            await call.answer("Операция уже завершена." if self.lang == "ru" else "Operation already finished.")

    # ------------------------------------------------------------------
    # Audit Log Callbacks
    # ------------------------------------------------------------------

    async def _edit_history_list(self, call, page: int, query: str = "", only_det: bool = False):
        if not self.history:
            await call.edit(self._("history_empty"), reply_markup=[[{"text": self._("btn_delete"), "callback": self._cb_delete_message, "args": ()}]])
            return
        hdr = self._("history_title") + (f" · 🔍 <code>{html.escape(query)}</code>" if query else "") + (" · 🔴" if only_det else "")
        body = hdr + "\n\n" + (self._("history_list_hint") if self._filtered_history(query, only_det) else self._("history_empty_filter"))
        await call.edit(body, reply_markup=self._history_list_markup(page, query, only_det))

    async def _cb_history_page(self, call, page: int, query: str = "", only_det: bool = False):
        await call.answer()
        await self._edit_history_list(call, page, query, only_det)

    async def _cb_history_open(self, call, key: str, bp: int, query: str = "", only_det: bool = False):
        idx = self._history_find_index(key)
        if idx == -1:
            await call.answer(self._("record_not_found"), show_alert=True)
            return
        it = self.history[idx]
        txt = self._(
            "history_short",
            filename=html.escape(str(it.get("filename", "unknown"))),
            size=html.escape(str(it.get("size", "—"))),
            filetype=html.escape(str(it.get("filetype", "?"))),
            detections=len(it.get("threats", [])),
            checked_at=html.escape(str(it.get("checked_at", "?"))),
        )
        kb = [
            [{"text": self._("btn_open_full"), "callback": self._cb_history_full, "args": (key, bp, query, only_det)}],
            [
                {"text": self._("btn_back_history"), "callback": self._cb_history_page, "args": (bp, query, only_det)},
                {"text": self._("btn_delete_record"), "callback": self._cb_history_delete_confirm, "args": (key, bp, query, only_det)},
            ],
            [{"text": self._("btn_delete"), "callback": self._cb_delete_message, "args": ()}],
        ]
        await call.answer()
        await call.edit(txt, reply_markup=kb)

    async def _cb_history_full(self, call, key: str, bp: int, query: str = "", only_det: bool = False):
        idx = self._history_find_index(key)
        if idx == -1:
            await call.answer(self._("record_not_found"), show_alert=True)
            return
        it = self.history[idx]
        txt = self._("history_full") + "\n\n" + self._render_result_text({
            "page": 1,
            "filter_mode": "detections",
            "result": it.get("result", {}),
            "meta": it.get("meta", {}),
        })
        kb = [
            [{"text": self._("btn_back_history"), "callback": self._cb_history_open, "args": (key, bp, query, only_det)}],
            [
                {"text": self._("btn_delete_record"), "callback": self._cb_history_delete_confirm, "args": (key, bp, query, only_det)},
                {"text": self._("btn_back_list"), "callback": self._cb_history_page, "args": (bp, query, only_det)},
            ],
            [{"text": self._("btn_delete"), "callback": self._cb_delete_message, "args": ()}],
        ]
        await call.answer()
        await call.edit(txt, reply_markup=kb)

    async def _cb_history_delete_confirm(self, call, key: str, bp: int, query: str = "", only_det: bool = False):
        await call.answer()
        await call.edit(
            self._("history_delete_confirm"),
            reply_markup=[[
                {"text": self._("btn_confirm_yes"), "callback": self._cb_history_delete_yes, "args": (key, bp, query, only_det)},
                {"text": self._("btn_confirm_no"), "callback": self._cb_history_open, "args": (key, bp, query, only_det)},
            ]],
        )

    async def _cb_history_delete_yes(self, call, key: str, bp: int, query: str = "", only_det: bool = False):
        idx = self._history_find_index(key)
        if idx == -1:
            await call.answer(self._("record_not_found"), show_alert=True)
            return
        self.history.pop(idx)
        self._save_history()
        await call.answer(self._("record_deleted"))
        await self._edit_history_list(call, bp, query, only_det)

    async def _cb_history_clear_confirm(self, call, query: str = "", only_det: bool = False):
        await call.answer()
        await call.edit(
            self._("history_clear_confirm"),
            reply_markup=[[
                {"text": self._("btn_confirm_yes"), "callback": self._cb_history_clear_yes, "args": ()},
                {"text": self._("btn_confirm_no"), "callback": self._cb_history_page, "args": (1, query, only_det)},
            ]],
        )

    async def _cb_history_clear_yes(self, call):
        self.history.clear()
        self._save_history()
        await call.answer()
        await call.edit(self._("history_empty"), reply_markup=[[{"text": self._("btn_delete"), "callback": self._cb_delete_message, "args": ()}]])

    # ------------------------------------------------------------------
    # Hardened Archive Extraction & Analysis (ZIP, TAR, 7Z, RAR)
    # ------------------------------------------------------------------

    def _sanitize_rel_path(self, raw_name: str, idx: int) -> str:
        parts = [p for p in str(raw_name or "").replace("\x00", "").replace("\\", "/").split("/") if p and p not in (".", "..")]
        return "/".join(parts)[:180] if parts else f"member_{idx}"

    def _is_within_dir(self, base_dir: str, target_path: str) -> bool:
        try:
            real_base = os.path.realpath(base_dir)
            real_target = os.path.realpath(target_path)
            return os.path.commonpath([real_base, real_target]) == real_base and real_target != real_base
        except ValueError:
            return False

    def _copy_member_limited(self, src, dst, limit: int, remaining_total: int) -> int:
        written = 0
        hard_limit = min(limit, MAX_ARCHIVE_MEMBER_SIZE, remaining_total)
        while chunk := src.read(1024 * 1024):
            written += len(chunk)
            if written > hard_limit:
                raise ValueError("Archive member expanded beyond its safety limit")
            dst.write(chunk)
        return written

    def _extract_archive_safe(self, path: str, dest: str, password: Optional[str], max_files: int):
        extracted, total_size = [], 0
        archive_disk_size = max(1, os.path.getsize(path))

        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as arc:
                infos = [i for i in arc.infolist() if not i.is_dir()]
                if len(infos) > max_files:
                    raise ValueError(f"Archive contains too many files ({len(infos)} > {max_files})")
                for idx, info in enumerate(infos):
                    if (((info.external_attr >> 16) & 0xFFFF) & 0o170000) == 0o120000:
                        continue
                    if info.file_size > MAX_ARCHIVE_MEMBER_SIZE:
                        raise ValueError(f"Archive member exceeds 128 MB limit: {info.filename[:80]}")
                    if info.compress_size and info.file_size / max(1, info.compress_size) > MAX_ARCHIVE_RATIO:
                        raise ValueError(f"Suspicious compression ratio detected: {info.filename[:80]}")
                    if total_size + info.file_size > MAX_ARCHIVE_TOTAL_SIZE:
                        raise ValueError("Expanded archive exceeds 512 MB safety limit")
                    rel = self._sanitize_rel_path(info.filename, idx)
                    target = os.path.join(dest, f"{idx:03d}_{os.path.basename(rel) or 'file'}")
                    try:
                        with arc.open(info, "r", pwd=password.encode("utf-8") if password else None) as s, open(target, "wb") as d:
                            written = self._copy_member_limited(
                                s,
                                d,
                                min(MAX_ARCHIVE_MEMBER_SIZE, info.file_size),
                                MAX_ARCHIVE_TOTAL_SIZE - total_size,
                            )
                            if written != info.file_size:
                                raise ValueError(f"Declared size mismatch: {rel[:80]}")
                    except RuntimeError as exc:
                        if "password" in str(exc).lower() or "encrypted" in str(exc).lower():
                            raise ValueError("Incorrect or missing archive password") from exc
                        raise
                    except zipfile.BadZipFile as exc:
                        raise ValueError("Archive is damaged or password is incorrect") from exc
                    except NotImplementedError as exc:
                        raise ValueError("Unsupported ZIP encryption method (AES requires external extractor)") from exc
                    total_size += written
                    if total_size / archive_disk_size > MAX_ARCHIVE_RATIO and total_size > 10 * 1024 * 1024:
                        raise ValueError("Suspicious overall archive compression ratio detected")
                    extracted.append((target, rel, written))
            return extracted, "ZIP"

        if tarfile.is_tarfile(path):
            if password:
                raise ValueError("TAR archives do not support password encryption")
            with tarfile.open(path, "r:*") as arc:
                members = [m for m in arc.getmembers() if m.isfile()]
                if len(members) > max_files:
                    raise ValueError(f"Archive contains too many files ({len(members)} > {max_files})")
                for idx, member in enumerate(members):
                    if member.size > MAX_ARCHIVE_MEMBER_SIZE or total_size + member.size > MAX_ARCHIVE_TOTAL_SIZE:
                        raise ValueError("Expanded TAR archive exceeds safety limits")
                    if (s := arc.extractfile(member)) is None:
                        continue
                    rel = self._sanitize_rel_path(member.name, idx)
                    target = os.path.join(dest, f"{idx:03d}_{os.path.basename(rel) or 'file'}")
                    with s, open(target, "wb") as d:
                        written = self._copy_member_limited(
                            s,
                            d,
                            min(MAX_ARCHIVE_MEMBER_SIZE, member.size),
                            MAX_ARCHIVE_TOTAL_SIZE - total_size,
                        )
                        if written != member.size:
                            raise ValueError(f"Declared size mismatch: {rel[:80]}")
                    total_size += written
                    if total_size / archive_disk_size > MAX_ARCHIVE_RATIO and total_size > 10 * 1024 * 1024:
                        raise ValueError("Suspicious overall TAR compression ratio detected")
                    extracted.append((target, rel, written))
            return extracted, "TAR"

        if path.lower().endswith(".7z"):
            if py7zr is None:
                raise ValueError("7Z format requires the 'py7zr' Python package")
            with py7zr.SevenZipFile(path, mode="r", password=password) as z:
                # Обязательная проверка метаданных, путей и размеров ДО распаковки (защита от 7z-бомбы и Path Traversal)
                infos = [
                    info
                    for info in z.list()
                    if not getattr(info, "is_directory", False)
                    and not getattr(info, "is_symlink", False)
                    and not str(getattr(info, "filename", "")).endswith("/")
                ]
                if len(infos) > max_files:
                    raise ValueError(f"Archive contains too many files ({len(infos)} > {max_files})")

                safe_targets: List[Tuple[str, str]] = []
                declared_total = 0
                for idx, info in enumerate(infos):
                    raw_name = str(getattr(info, "filename", "") or "")
                    if not raw_name or "\x00" in raw_name or os.path.isabs(raw_name):
                        raise ValueError(f"Unsafe path inside 7Z archive: {raw_name[:80]}")
                    norm_parts = raw_name.replace("\\", "/").split("/")
                    if any(p == ".." for p in norm_parts):
                        raise ValueError(f"Path traversal blocked inside 7Z archive: {raw_name[:80]}")
                    candidate_path = os.path.join(dest, raw_name)
                    if not self._is_within_dir(dest, candidate_path):
                        raise ValueError(f"Path traversal blocked inside 7Z archive: {raw_name[:80]}")

                    uncompressed = int(getattr(info, "uncompressed", 0) or 0)
                    compressed = int(getattr(info, "compressed", 0) or 0)
                    if uncompressed > MAX_ARCHIVE_MEMBER_SIZE:
                        raise ValueError(f"7Z member exceeds 128 MB limit: {raw_name[:80]}")
                    if compressed > 0 and uncompressed / compressed > MAX_ARCHIVE_RATIO:
                        raise ValueError(f"Suspicious 7Z compression ratio detected: {raw_name[:80]}")
                    declared_total += uncompressed
                    if declared_total > MAX_ARCHIVE_TOTAL_SIZE:
                        raise ValueError("Expanded 7Z archive exceeds 512 MB safety limit")
                    safe_targets.append((raw_name, self._sanitize_rel_path(raw_name, idx)))

                if declared_total / archive_disk_size > MAX_ARCHIVE_RATIO and declared_total > 10 * 1024 * 1024:
                    raise ValueError("Suspicious overall 7Z compression ratio detected")

                if not safe_targets:
                    return [], "7Z"

                z.extract(path=dest, targets=[raw_name for raw_name, _ in safe_targets])
                for raw_name, rel in safe_targets:
                    full = os.path.join(dest, raw_name)
                    if os.path.islink(full) or not os.path.isfile(full) or not self._is_within_dir(dest, full):
                        continue
                    sz = os.path.getsize(full)
                    total_size += sz
                    if sz > MAX_ARCHIVE_MEMBER_SIZE or total_size > MAX_ARCHIVE_TOTAL_SIZE:
                        raise ValueError("Extracted 7Z payload exceeded safety limits")
                    extracted.append((full, rel, sz))
            return extracted, "7Z"

        if path.lower().endswith(".rar"):
            if rarfile is None:
                raise ValueError("RAR format requires the 'rarfile' package and unrar binary")
            with rarfile.RarFile(path) as rf:
                infos = [i for i in rf.infolist() if not i.is_dir()]
                if len(infos) > max_files:
                    raise ValueError(f"Archive contains too many files ({len(infos)} > {max_files})")
                for idx, info in enumerate(infos):
                    is_sym = (
                        info.is_symlink()
                        if hasattr(info, "is_symlink") and callable(info.is_symlink)
                        else ((getattr(info, "mode", 0) & 0o170000) == 0o120000)
                    )
                    if is_sym:
                        continue
                    if info.file_size > MAX_ARCHIVE_MEMBER_SIZE:
                        raise ValueError(f"RAR member exceeds 128 MB limit: {info.filename[:80]}")
                    comp_sz = int(getattr(info, "compress_size", 0) or 0)
                    if comp_sz > 0 and info.file_size / comp_sz > MAX_ARCHIVE_RATIO:
                        raise ValueError(f"Suspicious RAR compression ratio detected: {info.filename[:80]}")
                    if total_size + info.file_size > MAX_ARCHIVE_TOTAL_SIZE:
                        raise ValueError("Expanded RAR archive exceeds 512 MB safety limit")
                    rel = self._sanitize_rel_path(info.filename, idx)
                    target = os.path.join(dest, f"{idx:03d}_{os.path.basename(rel) or 'file'}")
                    with rf.open(info, pwd=password) as s, open(target, "wb") as d:
                        written = self._copy_member_limited(
                            s,
                            d,
                            min(MAX_ARCHIVE_MEMBER_SIZE, info.file_size or MAX_ARCHIVE_MEMBER_SIZE),
                            MAX_ARCHIVE_TOTAL_SIZE - total_size,
                        )
                    total_size += written
                    if total_size / archive_disk_size > MAX_ARCHIVE_RATIO and total_size > 10 * 1024 * 1024:
                        raise ValueError("Suspicious overall RAR compression ratio detected")
                    extracted.append((target, rel, written))
            return extracted, "RAR"

        raise ValueError("Unsupported archive format")

    async def _scan_archive(
        self,
        archive_path: str,
        password: Optional[str],
        archive_name: str,
        archive_sha256: str = "",
        archive_size_fmt: str = "—",
        progress_cb=None,
    ):
        max_files = int(self.config["max_archive_files"] or 25)
        allow_upload = bool(self.config["auto_upload"])

        with tempfile.TemporaryDirectory(prefix="vt_archive_") as workdir:
            root_items, arc_type = await asyncio.to_thread(self._extract_archive_safe, archive_path, workdir, password, max_files)
            if not root_items:
                return {"error": "archive_empty"}

            scan_items, extraction_errors, total_exp, seen_arcs = [], [], 0, set()
            limit_hit = False

            async def expand(items, depth: int, prefix: str = ""):
                nonlocal total_exp, limit_hit
                for p, name, sz in items:
                    if len(scan_items) >= max_files:
                        if not limit_hit:
                            limit_hit = True
                            extraction_errors.append((prefix + name, f"Reached configured file scan limit ({max_files} files); remaining items were skipped"))
                        return
                    total_exp += int(sz or 0)
                    if total_exp > MAX_ARCHIVE_TOTAL_SIZE:
                        extraction_errors.append((prefix + name, "Global expanded archive size limit exceeded (512 MB)"))
                        return
                    dname = (prefix + name)[:180]
                    scan_items.append((p, dname, sz))

                    if not await asyncio.to_thread(self._detect_archive_kind, p, name):
                        continue
                    if depth >= MAX_ARCHIVE_DEPTH:
                        extraction_errors.append((dname, f"Nested archive depth limit reached ({MAX_ARCHIVE_DEPTH})"))
                        continue
                    try:
                        dig = await asyncio.to_thread(self._compute_sha256, p)
                        if dig in seen_arcs:
                            continue
                        seen_arcs.add(dig)
                        ndir = os.path.join(workdir, f"nested_{len(seen_arcs):03d}")
                        os.makedirs(ndir, exist_ok=True)
                        nitems, _ = await asyncio.to_thread(self._extract_archive_safe, p, ndir, password, max_files)
                        if nitems:
                            await expand(nitems, depth + 1, dname + "!/")
                        else:
                            extraction_errors.append((dname, "Nested archive is empty"))
                    except Exception as exc:
                        extraction_errors.append((dname, "Nested archive extraction error: " + str(exc)[:120]))

            await expand(root_items, 0)
            if not scan_items:
                return {"error": "archive_empty"}

            results, errors, done, flagged, last_ts = [], list(extraction_errors), 0, 0, 0.0
            total = len(scan_items)

            async def scan_one(item):
                nonlocal done, flagged, last_ts
                p, name, sz = item
                try:
                    triage = await asyncio.to_thread(self._local_triage, p, os.path.basename(name))
                    res = await self._scan_file(triage["sha256"], filepath=p, filename=os.path.basename(name), allow_upload=allow_upload)
                    if not isinstance(res, dict) or res.get("error"):
                        errors.append((name, self._format_api_error_plain(res or {"error": "internal"})[:350]))
                    else:
                        if res.get("threats"):
                            flagged += 1
                        results.append({"name": name, "size": sz, "sha256": triage["sha256"], "triage": triage, "result": res})
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    errors.append((name, str(exc)[:150]))
                finally:
                    done += 1
                    now = time.time()
                    if progress_cb and (now - last_ts >= 3.0 or done == total):
                        last_ts = now
                        await progress_cb(done, total, flagged)

            await asyncio.gather(*(scan_one(it) for it in scan_items))
            results.sort(key=lambda x: (-len(x["result"].get("threats", [])), x["name"].lower()))
            errors.sort(key=lambda x: x[0].lower())

            files = [{"name": n, "size": sz, "filetype": self._get_file_type(n)} for _, n, sz in scan_items]
            agg_stats = {k: 0 for k in ("malicious", "suspicious", "harmless", "undetected", "failure", "timeout")}
            agg_threats, agg_engines = [], []
            peak_item = None
            peak_key = (-1.0, -1, -1)

            for it in results:
                st = it["result"].get("stats", {})
                for k in agg_stats:
                    val = int(st.get(k, 0) or 0)
                    if k == "timeout":
                        val += int(st.get("confirmed-timeout", 0) or 0)
                    elif k == "failure":
                        val += int(st.get("type-unsupported", 0) or 0)
                    agg_stats[k] += max(0, val)
                agg_threats.extend((f"{it['name']} · {e}", t) for e, t in it["result"].get("threats", []))
                agg_engines.extend((f"{it['name']} · {e}", c, v) for e, c, v in it["result"].get("engines", []))

                prof = self._threat_profile(st, it["result"].get("threats", []))
                cur_key = (
                    prof["risk_pct"] if prof["risk_pct"] is not None else -1.0,
                    prof["malicious"],
                    prof["det"],
                )
                if cur_key > peak_key:
                    peak_key = cur_key
                    peak_item = it

            agg_engines.sort(key=lambda x: (ENGINE_SEVERITY_ORDER.get(x[1], 8), x[0].lower()))

            peak_stats = peak_item["result"].get("stats", {}) if peak_item else agg_stats
            peak_threats = peak_item["result"].get("threats", []) if peak_item else agg_threats
            peak_file = peak_item["name"] if (peak_item and peak_threats) else None
            peak_family = peak_item["result"].get("family") if peak_item else None

            return {
                "archive_name": archive_name,
                "archive_type": arc_type,
                "archive_sha256": archive_sha256,
                "archive_size_fmt": archive_size_fmt,
                "scanned": results,
                "errors": errors,
                "files": files,
                "formats": sorted({f["filetype"] for f in files}, key=str.lower),
                "stats": agg_stats,
                "threats": agg_threats,
                "engines": agg_engines,
                "peak_stats": peak_stats,
                "peak_threats": peak_threats,
                "peak_file": peak_file,
                "peak_family": peak_family,
                "total": total,
                "allow_upload": allow_upload,
            }

    def _render_archive_page(self, state: dict) -> str:
        rep, tab, page, ru = state["report"], state.get("tab", "summary"), max(0, int(state.get("page", 0))), self.lang == "ru"
        scanned, errors = rep.get("scanned", []), rep.get("errors", [])

        if state.get("view") == "file":
            idx = int(state.get("file_index", -1))
            if not (0 <= idx < len(scanned)):
                state["view"] = "archive"
                return self._render_archive_page(state)
            it = scanned[idx]
            return self._render_result_text({
                "result": it["result"],
                "meta": {
                    "filename": it["name"],
                    "size": self._format_size(it["size"]),
                    "filetype": self._get_file_type(it["name"]),
                    "sha256": it["sha256"],
                    "triage": it.get("triage"),
                },
                "page": int(state.get("file_detection_page", 1)),
                "filter_mode": state.get("file_filter_mode", "detections" if it["result"].get("threats") else "all"),
            })

        if tab == "files":
            items = rep.get("files", [])
            pages = max(1, math.ceil(max(1, len(items)) / 8))
            state["page"] = page = min(page, pages - 1)
            by_name = {x["name"]: x for x in scanned}
            rows = []
            for it in items[page * 8 : (page + 1) * 8]:
                if sc := by_name.get(it["name"]):
                    st = sc["result"].get("stats", {})
                    m, s = int(st.get("malicious", 0) or 0), int(st.get("suspicious", 0) or 0)
                    icon = "🔴" if m else ("🟡" if s else "🟢")
                    verdict = (
                        f"{m} вредоносных, {s} подозрительных"
                        if ru
                        else f"{m} malicious, {s} suspicious"
                    )
                else:
                    icon, verdict = "⚠️", ("анализ не завершён" if ru else "not scanned")
                rows.append(
                    f"▪ {icon} <b>{html.escape(str(it['name'])[:90])}</b> "
                    f"({html.escape(str(it['filetype']))} · {self._format_size(it['size'])}) — {verdict}"
                )
            return (
                f"📂 <b>{'СОДЕРЖИМОЕ АРХИВА' if ru else 'ARCHIVE CONTENTS'}:</b> {html.escape(str(rep['archive_name'])[:100])}\n"
                f"{'Всего файлов' if ru else 'Total files'}: {len(items)} · {'Страница' if ru else 'Page'} {page + 1}/{pages}\n\n"
                + self._q("\n".join(rows) or "—", True)
            )

        if tab == "errors":
            pages = max(1, math.ceil(max(1, len(errors)) / 8))
            state["page"] = page = min(page, pages - 1)
            hdr = f"⚠️ <b>{'ОШИБКИ И ПРОПУЩЕННЫЕ ОБЪЕКТЫ' if ru else 'ERRORS AND SKIPPED ITEMS'}</b> · {'Страница' if ru else 'Page'} {page + 1}/{pages}"
            if not errors:
                return hdr + "\n\n" + ("✅ Ошибок при анализе архива не зафиксировано." if ru else "✅ No errors were recorded during archive analysis.")
            rows = [f"▪ <b>{html.escape(str(n)[:80])}</b>: <code>{html.escape(str(e)[:240])}</code>" for n, e in errors[page * 8 : (page + 1) * 8]]
            return hdr + "\n\n" + self._q("\n".join(rows), True)

        st = rep.get("stats", {})
        peak_stats = rep.get("peak_stats") or st
        peak_threats = rep.get("peak_threats") if rep.get("peak_stats") is not None else rep.get("threats", [])
        blocks = [
            f"🛡️ <b>{'ОТЧЁТ АНАЛИЗА АРХИВА' if ru else 'ARCHIVE ANALYSIS REPORT'}</b>\n\n"
            f"📦 <b>{'Имя архива' if ru else 'Archive name'}:</b> {html.escape(str(rep['archive_name'])[:100])}\n"
            f"📁 <b>{'Количество файлов' if ru else 'Total files'}:</b> {rep['total']} ({html.escape(str(rep['archive_type']))})\n"
            f"🧾 <b>{'Обнаруженные форматы' if ru else 'Detected formats'}:</b> {', '.join(html.escape(x) for x in rep.get('formats', []))[:180] or '—'}\n"
            f"✅ <b>{'Успешно проверено' if ru else 'Successfully scanned'}:</b> {len(scanned)} · "
            f"⚠️ <b>{'Ошибок и пропусков' if ru else 'Errors and skipped'}:</b> {len(errors)}",
            self._(
                "stats_line",
                malicious=st.get("malicious", 0),
                suspicious=st.get("suspicious", 0),
                harmless=st.get("harmless", 0),
                undetected=st.get("undetected", 0),
                failure=st.get("failure", 0),
                timeout=st.get("timeout", 0),
            ),
            self._render_risk_summary(
                peak_stats,
                peak_threats,
                {"type": "archive", "family": rep.get("peak_family")},
                peak_source=rep.get("peak_file"),
            ),
        ]
        if not rep.get("allow_upload") and errors:
            blocks.append(
                "<i>🔒 Активен режим приватности (auto_upload = False): файлы, отсутствующие в базе VirusTotal, не отправлялись.</i>"
                if ru
                else "<i>🔒 Privacy mode is active (auto_upload = False): files absent from VirusTotal were not uploaded.</i>"
            )
        if not rep.get("threats"):
            if self._threat_profile(st, []).get("total", 0) == 0:
                blocks.append(
                    "⚠️ <b>Результаты сканирования отсутствуют.</b> Ни один файл не получил подтверждённого отчёта VirusTotal. Проверьте раздел «Ошибки»."
                    if ru
                    else "⚠️ <b>No scan results available.</b> No file received a confirmed VirusTotal report. Inspect the Errors tab."
                )
            else:
                blocks.append(self._("no_detections"))
        fmode = state.get("filter_mode", "detections" if rep.get("threats") else "all")
        return self._assemble_report_with_engines(
            blocks,
            self._filtered_engines(rep, fmode),
            int(state.get("detection_page", 1)),
            fmode,
        )

    def _archive_markup(self, state_key: str):
        state = self._inline_get(state_key)
        if not state:
            return []
        rep, ru = state["report"], self.lang == "ru"

        if state.get("view") == "file":
            idx, scanned = int(state.get("file_index", -1)), rep.get("scanned", [])
            it = scanned[idx] if 0 <= idx < len(scanned) else {}
            res = it.get("result", {})
            fmode = state.get("file_filter_mode", "detections" if res.get("threats") else "all")
            shown = self._filtered_engines(res, fmode)
            pages = max(1, math.ceil(max(1, len(shown)) / PAGE_SIZE))
            rows = []
            if shown and pages > 1:
                rows.append([
                    {"text": self._("btn_prev"), "callback": self._cb_archive_file_det_page, "args": (state_key, -1)},
                    {"text": f"{int(state.get('file_detection_page', 1))}/{pages}", "callback": self._cb_noop, "args": (state_key,)},
                    {"text": self._("btn_next"), "callback": self._cb_archive_file_det_page, "args": (state_key, 1)},
                ])
            if res.get("threats"):
                rows.append([
                    {
                        "text": self._("btn_filter_all") if fmode == "detections" else self._("btn_filter_det"),
                        "callback": self._cb_archive_file_filter,
                        "args": (state_key,),
                    }
                ])
            if it.get("sha256"):
                rows.append([{"text": self._("btn_report"), "url": f"https://www.virustotal.com/gui/file/{it['sha256']}/detection"}])
            rows.extend([
                [
                    {"text": self._("btn_export_txt"), "callback": self._cb_archive_file_export, "args": (state_key, "txt")},
                    {"text": self._("btn_export_json"), "callback": self._cb_archive_file_export, "args": (state_key, "json")},
                ],
                [
                    {"text": self._("btn_details"), "callback": self._cb_archive_extra_tab, "args": (state_key, "details", 0)},
                    {"text": self._("btn_relations"), "callback": self._cb_archive_extra_tab, "args": (state_key, "relations", 0)},
                ],
                [
                    {"text": self._("btn_behavior"), "callback": self._cb_archive_extra_tab, "args": (state_key, "behavior", 0)},
                    {"text": self._("btn_community"), "callback": self._cb_archive_extra_tab, "args": (state_key, "community", 0)},
                ],
                [
                    {"text": "↩️ К сводке архива" if ru else "↩️ Back to Archive", "callback": self._cb_archive_back, "args": (state_key,)},
                    {"text": self._("btn_delete"), "callback": self._cb_delete, "args": (state_key,)},
                ],
            ])
            return rows

        tab = state.get("tab", "summary")
        rows = [[
            {"text": "📊 Сводка" if ru else "📊 Summary", "callback": self._cb_archive_tab, "args": (state_key, "summary")},
            {"text": "📂 Файлы" if ru else "📂 Files", "callback": self._cb_archive_tab, "args": (state_key, "files")},
            {"text": f"⚠️ {'Ошибки' if ru else 'Errors'} ({len(rep.get('errors', []))})", "callback": self._cb_archive_tab, "args": (state_key, "errors")},
        ]]
        if tab in ("files", "errors"):
            cnt = len(rep.get("files", [])) if tab == "files" else len(rep.get("errors", []))
            pages = max(1, math.ceil(max(1, cnt) / 8))
            page = int(state.get("page", 0))
            if pages > 1:
                rows.append([
                    {"text": self._("btn_prev"), "callback": self._cb_archive_page, "args": (state_key, -1)},
                    {"text": f"{page + 1}/{pages}", "callback": self._cb_noop, "args": (state_key,)},
                    {"text": self._("btn_next"), "callback": self._cb_archive_page, "args": (state_key, 1)},
                ])
            if tab == "files":
                by_name = {x["name"]: i for i, x in enumerate(rep.get("scanned", []))}
                for fi in rep.get("files", [])[page * 8 : (page + 1) * 8]:
                    if (idx := by_name.get(fi["name"])) is not None:
                        rows.append([{"text": "🔎 " + str(fi["name"])[:40], "callback": self._cb_archive_open_file, "args": (state_key, idx)}])
        else:
            fmode = state.get("filter_mode", "detections" if rep.get("threats") else "all")
            shown = self._filtered_engines(rep, fmode)
            dpages = max(1, math.ceil(max(1, len(shown)) / PAGE_SIZE))
            if shown and dpages > 1:
                rows.append([
                    {"text": self._("btn_prev"), "callback": self._cb_archive_det_page, "args": (state_key, -1)},
                    {"text": f"{int(state.get('detection_page', 1))}/{dpages}", "callback": self._cb_noop, "args": (state_key,)},
                    {"text": self._("btn_next"), "callback": self._cb_archive_det_page, "args": (state_key, 1)},
                ])
            if rep.get("threats"):
                rows.append([
                    {
                        "text": self._("btn_filter_all") if fmode == "detections" else self._("btn_filter_det"),
                        "callback": self._cb_archive_filter,
                        "args": (state_key,),
                    }
                ])
            rows.append([
                {"text": self._("btn_export_txt"), "callback": self._cb_export, "args": (state_key, "txt")},
                {"text": self._("btn_export_json"), "callback": self._cb_export, "args": (state_key, "json")},
            ])
        rows.append([{"text": self._("btn_delete"), "callback": self._cb_delete, "args": (state_key,)}])
        return rows

    async def _cb_archive_tab(self, call, skey: str, tab: str):
        if not (st := self._inline_get(skey)):
            return await call.answer(self._("inline_expired"), show_alert=True)
        st["tab"], st["page"] = tab, 0
        self._inline_set(skey, st)
        await call.answer()
        await call.edit(self._render_archive_page(st), reply_markup=self._archive_markup(skey))

    async def _cb_archive_page(self, call, skey: str, delta: int):
        if not (st := self._inline_get(skey)):
            return await call.answer(self._("inline_expired"), show_alert=True)
        cnt = len(st["report"]["files" if st.get("tab") == "files" else "errors"])
        st["page"] = (int(st.get("page", 0)) + delta) % max(1, math.ceil(max(1, cnt) / 8))
        self._inline_set(skey, st)
        await call.answer()
        await call.edit(self._render_archive_page(st), reply_markup=self._archive_markup(skey))

    async def _cb_archive_det_page(self, call, skey: str, delta: int):
        if not (st := self._inline_get(skey)):
            return await call.answer(self._("inline_expired"), show_alert=True)
        shown = self._filtered_engines(st["report"], st.get("filter_mode", "all"))
        pages = max(1, math.ceil(max(1, len(shown)) / PAGE_SIZE))
        st["detection_page"] = ((int(st.get("detection_page", 1)) - 1 + delta) % pages) + 1
        self._inline_set(skey, st)
        await call.answer()
        await call.edit(self._render_archive_page(st), reply_markup=self._archive_markup(skey))

    async def _cb_archive_filter(self, call, skey: str):
        if not (st := self._inline_get(skey)):
            return await call.answer(self._("inline_expired"), show_alert=True)
        st["filter_mode"], st["detection_page"] = ("all" if st.get("filter_mode") == "detections" else "detections"), 1
        self._inline_set(skey, st)
        await call.answer()
        await call.edit(self._render_archive_page(st), reply_markup=self._archive_markup(skey))

    async def _cb_archive_open_file(self, call, skey: str, index: int):
        if not (st := self._inline_get(skey)):
            return await call.answer(self._("inline_expired"), show_alert=True)
        scanned = st["report"].get("scanned", [])
        if not (0 <= index < len(scanned)):
            return await call.answer("Объект недоступен." if self.lang == "ru" else "Object unavailable.", show_alert=True)
        st.update({
            "view": "file",
            "file_index": index,
            "file_detection_page": 1,
            "file_filter_mode": "detections" if scanned[index]["result"].get("threats") else "all",
        })
        self._inline_set(skey, st)
        await call.answer()
        await call.edit(self._render_archive_page(st), reply_markup=self._archive_markup(skey))

    async def _cb_archive_file_det_page(self, call, skey: str, delta: int):
        if not (st := self._inline_get(skey)):
            return await call.answer(self._("inline_expired"), show_alert=True)
        idx, sc = int(st.get("file_index", -1)), st["report"].get("scanned", [])
        if not (0 <= idx < len(sc)):
            return
        pages = max(1, math.ceil(max(1, len(self._filtered_engines(sc[idx]["result"], st.get("file_filter_mode", "all")))) / PAGE_SIZE))
        st["file_detection_page"] = ((int(st.get("file_detection_page", 1)) - 1 + delta) % pages) + 1
        self._inline_set(skey, st)
        await call.answer()
        await call.edit(self._render_archive_page(st), reply_markup=self._archive_markup(skey))

    async def _cb_archive_file_filter(self, call, skey: str):
        if not (st := self._inline_get(skey)):
            return await call.answer(self._("inline_expired"), show_alert=True)
        st["file_filter_mode"], st["file_detection_page"] = ("all" if st.get("file_filter_mode") == "detections" else "detections"), 1
        self._inline_set(skey, st)
        await call.answer()
        await call.edit(self._render_archive_page(st), reply_markup=self._archive_markup(skey))

    async def _cb_archive_back(self, call, skey: str):
        if not (st := self._inline_get(skey)):
            return await call.answer(self._("inline_expired"), show_alert=True)
        st["view"] = "archive"
        self._inline_set(skey, st)
        await call.answer()
        await call.edit(self._render_archive_page(st), reply_markup=self._archive_markup(skey))

    async def _cb_archive_extra_tab(self, call, skey: str, tab: str, page: int = 0):
        if not (st := self._inline_get(skey)):
            return await call.answer(self._("inline_expired"), show_alert=True)
        idx, sc = int(st.get("file_index", -1)), st["report"].get("scanned", [])
        if not (0 <= idx < len(sc)):
            return await call.answer("Объект недоступен." if self.lang == "ru" else "Object unavailable.", show_alert=True)
        res = sc[idx]["result"]
        back_only = [[{"text": self._("btn_back_report"), "callback": self._cb_archive_file_back, "args": (skey,)}]]
        try:
            await call.answer()
            oid, kind = self._extra_id_kind(res)
            if not self._cache_get(f"extra:{kind}:{oid}:{tab}"):
                await call.edit(self._("extra_loading"), reply_markup=back_only)
            payload = await self._load_extra_tab(res, tab)
            if not isinstance(payload, dict) or payload.get("error"):
                err = payload.get("error", "unavailable") if isinstance(payload, dict) else "unavailable"
                txt = (
                    self._("extra_unavailable")
                    if err in ("forbidden", "not_found", "unavailable", "missing_object_id")
                    else self._("extra_error", error=html.escape(str(err)))
                )
                return await call.edit(txt, reply_markup=back_only)
            pages = self._render_extra_pages(tab, payload)
            p = max(0, min(int(page), len(pages) - 1))
            await call.edit(pages[p], reply_markup=self._extra_tab_markup(skey, tab, p, len(pages), archive_mode=True))
        except Exception as exc:
            await call.edit(self._("extra_error", error=html.escape(str(exc)[:120])), reply_markup=back_only)

    async def _cb_archive_file_back(self, call, skey: str):
        if not (st := self._inline_get(skey)):
            return await call.answer(self._("inline_expired"), show_alert=True)
        st["view"] = "file"
        self._inline_set(skey, st)
        await call.answer()
        await call.edit(self._render_archive_page(st), reply_markup=self._archive_markup(skey))

    # ------------------------------------------------------------------
    # Upload Confirmation, Archive Choice & Abortable Tasks
    # ------------------------------------------------------------------

    async def _cb_confirm_upload(self, call, pkey: str):
        entry = self._pending_files.get(pkey)
        if not entry or not os.path.exists(entry["tmpfile"]):
            self._cleanup_pending(pkey)
            return await call.answer(self._("inline_expired"), show_alert=True)
        await call.answer("📤 Отправка файла..." if self.lang == "ru" else "📤 Submitting file...")
        tkey = f"upload_{pkey}"
        cancel_kb = [[{"text": self._("btn_cancel"), "callback": self._cb_cancel_task, "args": (tkey,)}]]

        async def _runner():
            try:
                await call.edit(
                    self._("uploading", filename=html.escape(entry["filename"][:80]), size=entry["size_fmt"]),
                    reply_markup=cancel_kb,
                )
                # force=False: файл уже проверен и отсутствует в VT, нужно именно загрузить его
                res = await self._scan_file(
                    entry["sha256"],
                    filepath=entry["tmpfile"],
                    filename=entry["filename"],
                    force=False,
                    allow_upload=True,
                )
                if isinstance(res, dict) and res.get("error"):
                    return await call.edit(self._format_api_error(res), reply_markup=None)
                state = {
                    "page": 1,
                    "filter_mode": "detections" if res.get("threats") else "all",
                    "chat_id": entry.get("chat_id"),
                    "result": res,
                    "meta": {
                        "filename": entry["filename"][:120],
                        "size": entry["size_fmt"],
                        "filetype": entry["filetype"],
                        "sha256": entry["sha256"],
                        "triage": entry.get("triage"),
                    },
                }
                skey = self._state_key(res)
                self._inline_set(skey, state)
                self._history_add(state)
                await call.edit(self._render_result_text(state), reply_markup=self._build_markup(skey))
            except asyncio.CancelledError:
                await call.edit(self._("cancelled"), reply_markup=None)
            except Exception as exc:
                await call.edit(f"❌ <b>Ошибка отправки:</b> <code>{html.escape(str(exc)[:250])}</code>", reply_markup=None)
            finally:
                self._active_tasks.pop(tkey, None)
                self._cleanup_pending(pkey)

        self._active_tasks[tkey] = asyncio.create_task(_runner())

    def _start_archive_unpack(self, editable, pkey: str):
        entry = self._pending_files.get(pkey)
        if not entry or not os.path.exists(entry["tmpfile"]):
            self._cleanup_pending(pkey)
            return
        tkey = f"arch_{pkey}"
        cancel_kb = [[{"text": self._("btn_cancel"), "callback": self._cb_cancel_task, "args": (tkey,)}]]

        async def _progress(done: int, total: int, threats: int):
            ru = self.lang == "ru"
            txt = (
                f"📦 <b>{'Анализ содержимого архива' if ru else 'Archive Contents Analysis'}:</b> {html.escape(entry['filename'][:60])}\n"
                f"⏳ {'Обработано файлов' if ru else 'Files processed'}: <b>{done} / {total}</b> · "
                f"🔴 {'Обнаружено угроз' if ru else 'Flagged files'}: <b>{threats}</b>"
            )
            try:
                await editable.edit(txt, reply_markup=cancel_kb)
            except Exception:
                pass

        async def _runner():
            try:
                await editable.edit(
                    "📦 <b>Статус:</b> выполняется извлечение содержимого архива..."
                    if self.lang == "ru"
                    else "📦 <b>Status:</b> extracting archive contents...",
                    reply_markup=cancel_kb,
                )
                rep = await self._scan_archive(
                    entry["tmpfile"],
                    entry.get("password"),
                    entry["filename"],
                    archive_sha256=entry.get("sha256", ""),
                    archive_size_fmt=entry.get("size_fmt", "—"),
                    progress_cb=_progress,
                )
                if rep.get("error"):
                    return await editable.edit(self._format_api_error(rep), reply_markup=None)
                skey = "archive:" + hashlib.sha256(f"{time.time()}:{entry['filename']}".encode()).hexdigest()[:16]
                st = {
                    "kind": "archive",
                    "chat_id": entry.get("chat_id"),
                    "report": rep,
                    "tab": "summary",
                    "page": 0,
                    "detection_page": 1,
                    "filter_mode": "detections" if rep.get("threats") else "all",
                    "view": "archive",
                }
                self._inline_set(skey, st)
                self._history_add(st)
                await editable.edit(self._render_archive_page(st), reply_markup=self._archive_markup(skey))
            except asyncio.CancelledError:
                await editable.edit(self._("cancelled"), reply_markup=None)
            except Exception as exc:
                await editable.edit(
                    f"❌ <b>{'Ошибка анализа архива' if self.lang == 'ru' else 'Archive Analysis Error'}:</b> <code>{html.escape(str(exc)[:250])}</code>",
                    reply_markup=None,
                )
            finally:
                self._active_tasks.pop(tkey, None)
                self._cleanup_pending(pkey)

        self._active_tasks[tkey] = asyncio.create_task(_runner())

    async def _cb_archive_choice(self, call, pkey: str, mode: str):
        entry = self._pending_files.get(pkey)
        if not entry or not os.path.exists(entry["tmpfile"]):
            self._cleanup_pending(pkey)
            return await call.answer(self._("inline_expired"), show_alert=True)
        await call.answer()
        if mode == "unpack":
            return self._start_archive_unpack(call, pkey)

        try:
            await call.edit(self._("checking_hash", sha256=entry["sha256"]), reply_markup=None)
            allow_up = bool(self.config["auto_upload"])
            res = await self._scan_file(
                entry["sha256"],
                filepath=entry["tmpfile"],
                filename=entry["filename"],
                force=entry.get("force", False),
                allow_upload=allow_up,
            )
            if isinstance(res, dict) and res.get("error") == "not_found" and not allow_up:
                prompt = self._(
                    "upload_prompt",
                    filename=html.escape(entry["filename"][:100]),
                    size=entry["size_fmt"],
                    sha256=entry["sha256"],
                    triage=self._render_triage_block(entry.get("triage")),
                )
                return await call.edit(
                    prompt,
                    reply_markup=[
                        [{"text": self._("btn_upload_confirm"), "callback": self._cb_confirm_upload, "args": (pkey,)}],
                        [{"text": self._("btn_delete"), "callback": self._cb_delete, "args": (pkey,)}],
                    ],
                )
            if isinstance(res, dict) and res.get("error"):
                self._cleanup_pending(pkey)
                return await call.edit(self._format_api_error(res), reply_markup=None)
            state = {
                "page": 1,
                "filter_mode": "detections" if res.get("threats") else "all",
                "chat_id": entry.get("chat_id"),
                "result": res,
                "meta": {
                    "filename": entry["filename"][:120],
                    "size": entry["size_fmt"],
                    "filetype": entry["filetype"],
                    "sha256": entry["sha256"],
                    "triage": entry.get("triage"),
                },
            }
            skey = self._state_key(res)
            self._inline_set(skey, state)
            self._history_add(state)
            await call.edit(self._render_result_text(state), reply_markup=self._build_markup(skey))
            self._cleanup_pending(pkey)
        except Exception as exc:
            self._cleanup_pending(pkey)
            await call.edit(f"❌ <code>{html.escape(str(exc)[:250])}</code>", reply_markup=None)

    # ------------------------------------------------------------------
    # Message & Error Formatting
    # ------------------------------------------------------------------

    async def _safe_delete(self, message, keep=None):
        if message is None:
            return
        try:
            if keep is not None and (
                message is keep
                or (
                    getattr(message, "id", None) is not None
                    and getattr(message, "id", None) == getattr(keep, "id", None)
                    and getattr(message, "chat_id", None) == getattr(keep, "chat_id", None)
                )
            ):
                return
            if delete := getattr(message, "delete", None):
                await delete()
        except Exception:
            pass

    async def _safe_edit_message(self, status, command_msg, text, **kwargs):
        if status is not None and hasattr(status, "edit"):
            try:
                await status.edit(text, **kwargs)
                return status
            except Exception as exc:
                if "MessageNotModified" in type(exc).__name__:
                    return status
        try:
            return await utils.answer(command_msg, text)
        except Exception:
            if (cid := getattr(command_msg, "chat_id", None)) and self.client:
                return await self.client.send_message(cid, text)
            raise

    def _error_summary_text(self, key: str) -> str:
        ru = self.lang == "ru"
        return {
            "auth": "Ключ доступа VirusTotal API отсутствует или отклонён." if ru else "VirusTotal API key is missing or rejected.",
            "bad_request": "Некорректные параметры запроса." if ru else "Invalid request or parameters.",
            "forbidden": "Доступ запрещён ограничениями тарифа или правами API." if ru else "Access denied by API permissions or plan limits.",
            "not_found": "Объект не найден в базе данных VirusTotal (это не является гарантией безопасности)." if ru else "Object not indexed in VirusTotal database (not a safety guarantee).",
            "method_not_allowed": "HTTP-метод не поддерживается указанным конечным узлом." if ru else "HTTP method is not supported by this endpoint.",
            "timeout": "Превышено время ожидания ответа от сервера." if ru else "Request timed out.",
            "conflict": "Конфликт с текущим состоянием объекта или анализа." if ru else "Conflict with the current object or analysis state.",
            "payload_too_large": "Размер передаваемых данных превышает допустимый предел." if ru else "Request payload exceeds the maximum limit.",
            "unsupported_media": "Неподдерживаемый тип содержимого." if ru else "Unsupported media type.",
            "unprocessable": "Сервис не смог обработать переданное содержимое." if ru else "The service could not process the submitted content.",
            "ratelimit": "Исчерпан лимит запросов VirusTotal API." if ru else "VirusTotal API rate limit reached.",
            "server": "Внутренняя ошибка сервера VirusTotal." if ru else "VirusTotal internal server error.",
            "network": "Сетевая ошибка при обращении к VirusTotal API." if ru else "Network error while contacting VirusTotal API.",
            "connection_error": "Не удалось установить соединение: проверьте сеть, DNS или параметры прокси." if ru else "Connection failed: check network, DNS, or proxy settings.",
            "tls_error": "Ошибка проверки TLS-сертификата." if ru else "TLS certificate validation failed.",
            "request_data": "Ошибка чтения локального файла или подготовки запроса." if ru else "Failed to read local file or prepare request.",
            "parse": "Не удалось разобрать ответ VirusTotal API." if ru else "Failed to parse VirusTotal API response.",
            "invalid_response": "API вернул неожиданный формат ответа." if ru else "API returned an unexpected response format.",
            "too_big": "Размер объекта превышает допустимый предел 650 МБ." if ru else "File size exceeds the 650 MB limit.",
            "upload_url": "Не удалось получить адрес загрузки для крупного файла." if ru else "Could not obtain large-file upload URL.",
            "report_not_ready": "Анализ завершён, но отчёт ещё находится в очереди индексации." if ru else "Analysis completed, but the report is still indexing.",
            "archive_empty": "В архиве отсутствуют файлы, пригодные для проверки." if ru else "No scannable files were found inside the archive.",
            "http_error": "Необработанная ошибка протокола HTTP." if ru else "Unhandled HTTP error.",
        }.get(key, "Внутренняя ошибка модуля или API." if ru else "Internal module or API error.")

    def _format_api_error_plain(self, err) -> str:
        d = err if isinstance(err, dict) else {"error": str(err)}
        parts = [self._error_summary_text(str(d.get("error") or "internal"))]
        if d.get("http_status"):
            parts.append(f"HTTP {int(d['http_status'])}")
        if d.get("api_message"):
            parts.append(str(d["api_message"])[:200])
        return " · ".join(parts)

    def _format_api_error(self, err) -> str:
        d = err if isinstance(err, dict) else {"error": str(err)}
        ru = self.lang == "ru"
        head = f"❌ <b>{'Ошибка анализа' if ru else 'Analysis Error'}:</b> {self._error_summary_text(str(d.get('error') or 'internal'))}"
        details = []
        if d.get("http_status"):
            details.append(f"▪ HTTP: <code>{int(d['http_status'])}</code>")
        if d.get("api_code"):
            details.append(f"▪ {'Код VirusTotal' if ru else 'VirusTotal code'}: <code>{html.escape(str(d['api_code'])[:120])}</code>")
        if d.get("api_message"):
            details.append(f"▪ {'Сообщение API' if ru else 'API message'}: <code>{html.escape(str(d['api_message'])[:350])}</code>")
        return (head + "\n" + self._q("\n".join(details), True)) if details else head

    async def _show_error(self, status, err, cmd_msg=None):
        await self._safe_edit_message(status, cmd_msg or status, self._format_api_error(err))

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    @loader.command()
    async def vthelpcmd(self, msg):
        """Вывести справочное руководство по командам и параметрам модуля"""
        await utils.answer(msg, self._("help_text", prefix=self.prefix))

    @loader.command()
    async def vtstatuscmd(self, msg):
        """Показать диагностику модуля, локального кэша и квот VirusTotal API"""
        ru, keys = self.lang == "ru", self._api_keys()
        info = [
            f"▪ <b>{'Настроенных ключей API' if ru else 'Configured API keys'}:</b> {len(keys)}",
            f"▪ <b>{'Записей в локальном кэше' if ru else 'Local cache entries'}:</b> {len(self.cache)} ({'время жизни' if ru else 'TTL'}: {CACHE_TTL // 60} {'минут' if ru else 'minutes'})",
            f"▪ <b>{'Активных интерактивных сессий' if ru else 'Active interactive states'}:</b> {len(self.inline_states)}",
            f"▪ <b>{'Записей в журнале проверок' if ru else 'Audit log entries'}:</b> {len(self.history)} / {MAX_HISTORY_ITEMS}",
            f"▪ <b>{'Автоматическая отправка (auto_upload)' if ru else 'Automatic upload (auto_upload)'}:</b> {'✅ Включена' if self.config['auto_upload'] and ru else ('✅ Enabled' if self.config['auto_upload'] else ('🔒 Отключена' if ru else '🔒 Disabled'))}",
            f"▪ <b>{'Автораспаковка архивов (auto_unpack_archives)' if ru else 'Auto archive extraction'}:</b> {'✅ Включена' if self.config['auto_unpack_archives'] and ru else ('✅ Enabled' if self.config['auto_unpack_archives'] else ('Отключена' if ru else 'Disabled'))} ({'лимит файлов' if ru else 'file limit'}: {self.config['max_archive_files']})",
            f"▪ <b>{'Прокси-сервер' if ru else 'Proxy server'}:</b> {'✅ Настроен' if self._proxy() and ru else ('✅ Configured' if self._proxy() else ('Не используется' if ru else 'Not configured'))}",
            f"▪ <b>{'Поддержка форматов 7Z / RAR' if ru else '7Z / RAR format support'}:</b> {'✅' if py7zr else '❌'} / {'✅' if rarfile else '❌'}",
        ]
        blocks = [f"🛡️ <b>VIRUSTOTAL CHECKER · {'ДИАГНОСТИКА' if ru else 'DIAGNOSTICS'}</b>", self._q("\n".join(info), True)]
        if keys:
            qd = await self._request("GET", f"{VT_API}/users/{keys[0]}/overall_quotas", retry=0, api_key_override=keys[0])
            if isinstance(qd, dict) and not qd.get("error"):
                quotas = qd.get("data") or {}
                qlines = []
                for qk, label in (
                    ("api_requests_hourly", "Лимит в час" if ru else "Hourly quota"),
                    ("api_requests_daily", "Лимит в сутки" if ru else "Daily quota"),
                    ("api_requests_monthly", "Лимит в месяц" if ru else "Monthly quota"),
                ):
                    grp = (quotas.get(qk) or {}).get("user") or {}
                    if "used" in grp and "allowed" in grp:
                        qlines.append(f"▪ <b>{label}:</b> <code>{grp['used']} / {grp['allowed']}</code>")
                if qlines:
                    blocks.append(f"📊 <b>{'Квоты VirusTotal API (ключ №1)' if ru else 'VirusTotal API Quotas (Key #1)'}</b>\n" + self._q("\n".join(qlines), True))
        await utils.answer(msg, "\n\n".join(blocks))

    @loader.command()
    async def vttriagecmd(self, msg):
        """Выполнить локальный первичный анализ файла без обращения к VirusTotal API"""
        reply = await msg.get_reply_message() if msg.reply_to else None
        if not reply or not getattr(reply, "document", None):
            return await utils.answer(msg, self._("no_input"))
        status = await utils.answer(msg, self._("downloading"))
        tmpdir = tempfile.mkdtemp(prefix="vt_dl_")
        tmpfile = None
        try:
            tmpfile = await self.client.download_media(reply, tmpdir)
            if not tmpfile or not os.path.exists(tmpfile):
                return await self._safe_edit_message(status, msg, self._("download_error", error="unknown"))
            fname = next((a.file_name for a in (getattr(reply.document, "attributes", []) or []) if getattr(a, "file_name", None)), "unknown")
            triage = await asyncio.to_thread(self._local_triage, tmpfile, fname)
            ru = self.lang == "ru"
            txt = (
                f"🔬 <b>{'ЛОКАЛЬНЫЙ ПЕРВИЧНЫЙ АНАЛИЗ ФАЙЛА' if ru else 'LOCAL STATIC FILE TRIAGE'}</b>\n\n"
                f"📄 <b>{'Имя файла' if ru else 'Filename'}:</b> {html.escape(fname[:120])}\n"
                f"📦 <b>{'Размер' if ru else 'Size'}:</b> {self._format_size(triage['size'])} ({triage['size']} {'байт' if ru else 'bytes'})"
                f"{self._render_triage_block(triage, include_hashes=True)}"
            )
            await self._safe_edit_message(status, msg, txt)
        except Exception as exc:
            await self._safe_edit_message(status, msg, f"❌ <code>{html.escape(str(exc)[:250])}</code>")
        finally:
            self._cleanup_temp_path(tmpfile, tmpdir)

    @loader.command()
    async def vthistorycmd(self, msg):
        """Открыть журнал проверок с поддержкой поиска и фильтрации"""
        if not self.history:
            return await utils.answer(msg, self._("history_empty"))
        q = utils.get_args_raw(msg).strip()[:64]
        hdr = self._("history_title") + (f" · 🔍 <code>{html.escape(q)}</code>" if q else "")
        txt = hdr + "\n\n" + (self._("history_list_hint") if self._filtered_history(q, False) else self._("history_empty_filter"))
        if hasattr(self, "inline") and hasattr(self.inline, "form"):
            return await self.inline.form(text=txt, message=msg, reply_markup=self._history_list_markup(1, q, False))
        await utils.answer(msg, txt)

    @loader.command()
    async def chashcmd(self, msg):
        """Проверить контрольную сумму файла (MD5, SHA-1 или SHA-256)"""
        await self._run_check(msg, hash_mode=True)

    @loader.command()
    async def vtcheckcmd(self, msg):
        """Проверить файл, архив, URL, IP-адрес, домен или контрольную сумму через VirusTotal"""
        await self._run_check(msg, hash_mode=False)

    # ------------------------------------------------------------------
    # Main Analysis Dispatcher & Abortable Batch Runner
    # ------------------------------------------------------------------

    def _parse_flags(self, raw: str) -> Tuple[bool, bool, str]:
        force, unpack, rest = False, False, []
        for tok in (raw or "").split():
            if tok in ("-f", "--force"):
                force = True
            elif tok in ("-u", "--unpack"):
                unpack = True
            else:
                rest.append(tok)
        return force, unpack, " ".join(rest).strip()

    async def _scan_single_target(self, msg, kind: str, value: str, force: bool):
        if kind == "hash":
            st = await utils.answer(msg, self._("checking_hash", sha256=value))
            res = await self._scan_file(value, force=force, report_type="hash", allow_upload=False)
            if isinstance(res, dict) and res.get("error"):
                return await self._show_error(st, res, msg)
            vtm = res.get("vt_meta") or {}
            state = {
                "page": 1,
                "result": res,
                "meta": {
                    "filename": vtm.get("filename") or "unknown",
                    "size": self._format_size(vtm["size"]) if vtm.get("size") is not None else "—",
                    "filetype": vtm.get("filetype") or "Unknown",
                    "sha256": res.get("sha256", value),
                },
            }
        elif kind == "url":
            st = await utils.answer(msg, self._("checking_url", url=html.escape(value[:200])))
            res = await self._scan_url(value, force=force)
            if isinstance(res, dict) and res.get("error"):
                return await self._show_error(st, res, msg)
            state = {"page": 1, "result": res, "meta": {"url": value, "filetype": "URL"}}
        else:
            st = await utils.answer(msg, self._("checking_ip" if kind == "ip" else "checking_domain", **{kind: html.escape(value)}))
            res = await self._scan_ip_or_domain(kind, value, force=force)
            if isinstance(res, dict) and res.get("error"):
                return await self._show_error(st, res, msg)
            state = {"page": 1, "result": res, "meta": {kind: value, "filetype": kind.upper()}}
        await self._safe_delete(st, keep=msg)
        await self._answer_inline(msg, state)

    async def _run_batch(self, msg, targets: List[Tuple[str, str]], force: bool):
        ru = self.lang == "ru"
        tkey = "batch_" + hashlib.md5(f"{time.time()}:{len(targets)}".encode()).hexdigest()[:12]
        cancel_kb = [[{"text": self._("btn_cancel"), "callback": self._cb_cancel_task, "args": (tkey,)}]]

        editable = None
        if hasattr(self, "inline") and hasattr(self.inline, "form"):
            try:
                editable = await self.inline.form(
                    text=f"📦 <b>{'Пакетный анализ индикаторов' if ru else 'Batch Indicator Analysis'}:</b> 0 / {len(targets)}...",
                    message=msg,
                    reply_markup=cancel_kb,
                )
            except Exception:
                editable = None

        status_fallback = None
        if editable is None:
            status_fallback = await utils.answer(
                msg,
                f"📦 <b>{'Пакетный анализ индикаторов' if ru else 'Batch Indicator Analysis'}:</b> 0 / {len(targets)}...",
            )

        async def _update(text: str, markup=None):
            if editable is not None:
                try:
                    await editable.edit(text, reply_markup=markup)
                    return
                except Exception:
                    pass
            await self._safe_edit_message(status_fallback, msg, text)

        async def _runner():
            try:
                rows = []
                for idx, (kind, val) in enumerate(targets, 1):
                    if kind == "hash":
                        res = await self._scan_file(val, force=force, report_type="hash", allow_upload=False)
                    elif kind == "url":
                        res = await self._scan_url(val, force=force)
                    else:
                        res = await self._scan_ip_or_domain(kind, val, force=force)

                    if isinstance(res, dict) and res.get("error"):
                        rows.append(
                            f"▪ {idx}. ⚠️ <code>{html.escape(val[:70])}</code> — "
                            f"<i>{html.escape(self._error_summary_text(str(res['error'])))}</i>"
                        )
                    else:
                        s = res.get("stats", {})
                        m, su = int(s.get("malicious", 0) or 0), int(s.get("suspicious", 0) or 0)
                        tot = sum(int(v or 0) for v in s.values() if isinstance(v, (int, float)))
                        icon = "🔴" if m else ("🟡" if su else "🟢")
                        verdict = (
                            f"<b>{m}</b> вредоносных, <b>{su}</b> подозрительных из {tot}"
                            if ru
                            else f"<b>{m}</b> malicious, <b>{su}</b> suspicious of {tot}"
                        )
                        rows.append(
                            f"▪ {idx}. {icon} <a href='{html.escape(self._report_url(res))}'>{html.escape(val[:65])}</a> "
                            f"({kind.upper()}) — {verdict}"
                        )
                    if idx < len(targets):
                        await _update(
                            f"📦 <b>{'Пакетный анализ индикаторов' if ru else 'Batch Indicator Analysis'}:</b> {idx} / {len(targets)}...",
                            markup=cancel_kb,
                        )
                final_text = (
                    f"🛡️ <b>{'ПАКЕТНЫЙ ОТЧЁТ VIRUSTOTAL' if ru else 'VIRUSTOTAL BATCH REPORT'}</b> ({len(targets)})\n\n"
                    + self._q("\n".join(rows), True)
                )
                close_kb = [[{"text": self._("btn_delete"), "callback": self._cb_delete_message, "args": ()}]] if editable else None
                await _update(final_text, markup=close_kb)
            except asyncio.CancelledError:
                await _update(self._("cancelled"), markup=None)
            except Exception as exc:
                await _update(f"❌ <b>Ошибка пакетного анализа:</b> <code>{html.escape(str(exc)[:250])}</code>", markup=None)
            finally:
                self._active_tasks.pop(tkey, None)

        self._active_tasks[tkey] = asyncio.create_task(_runner())

    async def _run_check(self, msg, hash_mode: bool = False):
        if not self.api_key:
            return await utils.answer(msg, self._("config_missing"))
        self._cleanup_expired_pending()
        tmpdir, tmpfile, keep_tmp = None, None, False

        try:
            force, unpack_flag, clean_args = self._parse_flags(utils.get_args_raw(msg))
            reply = await msg.get_reply_message() if msg.reply_to else None

            if hash_mode:
                cand = clean_args.split()[0] if clean_args else ""
                if not cand and reply:
                    rtxt = getattr(reply, "text", None) or getattr(reply, "raw_text", None) or ""
                    cand = next((v for k, v in self._extract_targets(rtxt) if k == "hash"), "")
                if not self._is_hash(cand):
                    return await utils.answer(msg, self._("invalid_hash"))
                return await self._scan_single_target(msg, "hash", cand.lower(), force)

            if reply and getattr(reply, "document", None):
                password = clean_args.split(maxsplit=1)[0][:256] if clean_args else None
                status = await utils.answer(msg, self._("downloading"))
                tmpdir = tempfile.mkdtemp(prefix="vt_dl_")
                try:
                    tmpfile = await self.client.download_media(reply, tmpdir)
                except Exception as exc:
                    return await self._safe_edit_message(status, msg, self._("download_error", error=html.escape(str(exc)[:120])))
                if not tmpfile or not os.path.exists(tmpfile):
                    return await self._safe_edit_message(status, msg, self._("download_error", error="unknown"))

                size = os.path.getsize(tmpfile)
                size_fmt = self._format_size(size)
                if size > MAX_FILE_SIZE_HARD:
                    return await self._safe_edit_message(status, msg, self._("too_big", size=size_fmt))

                fname = next((a.file_name for a in (getattr(reply.document, "attributes", []) or []) if getattr(a, "file_name", None)), "unknown")
                ftype = self._get_file_type(fname)
                triage = await asyncio.to_thread(self._local_triage, tmpfile, fname)
                sha256 = triage["sha256"]

                if await asyncio.to_thread(self._detect_archive_kind, tmpfile, fname):
                    pkey = "pend_" + hashlib.md5(f"{time.time()}:{sha256}".encode()).hexdigest()[:14]
                    self._pending_files[pkey] = {
                        "created_at": time.time(),
                        "tmpdir": tmpdir,
                        "tmpfile": tmpfile,
                        "filename": fname,
                        "size_fmt": size_fmt,
                        "filetype": ftype,
                        "sha256": sha256,
                        "triage": triage,
                        "password": password,
                        "force": force,
                        "chat_id": getattr(msg, "chat_id", None),
                    }
                    keep_tmp = True
                    if unpack_flag or password or self.config["auto_unpack_archives"]:
                        await self._safe_delete(status, keep=msg)
                        if hasattr(self, "inline") and hasattr(self.inline, "form"):
                            fmsg = await self.inline.form(
                                text="📦 <b>Статус:</b> инициализация анализа архива..." if self.lang == "ru" else "📦 <b>Status:</b> initializing archive analysis...",
                                message=msg,
                                reply_markup=[[{"text": self._("btn_delete"), "callback": self._cb_delete, "args": (pkey,)}]],
                            )
                            self._start_archive_unpack(fmsg, pkey)
                        else:
                            rep = await self._scan_archive(tmpfile, password, fname, archive_sha256=sha256, archive_size_fmt=size_fmt)
                            self._cleanup_pending(pkey)
                            if rep.get("error"):
                                await utils.answer(msg, self._format_api_error(rep))
                            else:
                                st = {"kind": "archive", "report": rep, "tab": "summary", "page": 0, "detection_page": 1, "view": "archive"}
                                self._history_add(st)
                                await utils.answer(msg, self._render_archive_page(st))
                        return
                    prompt = self._("archive_prompt", filename=html.escape(fname[:100]), size=size_fmt, sha256=sha256, triage=self._render_triage_block(triage))
                    await self._safe_delete(status, keep=msg)
                    if hasattr(self, "inline") and hasattr(self.inline, "form"):
                        return await self.inline.form(
                            text=prompt,
                            message=msg,
                            reply_markup=[
                                [{"text": self._("btn_archive_as_file"), "callback": self._cb_archive_choice, "args": (pkey, "file")}],
                                [{"text": self._("btn_archive_unpack"), "callback": self._cb_archive_choice, "args": (pkey, "unpack")}],
                                [{"text": self._("btn_delete"), "callback": self._cb_delete, "args": (pkey,)}],
                            ],
                        )
                    self._cleanup_pending(pkey)
                    keep_tmp = False

                allow_up = bool(self.config["auto_upload"])
                status = await self._safe_edit_message(
                    status,
                    msg,
                    self._("reanalyzing_file", target=sha256)
                    if force
                    else (
                        self._("uploading", filename=html.escape(fname[:80]), size=size_fmt)
                        if allow_up
                        else self._("checking_hash", sha256=sha256)
                    ),
                )
                res = await self._scan_file(sha256, filepath=tmpfile, filename=fname, force=force, allow_upload=allow_up)

                if isinstance(res, dict) and res.get("error") == "not_found" and not allow_up:
                    pkey = "up_" + hashlib.md5(f"{time.time()}:{sha256}".encode()).hexdigest()[:14]
                    self._pending_files[pkey] = {
                        "created_at": time.time(),
                        "tmpdir": tmpdir,
                        "tmpfile": tmpfile,
                        "filename": fname,
                        "size_fmt": size_fmt,
                        "filetype": ftype,
                        "sha256": sha256,
                        "triage": triage,
                        "force": force,
                        "chat_id": getattr(msg, "chat_id", None),
                    }
                    keep_tmp = True
                    prompt = self._("upload_prompt", filename=html.escape(fname[:100]), size=size_fmt, sha256=sha256, triage=self._render_triage_block(triage))
                    await self._safe_delete(status, keep=msg)
                    if hasattr(self, "inline") and hasattr(self.inline, "form"):
                        return await self.inline.form(
                            text=prompt,
                            message=msg,
                            reply_markup=[
                                [{"text": self._("btn_upload_confirm"), "callback": self._cb_confirm_upload, "args": (pkey,)}],
                                [{"text": self._("btn_delete"), "callback": self._cb_delete, "args": (pkey,)}],
                            ],
                        )
                    self._cleanup_pending(pkey)
                    return await utils.answer(msg, prompt)

                if isinstance(res, dict) and res.get("error"):
                    return await self._show_error(status, res, msg)

                await self._safe_delete(status, keep=msg)
                return await self._answer_inline(
                    msg,
                    {
                        "page": 1,
                        "result": res,
                        "meta": {"filename": fname[:120], "size": size_fmt, "filetype": ftype, "sha256": sha256, "triage": triage},
                    },
                )

            targets = self._extract_targets(clean_args) or (
                self._extract_targets(getattr(reply, "text", None) or getattr(reply, "raw_text", None) or "") if reply else []
            )
            if not targets:
                return await utils.answer(msg, self._("no_input"))
            if len(targets) == 1:
                await self._scan_single_target(msg, targets[0][0], targets[0][1], force)
            else:
                await self._run_batch(msg, targets, force)
        except Exception as exc:
            await utils.answer(
                msg,
                self._format_api_error({"error": "internal", "api_code": type(exc).__name__, "api_message": str(exc)[:350]}),
            )
        finally:
            if not keep_tmp:
                self._cleanup_temp_path(tmpfile, tmpdir)
