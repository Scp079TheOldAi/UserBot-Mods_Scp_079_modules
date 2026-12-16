# meta developer: @Scp079Modules
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/linktools_banner.jpg
# meta desc: URL management, redirect inspection, tracker stripping, and QR code processing suite
# License: MIT - You can modify this file but must keep author credit
# scope: hikka_min 1.6.2

import asyncio
import hashlib
import html
import io
import ipaddress
import logging
import math
import os
import re
import shutil
import socket
import tempfile
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Tuple
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit, urlunsplit

import aiohttp
from hikkatl.types import Message

try:
    from .. import loader, utils
    from ..inline.types import InlineCall
except ImportError:
    from hikka import loader, utils
    from hikka.inline.types import InlineCall

try:
    import qrcode
except ImportError:
    qrcode = None

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
    np = None

try:
    from PIL import Image, ImageOps
except ImportError:
    Image = None
    ImageOps = None

try:
    from pyzbar.pyzbar import decode as pyzbar_decode
except ImportError:
    pyzbar_decode = None


logger = logging.getLogger(__name__)

API_USER_AGENT = "LinkToolsHikka/3.0 (https://t.me/Scp079Modules; aiohttp)"
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

CACHE_MAX_SIZE = 300
CACHE_TTL = 1800
HISTORY_MAX_SIZE = 100
STATE_MAX_SIZE = 120
MAX_BATCH_URLS = 8
BATCH_CONCURRENCY = 4
MAX_QR_IMAGE_BYTES = 10 * 1024 * 1024
MAX_HTML_SNIPPET_BYTES = 48 * 1024
MAX_BUTTON_URL_LEN = 2048

PROVIDERS: Dict[str, Dict[str, Any]] = {
    "isgd": {"name": "is.gd", "alias": True, "password": False, "max_clicks": False, "stats": True},
    "vgd": {"name": "v.gd", "alias": True, "password": False, "max_clicks": False, "stats": True},
    "spoome": {"name": "spoo.me", "alias": True, "password": True, "max_clicks": True, "stats": True},
    "dagd": {"name": "da.gd", "alias": True, "password": False, "max_clicks": False, "stats": False},
    "tinyurl": {"name": "TinyURL", "alias": False, "password": False, "max_clicks": False, "stats": False},
    "cleanuri": {"name": "CleanURI", "alias": False, "password": False, "max_clicks": False, "stats": False},
}

FALLBACK_ORDER = ("isgd", "spoome", "tinyurl", "dagd", "vgd", "cleanuri")

# Strictly ad/analytics tracking parameters safe to strip globally
TRACKING_EXACT: FrozenSet[str] = frozenset({
    "fbclid", "gclid", "dclid", "gbraid", "wbraid", "msclkid", "yclid", "ysclid",
    "twclid", "ttclid", "li_fat_id", "mc_cid", "mc_eid", "igshid", "igsh",
    "spm", "scm", "pvid", "algo_pvid", "algo_exp_id", "btsid", "ws_ab_test",
    "ref_src", "ref_url", "mkt_tok", "trk", "trkcampaign", "scid", "s_cid",
    "vero_id", "oly_enc_id", "oly_anon_id", "_hsenc", "_hsmi", "__hstc",
    "__hssc", "__hsfp", "hsctatracking", "wickedid", "rb_clickid", "sclid",
    "epik", "share_id", "share_from", "etext", "erid", "admitad_uid",
    "aff_platform", "aff_fcid", "aff_fsk", "aff_trace_key", "terminal_id",
    "afsmartredirect",
})

TRACKING_PREFIXES: Tuple[str, ...] = (
    "utm_", "ga_", "_ga", "pk_", "piwik_", "mtm_", "hsa_", "icid", "yclid_",
    "fb_", "mc_", "oly_", "vero_", "wicked", "pf_rd_", "pd_rd_",
)

# Domain-scoped tracking parameters (avoids breaking functional params like ?ref=main)
DOMAIN_TRACKING_EXACT: Dict[Tuple[str, ...], FrozenSet[str]] = {
    ("twitter.com", "x.com", "mobile.twitter.com", "fxtwitter.com", "vxtwitter.com"): frozenset({"s", "t"}),
    ("youtu.be", "youtube.com", "m.youtube.com", "music.youtube.com"): frozenset({"si", "feature", "pp"}),
    ("open.spotify.com", "spotify.com"): frozenset({"si", "nd", "context"}),
    ("ozon.ru", "wildberries.ru"): frozenset({
        "asb", "asb2", "avtc", "avte", "avts", "keywords", "sh", "from_sku", "from_url",
    }),
    ("instagram.com", "threads.net"): frozenset({"igshid", "igsh", "img_index"}),
    ("tiktok.com", "vm.tiktok.com", "vt.tiktok.com"): frozenset({"is_from_webapp", "sender_device", "sender_web_id", "_r", "_t"}),
    ("vk.com", "m.vk.com"): frozenset({"from", "ref"}),
}

AMAZON_TRACKING_EXACT: FrozenSet[str] = frozenset({
    "tag", "linkcode", "linkid", "psc", "keywords", "qid", "sr", "ref", "ref_", "crid", "sprefix",
})

URL_RE = re.compile(
    r"(?:https?://[^\s<>\"']+|(?:www\.)[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+(?:/[^\s<>\"']*)?)",
    re.IGNORECASE,
)

META_TAG_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
HTTP_EQUIV_REFRESH_RE = re.compile(
    r"""http-equiv\s*=\s*(?:["']refresh["']|refresh(?=[\s>/]))""",
    re.IGNORECASE,
)
META_CONTENT_RE = re.compile(
    r"""content\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
    re.IGNORECASE,
)
META_URL_RE = re.compile(
    r"""url\s*=\s*(?:"([^"]+)"|'([^']+)'|([^;\s"']+))""",
    re.IGNORECASE,
)
META_CHARSET_RE = re.compile(
    r"""<meta[^>]+charset\s*=\s*["']?([a-zA-Z0-9._-]+)""",
    re.IGNORECASE,
)
CT_CHARSET_RE = re.compile(r"""charset\s*=\s*["']?([a-zA-Z0-9._-]+)""", re.IGNORECASE)
JS_REDIRECT_RE = re.compile(
    r"""(?:window\.)?location(?:\.href\s*=\s*|\.(?:replace|assign)\s*\(\s*)["']((?:https?://|/)[^"'<>\s]+)["']""",
    re.IGNORECASE,
)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


# ─── Data Models ────────────────────────────────────────────


@dataclass
class ShortFlags:
    provider: Optional[str] = None
    invalid_provider: Optional[str] = None
    alias: Optional[str] = None
    password: Optional[str] = None
    max_clicks: Optional[int] = None
    clean: Optional[bool] = None


@dataclass
class RedirectHop:
    url: str
    status: Any
    ip: Optional[str] = None
    hop_type: str = "HTTP"


@dataclass
class TraceResult:
    start_url: str
    final_url: str
    cleaned_final: str
    removed_trackers: List[str] = field(default_factory=list)
    chain: List[RedirectHop] = field(default_factory=list)
    final_ip: Optional[str] = None
    final_status: Optional[int] = None
    content_type: str = ""
    title: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None


# ─── Pure Utilities ─────────────────────────────────────────


def _safe_button_url(url: str) -> Optional[str]:
    """Validates a URL for Telegram inline URL buttons (must NOT be HTML-escaped)."""
    if not url:
        return None
    u = str(url).strip()
    if len(u) > MAX_BUTTON_URL_LEN:
        return None
    if any(ord(c) <= 0x20 or ord(c) == 0x7F for c in u):
        return None
    if not re.match(r"^https?://", u, re.IGNORECASE):
        return None
    try:
        parsed = urlsplit(u)
    except Exception:
        return None
    if not parsed.hostname:
        return None
    return u


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _normalize_input_url(raw: str) -> Optional[str]:
    u = (raw or "").strip()
    if not u:
        return None

    # Strip matching wrapping delimiters
    while len(u) >= 2 and (
        (u[0], u[-1]) in (("<", ">"), ("(", ")"), ("[", "]"), ('"', '"'), ("'", "'"))
    ):
        u = u[1:-1].strip()

    u = u.lstrip("<([\"'")

    # Strip trailing punctuation and unbalanced closing brackets (preserves Wikipedia URLs)
    while u:
        last = u[-1]
        if last in ".,;:!?'\"":
            u = u[:-1]
        elif last == ")" and u.count(")") > u.count("("):
            u = u[:-1]
        elif last == "]" and u.count("]") > u.count("["):
            u = u[:-1]
        elif last == ">" and u.count(">") > u.count("<"):
            u = u[:-1]
        else:
            break

    if not u:
        return None
    if re.match(r"^www\.", u, re.IGNORECASE):
        u = "https://" + u
    if not re.match(r"^https?://", u, re.IGNORECASE):
        return None
    try:
        parsed = urlsplit(u)
    except Exception:
        return None
    host = (parsed.hostname or "").strip()
    if not host:
        return None
    if "." not in host and not _is_ip_literal(host):
        return None
    return u


def _slice_utf16(text: str, offset: int, length: int) -> str:
    """Slices a Python string using Telegram UTF-16 code unit offset and length."""
    if not text or offset < 0 or length <= 0:
        return ""
    try:
        raw = text.encode("utf-16-le")
        start = offset * 2
        end = (offset + length) * 2
        if start >= len(raw):
            return ""
        return raw[start:end].decode("utf-16-le", errors="ignore")
    except Exception:
        return ""


def _is_domain_tracker(host: str, key_lower: str) -> bool:
    if host.startswith("amazon.") or ".amazon." in host:
        if key_lower in AMAZON_TRACKING_EXACT:
            return True
    for domains, keys in DOMAIN_TRACKING_EXACT.items():
        if host in domains and key_lower in keys:
            return True
    return False


def _clean_tracking_url(url: str) -> Tuple[str, List[str]]:
    """Strips known tracking parameters from a URL. Returns (cleaned_url, removed_keys)."""
    try:
        parsed = urlsplit(url)
    except Exception:
        return url, []

    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]

    removed: List[str] = []
    kept_params: List[Tuple[str, str]] = []

    if parsed.query:
        for k, v in parse_qsl(parsed.query, keep_blank_values=True):
            kl = k.lower()
            is_tracker = (
                kl in TRACKING_EXACT
                or any(kl.startswith(p) for p in TRACKING_PREFIXES)
                or _is_domain_tracker(host, kl)
            )
            if is_tracker:
                removed.append(k)
            else:
                kept_params.append((k, v))

    new_query = urlencode(kept_params, doseq=True)
    new_frag = parsed.fragment
    if new_frag and any(new_frag.lower().startswith(p) for p in ("utm_", "fbclid", "yclid")):
        removed.append(f"#{new_frag.split('=', 1)[0]}")
        new_frag = ""

    cleaned = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, new_query, new_frag))
    return cleaned, removed


def _extract_meta_refresh_url(html_snippet: str) -> Optional[str]:
    """Extracts meta-refresh target URL regardless of attribute order."""
    for match in META_TAG_RE.finditer(html_snippet):
        tag = match.group(0)
        if not HTTP_EQUIV_REFRESH_RE.search(tag):
            continue
        cm = META_CONTENT_RE.search(tag)
        if not cm:
            continue
        content = next((g for g in cm.groups() if g is not None), "")
        um = META_URL_RE.search(content)
        if not um:
            continue
        target = next((g for g in um.groups() if g is not None), "")
        target = html.unescape(target).strip()
        if target:
            return target
    return None


def _decode_html_bytes(raw: bytes, content_type: str) -> str:
    """Decodes an HTML snippet respecting Content-Type or <meta charset>."""
    charset = None
    m_ct = CT_CHARSET_RE.search(content_type or "")
    if m_ct:
        charset = m_ct.group(1)
    else:
        head_ascii = raw[:2048].decode("ascii", errors="ignore")
        m_meta = META_CHARSET_RE.search(head_ascii)
        if m_meta:
            charset = m_meta.group(1)

    if charset:
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            pass
    return raw.decode("utf-8", errors="replace")


# ─── QR Payload Parsers ─────────────────────────────────────


def _parse_wifi_qr(payload: str) -> Optional[Dict[str, str]]:
    """Parses Wi-Fi QR payload: WIFI:T:WPA;S:SSID;P:PASS;H:false;;"""
    if not payload or not payload.upper().startswith("WIFI:"):
        return None
    body = payload[5:]
    fields: Dict[str, str] = {}
    for tok in re.split(r"(?<!\\);", body):
        if ":" not in tok:
            continue
        k, v = tok.split(":", 1)
        k = k.strip().upper()
        v = v.replace(r"\;", ";").replace(r"\:", ":").replace(r"\\", "\\")
        if k in ("S", "T", "P", "H") and v:
            fields[k] = v
    return fields if "S" in fields else None


def _parse_vcard_qr(payload: str) -> Optional[Dict[str, Any]]:
    """Parses vCard QR payload (BEGIN:VCARD ... END:VCARD)."""
    if not payload or "BEGIN:VCARD" not in payload.upper():
        return None
    info: Dict[str, Any] = {"phones": [], "emails": []}
    for raw_line in payload.splitlines():
        line = raw_line.strip()
        if ":" not in line:
            continue
        key_part, val = line.split(":", 1)
        val = val.strip()
        if not val:
            continue
        key = key_part.split(";", 1)[0].strip().upper()
        if key == "FN":
            info["name"] = val
        elif key == "N" and "name" not in info:
            parts = [p for p in val.split(";") if p]
            if parts:
                info["name"] = " ".join(parts[:2])
        elif key == "TEL" and val not in info["phones"]:
            info["phones"].append(val)
        elif key == "EMAIL" and val not in info["emails"]:
            info["emails"].append(val)
        elif key == "ORG":
            info["org"] = val.replace(";", ", ")
        elif key == "URL" and "url" not in info:
            info["url"] = val
    if info.get("name") or info["phones"] or info["emails"]:
        return info
    return None


def _parse_geo_qr(payload: str) -> Optional[Tuple[str, str]]:
    """Parses geo:lat,lon QR payload."""
    m = re.match(r"^geo:(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)", (payload or "").strip(), re.IGNORECASE)
    if not m:
        return None
    return m.group(1), m.group(2)


def _parse_otpauth_qr(payload: str) -> Optional[Dict[str, str]]:
    """Parses otpauth://totp/... or otpauth://hotp/... 2FA QR payload."""
    if not payload or not payload.lower().startswith("otpauth://"):
        return None
    try:
        parsed = urlsplit(payload)
        otp_type = (parsed.netloc or "totp").upper()
        label = unquote(parsed.path.lstrip("/"))
        params = dict(parse_qsl(parsed.query))
        issuer = params.get("issuer", "")
        account = label
        if ":" in label:
            lbl_issuer, account = label.split(":", 1)
            if not issuer:
                issuer = lbl_issuer.strip()
            account = account.strip()
        secret = params.get("secret", "")
        if not secret:
            return None
        return {
            "type": otp_type,
            "issuer": issuer or "—",
            "account": account or "—",
            "secret": secret,
        }
    except Exception:
        return None


def _parse_mailto_qr(payload: str) -> Optional[Dict[str, str]]:
    if not payload or not payload.lower().startswith("mailto:"):
        return None
    try:
        parsed = urlsplit(payload)
        addr = unquote(parsed.path).strip()
        if not addr or "@" not in addr:
            return None
        params = {k.lower(): v for k, v in parse_qsl(parsed.query)}
        return {"email": addr, "subject": params.get("subject", "").strip()}
    except Exception:
        return None


def _parse_tel_qr(payload: str) -> Optional[str]:
    if not payload or not payload.lower().startswith("tel:"):
        return None
    num = unquote(payload[4:]).strip()
    return num if num else None


# ─── Module Definition ──────────────────────────────────────


@loader.tds
class LinkToolsMod(loader.Module):
    """URL shortening, redirect inspection, tracking parameter sanitization, and QR code encoding/decoding utility."""

    strings = {
        "name": "LinkTools",
        "_cls_doc": "URL shortening, redirect chain inspection, tracking parameter sanitization, and QR code encoding/decoding utility.",
        # Configuration descriptions
        "_cfg_default_provider": "Default URL shortening service (isgd, vgd, spoome, dagd, tinyurl, cleanuri).",
        "_cfg_auto_clean_trackers": "Automatically strip tracking query parameters prior to URL shortening.",
        "_cfg_max_redirects": "Maximum number of HTTP/meta redirect hops followed during URL inspection.",
        "_cfg_allow_private_targets": "Permit redirect inspection against private, loopback, or CGNAT IP addresses (disabled by default for SSRF mitigation).",
        "_cfg_allow_online_qr_fallback": "Use remote QR API fallback (qrserver.com) when local libraries (qrcode/cv2/pyzbar) are unavailable.",
        "_cfg_timeout": "Network request timeout in seconds.",
        "_cfg_save_history": "Persist shortened URL records in the local module journal.",
        # General status & error messages
        "no_url": (
            "⚠️ <b>Input Error:</b> No valid URL specified.\n"
            "Provide a URL as an argument or reply to a message containing one.\n"
            "Documentation: <code>{prefix}linkhelp</code>"
        ),
        "processing": "⏳ <b>Status:</b> Processing request...",
        "scanning_qr": "📷 <b>Status:</b> Decoding QR code payload...",
        "generating_qr": "📱 <b>Status:</b> Generating QR code image...",
        "unshorting": "🔍 <b>Status:</b> Tracing redirect chain...",
        "loading_stats": "📊 <b>Status:</b> Fetching click analytics...",
        "session_expired": "⌛ <b>Session Expired:</b> Interactive state is no longer available. Reissue the command.",
        "no_image": "⚠️ <b>Input Error:</b> Reply to a photo, image document, or static sticker containing a QR code.",
        "qr_animated_sticker": "⚠️ <b>Unsupported Media:</b> Animated and video stickers cannot be decoded as QR codes. Use a photo or static sticker.",
        "qr_not_found": "❌ <b>Decode Failed:</b> No readable QR code was detected in the provided image.",
        "qr_offline_only": (
            "❌ <b>Engine Unavailable:</b> Local QR decoders (OpenCV / pyzbar) are not installed, "
            "and remote fallback is disabled in configuration."
        ),
        "qr_gen_offline_only": (
            "Local library <code>qrcode</code> is not installed, "
            "and remote fallback is disabled in configuration."
        ),
        "img_too_big": "❌ <b>Limit Exceeded:</b> Image payload exceeds the 10 MB maximum limit.",
        "download_failed": "❌ <b>Transfer Error:</b> Unable to retrieve the media attachment.",
        "shorten_failed": "❌ <b>Shortening Failed</b>\n<code>{error}</code>",
        "provider_no_feature": "Provider {provider} does not support password or click limits (use spoo.me).",
        "history_empty": "🕘 <b>Audit Log:</b> No shortened URL records stored.",
        "history_not_found": "<i>No matching records found.</i>",
        "record_not_found": "Record not found in the journal.",
        "record_deleted": "Record removed from journal.",
        "history_cleared": "Journal purged.",
        "url_not_found": "Target URL unavailable in session state.",
        "no_qr_data": "No payload available for QR code generation.",
        "qr_gen_err": "QR generation failed (HTTP {status}).",
        "qr_gen_exc": "QR generation error: {error}",
        "qr_api_err": "Remote QR decoder returned HTTP {status}.",
        "qr_scan_exc": "QR decoding error: {error}",
        "qr_payload_missing": "⚠️ <b>Input Error:</b> Provide text or a URL, or reply to a target message.",
        "qr_payload_too_long": "❌ <b>Limit Exceeded:</b> QR code payload must not exceed 1,500 characters.",
        "qr_send_failed": "❌ <b>Delivery Error:</b> Failed to upload QR code image: <code>{error}</code>",
        "qr_sent": "QR code sent.",
        "stats_unavailable": "Statistics unavailable.",
        "stats_invalid_url": "Malformed URL.",
        "stats_no_slug": "Unable to extract short link identifier.",
        "stats_unsupported": (
            "Click analytics are supported for <code>spoo.me</code>, <code>is.gd</code>, and <code>v.gd</code> links.\n"
            "Use <code>{prefix}unshort</code> to inspect destination URLs for other providers."
        ),
        "stats_http_err": "{host} did not return statistics (HTTP {status}).",
        "stats_bad_resp": "Invalid response structure from {host}.",
        "stats_req_err": "Request to {host} failed: {error}",
        "stats_not_logged": "Click statistics were not enabled for this {host} link at creation time.",
        "stats_parse_err": "Unable to parse statistics from {host} (link may not exist).",
        "err_unknown_provider": "Unsupported provider: {provider}",
        "err_timeout": "{provider}: request timed out",
        "err_all_failed": "All configured providers failed to respond.",
        # SSRF & Redirect tracing
        "ssrf_invalid_url": "Malformed URL syntax.",
        "ssrf_bad_scheme": "Disallowed URI scheme: {scheme}",
        "ssrf_no_host": "Missing hostname component.",
        "ssrf_bad_port": "Invalid port number.",
        "ssrf_dns_fail": "DNS resolution failed for {host}.",
        "ssrf_dns_empty": "No DNS address records found for {host}.",
        "ssrf_bad_ip": "Invalid resolved IP address: {ip}",
        "ssrf_blocked": "Access to non-global address {ip} ({host}) is blocked by SSRF policy.",
        "trace_loop": "Redirect loop detected.",
        "trace_timeout": "Remote host timed out.",
        "trace_conn_err": "Connection error: {error}",
        "trace_max_hops": "Maximum redirect limit reached ({max_hops}).",
        # Security heuristic warnings
        "warn_http": "🔓 Unencrypted transport protocol (HTTP instead of HTTPS).",
        "warn_userinfo": "⚠️ URL contains embedded credentials (@), commonly used for host obfuscation.",
        "warn_punycode_dec": "⚠️ Internationalized domain (Punycode): <code>{decoded}</code> — verify for homograph spoofing.",
        "warn_punycode": "⚠️ Internationalized domain (Punycode) — verify for character spoofing.",
        "warn_non_ascii": "⚠️ Non-ASCII characters in hostname — verify for homograph spoofing.",
        "warn_raw_ip": "⚠️ Direct IP address used instead of a domain name.",
        # Cards & UI labels
        "card_short_title": "✂️ <b>URL SHORTENED</b> · {provider}",
        "lbl_short_url": "Short URL",
        "lbl_orig_url": "Original URL",
        "lbl_saved_chars": "Length reduction",
        "unit_chars": "chars",
        "lbl_trackers_removed": "Trackers stripped ({count})",
        "lbl_protection": "Access control",
        "val_password_set": "Password protected (spoo.me)",
        "lbl_max_clicks": "Click quota",
        "batch_short_title": "✂️ <b>BATCH URL SHORTENING</b> ({count})",
        "card_unshort_title": "🔍 <b>URL INSPECTION REPORT</b> · Redirects: <code>{hops}</code>",
        "lbl_final_url": "Destination URL",
        "lbl_domain": "Resolved host",
        "lbl_http_status": "HTTP status",
        "lbl_page_title": "Document title",
        "hdr_spoof_alert": "🚨 <b>HYPERLINK SPOOFING DETECTED:</b>",
        "lbl_visible": "Displayed",
        "lbl_actual": "Target",
        "hdr_sec_warnings": "⚠️ <b>Security Advisories:</b>",
        "lbl_trackers_found": "Tracking parameters detected",
        "lbl_note": "Notice",
        "hdr_redirect_chain": "↪️ Redirect Chain:",
        "batch_clean_title": "🧹 <b>BATCH URL SANITIZATION</b> ({count})",
        "batch_clean_removed": "stripped: {count}",
        "batch_clean_none": "clean",
        "clean_done_title": "🧹 <b>URL SANITIZED</b>",
        "lbl_clean_url": "Sanitized URL",
        "lbl_removed_params": "Removed parameters ({count})",
        "clean_none_title": "✅ <b>NO TRACKING PARAMETERS DETECTED</b>",
        "clean_view_title": "🧹 <b>SANITIZED URL</b>",
        "qr_caption": "📱 <b>QR CODE</b>",
        "qr_decoded_title": "📷 <b>QR CODE DECODED</b> (<i>{engine}</i>)",
        "qr_engine_local": "local",
        "qr_engine_cloud": "remote API",
        "lbl_url": "URL",
        "hdr_sec_check": "⚠️ <b>Security Analysis:</b>",
        "qr_trackers_note": "🧹 <i>Tracking parameters detected: {count}</i>",
        "qr_more_codes": "<i>Additional QR codes detected in image: {count}</i>",
        "qr_wifi_title": "📶 <b>WI-FI CONFIGURATION QR</b> (<i>{engine}</i>)",
        "lbl_ssid": "Network (SSID)",
        "lbl_auth": "Security",
        "lbl_password": "Password",
        "lbl_hidden_net": "Hidden SSID",
        "val_yes": "Yes",
        "qr_vcard_title": "👤 <b>CONTACT CARD (vCard)</b> (<i>{engine}</i>)",
        "lbl_contact_name": "Name",
        "lbl_phone": "Phone",
        "lbl_email": "Email",
        "lbl_org": "Organization",
        "qr_geo_title": "📍 <b>GEOGRAPHIC COORDINATES</b> (<i>{engine}</i>)",
        "lbl_coords": "Coordinates",
        "btn_open_map": "🗺 Open Map",
        "qr_otp_title": "🔐 <b>2FA / OTP TOKEN</b> (<i>{engine}</i>)",
        "lbl_otp_type": "Type",
        "lbl_otp_issuer": "Issuer",
        "lbl_otp_account": "Account",
        "lbl_otp_secret": "Secret",
        "qr_mailto_title": "✉️ <b>EMAIL ADDRESS (QR)</b> (<i>{engine}</i>)",
        "lbl_subject": "Subject",
        "qr_tel_title": "📞 <b>PHONE NUMBER (QR)</b> (<i>{engine}</i>)",
        "stats_title": "📊 <b>LINK ANALYTICS</b> ({host})",
        "lbl_destination": "Destination",
        "lbl_total_clicks": "Total clicks",
        "lbl_unique_clicks": "unique: <code>{count}</code>",
        "lbl_created": "Created",
        "lbl_last_click": "Last click",
        "lbl_countries": "Top regions",
        "lbl_open_charts": "Open full analytics on {host}",
        "hist_title": "🕘 <b>LINKTOOLS AUDIT LOG</b>",
        "hist_page": "page {page}/{total}",
        "hist_entry_title": "🔗 <b>AUDIT LOG ENTRY</b> ({provider})",
        "hist_clear_confirm": "⚠️ <b>Confirmation Required</b>\nPermanently purge all entries from the LinkTools journal?",
        # Buttons & callback status
        "btn_open": "🌐 Open",
        "btn_qr": "📱 QR Code",
        "btn_unshort": "🔍 Inspect",
        "btn_shorten": "✂️ Shorten",
        "btn_stats": "📊 Stats",
        "btn_clean": "🧹 Sanitized URL",
        "btn_clean_short": "🧹 Strip Trackers",
        "btn_close": "✖️ Close",
        "btn_back": "⬅️ Back",
        "btn_delete": "🗑 Delete",
        "btn_clear_all": "🧹 Purge All",
        "btn_confirm_yes": "✅ Confirm",
        "btn_confirm_no": "❌ Cancel",
        "cb_reshortening": "⏳ <b>Status:</b> Shortening via {provider}...",
        "cb_shortening": "⏳ <b>Status:</b> Shortening URL...",
        "cb_error": "Error: {error}",
        # Help
        "help_engine_local": "✅ local",
        "help_engine_cloud": "🌐 remote API",
        "help_text": (
            "🔗 <b>LINKTOOLS v3 · REFERENCE MANUAL</b>\n\n"
            "Utility suite for URL shortening, redirect chain inspection, tracking parameter removal, "
            "and QR code encoding/decoding.\n\n"
            "<blockquote expandable>"
            "▪ <b>{prefix}short</b> [flags] &lt;url&gt; — shorten one or up to 8 URLs (supports reply and hidden links)\n"
            "   Flags: <code>-s isgd|vgd|spoome|dagd|tinyurl|cleanuri</code>, "
            "<code>-a alias</code>, <code>-p password</code>, <code>-m max_clicks</code>, <code>-c</code>/<code>--raw</code>\n"
            "▪ <b>{prefix}unshort</b> &lt;url&gt; — trace HTTP/Meta/JS redirects, resolve destination host/IP, and inspect security indicators\n"
            "▪ <b>{prefix}cleanlink</b> &lt;url&gt; — strip tracking parameters (UTM, fbclid, yclid, domain trackers)\n"
            "▪ <b>{prefix}qr</b> [-inv] &lt;text|url&gt; — generate PNG QR code (engine: {gen_engine}; <code>-inv</code> for dark theme)\n"
            "▪ <b>{prefix}qrscan</b> (reply to photo/static sticker) — decode QR payloads (URL, Wi-Fi, vCard, 2FA, Geo; engine: {scan_engine})\n"
            "▪ <b>{prefix}shortstats</b> &lt;url&gt; — retrieve click statistics (spoo.me, is.gd, v.gd)\n"
            "▪ <b>{prefix}linkhistory</b> [query] — browse, filter, and manage the audit log\n"
            "▪ <b>{prefix}config LinkTools</b> — configure default provider, SSRF policy, and tracker stripping"
            "</blockquote>"
        ),
    }

    strings_ru = {
        "name": "LinkTools",
        "_cls_doc": "Программный модуль для сокращения URL, трассировки перенаправлений, удаления трекеров, а также генерации и декодирования QR-кодов.",
        "_cfg_default_provider": "Сервис сокращения ссылок по умолчанию (isgd, vgd, spoome, dagd, tinyurl, cleanuri).",
        "_cfg_auto_clean_trackers": "Автоматически удалять параметры отслеживания (UTM и др.) перед сокращением ссылки.",
        "_cfg_max_redirects": "Максимальное количество перенаправлений (HTTP/meta/JS) при анализе ссылки.",
        "_cfg_allow_private_targets": "Разрешить проверку перенаправлений на приватные, локальные и CGNAT IP-адреса (отключено для защиты от SSRF).",
        "_cfg_allow_online_qr_fallback": "Использовать удалённый API (qrserver.com) при отсутствии локальных библиотек QR (qrcode/cv2/pyzbar).",
        "_cfg_timeout": "Таймаут сетевых запросов в секундах.",
        "_cfg_save_history": "Сохранять сокращённые ссылки в локальном журнале модуля.",
        "no_url": (
            "⚠️ <b>Ошибка ввода:</b> URL-адрес не указан.\n"
            "Передайте ссылку в аргументе команды или ответьте на сообщение со ссылкой.\n"
            "Справочное руководство: <code>{prefix}linkhelp</code>"
        ),
        "processing": "⏳ <b>Статус:</b> выполняется обработка запроса...",
        "scanning_qr": "📷 <b>Статус:</b> выполняется декодирование QR-кода...",
        "generating_qr": "📱 <b>Статус:</b> выполняется генерация изображения QR-кода...",
        "unshorting": "🔍 <b>Статус:</b> выполняется трассировка цепочки перенаправлений...",
        "loading_stats": "📊 <b>Статус:</b> загрузка статистики переходов...",
        "session_expired": "⌛ <b>Сессия завершена:</b> срок действия интерактивного состояния истёк. Выполните команду повторно.",
        "no_image": "⚠️ <b>Ошибка ввода:</b> ответьте на фотографию, изображение-файл или статичный стикер с QR-кодом.",
        "qr_animated_sticker": "⚠️ <b>Неподдерживаемый формат:</b> анимированные и видео-стикеры не поддерживаются. Используйте фото или статичный стикер.",
        "qr_not_found": "❌ <b>Ошибка декодирования:</b> на изображении не обнаружен читаемый QR-код.",
        "qr_offline_only": (
            "❌ <b>Модуль декодирования недоступен:</b> локальные библиотеки (OpenCV / pyzbar) не установлены, "
            "а использование удалённого API отключено в конфигурации."
        ),
        "qr_gen_offline_only": (
            "Локальная библиотека <code>qrcode</code> не установлена, "
            "а использование удалённого API отключено в конфигурации."
        ),
        "img_too_big": "❌ <b>Превышен лимит:</b> размер изображения превышает допустимый предел 10 МБ.",
        "download_failed": "❌ <b>Ошибка загрузки:</b> не удалось получить медиафайл с серверов Telegram.",
        "shorten_failed": "❌ <b>Ошибка сокращения ссылки</b>\n<code>{error}</code>",
        "provider_no_feature": "Провайдер {provider} не поддерживает пароль или лимит переходов (используйте spoo.me).",
        "history_empty": "🕘 <b>Журнал операций:</b> записи о сокращённых ссылках отсутствуют.",
        "history_not_found": "<i>Записи, соответствующие условиям поиска, не найдены.</i>",
        "record_not_found": "Запись не найдена в журнале.",
        "record_deleted": "Запись удалена из журнала.",
        "history_cleared": "Журнал очищен.",
        "url_not_found": "Целевой URL отсутствует в состоянии сессии.",
        "no_qr_data": "Отсутствуют данные для генерации QR-кода.",
        "qr_gen_err": "Ошибка генерации QR-кода (HTTP {status}).",
        "qr_gen_exc": "Ошибка генерации QR-кода: {error}",
        "qr_api_err": "Удалённый декодер QR вернул HTTP {status}.",
        "qr_scan_exc": "Ошибка декодирования QR-кода: {error}",
        "qr_payload_missing": "⚠️ <b>Ошибка ввода:</b> укажите текст или URL, либо ответьте на целевое сообщение.",
        "qr_payload_too_long": "❌ <b>Превышен лимит:</b> длина данных для QR-кода не должна превышать 1 500 символов.",
        "qr_send_failed": "❌ <b>Ошибка отправки:</b> не удалось передать изображение QR-кода: <code>{error}</code>",
        "qr_sent": "QR-код отправлен.",
        "stats_unavailable": "Статистика недоступна.",
        "stats_invalid_url": "Некорректный формат URL.",
        "stats_no_slug": "Не удалось извлечь идентификатор короткой ссылки.",
        "stats_unsupported": (
            "Статистика переходов поддерживается для ссылок <code>spoo.me</code>, <code>is.gd</code> и <code>v.gd</code>.\n"
            "Для анализа назначения ссылок других сервисов используйте <code>{prefix}unshort</code>."
        ),
        "stats_http_err": "Сервис {host} не вернул статистику (HTTP {status}).",
        "stats_bad_resp": "Некорректная структура ответа от {host}.",
        "stats_req_err": "Сбой запроса к {host}: {error}",
        "stats_not_logged": "Для данной ссылки на {host} сбор статистики не был активирован при создании.",
        "stats_parse_err": "Не удалось извлечь статистику с {host} (возможно, ссылка не существует).",
        "err_unknown_provider": "Неподдерживаемый провайдер: {provider}",
        "err_timeout": "{provider}: превышено время ожидания ответа",
        "err_all_failed": "Все доступные сервисы сокращения не ответили.",
        "ssrf_invalid_url": "Некорректный синтаксис URL.",
        "ssrf_bad_scheme": "Недопустимая схема URI: {scheme}",
        "ssrf_no_host": "Отсутствует имя хоста.",
        "ssrf_bad_port": "Некорректный номер порта.",
        "ssrf_dns_fail": "Сбой DNS-разрешения для {host}.",
        "ssrf_dns_empty": "DNS-записи для {host} не найдены.",
        "ssrf_bad_ip": "Некорректный IP-адрес: {ip}",
        "ssrf_blocked": "Доступ к непубличному адресу {ip} ({host}) заблокирован политикой защиты от SSRF.",
        "trace_loop": "Обнаружено циклическое перенаправление.",
        "trace_timeout": "Превышено время ожидания ответа удалённого узла.",
        "trace_conn_err": "Ошибка соединения: {error}",
        "trace_max_hops": "Достигнут максимальный лимит перенаправлений ({max_hops}).",
        "warn_http": "🔓 Незашифрованный протокол передачи (HTTP вместо HTTPS).",
        "warn_userinfo": "⚠️ URL содержит встроенные учётные данные (@) — возможна маскировка домена.",
        "warn_punycode_dec": "⚠️ Интернационализированный домен (Punycode): <code>{decoded}</code> — проверьте на подмену символов.",
        "warn_punycode": "⚠️ Интернационализированный домен (Punycode) — проверьте на гомографы.",
        "warn_non_ascii": "⚠️ Не-ASCII символы в имени хоста — проверьте на гомографы.",
        "warn_raw_ip": "⚠️ Используется прямой IP-адрес вместо доменного имени.",
        "card_short_title": "✂️ <b>ССЫЛКА СОКРАЩЕНА</b> · {provider}",
        "lbl_short_url": "Короткий URL",
        "lbl_orig_url": "Исходный URL",
        "lbl_saved_chars": "Сокращение длины",
        "unit_chars": "симв.",
        "lbl_trackers_removed": "Удалено трекеров ({count})",
        "lbl_protection": "Контроль доступа",
        "val_password_set": "Защищено паролем (spoo.me)",
        "lbl_max_clicks": "Лимит переходов",
        "batch_short_title": "✂️ <b>ПАКЕТНОЕ СОКРАЩЕНИЕ ССЫЛОК</b> ({count})",
        "card_unshort_title": "🔍 <b>ОТЧЁТ АНАЛИЗА ССЫЛКИ</b> · Перенаправлений: <code>{hops}</code>",
        "lbl_final_url": "Конечный URL",
        "lbl_domain": "Конечный узел",
        "lbl_http_status": "HTTP-статус",
        "lbl_page_title": "Заголовок документа",
        "hdr_spoof_alert": "🚨 <b>ОБНАРУЖЕНА ПОДМЕНА ГИПЕРССЫЛКИ:</b>",
        "lbl_visible": "Отображается",
        "lbl_actual": "Фактически",
        "hdr_sec_warnings": "⚠️ <b>Предупреждения безопасности:</b>",
        "lbl_trackers_found": "Обнаружено параметров отслеживания",
        "lbl_note": "Примечание",
        "hdr_redirect_chain": "↪️ Цепочка перенаправлений:",
        "batch_clean_title": "🧹 <b>ПАКЕТНАЯ ОЧИСТКА ССЫЛОК</b> ({count})",
        "batch_clean_removed": "удалено: {count}",
        "batch_clean_none": "без трекеров",
        "clean_done_title": "🧹 <b>ССЫЛКА ОЧИЩЕНА</b>",
        "lbl_clean_url": "Очищенный URL",
        "lbl_removed_params": "Удалённые параметры ({count})",
        "clean_none_title": "✅ <b>ПАРАМЕТРЫ ОТСЛЕЖИВАНИЯ НЕ ОБНАРУЖЕНЫ</b>",
        "clean_view_title": "🧹 <b>ОЧИЩЕННЫЙ URL</b>",
        "qr_caption": "📱 <b>QR-КОД</b>",
        "qr_decoded_title": "📷 <b>QR-КОД ДЕКОДИРОВАН</b> (<i>{engine}</i>)",
        "qr_engine_local": "локально",
        "qr_engine_cloud": "удалённый API",
        "lbl_url": "URL",
        "hdr_sec_check": "⚠️ <b>Анализ безопасности:</b>",
        "qr_trackers_note": "🧹 <i>Обнаружено параметров отслеживания: {count}</i>",
        "qr_more_codes": "<i>Дополнительных QR-кодов на изображении: {count}</i>",
        "qr_wifi_title": "📶 <b>КОНФИГУРАЦИЯ WI-FI (QR)</b> (<i>{engine}</i>)",
        "lbl_ssid": "Сеть (SSID)",
        "lbl_auth": "Шифрование",
        "lbl_password": "Пароль",
        "lbl_hidden_net": "Скрытая сеть",
        "val_yes": "Да",
        "qr_vcard_title": "👤 <b>КОНТАКТ (vCard)</b> (<i>{engine}</i>)",
        "lbl_contact_name": "Имя",
        "lbl_phone": "Телефон",
        "lbl_email": "Email",
        "lbl_org": "Организация",
        "qr_geo_title": "📍 <b>ГЕОКООРДИНАТЫ</b> (<i>{engine}</i>)",
        "lbl_coords": "Координаты",
        "btn_open_map": "🗺 Открыть карту",
        "qr_otp_title": "🔐 <b>ТОКЕН 2FA / OTP</b> (<i>{engine}</i>)",
        "lbl_otp_type": "Тип",
        "lbl_otp_issuer": "Сервис",
        "lbl_otp_account": "Аккаунт",
        "lbl_otp_secret": "Секрет",
        "qr_mailto_title": "✉️ <b>АДРЕС EMAIL (QR)</b> (<i>{engine}</i>)",
        "lbl_subject": "Тема",
        "qr_tel_title": "📞 <b>НОМЕР ТЕЛЕФОНА (QR)</b> (<i>{engine}</i>)",
        "stats_title": "📊 <b>АНАЛИТИКА ПЕРЕХОДОВ</b> ({host})",
        "lbl_destination": "Назначение",
        "lbl_total_clicks": "Всего переходов",
        "lbl_unique_clicks": "уникальных: <code>{count}</code>",
        "lbl_created": "Дата создания",
        "lbl_last_click": "Последний переход",
        "lbl_countries": "География",
        "lbl_open_charts": "Открыть полную статистику на {host}",
        "hist_title": "🕘 <b>ЖУРНАЛ ОПЕРАЦИЙ LINKTOOLS</b>",
        "hist_page": "стр. {page}/{total}",
        "hist_entry_title": "🔗 <b>ЗАПИСЬ ЖУРНАЛА</b> ({provider})",
        "hist_clear_confirm": "⚠️ <b>Подтверждение операции</b>\nБезвозвратно очистить все записи журнала LinkTools?",
        "btn_open": "🌐 Открыть",
        "btn_qr": "📱 QR-код",
        "btn_unshort": "🔍 Анализ",
        "btn_shorten": "✂️ Сократить",
        "btn_stats": "📊 Статистика",
        "btn_clean": "🧹 Очищенный URL",
        "btn_clean_short": "🧹 Без трекеров",
        "btn_close": "✖️ Закрыть",
        "btn_back": "⬅️ Назад",
        "btn_delete": "🗑 Удалить",
        "btn_clear_all": "🧹 Очистить журнал",
        "btn_confirm_yes": "✅ Подтвердить",
        "btn_confirm_no": "❌ Отмена",
        "cb_reshortening": "⏳ <b>Статус:</b> выполняется сокращение через {provider}...",
        "cb_shortening": "⏳ <b>Статус:</b> выполняется сокращение URL...",
        "cb_error": "Ошибка: {error}",
        "help_engine_local": "✅ локально",
        "help_engine_cloud": "🌐 удалённый API",
        "help_text": (
            "🔗 <b>LINKTOOLS v3 · СПРАВОЧНОЕ РУКОВОДСТВО</b>\n\n"
            "Программный модуль для сокращения URL, трассировки перенаправлений, удаления параметров "
            "отслеживания, а также генерации и декодирования QR-кодов.\n\n"
            "<blockquote expandable>"
            "▪ <b>{prefix}short</b> [флаги] &lt;url&gt; — сокращение одной или до 8 ссылок (поддержка ответа и скрытых гиперссылок)\n"
            "   Параметры: <code>-s isgd|vgd|spoome|dagd|tinyurl|cleanuri</code>, "
            "<code>-a алиас</code>, <code>-p пароль</code>, <code>-m лимит</code>, <code>-c</code>/<code>--raw</code>\n"
            "▪ <b>{prefix}unshort</b> &lt;url&gt; — трассировка HTTP/Meta/JS редиректов, определение узла/IP и проверка рисков\n"
            "▪ <b>{prefix}cleanlink</b> &lt;url&gt; — удаление параметров отслеживания (UTM, fbclid, yclid, доменные трекеры)\n"
            "▪ <b>{prefix}qr</b> [-inv] &lt;текст|url&gt; — генерация PNG QR-кода (движок: {gen_engine}; <code>-inv</code> — тёмная тема)\n"
            "▪ <b>{prefix}qrscan</b> (ответ на фото/статичный стикер) — декодирование QR (URL, Wi-Fi, vCard, 2FA, Geo; движок: {scan_engine})\n"
            "▪ <b>{prefix}shortstats</b> &lt;url&gt; — получение статистики переходов (spoo.me, is.gd, v.gd)\n"
            "▪ <b>{prefix}linkhistory</b> [поиск] — просмотр, фильтрация и управление журналом операций\n"
            "▪ <b>{prefix}config LinkTools</b> — настройка провайдера, политики SSRF и очистки трекеров"
            "</blockquote>"
        ),
    }

    strings_de = {
        "name": "LinkTools",
        "_cls_doc": "Werkzeugmodul zum Kürzen von URLs, Verfolgen von Weiterleitungen, Entfernen von Trackern sowie Erstellen und Dekodieren von QR-Codes.",
        "_cfg_default_provider": "Standard-URL-Kürzungsdienst (isgd, vgd, spoome, dagd, tinyurl, cleanuri).",
        "_cfg_auto_clean_trackers": "Tracking-Parameter (UTM usw.) vor dem Kürzen automatisch entfernen.",
        "_cfg_max_redirects": "Maximale Anzahl an HTTP-/Meta-/JS-Weiterleitungen bei der URL-Prüfung.",
        "_cfg_allow_private_targets": "Weiterleitungsprüfung auf private, lokale oder CGNAT-IP-Adressen erlauben (standardmäßig deaktiviert zum SSRF-Schutz).",
        "_cfg_allow_online_qr_fallback": "Externen QR-API-Fallback (qrserver.com) verwenden, falls lokale Bibliotheken (qrcode/cv2/pyzbar) fehlen.",
        "_cfg_timeout": "Zeitlimit für Netzwerkanfragen in Sekunden.",
        "_cfg_save_history": "Gekürzte URLs im lokalen Modulprotokoll speichern.",
        "no_url": (
            "⚠️ <b>Eingabefehler:</b> Keine gültige URL angegeben.\n"
            "Übergeben Sie eine URL als Argument oder antworten Sie auf eine Nachricht mit einem Link.\n"
            "Dokumentation: <code>{prefix}linkhelp</code>"
        ),
        "processing": "⏳ <b>Status:</b> Anfrage wird verarbeitet...",
        "scanning_qr": "📷 <b>Status:</b> QR-Code wird dekodiert...",
        "generating_qr": "📱 <b>Status:</b> QR-Code-Bild wird generiert...",
        "unshorting": "🔍 <b>Status:</b> Weiterleitungskette wird verfolgt...",
        "loading_stats": "📊 <b>Status:</b> Klickstatistiken werden abgerufen...",
        "session_expired": "⌛ <b>Sitzung abgelaufen:</b> Interaktiver Zustand nicht mehr verfügbar. Führen Sie den Befehl erneut aus.",
        "no_image": "⚠️ <b>Eingabefehler:</b> Antworten Sie auf ein Foto, eine Bilddatei oder einen statischen Sticker mit QR-Code.",
        "qr_animated_sticker": "⚠️ <b>Nicht unterstützt:</b> Animierte und Video-Sticker können nicht als QR-Code dekodiert werden.",
        "qr_not_found": "❌ <b>Dekodierung fehlgeschlagen:</b> Kein lesbarer QR-Code im Bild erkannt.",
        "qr_offline_only": (
            "❌ <b>Dekoder nicht verfügbar:</b> Lokale QR-Bibliotheken (OpenCV / pyzbar) sind nicht installiert "
            "und der Online-Fallback ist in der Konfiguration deaktiviert."
        ),
        "qr_gen_offline_only": (
            "Die lokale Bibliothek <code>qrcode</code> ist nicht installiert "
            "und der Online-Fallback ist in der Konfiguration deaktiviert."
        ),
        "img_too_big": "❌ <b>Limit überschritten:</b> Die Bilddatei überschreitet das Maximum von 10 MB.",
        "download_failed": "❌ <b>Übertragungsfehler:</b> Mediendatei konnte nicht heruntergeladen werden.",
        "shorten_failed": "❌ <b>Kürzung fehlgeschlagen</b>\n<code>{error}</code>",
        "provider_no_feature": "Anbieter {provider} unterstützt kein Passwort oder Klicklimit (verwenden Sie spoo.me).",
        "history_empty": "🕘 <b>Protokoll:</b> Keine Einträge zu gekürzten URLs vorhanden.",
        "history_not_found": "<i>Keine passenden Einträge gefunden.</i>",
        "record_not_found": "Eintrag im Protokoll nicht gefunden.",
        "record_deleted": "Eintrag aus dem Protokoll entfernt.",
        "history_cleared": "Protokoll geleert.",
        "url_not_found": "Ziel-URL im Sitzungszustand nicht verfügbar.",
        "no_qr_data": "Keine Daten für die QR-Code-Generierung vorhanden.",
        "qr_gen_err": "QR-Code-Generierung fehlgeschlagen (HTTP {status}).",
        "qr_gen_exc": "QR-Generierungsfehler: {error}",
        "qr_api_err": "Externer QR-Dekoder lieferte HTTP {status}.",
        "qr_scan_exc": "QR-Dekodierungsfehler: {error}",
        "qr_payload_missing": "⚠️ <b>Eingabefehler:</b> Geben Sie Text oder eine URL an oder antworten Sie auf eine Nachricht.",
        "qr_payload_too_long": "❌ <b>Limit überschritten:</b> QR-Code-Daten dürfen maximal 1.500 Zeichen enthalten.",
        "qr_send_failed": "❌ <b>Übermittlungsfehler:</b> QR-Code-Bild konnte nicht gesendet werden: <code>{error}</code>",
        "qr_sent": "QR-Code gesendet.",
        "stats_unavailable": "Statistiken nicht verfügbar.",
        "stats_invalid_url": "Ungültiges URL-Format.",
        "stats_no_slug": "Kurzlink-Kennung konnte nicht extrahiert werden.",
        "stats_unsupported": (
            "Klickstatistiken werden für <code>spoo.me</code>, <code>is.gd</code> und <code>v.gd</code> unterstützt.\n"
            "Verwenden Sie <code>{prefix}unshort</code>, um Zieladressen anderer Dienste zu prüfen."
        ),
        "stats_http_err": "{host} hat keine Statistiken zurückgegeben (HTTP {status}).",
        "stats_bad_resp": "Ungültige Antwortstruktur von {host}.",
        "stats_req_err": "Anfrage an {host} fehlgeschlagen: {error}",
        "stats_not_logged": "Für diesen Link auf {host} wurde bei der Erstellung keine Statistik aktiviert.",
        "stats_parse_err": "Statistiken von {host} konnten nicht gelesen werden (Link existiert möglicherweise nicht).",
        "err_unknown_provider": "Nicht unterstützter Anbieter: {provider}",
        "err_timeout": "{provider}: Zeitüberschreitung der Anfrage",
        "err_all_failed": "Alle konfigurierten Kürzungsdienste sind nicht erreichbar.",
        "ssrf_invalid_url": "Ungültige URL-Syntax.",
        "ssrf_bad_scheme": "Unzulässiges URI-Schema: {scheme}",
        "ssrf_no_host": "Hostname fehlt.",
        "ssrf_bad_port": "Ungültige Portnummer.",
        "ssrf_dns_fail": "DNS-Auflösung für {host} fehlgeschlagen.",
        "ssrf_dns_empty": "Keine DNS-Adresseinträge für {host} gefunden.",
        "ssrf_bad_ip": "Ungültige aufgelöste IP-Adresse: {ip}",
        "ssrf_blocked": "Zugriff auf nicht-öffentliche Adresse {ip} ({host}) durch SSRF-Richtlinie blockiert.",
        "trace_loop": "Weiterleitungsschleife erkannt.",
        "trace_timeout": "Zeitüberschreitung beim Zielserver.",
        "trace_conn_err": "Verbindungsfehler: {error}",
        "trace_max_hops": "Maximales Weiterleitungslimit erreicht ({max_hops}).",
        "warn_http": "🔓 Unverschlüsseltes Übertragungsprotokoll (HTTP statt HTTPS).",
        "warn_userinfo": "⚠️ URL enthält eingebettete Zugangsdaten (@) — häufig zur Domain-Tarnung verwendet.",
        "warn_punycode_dec": "⚠️ Internationalisierte Domain (Punycode): <code>{decoded}</code> — auf Homograph-Täuschung prüfen.",
        "warn_punycode": "⚠️ Internationalisierte Domain (Punycode) — auf Zeichenersetzung prüfen.",
        "warn_non_ascii": "⚠️ Nicht-ASCII-Zeichen im Hostnamen — auf Homograph-Täuschung prüfen.",
        "warn_raw_ip": "⚠️ Direkte IP-Adresse anstelle eines Domainnamens verwendet.",
        "card_short_title": "✂️ <b>URL GEKÜRZT</b> · {provider}",
        "lbl_short_url": "Kurz-URL",
        "lbl_orig_url": "Original-URL",
        "lbl_saved_chars": "Längenreduktion",
        "unit_chars": "Zeichen",
        "lbl_trackers_removed": "Entfernte Tracker ({count})",
        "lbl_protection": "Zugriffsschutz",
        "val_password_set": "Passwortgeschützt (spoo.me)",
        "lbl_max_clicks": "Klicklimit",
        "batch_short_title": "✂️ <b>STAPEL-URL-KÜRZUNG</b> ({count})",
        "card_unshort_title": "🔍 <b>URL-ANALYSEBERICHT</b> · Weiterleitungen: <code>{hops}</code>",
        "lbl_final_url": "Ziel-URL",
        "lbl_domain": "Zielhost",
        "lbl_http_status": "HTTP-Status",
        "lbl_page_title": "Dokumenttitel",
        "hdr_spoof_alert": "🚨 <b>HYPERLINK-TÄUSCHUNG ERKANNT:</b>",
        "lbl_visible": "Angezeigt",
        "lbl_actual": "Tatsächlich",
        "hdr_sec_warnings": "⚠️ <b>Sicherheitshinweise:</b>",
        "lbl_trackers_found": "Erkannte Tracking-Parameter",
        "lbl_note": "Hinweis",
        "hdr_redirect_chain": "↪️ Weiterleitungskette:",
        "batch_clean_title": "🧹 <b>STAPEL-URL-BEREINIGUNG</b> ({count})",
        "batch_clean_removed": "entfernt: {count}",
        "batch_clean_none": "bereinigt",
        "clean_done_title": "🧹 <b>URL BEREINIGT</b>",
        "lbl_clean_url": "Bereinigte URL",
        "lbl_removed_params": "Entfernte Parameter ({count})",
        "clean_none_title": "✅ <b>KEINE TRACKING-PARAMETER ERKANNT</b>",
        "clean_view_title": "🧹 <b>BEREINIGTE URL</b>",
        "qr_caption": "📱 <b>QR-CODE</b>",
        "qr_decoded_title": "📷 <b>QR-CODE DEKODIERT</b> (<i>{engine}</i>)",
        "qr_engine_local": "lokal",
        "qr_engine_cloud": "externes API",
        "lbl_url": "URL",
        "hdr_sec_check": "⚠️ <b>Sicherheitsanalyse:</b>",
        "qr_trackers_note": "🧹 <i>Erkannte Tracking-Parameter: {count}</i>",
        "qr_more_codes": "<i>Weitere QR-Codes im Bild erkannt: {count}</i>",
        "qr_wifi_title": "📶 <b>WLAN-KONFIGURATION (QR)</b> (<i>{engine}</i>)",
        "lbl_ssid": "Netzwerk (SSID)",
        "lbl_auth": "Verschlüsselung",
        "lbl_password": "Passwort",
        "lbl_hidden_net": "Verborgene SSID",
        "val_yes": "Ja",
        "qr_vcard_title": "👤 <b>KONTAKTKARTE (vCard)</b> (<i>{engine}</i>)",
        "lbl_contact_name": "Name",
        "lbl_phone": "Telefon",
        "lbl_email": "E-Mail",
        "lbl_org": "Organisation",
        "qr_geo_title": "📍 <b>GEOKOORDINATEN</b> (<i>{engine}</i>)",
        "lbl_coords": "Koordinaten",
        "btn_open_map": "🗺 Karte öffnen",
        "qr_otp_title": "🔐 <b>2FA / OTP-TOKEN</b> (<i>{engine}</i>)",
        "lbl_otp_type": "Typ",
        "lbl_otp_issuer": "Anbieter",
        "lbl_otp_account": "Konto",
        "lbl_otp_secret": "Schlüssel",
        "qr_mailto_title": "✉️ <b>E-MAIL-ADRESSE (QR)</b> (<i>{engine}</i>)",
        "lbl_subject": "Betreff",
        "qr_tel_title": "📞 <b>TELEFONNUMMER (QR)</b> (<i>{engine}</i>)",
        "stats_title": "📊 <b>LINK-ANALYTIK</b> ({host})",
        "lbl_destination": "Zieladresse",
        "lbl_total_clicks": "Klicks gesamt",
        "lbl_unique_clicks": "eindeutig: <code>{count}</code>",
        "lbl_created": "Erstellt am",
        "lbl_last_click": "Letzter Klick",
        "lbl_countries": "Regionen",
        "lbl_open_charts": "Vollständige Statistik auf {host} öffnen",
        "hist_title": "🕘 <b>LINKTOOLS-PROTOKOLL</b>",
        "hist_page": "Seite {page}/{total}",
        "hist_entry_title": "🔗 <b>PROTOKOLLEINTRAG</b> ({provider})",
        "hist_clear_confirm": "⚠️ <b>Bestätigung erforderlich</b>\nAlle Einträge im LinkTools-Protokoll unwiderruflich löschen?",
        "btn_open": "🌐 Öffnen",
        "btn_qr": "📱 QR-Code",
        "btn_unshort": "🔍 Prüfen",
        "btn_shorten": "✂️ Kürzen",
        "btn_stats": "📊 Statistik",
        "btn_clean": "🧹 Bereinigte URL",
        "btn_clean_short": "🧹 Ohne Tracker",
        "btn_close": "✖️ Schließen",
        "btn_back": "⬅️ Zurück",
        "btn_delete": "🗑 Löschen",
        "btn_clear_all": "🧹 Protokoll leeren",
        "btn_confirm_yes": "✅ Bestätigen",
        "btn_confirm_no": "❌ Abbrechen",
        "cb_reshortening": "⏳ <b>Status:</b> Kürze über {provider}...",
        "cb_shortening": "⏳ <b>Status:</b> URL wird gekürzt...",
        "cb_error": "Fehler: {error}",
        "help_engine_local": "✅ lokal",
        "help_engine_cloud": "🌐 externes API",
        "help_text": (
            "🔗 <b>LINKTOOLS v3 · REFERENZHANDBUCH</b>\n\n"
            "Werkzeugmodul zum Kürzen von URLs, Verfolgen von Weiterleitungen, Entfernen von "
            "Tracking-Parametern sowie Erstellen und Dekodieren von QR-Codes.\n\n"
            "<blockquote expandable>"
            "▪ <b>{prefix}short</b> [Optionen] &lt;url&gt; — eine oder bis zu 8 URLs kürzen (unterstützt Antworten und versteckte Links)\n"
            "   Optionen: <code>-s isgd|vgd|spoome|dagd|tinyurl|cleanuri</code>, "
            "<code>-a Alias</code>, <code>-p Passwort</code>, <code>-m Limit</code>, <code>-c</code>/<code>--raw</code>\n"
            "▪ <b>{prefix}unshort</b> &lt;url&gt; — HTTP-/Meta-/JS-Weiterleitungen verfolgen, Zielhost/IP auflösen und Risiken prüfen\n"
            "▪ <b>{prefix}cleanlink</b> &lt;url&gt; — Tracking-Parameter (UTM, fbclid, yclid, Domain-Tracker) entfernen\n"
            "▪ <b>{prefix}qr</b> [-inv] &lt;Text|URL&gt; — PNG-QR-Code generieren (Engine: {gen_engine}; <code>-inv</code> — Dunkelmodus)\n"
            "▪ <b>{prefix}qrscan</b> (Antwort auf Bild/statischen Sticker) — QR dekodieren (URL, WLAN, vCard, 2FA, Geo; Engine: {scan_engine})\n"
            "▪ <b>{prefix}shortstats</b> &lt;url&gt; — Klickstatistiken abrufen (spoo.me, is.gd, v.gd)\n"
            "▪ <b>{prefix}linkhistory</b> [Suche] — Protokoll durchsuchen, filtern und verwalten\n"
            "▪ <b>{prefix}config LinkTools</b> — Standardanbieter, SSRF-Richtlinie und Tracker-Filter konfigurieren"
            "</blockquote>"
        ),
    }

    strings_ua = {
        "name": "LinkTools",
        "_cls_doc": "Програмний модуль для скорочення URL, трасування перенаправлень, видалення трекерів, а також генерації та декодування QR-кодів.",
        "_cfg_default_provider": "Сервіс скорочення посилань за замовчуванням (isgd, vgd, spoome, dagd, tinyurl, cleanuri).",
        "_cfg_auto_clean_trackers": "Автоматично видаляти параметри відстеження (UTM тощо) перед скороченням посилання.",
        "_cfg_max_redirects": "Максимальна кількість перенаправлень (HTTP/meta/JS) під час аналізу посилання.",
        "_cfg_allow_private_targets": "Дозволити перевірку перенаправлень на приватні, локальні та CGNAT IP-адреси (вимкнено для захисту від SSRF).",
        "_cfg_allow_online_qr_fallback": "Використовувати віддалений API (qrserver.com) за відсутності локальних бібліотек QR (qrcode/cv2/pyzbar).",
        "_cfg_timeout": "Таймаут мережевих запитів у секундах.",
        "_cfg_save_history": "Зберігати скорочені посилання в локальному журналі модуля.",
        "no_url": (
            "⚠️ <b>Помилка введення:</b> URL-адресу не вказано.\n"
            "Передайте посилання в аргументі команди або дайте відповідь на повідомлення з посиланням.\n"
            "Довідкова документація: <code>{prefix}linkhelp</code>"
        ),
        "processing": "⏳ <b>Статус:</b> виконується обробка запиту...",
        "scanning_qr": "📷 <b>Статус:</b> виконується декодування QR-коду...",
        "generating_qr": "📱 <b>Статус:</b> виконується генерація зображення QR-коду...",
        "unshorting": "🔍 <b>Статус:</b> виконується трасування ланцюжка перенаправлень...",
        "loading_stats": "📊 <b>Статус:</b> завантаження статистики переходів...",
        "session_expired": "⌛ <b>Сесію завершено:</b> термін дії інтерактивного стану вичерпано. Виконайте команду повторно.",
        "no_image": "⚠️ <b>Помилка введення:</b> дайте відповідь на фото, файл-зображення або статичний стикер із QR-кодом.",
        "qr_animated_sticker": "⚠️ <b>Непідтримуваний формат:</b> анімовані та відео-стикери не підтримуються. Використовуйте фото або статичний стикер.",
        "qr_not_found": "❌ <b>Помилка декодування:</b> на зображенні не виявлено читабельного QR-коду.",
        "qr_offline_only": (
            "❌ <b>Модуль декодування недоступний:</b> локальні бібліотеки (OpenCV / pyzbar) не встановлено, "
            "а віддалений API вимкнено в конфігурації."
        ),
        "qr_gen_offline_only": (
            "Локальну бібліотеку <code>qrcode</code> не встановлено, "
            "а віддалений API вимкнено в конфігурації."
        ),
        "img_too_big": "❌ <b>Перевищено ліміт:</b> розмір зображення перевищує допустиму межу 10 МБ.",
        "download_failed": "❌ <b>Помилка завантаження:</b> не вдалося отримати медіафайл із серверів Telegram.",
        "shorten_failed": "❌ <b>Помилка скорочення посилання</b>\n<code>{error}</code>",
        "provider_no_feature": "Провайдер {provider} не підтримує пароль або ліміт переходів (використовуйте spoo.me).",
        "history_empty": "🕘 <b>Журнал операцій:</b> записи про скорочені посилання відсутні.",
        "history_not_found": "<i>Записів, що відповідають умовам пошуку, не знайдено.</i>",
        "record_not_found": "Запис не знайдено в журналі.",
        "record_deleted": "Запис видалено з журналу.",
        "history_cleared": "Журнал очищено.",
        "url_not_found": "Цільовий URL відсутній у стані сесії.",
        "no_qr_data": "Відсутні дані для генерації QR-коду.",
        "qr_gen_err": "Помилка генерації QR-коду (HTTP {status}).",
        "qr_gen_exc": "Помилка генерації QR-коду: {error}",
        "qr_api_err": "Віддалений декодер QR повернув HTTP {status}.",
        "qr_scan_exc": "Помилка декодування QR-коду: {error}",
        "qr_payload_missing": "⚠️ <b>Помилка введення:</b> вкажіть текст або URL, або дайте відповідь на цільове повідомлення.",
        "qr_payload_too_long": "❌ <b>Перевищено ліміт:</b> довжина даних для QR-коду не повинна перевищувати 1 500 символів.",
        "qr_send_failed": "❌ <b>Помилка надсилання:</b> не вдалося передати зображення QR-коду: <code>{error}</code>",
        "qr_sent": "QR-код надіслано.",
        "stats_unavailable": "Статистика недоступна.",
        "stats_invalid_url": "Некоректний формат URL.",
        "stats_no_slug": "Не вдалося отримати ідентифікатор короткого посилання.",
        "stats_unsupported": (
            "Статистика переходів підтримується для посилань <code>spoo.me</code>, <code>is.gd</code> та <code>v.gd</code>.\n"
            "Для аналізу призначення посилань інших сервісів використовуйте <code>{prefix}unshort</code>."
        ),
        "stats_http_err": "Сервіс {host} не повернув статистику (HTTP {status}).",
        "stats_bad_resp": "Некоректна структура відповіді від {host}.",
        "stats_req_err": "Збій запиту до {host}: {error}",
        "stats_not_logged": "Для цього посилання на {host} збір статистики не було активовано під час створення.",
        "stats_parse_err": "Не вдалося отримати статистику з {host} (можливо, посилання не існує).",
        "err_unknown_provider": "Непідтримуваний провайдер: {provider}",
        "err_timeout": "{provider}: перевищено час очікування відповіді",
        "err_all_failed": "Усі доступні сервіси скорочення не відповіли.",
        "ssrf_invalid_url": "Некоректний синтаксис URL.",
        "ssrf_bad_scheme": "Неприпустима схема URI: {scheme}",
        "ssrf_no_host": "Відсутнє ім'я хоста.",
        "ssrf_bad_port": "Некоректний номер порту.",
        "ssrf_dns_fail": "Збій DNS-визначення для {host}.",
        "ssrf_dns_empty": "DNS-записів для {host} не знайдено.",
        "ssrf_bad_ip": "Некоректна IP-адреса: {ip}",
        "ssrf_blocked": "Доступ до непублічної адреси {ip} ({host}) заблоковано політикою захисту від SSRF.",
        "trace_loop": "Виявлено циклічне перенаправлення.",
        "trace_timeout": "Перевищено час очікування відповіді віддаленого вузла.",
        "trace_conn_err": "Помилка з'єднання: {error}",
        "trace_max_hops": "Досягнуто максимальний ліміт перенаправлень ({max_hops}).",
        "warn_http": "🔓 Незашифрований протокол передавання (HTTP замість HTTPS).",
        "warn_userinfo": "⚠️ URL містить вбудовані облікові дані (@) — можливе маскування домену.",
        "warn_punycode_dec": "⚠️ Інтернаціоналізований домен (Punycode): <code>{decoded}</code> — перевірте на підміну символів.",
        "warn_punycode": "⚠️ Інтернаціоналізований домен (Punycode) — перевірте на гомографи.",
        "warn_non_ascii": "⚠️ Не-ASCII символи в імені хоста — перевірте на гомографи.",
        "warn_raw_ip": "⚠️ Використовується пряма IP-адреса замість доменного імені.",
        "card_short_title": "✂️ <b>ПОСИЛАННЯ СКОРОЧЕНО</b> · {provider}",
        "lbl_short_url": "Короткий URL",
        "lbl_orig_url": "Початковий URL",
        "lbl_saved_chars": "Зменшення довжини",
        "unit_chars": "симв.",
        "lbl_trackers_removed": "Видалено трекерів ({count})",
        "lbl_protection": "Контроль доступу",
        "val_password_set": "Захищено паролем (spoo.me)",
        "lbl_max_clicks": "Ліміт переходів",
        "batch_short_title": "✂️ <b>ПАКЕТНЕ СКОРОЧЕННЯ ПОСИЛАНЬ</b> ({count})",
        "card_unshort_title": "🔍 <b>ЗВІТ АНАЛІЗУ ПОСИЛАННЯ</b> · Перенаправлень: <code>{hops}</code>",
        "lbl_final_url": "Кінцевий URL",
        "lbl_domain": "Кінцевий вузол",
        "lbl_http_status": "HTTP-статус",
        "lbl_page_title": "Заголовок документа",
        "hdr_spoof_alert": "🚨 <b>ВИЯВЛЕНО ПІДМІНУ ГІПЕРПОСИЛАННЯ:</b>",
        "lbl_visible": "Відображається",
        "lbl_actual": "Фактично",
        "hdr_sec_warnings": "⚠️ <b>Попередження безпеки:</b>",
        "lbl_trackers_found": "Виявлено параметрів відстеження",
        "lbl_note": "Примітка",
        "hdr_redirect_chain": "↪️ Ланцюжок перенаправлень:",
        "batch_clean_title": "🧹 <b>ПАКЕТНЕ ОЧИЩЕННЯ ПОСИЛАНЬ</b> ({count})",
        "batch_clean_removed": "видалено: {count}",
        "batch_clean_none": "без трекерів",
        "clean_done_title": "🧹 <b>ПОСИЛАННЯ ОЧИЩЕНО</b>",
        "lbl_clean_url": "Очищений URL",
        "lbl_removed_params": "Видалені параметри ({count})",
        "clean_none_title": "✅ <b>ПАРАМЕТРІВ ВІДСТЕЖЕННЯ НЕ ВИЯВЛЕНО</b>",
        "clean_view_title": "🧹 <b>ОЧИЩЕНИЙ URL</b>",
        "qr_caption": "📱 <b>QR-КОД</b>",
        "qr_decoded_title": "📷 <b>QR-КОД ДЕКОДОВАНО</b> (<i>{engine}</i>)",
        "qr_engine_local": "локально",
        "qr_engine_cloud": "віддалений API",
        "lbl_url": "URL",
        "hdr_sec_check": "⚠️ <b>Аналіз безпеки:</b>",
        "qr_trackers_note": "🧹 <i>Виявлено параметрів відстеження: {count}</i>",
        "qr_more_codes": "<i>Додаткових QR-кодів на зображенні: {count}</i>",
        "qr_wifi_title": "📶 <b>КОНФІГУРАЦІЯ WI-FI (QR)</b> (<i>{engine}</i>)",
        "lbl_ssid": "Мережа (SSID)",
        "lbl_auth": "Шифрування",
        "lbl_password": "Пароль",
        "lbl_hidden_net": "Прихована мережа",
        "val_yes": "Так",
        "qr_vcard_title": "👤 <b>КОНТАКТ (vCard)</b> (<i>{engine}</i>)",
        "lbl_contact_name": "Ім'я",
        "lbl_phone": "Телефон",
        "lbl_email": "Email",
        "lbl_org": "Організація",
        "qr_geo_title": "📍 <b>ГЕОКООРДИНАТИ</b> (<i>{engine}</i>)",
        "lbl_coords": "Координати",
        "btn_open_map": "🗺 Відкрити мапу",
        "qr_otp_title": "🔐 <b>ТОКЕН 2FA / OTP</b> (<i>{engine}</i>)",
        "lbl_otp_type": "Тип",
        "lbl_otp_issuer": "Сервіс",
        "lbl_otp_account": "Акаунт",
        "lbl_otp_secret": "Секрет",
        "qr_mailto_title": "✉️ <b>АДРЕСА EMAIL (QR)</b> (<i>{engine}</i>)",
        "lbl_subject": "Тема",
        "qr_tel_title": "📞 <b>НОМЕР ТЕЛЕФОНУ (QR)</b> (<i>{engine}</i>)",
        "stats_title": "📊 <b>АНАЛІТИКА ПЕРЕХОДІВ</b> ({host})",
        "lbl_destination": "Призначення",
        "lbl_total_clicks": "Усього переходів",
        "lbl_unique_clicks": "унікальних: <code>{count}</code>",
        "lbl_created": "Дата створення",
        "lbl_last_click": "Останній перехід",
        "lbl_countries": "Географія",
        "lbl_open_charts": "Відкрити повну статистику на {host}",
        "hist_title": "🕘 <b>ЖУРНАЛ ОПЕРАЦІЙ LINKTOOLS</b>",
        "hist_page": "стор. {page}/{total}",
        "hist_entry_title": "🔗 <b>ЗАПИС ЖУРНАЛУ</b> ({provider})",
        "hist_clear_confirm": "⚠️ <b>Підтвердження операції</b>\nБезповоротно очистити всі записи журналу LinkTools?",
        "btn_open": "🌐 Відкрити",
        "btn_qr": "📱 QR-код",
        "btn_unshort": "🔍 Аналіз",
        "btn_shorten": "✂️ Скоротити",
        "btn_stats": "📊 Статистика",
        "btn_clean": "🧹 Очищений URL",
        "btn_clean_short": "🧹 Без трекерів",
        "btn_close": "✖️ Закрити",
        "btn_back": "⬅️ Назад",
        "btn_delete": "🗑 Видалити",
        "btn_clear_all": "🧹 Очистити журнал",
        "btn_confirm_yes": "✅ Підтвердити",
        "btn_confirm_no": "❌ Скасувати",
        "cb_reshortening": "⏳ <b>Статус:</b> виконується скорочення через {provider}...",
        "cb_shortening": "⏳ <b>Статус:</b> виконується скорочення URL...",
        "cb_error": "Помилка: {error}",
        "help_engine_local": "✅ локально",
        "help_engine_cloud": "🌐 віддалений API",
        "help_text": (
            "🔗 <b>LINKTOOLS v3 · ДОВІДКОВЕ КЕРІВНИЦТВО</b>\n\n"
            "Програмний модуль для скорочення URL, трасування перенаправлень, видалення параметрів "
            "відстеження, а також генерації та декодування QR-кодів.\n\n"
            "<blockquote expandable>"
            "▪ <b>{prefix}short</b> [параметри] &lt;url&gt; — скорочення одного або до 8 посилань (підтримка відповіді та прихованих гіперпосилань)\n"
            "   Параметри: <code>-s isgd|vgd|spoome|dagd|tinyurl|cleanuri</code>, "
            "<code>-a аліас</code>, <code>-p пароль</code>, <code>-m ліміт</code>, <code>-c</code>/<code>--raw</code>\n"
            "▪ <b>{prefix}unshort</b> &lt;url&gt; — трасування HTTP/Meta/JS редиректів, визначення вузла/IP та перевірка ризиків\n"
            "▪ <b>{prefix}cleanlink</b> &lt;url&gt; — видалення параметрів відстеження (UTM, fbclid, yclid, доменні трекери)\n"
            "▪ <b>{prefix}qr</b> [-inv] &lt;текст|url&gt; — генерація PNG QR-коду (рушій: {gen_engine}; <code>-inv</code> — темна тема)\n"
            "▪ <b>{prefix}qrscan</b> (відповідь на фото/статичний стикер) — декодування QR (URL, Wi-Fi, vCard, 2FA, Geo; рушій: {scan_engine})\n"
            "▪ <b>{prefix}shortstats</b> &lt;url&gt; — отримання статистики переходів (spoo.me, is.gd, v.gd)\n"
            "▪ <b>{prefix}linkhistory</b> [пошук] — перегляд, фільтрація та керування журналом операцій\n"
            "▪ <b>{prefix}config LinkTools</b> — налаштування провайдера, політики SSRF та очищення трекерів"
            "</blockquote>"
        ),
    }

    strings_uk = strings_ua

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "default_provider",
                "isgd",
                lambda: self.strings("_cfg_default_provider"),
                validator=loader.validators.Choice(list(PROVIDERS.keys())),
            ),
            loader.ConfigValue(
                "auto_clean_trackers",
                True,
                lambda: self.strings("_cfg_auto_clean_trackers"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "max_redirects",
                10,
                lambda: self.strings("_cfg_max_redirects"),
                validator=loader.validators.Integer(minimum=1, maximum=15),
            ),
            loader.ConfigValue(
                "allow_private_targets",
                False,
                lambda: self.strings("_cfg_allow_private_targets"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "allow_online_qr_fallback",
                True,
                lambda: self.strings("_cfg_allow_online_qr_fallback"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "timeout",
                12,
                lambda: self.strings("_cfg_timeout"),
                validator=loader.validators.Integer(minimum=5, maximum=30),
            ),
            loader.ConfigValue(
                "save_history",
                True,
                lambda: self.strings("_cfg_save_history"),
                validator=loader.validators.Boolean(),
            ),
        )
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_lock = asyncio.Lock()
        self._cache: "OrderedDict[str, Tuple[float, Any]]" = OrderedDict()
        self._states: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._history: List[Dict[str, Any]] = []

    async def client_ready(self, client, db):
        self._client = client
        self._db = db
        saved = self.get("history", [])
        if isinstance(saved, list):
            self._history = [h for h in saved[:HISTORY_MAX_SIZE] if isinstance(h, dict)]

    async def on_unload(self):
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None
        self._cache.clear()
        self._states.clear()

    # ─── HTTP, Cache & Interactive State Store ──────────────

    async def _get_session(self) -> aiohttp.ClientSession:
        async with self._session_lock:
            if self._session is None or self._session.closed:
                connector = aiohttp.TCPConnector(limit=24, ttl_dns_cache=300)
                self._session = aiohttp.ClientSession(
                    connector=connector,
                    headers={"User-Agent": API_USER_AGENT},
                )
        return self._session

    @staticmethod
    async def _read_json_safe(resp: aiohttp.ClientResponse) -> Optional[Any]:
        try:
            return await resp.json(content_type=None)
        except Exception:
            return None

    async def _send_form(
        self,
        target_msg: Any,
        text: str,
        reply_markup: List[List[dict]],
    ):
        msg = target_msg[0] if isinstance(target_msg, list) else target_msg
        try:
            await self.inline.form(text=text, message=msg, reply_markup=reply_markup)
        except Exception as exc:
            logger.debug(f"Inline form failed, falling back to text message: {exc}")
            await utils.answer(msg, text)

    @staticmethod
    async def _safe_cb_answer(call: InlineCall, text: str = "", *, show_alert: bool = False):
        try:
            await call.answer(text, show_alert=show_alert)
        except Exception as exc:
            logger.debug(f"Callback answer skipped: {exc}")

    def _cache_get(self, key: str) -> Any:
        item = self._cache.get(key)
        if not item:
            return None
        ts, val = item
        if time.time() - ts > CACHE_TTL:
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return val

    def _cache_set(self, key: str, val: Any):
        self._cache[key] = (time.time(), val)
        self._cache.move_to_end(key)
        while len(self._cache) > CACHE_MAX_SIZE:
            self._cache.popitem(last=False)

    def _state_put(self, data: Dict[str, Any]) -> str:
        skey = hashlib.md5(f"{time.time_ns()}:{len(self._states)}".encode()).hexdigest()[:14]
        self._states[skey] = data
        self._states.move_to_end(skey)
        while len(self._states) > STATE_MAX_SIZE:
            self._states.popitem(last=False)
        return skey

    def _state_get(self, skey: str) -> Optional[Dict[str, Any]]:
        st = self._states.get(skey)
        if st is not None:
            self._states.move_to_end(skey)
        return st

    def _history_add(self, short_url: str, orig_url: str, provider: str):
        if not self.config["save_history"]:
            return
        entry = {
            "id": hashlib.md5(f"{short_url}:{orig_url}".encode()).hexdigest()[:10],
            "short": short_url,
            "orig": orig_url,
            "provider": provider,
            "ts": time.strftime("%Y-%m-%d %H:%M", time.localtime()),
        }
        self._history = [h for h in self._history if h.get("short") != short_url]
        self._history.insert(0, entry)
        del self._history[HISTORY_MAX_SIZE:]
        self.set("history", self._history)

    @staticmethod
    def _supports_stats(url: str) -> bool:
        try:
            host = (urlsplit(url).hostname or "").lower()
            if host.startswith("www."):
                host = host[4:]
            return host in ("spoo.me", "is.gd", "v.gd")
        except Exception:
            return False

    # ─── URL Extraction, Spoof Detection & Security Analysis ─

    def _analyze_url_security(self, url: str) -> List[str]:
        warnings: List[str] = []
        try:
            parsed = urlsplit(url)
        except Exception:
            return warnings

        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() == "http":
            warnings.append(self.strings("warn_http"))
        if parsed.username or parsed.password:
            warnings.append(self.strings("warn_userinfo"))
        if "xn--" in host:
            try:
                decoded = host.encode("ascii").decode("idna")
                warnings.append(
                    self.strings("warn_punycode_dec").format(decoded=utils.escape_html(decoded))
                )
            except Exception:
                warnings.append(self.strings("warn_punycode"))
        elif any(ord(ch) > 127 for ch in host):
            warnings.append(self.strings("warn_non_ascii"))
        if _is_ip_literal(host):
            warnings.append(self.strings("warn_raw_ip"))
        return warnings

    def _extract_urls_from_text(
        self,
        plain_text: str,
        *,
        entity_source_text: Optional[str] = None,
        entities=None,
    ) -> Tuple[List[str], List[Tuple[str, str]]]:
        """Extracts URLs from hidden hyperlink entities (UTF-16 accurate) and plain text."""
        urls: List[str] = []
        spoofs: List[Tuple[str, str]] = []
        seen = set()

        def _add(u: str):
            norm = _normalize_input_url(u)
            if norm and norm not in seen and len(urls) < MAX_BATCH_URLS:
                seen.add(norm)
                urls.append(norm)

        src_for_entities = entity_source_text if entity_source_text is not None else (plain_text or "")
        if entities:
            for ent in entities:
                ent_url = getattr(ent, "url", None)
                if not ent_url:
                    continue
                _add(ent_url)
                off = getattr(ent, "offset", None)
                length = getattr(ent, "length", None)
                if isinstance(off, int) and isinstance(length, int) and src_for_entities:
                    visible = _slice_utf16(src_for_entities, off, length).strip()
                    vis_url = _normalize_input_url(visible)
                    real_url = _normalize_input_url(ent_url)
                    if vis_url and real_url:
                        h_vis = (urlsplit(vis_url).hostname or "").lower()
                        h_real = (urlsplit(real_url).hostname or "").lower()
                        if h_vis and h_real and h_vis != h_real:
                            spoofs.append((vis_url, real_url))

        for match in URL_RE.finditer(plain_text or ""):
            _add(match.group(0))

        return urls, spoofs

    async def _collect_input_urls(
        self, m: Message, clean_args: str
    ) -> Tuple[List[str], List[Tuple[str, str]]]:
        urls, spoofs = self._extract_urls_from_text(
            clean_args,
            entity_source_text=m.raw_text or "",
            entities=getattr(m, "entities", None),
        )
        if urls:
            return urls, spoofs

        reply = await m.get_reply_message()
        if reply:
            raw_reply = reply.raw_text or ""
            return self._extract_urls_from_text(
                raw_reply,
                entity_source_text=raw_reply,
                entities=getattr(reply, "entities", None),
            )
        return [], []

    # ─── SSRF Validation (IPv4 + IPv6 + Mapped + Multicast) ─

    @staticmethod
    def _is_public_ip(ip_obj: ipaddress._BaseAddress) -> bool:
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped
        return bool(ip_obj.is_global) and not bool(ip_obj.is_multicast)

    async def _validate_host_ssrf(self, url: str) -> Tuple[Optional[str], Optional[str]]:
        try:
            parsed = urlsplit(url)
        except Exception:
            return None, self.strings("ssrf_invalid_url")

        if parsed.scheme.lower() not in ("http", "https"):
            return None, self.strings("ssrf_bad_scheme").format(scheme=parsed.scheme)

        host = (parsed.hostname or "").strip().strip("[]")
        if not host:
            return None, self.strings("ssrf_no_host")

        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        if not (1 <= port <= 65535):
            return None, self.strings("ssrf_bad_port")

        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except Exception:
            return None, self.strings("ssrf_dns_fail").format(host=host)

        if not infos:
            return None, self.strings("ssrf_dns_empty").format(host=host)

        first_ip = None
        allow_priv = bool(self.config["allow_private_targets"])
        for info in infos:
            ip_str = info[4][0]
            if first_ip is None:
                first_ip = ip_str
            try:
                ip_obj = ipaddress.ip_address(ip_str)
            except ValueError:
                return None, self.strings("ssrf_bad_ip").format(ip=ip_str)
            if not allow_priv and not self._is_public_ip(ip_obj):
                return None, self.strings("ssrf_blocked").format(ip=ip_str, host=host)

        return first_ip, None

    # ─── URL Shortening Providers ───────────────────────────

    async def _shorten_via_provider(
        self,
        url: str,
        provider: str,
        *,
        alias: Optional[str] = None,
        password: Optional[str] = None,
        max_clicks: Optional[int] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=self.config["timeout"])

        try:
            if provider in ("isgd", "vgd"):
                domain = "is.gd" if provider == "isgd" else "v.gd"
                params = {"format": "json", "url": url, "logstats": "1"}
                if alias:
                    params["shorturl"] = alias
                async with session.get(
                    f"https://{domain}/create.php", params=params, timeout=timeout
                ) as resp:
                    data = await self._read_json_safe(resp)
                    if isinstance(data, dict) and data.get("shorturl"):
                        return str(data["shorturl"]).strip(), None
                    err = (data.get("errormessage") if isinstance(data, dict) else None) or f"HTTP {resp.status}"
                    return None, f"{domain}: {err}"

            if provider == "spoome":
                form: Dict[str, str] = {"url": url}
                if alias:
                    form["alias"] = alias
                if password:
                    form["password"] = password
                if max_clicks is not None:
                    form["max-clicks"] = str(max_clicks)
                async with session.post(
                    "https://spoo.me/",
                    data=form,
                    headers={"Accept": "application/json"},
                    timeout=timeout,
                ) as resp:
                    data = await self._read_json_safe(resp)
                    if resp.status == 200 and isinstance(data, dict) and data.get("short_url"):
                        return str(data["short_url"]).strip(), None
                    err = None
                    if isinstance(data, dict):
                        err = (
                            data.get("AliasError")
                            or data.get("UrlError")
                            or data.get("PasswordError")
                            or data.get("MaxClicksError")
                            or data.get("message")
                        )
                    return None, f"spoo.me: {err or f'HTTP {resp.status}'}"

            if provider == "dagd":
                params = {"url": url}
                if alias:
                    params["shorturl"] = alias
                async with session.get(
                    "https://da.gd/s", params=params, timeout=timeout
                ) as resp:
                    txt = (await resp.text()).strip()
                    if resp.status == 200 and txt.startswith(("http://", "https://")):
                        return txt, None
                    return None, f"da.gd: {txt[:120] or f'HTTP {resp.status}'}"

            if provider == "tinyurl":
                async with session.get(
                    "https://tinyurl.com/api-create.php",
                    params={"url": url},
                    timeout=timeout,
                ) as resp:
                    txt = (await resp.text()).strip()
                    if resp.status == 200 and txt.startswith(("http://", "https://")):
                        return txt, None
                    return None, f"TinyURL: {txt[:120] or f'HTTP {resp.status}'}"

            if provider == "cleanuri":
                async with session.post(
                    "https://cleanuri.com/api/v1/shorten",
                    data={"url": url},
                    timeout=timeout,
                ) as resp:
                    data = await self._read_json_safe(resp)
                    if resp.status == 200 and isinstance(data, dict) and data.get("result_url"):
                        return str(data["result_url"]).strip(), None
                    err = data.get("error") if isinstance(data, dict) else None
                    return None, f"CleanURI: {err or f'HTTP {resp.status}'}"

            return None, self.strings("err_unknown_provider").format(provider=provider)
        except asyncio.TimeoutError:
            return None, self.strings("err_timeout").format(provider=provider)
        except Exception as exc:
            return None, f"{provider}: {str(exc)[:120]}"

    async def _shorten_smart(
        self,
        url: str,
        *,
        provider: Optional[str] = None,
        alias: Optional[str] = None,
        password: Optional[str] = None,
        max_clicks: Optional[int] = None,
        allow_fallback: bool = True,
    ) -> Tuple[Optional[str], str, Optional[str]]:
        if password or max_clicks is not None:
            if provider and not (
                PROVIDERS.get(provider, {}).get("password")
                and PROVIDERS.get(provider, {}).get("max_clicks")
            ):
                return (
                    None,
                    provider,
                    self.strings("provider_no_feature").format(
                        provider=PROVIDERS.get(provider, {}).get("name", provider)
                    ),
                )
            provider = "spoome"
            allow_fallback = False

        chosen = (provider or self.config["default_provider"] or "isgd").lower()
        if chosen not in PROVIDERS:
            chosen = "isgd"

        is_custom = bool(alias or password or max_clicks is not None)
        cache_key = f"short:{chosen}:{url}"
        if not is_custom:
            cached = self._cache_get(cache_key)
            if cached:
                return cached, chosen, None

        candidates = [chosen]
        if allow_fallback and not is_custom:
            for p in FALLBACK_ORDER:
                if p not in candidates:
                    candidates.append(p)

        errors: List[str] = []
        for prov in candidates:
            short_url, err = await self._shorten_via_provider(
                url,
                prov,
                alias=alias,
                password=password,
                max_clicks=max_clicks,
            )
            if short_url:
                if not is_custom:
                    self._cache_set(f"short:{prov}:{url}", short_url)
                return short_url, prov, None
            if err:
                errors.append(err)

        return None, chosen, " | ".join(errors[:3]) or self.strings("err_all_failed")

    # ─── Redirect Chain Tracer (HTTP + Meta + JS) ───────────

    async def _trace_redirects(self, start_url: str) -> TraceResult:
        max_hops = int(self.config["max_redirects"] or 10)
        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=self.config["timeout"])
        headers = {
            "User-Agent": BROWSER_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
        }

        chain: List[RedirectHop] = []
        current_url = start_url
        final_ip: Optional[str] = None
        final_status: Optional[int] = None
        page_title: Optional[str] = None
        content_type = ""
        error_note: Optional[str] = None
        visited = set()

        for _hop in range(max_hops + 1):
            if current_url in visited:
                error_note = self.strings("trace_loop")
                break
            visited.add(current_url)

            ip_str, ssrf_err = await self._validate_host_ssrf(current_url)
            if ssrf_err:
                error_note = ssrf_err
                chain.append(RedirectHop(url=current_url, status="BLOCKED", ip=ip_str))
                break

            final_ip = ip_str
            next_url: Optional[str] = None
            hop_type = "HTTP"
            status_code: Optional[int] = None

            try:
                async with session.head(
                    current_url, headers=headers, allow_redirects=False, timeout=timeout
                ) as resp:
                    status_code = resp.status
                    content_type = resp.headers.get("Content-Type", "")
                    loc = resp.headers.get("Location")
                    if status_code in (301, 302, 303, 307, 308) and loc:
                        next_url = urljoin(current_url, loc.strip())
            except Exception:
                status_code = None

            need_get = (
                status_code in (None, 400, 403, 405, 501)
                or (
                    not next_url
                    and status_code == 200
                    and ("html" in content_type.lower() or not content_type)
                )
            )
            if need_get:
                try:
                    async with session.get(
                        current_url, headers=headers, allow_redirects=False, timeout=timeout
                    ) as resp:
                        status_code = resp.status
                        content_type = resp.headers.get("Content-Type", "")
                        loc = resp.headers.get("Location")
                        if status_code in (301, 302, 303, 307, 308) and loc:
                            next_url = urljoin(current_url, loc.strip())
                        elif status_code == 200 and ("html" in content_type.lower() or not content_type):
                            chunk = await resp.content.read(MAX_HTML_SNIPPET_BYTES)
                            snippet = _decode_html_bytes(chunk, content_type)

                            meta_target = _extract_meta_refresh_url(snippet)
                            if meta_target:
                                next_url = urljoin(current_url, meta_target)
                                hop_type = "META"
                            elif len(snippet) < 4096:
                                m_js = JS_REDIRECT_RE.search(snippet)
                                if m_js:
                                    js_target = html.unescape(m_js.group(1)).strip()
                                    if js_target:
                                        next_url = urljoin(current_url, js_target)
                                        hop_type = "JS"

                            if not next_url:
                                m_title = TITLE_RE.search(snippet)
                                if m_title:
                                    t = re.sub(r"\s+", " ", html.unescape(m_title.group(1))).strip()
                                    if t:
                                        page_title = t[:140]
                except asyncio.TimeoutError:
                    error_note = self.strings("trace_timeout")
                    chain.append(RedirectHop(url=current_url, status="TIMEOUT", ip=ip_str))
                    break
                except Exception as exc:
                    error_note = self.strings("trace_conn_err").format(error=str(exc)[:120])
                    chain.append(RedirectHop(url=current_url, status="ERR", ip=ip_str))
                    break

            final_status = status_code
            chain.append(RedirectHop(url=current_url, status=status_code, ip=ip_str, hop_type=hop_type))

            if not next_url or next_url == current_url:
                break
            current_url = next_url
        else:
            error_note = self.strings("trace_max_hops").format(max_hops=max_hops)

        final_url = chain[-1].url if chain else start_url
        cleaned_final, removed_trackers = _clean_tracking_url(final_url)

        return TraceResult(
            start_url=start_url,
            final_url=final_url,
            cleaned_final=cleaned_final,
            removed_trackers=removed_trackers,
            chain=chain,
            final_ip=final_ip,
            final_status=final_status,
            content_type=content_type.split(";")[0].strip() if content_type else "",
            title=page_title,
            warnings=self._analyze_url_security(final_url),
            error=error_note,
        )

    # ─── QR Encoding & Multi-Pass Decoding ──────────────────

    @staticmethod
    def _generate_qr_local(payload: str, *, invert: bool = False) -> Optional[bytes]:
        if qrcode is None:
            return None
        try:
            qr = qrcode.QRCode(
                version=None,
                error_correction=qrcode.constants.ERROR_CORRECT_M,
                box_size=10,
                border=3,
            )
            qr.add_data(payload)
            qr.make(fit=True)
            fill = "#F0F4F8" if invert else "black"
            back = "#0E1117" if invert else "white"
            img = qr.make_image(fill_color=fill, back_color=back)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
        except Exception as exc:
            logger.debug(f"Local QR generation failed: {exc}")
            return None

    async def _generate_qr_bytes(
        self, payload: str, *, invert: bool = False
    ) -> Tuple[Optional[bytes], Optional[str]]:
        raw = await asyncio.to_thread(self._generate_qr_local, payload, invert=invert)
        if raw:
            return raw, None

        if not self.config["allow_online_qr_fallback"]:
            return None, self.strings("qr_gen_offline_only")

        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=self.config["timeout"])
        params = {
            "size": "512x512",
            "margin": "16",
            "format": "png",
            "data": payload,
            "color": "F0F4F8" if invert else "000000",
            "bgcolor": "0E1117" if invert else "FFFFFF",
        }
        try:
            async with session.get(
                "https://api.qrserver.com/v1/create-qr-code/",
                params=params,
                timeout=timeout,
            ) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    if data.startswith(b"\x89PNG"):
                        return data, None
                return None, self.strings("qr_gen_err").format(status=resp.status)
        except Exception as exc:
            return None, self.strings("qr_gen_exc").format(error=str(exc)[:120])

    @staticmethod
    def _cv2_decode_frame(detector: Any, frame: Any) -> List[str]:
        found: List[str] = []
        if hasattr(detector, "detectAndDecodeMulti"):
            ok, decoded_info, _, _ = detector.detectAndDecodeMulti(frame)
            if ok and decoded_info:
                for txt in decoded_info:
                    if txt and txt not in found:
                        found.append(txt)
        if not found:
            txt, _, _ = detector.detectAndDecode(frame)
            if txt:
                found.append(txt)
        return found

    def _scan_qr_local(self, filepath: str) -> List[str]:
        # Pass 1: OpenCV multi-pass (original -> 2x upscale -> Otsu threshold -> inverted)
        if cv2 is not None and np is not None:
            try:
                data = np.fromfile(filepath, dtype=np.uint8)
                img = cv2.imdecode(data, cv2.IMREAD_COLOR)
                if img is not None:
                    detector = cv2.QRCodeDetector()
                    candidates = [img]
                    h, w = img.shape[:2]
                    if min(h, w) < 420:
                        candidates.append(cv2.resize(img, (w * 2, h * 2), interpolation=cv2.INTER_CUBIC))
                    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                    _, otsu = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
                    candidates.append(otsu)
                    candidates.append(cv2.bitwise_not(gray))

                    for frame in candidates:
                        found = self._cv2_decode_frame(detector, frame)
                        if found:
                            return found
            except Exception as exc:
                logger.debug(f"OpenCV QR scan failed: {exc}")

        # Pass 2: pyzbar fallback (original -> inverted grayscale)
        if pyzbar_decode is not None and Image is not None:
            try:
                with Image.open(filepath) as pil_img:
                    frames = [pil_img]
                    if ImageOps is not None:
                        frames.append(ImageOps.invert(pil_img.convert("L")))
                    for frame in frames:
                        found = []
                        for r in pyzbar_decode(frame):
                            txt = r.data.decode("utf-8", errors="replace").strip()
                            if txt and txt not in found:
                                found.append(txt)
                        if found:
                            return found
            except Exception as exc:
                logger.debug(f"pyzbar QR scan failed: {exc}")

        return []

    @staticmethod
    def _prepare_upload_image(filepath: str) -> Tuple[bytes, str]:
        """Converts WebP or non-standard formats to PNG before uploading to remote QR API."""
        ext = os.path.splitext(filepath)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".gif"):
            with open(filepath, "rb") as fh:
                return fh.read(), os.path.basename(filepath) or "qr.png"

        if Image is not None:
            try:
                with Image.open(filepath) as im:
                    buf = io.BytesIO()
                    im.convert("RGB").save(buf, format="PNG")
                    return buf.getvalue(), "qr.png"
            except Exception:
                pass

        if cv2 is not None and np is not None:
            try:
                data = np.fromfile(filepath, dtype=np.uint8)
                img = cv2.imdecode(data, cv2.IMREAD_COLOR)
                if img is not None:
                    ok, enc = cv2.imencode(".png", img)
                    if ok:
                        return enc.tobytes(), "qr.png"
            except Exception:
                pass

        with open(filepath, "rb") as fh:
            return fh.read(), os.path.basename(filepath) or "qr.png"

    async def _scan_qr_file(self, filepath: str) -> Tuple[List[str], Optional[str], str]:
        local_res = await asyncio.to_thread(self._scan_qr_local, filepath)
        if local_res:
            return local_res, None, "local"

        has_local_engine = (cv2 is not None) or (pyzbar_decode is not None)
        if not self.config["allow_online_qr_fallback"]:
            if not has_local_engine:
                return [], self.strings("qr_offline_only"), "none"
            return [], None, "local"

        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=self.config["timeout"])
        try:
            file_bytes, filename = await asyncio.to_thread(self._prepare_upload_image, filepath)
            form = aiohttp.FormData()
            form.add_field("file", file_bytes, filename=filename, content_type="image/png")
            async with session.post(
                "https://api.qrserver.com/v1/read-qr-code/",
                data=form,
                timeout=timeout,
            ) as resp:
                if resp.status != 200:
                    return [], self.strings("qr_api_err").format(status=resp.status), "online"
                payload = await self._read_json_safe(resp)
                texts: List[str] = []
                if isinstance(payload, list):
                    for item in payload:
                        for sym in (item or {}).get("symbol") or []:
                            data = sym.get("data")
                            if data and str(data).strip() and str(data).strip() not in texts:
                                texts.append(str(data).strip())
                return texts, None, "online"
        except Exception as exc:
            return [], self.strings("qr_scan_exc").format(error=str(exc)[:140]), "online"

    # ─── Click Analytics ────────────────────────────────────

    async def _fetch_short_stats(self, short_url: str) -> Tuple[Optional[str], Optional[str]]:
        try:
            parsed = urlsplit(short_url)
        except Exception:
            return None, self.strings("stats_invalid_url")

        host = (parsed.hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        slug = parsed.path.strip("/").split("/")[0]
        if not slug:
            return None, self.strings("stats_no_slug")

        session = await self._get_session()
        timeout = aiohttp.ClientTimeout(total=self.config["timeout"])

        if host == "spoo.me":
            try:
                async with session.post(
                    f"https://spoo.me/stats/{quote(slug)}",
                    headers={"Accept": "application/json"},
                    timeout=timeout,
                ) as resp:
                    if resp.status != 200:
                        return None, self.strings("stats_http_err").format(host="spoo.me", status=resp.status)
                    data = await self._read_json_safe(resp)
                    if not isinstance(data, dict):
                        return None, self.strings("stats_bad_resp").format(host="spoo.me")

                    lines = [
                        self.strings("stats_title").format(host="spoo.me") + "\n",
                        f"▪ <b>{self.strings('lbl_short_url')}:</b> <code>{utils.escape_html(short_url)}</code>",
                    ]
                    if data.get("url"):
                        lines.append(
                            f"▪ <b>{self.strings('lbl_destination')}:</b> <code>{utils.escape_html(str(data['url'])[:220])}</code>"
                        )
                    clicks = data.get("total-clicks", data.get("total_clicks", 0))
                    uniq = data.get("total_unique_clicks")
                    c_line = f"▪ <b>{self.strings('lbl_total_clicks')}:</b> <code>{clicks}</code>"
                    if uniq is not None:
                        c_line += f" ({self.strings('lbl_unique_clicks').format(count=uniq)})"
                    lines.append(c_line)
                    if data.get("max-clicks"):
                        lines.append(
                            f"▪ <b>{self.strings('lbl_max_clicks')}:</b> <code>{data['max-clicks']}</code>"
                        )
                    if data.get("creation-date"):
                        lines.append(
                            f"▪ <b>{self.strings('lbl_created')}:</b> <code>{utils.escape_html(str(data['creation-date']))}</code>"
                        )
                    if data.get("last-click"):
                        lines.append(
                            f"▪ <b>{self.strings('lbl_last_click')}:</b> <code>{utils.escape_html(str(data['last-click']))}</code>"
                        )
                    if isinstance(data.get("country"), dict) and data["country"]:
                        top_c = sorted(data["country"].items(), key=lambda x: -int(x[1] or 0))[:5]
                        lines.append(
                            f"▪ <b>{self.strings('lbl_countries')}:</b> "
                            + ", ".join(f"{utils.escape_html(str(k))}: <code>{v}</code>" for k, v in top_c)
                        )
                    return "\n".join(lines), None
            except Exception as exc:
                return None, self.strings("stats_req_err").format(host="spoo.me", error=str(exc)[:120])

        if host in ("is.gd", "v.gd"):
            try:
                async with session.get(
                    f"https://{host}/stats.php",
                    params={"url": slug},
                    timeout=timeout,
                ) as resp:
                    if resp.status != 200:
                        return None, self.strings("stats_http_err").format(host=host, status=resp.status)
                    page = await resp.text()
                    if "does not have statistics" in page.lower() or "not logging statistics" in page.lower():
                        return None, self.strings("stats_not_logged").format(host=host)
                    m_clicks = re.search(r"has been accessed\s*<b>\s*([\d,]+)\s*</b>", page, re.IGNORECASE)
                    m_dest = re.search(r'forwards to\s*<a[^>]+href="([^"]+)"', page, re.IGNORECASE)
                    if not m_clicks and not m_dest:
                        return None, self.strings("stats_parse_err").format(host=host)
                    lines = [
                        self.strings("stats_title").format(host=host) + "\n",
                        f"▪ <b>{self.strings('lbl_short_url')}:</b> <code>{utils.escape_html(short_url)}</code>",
                    ]
                    if m_dest:
                        lines.append(
                            f"▪ <b>{self.strings('lbl_destination')}:</b> <code>{utils.escape_html(html.unescape(m_dest.group(1))[:220])}</code>"
                        )
                    if m_clicks:
                        lines.append(
                            f"▪ <b>{self.strings('lbl_total_clicks')}:</b> <code>{m_clicks.group(1)}</code>"
                        )
                    lines.append(
                        f"🌐 <a href='https://{host}/stats.php?url={quote(slug)}'>"
                        f"{self.strings('lbl_open_charts').format(host=host)}</a>"
                    )
                    return "\n".join(lines), None
            except Exception as exc:
                return None, self.strings("stats_req_err").format(host=host, error=str(exc)[:120])

        return None, self.strings("stats_unsupported").format(prefix=self.get_prefix())

    # ─── Card & Keyboard Renderers ──────────────────────────

    def _render_short_card(self, state: Dict[str, Any]) -> str:
        prov_code = state["provider"]
        prov_name = PROVIDERS.get(prov_code, {}).get("name", prov_code)
        short_url = state["short_url"]
        orig_url = state["orig_url"]
        removed = state.get("removed_trackers") or []
        saved_chars = len(orig_url) - len(short_url)

        lines = [
            self.strings("card_short_title").format(provider=utils.escape_html(prov_name)) + "\n",
            f"▪ <b>{self.strings('lbl_short_url')}:</b> <code>{utils.escape_html(short_url)}</code>",
            f"▪ <b>{self.strings('lbl_orig_url')}:</b> <code>{utils.escape_html(orig_url[:220])}{'…' if len(orig_url) > 220 else ''}</code>",
        ]
        if saved_chars > 0:
            lines.append(
                f"▪ <b>{self.strings('lbl_saved_chars')}:</b> <code>-{saved_chars}</code> {self.strings('unit_chars')}"
            )
        if removed:
            lines.append(
                f"▪ <b>{self.strings('lbl_trackers_removed').format(count=len(removed))}:</b> "
                f"<code>{utils.escape_html(', '.join(removed[:6]))}</code>"
            )
        if state.get("has_password"):
            lines.append(
                f"▪ <b>{self.strings('lbl_protection')}:</b> {self.strings('val_password_set')}"
            )
        if state.get("max_clicks"):
            lines.append(
                f"▪ <b>{self.strings('lbl_max_clicks')}:</b> <code>{state['max_clicks']}</code>"
            )
        return "\n".join(lines)

    def _short_markup(self, skey: str, current_provider: str, short_url: str) -> List[List[dict]]:
        row1: List[dict] = []
        btn_url = _safe_button_url(short_url)
        if btn_url:
            row1.append({"text": self.strings("btn_open"), "url": btn_url})
        row1.append({"text": self.strings("btn_qr"), "callback": self._cb_send_qr, "args": (skey, "short")})
        row1.append({"text": self.strings("btn_unshort"), "callback": self._cb_unshort_state, "args": (skey, "short")})

        rows = [row1]
        if PROVIDERS.get(current_provider, {}).get("stats"):
            rows.append([{"text": self.strings("btn_stats"), "callback": self._cb_stats_state, "args": (skey,)}])

        alt_provs = [p for p in ("isgd", "spoome", "dagd", "tinyurl") if p != current_provider][:3]
        if alt_provs:
            rows.append([
                {
                    "text": f"🔁 {PROVIDERS[p]['name']}",
                    "callback": self._cb_reshorten,
                    "args": (skey, p),
                }
                for p in alt_provs
            ])
        rows.append([{"text": self.strings("btn_close"), "action": "close"}])
        return rows

    def _render_unshort_card(self, info: TraceResult, spoofs: Optional[List[Tuple[str, str]]] = None) -> str:
        hops = max(0, len(info.chain) - 1)
        final_host = urlsplit(info.final_url).hostname or "—"

        lines = [
            self.strings("card_unshort_title").format(hops=hops) + "\n",
            f"▪ <b>{self.strings('lbl_final_url')}:</b>\n<code>{utils.escape_html(info.final_url[:400])}</code>",
            f"▪ <b>{self.strings('lbl_domain')}:</b> <code>{utils.escape_html(final_host)}</code>"
            + (f" (<code>{utils.escape_html(info.final_ip)}</code>)" if info.final_ip else ""),
        ]
        if info.final_status is not None:
            ct = f" · <code>{utils.escape_html(info.content_type)}</code>" if info.content_type else ""
            lines.append(f"▪ <b>{self.strings('lbl_http_status')}:</b> <code>HTTP {info.final_status}</code>{ct}")
        if info.title:
            lines.append(f"▪ <b>{self.strings('lbl_page_title')}:</b> {utils.escape_html(info.title)}")

        if spoofs:
            lines.append("\n" + self.strings("hdr_spoof_alert"))
            for vis, real in spoofs[:2]:
                lines.append(
                    f"▪ {self.strings('lbl_visible')}: <code>{utils.escape_html(vis[:90])}</code>\n"
                    f"▪ {self.strings('lbl_actual')}: <code>{utils.escape_html(real[:90])}</code>"
                )

        if info.warnings:
            lines.append("\n" + self.strings("hdr_sec_warnings"))
            for w in info.warnings:
                lines.append(f"▪ {w}")

        if info.removed_trackers:
            lines.append(
                f"\n▪ <b>{self.strings('lbl_trackers_found')}:</b> <code>{len(info.removed_trackers)}</code> "
                f"(<code>{utils.escape_html(', '.join(info.removed_trackers[:5]))}</code>)"
            )

        if info.error:
            lines.append(f"\n⚠️ <b>{self.strings('lbl_note')}:</b> <i>{utils.escape_html(info.error)}</i>")

        if len(info.chain) > 1:
            chain_lines = []
            for idx, step in enumerate(info.chain, 1):
                tag = f"[{step.hop_type} {step.status}]" if step.hop_type != "HTTP" else f"[{step.status}]"
                u_disp = step.url if len(step.url) <= 85 else step.url[:82] + "…"
                chain_lines.append(f"{idx}. {tag} <code>{utils.escape_html(u_disp)}</code>")
            lines.append(
                f"\n<blockquote expandable><b>{self.strings('hdr_redirect_chain')}</b>\n"
                + "\n".join(chain_lines)
                + "</blockquote>"
            )

        return "\n".join(lines)

    def _unshort_markup(self, skey: str, info: TraceResult) -> List[List[dict]]:
        rows: List[List[dict]] = []
        row1: List[dict] = []
        btn_url = _safe_button_url(info.final_url)
        if btn_url:
            row1.append({"text": self.strings("btn_open"), "url": btn_url})
        row1.append({"text": self.strings("btn_qr"), "callback": self._cb_send_qr, "args": (skey, "final")})
        row1.append({"text": self.strings("btn_shorten"), "callback": self._cb_shorten_from_state, "args": (skey, "final")})
        rows.append(row1)

        if info.removed_trackers:
            rows.append([{"text": self.strings("btn_clean"), "callback": self._cb_show_clean, "args": (skey,)}])
        rows.append([{"text": self.strings("btn_close"), "action": "close"}])
        return rows

    # ─── Flag Parsers ───────────────────────────────────────

    @staticmethod
    def _parse_short_flags(raw: str) -> Tuple[ShortFlags, str]:
        opts = ShortFlags()
        tokens = (raw or "").split()
        rest: List[str] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            low = tok.lower()
            if low in ("-s", "--service", "--provider") and i + 1 < len(tokens):
                p = tokens[i + 1].lower().replace(".", "")
                if p in PROVIDERS:
                    opts.provider = p
                else:
                    opts.invalid_provider = tokens[i + 1]
                i += 2
            elif low in ("-a", "--alias") and i + 1 < len(tokens):
                opts.alias = tokens[i + 1][:40]
                i += 2
            elif low in ("-p", "--pass", "--password") and i + 1 < len(tokens):
                opts.password = tokens[i + 1][:64]
                i += 2
            elif low in ("-m", "--max", "--max-clicks") and i + 1 < len(tokens):
                if tokens[i + 1].isdigit() and int(tokens[i + 1]) > 0:
                    opts.max_clicks = int(tokens[i + 1])
                i += 2
            elif low in ("-c", "--clean"):
                opts.clean = True
                i += 1
            elif low in ("--raw", "--noclean"):
                opts.clean = False
                i += 1
            else:
                rest.append(tok)
                i += 1
        return opts, " ".join(rest)

    @staticmethod
    def _parse_qr_flags(raw: str) -> Tuple[bool, str]:
        text = (raw or "").strip()
        invert = False
        for flag in ("-inv", "--invert"):
            if text.lower() == flag:
                return True, ""
            if text.lower().startswith(flag + " "):
                invert = True
                text = text[len(flag) + 1 :].strip()
                break
        return invert, text

    # ─── Commands ───────────────────────────────────────────

    @loader.command(
        ru_doc="[флаги] <url> — сократить одну или несколько ссылок (-s, -a, -p, -m, -c/--raw)",
        de_doc="[Optionen] <URL> — eine oder mehrere URLs kürzen (-s, -a, -p, -m, -c/--raw)",
        ua_doc="[параметри] <url> — скоротити одне або декілька посилань (-s, -a, -p, -m, -c/--raw)",
        alias="shorten",
    )
    async def short(self, m: Message):
        """[flags] <url(s)> — shorten one or multiple URLs (-s, -a, -p, -m, -c/--raw)"""
        raw_args = utils.get_args_raw(m)
        opts, clean_args = self._parse_short_flags(raw_args)

        if opts.invalid_provider:
            await utils.answer(
                m,
                self.strings("shorten_failed").format(
                    error=utils.escape_html(
                        self.strings("err_unknown_provider").format(provider=opts.invalid_provider)
                    )
                ),
            )
            return

        urls, _ = await self._collect_input_urls(m, clean_args)
        if not urls:
            await utils.answer(m, self.strings("no_url").format(prefix=self.get_prefix()))
            return

        status = await utils.answer(m, self.strings("processing"))
        do_clean = self.config["auto_clean_trackers"] if opts.clean is None else opts.clean

        if len(urls) > 1:
            sem = asyncio.Semaphore(BATCH_CONCURRENCY)

            async def _one(u: str) -> Tuple[str, Optional[str], Optional[str]]:
                async with sem:
                    target_u = _clean_tracking_url(u)[0] if do_clean else u
                    short_u, prov, err = await self._shorten_smart(
                        target_u,
                        provider=opts.provider,
                        allow_fallback=(opts.provider is None),
                    )
                    if short_u:
                        self._history_add(short_u, target_u, prov)
                    return u, short_u, err

            results = await asyncio.gather(*(_one(u) for u in urls))
            lines = [self.strings("batch_short_title").format(count=len(results)) + "\n"]
            for idx, (orig, short_u, err) in enumerate(results, 1):
                if short_u:
                    host = (urlsplit(orig).hostname or orig)[:40]
                    lines.append(
                        f"{idx}. <code>{utils.escape_html(short_u)}</code> ← <i>{utils.escape_html(host)}</i>"
                    )
                else:
                    lines.append(f"{idx}. ❌ <i>{utils.escape_html(str(err)[:80])}</i>")
            await self._send_form(
                status,
                "\n".join(lines),
                [[{"text": self.strings("btn_close"), "action": "close"}]],
            )
            return

        orig_url = urls[0]
        removed: List[str] = []
        target_url = orig_url
        if do_clean:
            target_url, removed = _clean_tracking_url(orig_url)

        short_url, used_prov, err = await self._shorten_smart(
            target_url,
            provider=opts.provider,
            alias=opts.alias,
            password=opts.password,
            max_clicks=opts.max_clicks,
            allow_fallback=(opts.provider is None),
        )
        if not short_url:
            await utils.answer(
                status,
                self.strings("shorten_failed").format(error=utils.escape_html(err or "unknown")),
            )
            return

        self._history_add(short_url, target_url, used_prov)
        state = {
            "short_url": short_url,
            "orig_url": target_url,
            "provider": used_prov,
            "removed_trackers": removed,
            "has_password": bool(opts.password),
            "max_clicks": opts.max_clicks,
            "chat_id": utils.get_chat_id(m),
        }
        skey = self._state_put(state)
        await self._send_form(
            status,
            self._render_short_card(state),
            self._short_markup(skey, used_prov, short_url),
        )

    @loader.command(
        ru_doc="<url> — трассировка цепочки перенаправлений и проверка безопасности ссылки",
        de_doc="<URL> — Weiterleitungskette verfolgen und Sicherheitsprüfung durchführen",
        ua_doc="<url> — трасування ланцюжка перенаправлень та перевірка безпеки посилання",
        alias="expand",
    )
    async def unshort(self, m: Message):
        """<url> — trace redirect chain and inspect destination security indicators"""
        raw_args = utils.get_args_raw(m)
        urls, spoofs = await self._collect_input_urls(m, raw_args)
        if not urls:
            await utils.answer(m, self.strings("no_url").format(prefix=self.get_prefix()))
            return

        status = await utils.answer(m, self.strings("unshorting"))
        info = await self._trace_redirects(urls[0])
        state = {
            "unshort_info": info,
            "final_url": info.final_url,
            "cleaned_url": info.cleaned_final,
            "orig_url": info.final_url,
            "chat_id": utils.get_chat_id(m),
        }
        skey = self._state_put(state)
        await self._send_form(
            status,
            self._render_unshort_card(info, spoofs=spoofs),
            self._unshort_markup(skey, info),
        )

    @loader.command(
        ru_doc="<url> — удалить параметры отслеживания (UTM, fbclid, yclid и др.)",
        de_doc="<URL> — Tracking-Parameter (UTM, fbclid, yclid usw.) aus URLs entfernen",
        ua_doc="<url> — видалити параметри відстеження (UTM, fbclid, yclid тощо)",
        alias="linkclean",
    )
    async def cleanlink(self, m: Message):
        """<url(s)> — strip tracking parameters (UTM, fbclid, yclid, domain trackers)"""
        urls, _ = await self._collect_input_urls(m, utils.get_args_raw(m))
        if not urls:
            await utils.answer(m, self.strings("no_url").format(prefix=self.get_prefix()))
            return

        if len(urls) > 1:
            lines = [self.strings("batch_clean_title").format(count=len(urls)) + "\n"]
            for idx, u in enumerate(urls, 1):
                cleaned, rem = _clean_tracking_url(u)
                badge = (
                    self.strings("batch_clean_removed").format(count=len(rem))
                    if rem
                    else self.strings("batch_clean_none")
                )
                lines.append(f"{idx}. <code>{utils.escape_html(cleaned)}</code> ({badge})")
            await utils.answer(m, "\n".join(lines))
            return

        cleaned, rem = _clean_tracking_url(urls[0])
        if rem:
            text = (
                f"{self.strings('clean_done_title')}\n\n"
                f"▪ <b>{self.strings('lbl_clean_url')}:</b>\n<code>{utils.escape_html(cleaned)}</code>\n\n"
                f"▪ <b>{self.strings('lbl_removed_params').format(count=len(rem))}:</b> "
                f"<code>{utils.escape_html(', '.join(rem[:12]))}</code>"
            )
        else:
            text = (
                f"{self.strings('clean_none_title')}\n\n"
                f"▪ <code>{utils.escape_html(cleaned)}</code>"
            )

        state = {"final_url": cleaned, "orig_url": cleaned, "chat_id": utils.get_chat_id(m)}
        skey = self._state_put(state)
        await self._send_form(
            m,
            text,
            [
                [
                    {"text": self.strings("btn_shorten"), "callback": self._cb_shorten_from_state, "args": (skey, "final")},
                    {"text": self.strings("btn_qr"), "callback": self._cb_send_qr, "args": (skey, "final")},
                ],
                [{"text": self.strings("btn_close"), "action": "close"}],
            ],
        )

    @loader.command(
        ru_doc="[-inv] <текст|url> — сгенерировать PNG QR-код (-inv для тёмной темы)",
        de_doc="[-inv] <Text|URL> — PNG-QR-Code generieren (-inv für Dunkelmodus)",
        ua_doc="[-inv] <текст|url> — згенерувати PNG QR-код (-inv для темної теми)",
        alias="makeqr",
    )
    async def qr(self, m: Message):
        """[-inv] <text|url> — generate a PNG QR code image"""
        invert, payload = self._parse_qr_flags(utils.get_args_raw(m))
        if not payload:
            reply = await m.get_reply_message()
            if reply:
                raw_reply = reply.raw_text or ""
                urls, _ = self._extract_urls_from_text(
                    raw_reply, entity_source_text=raw_reply, entities=getattr(reply, "entities", None)
                )
                payload = urls[0] if urls else raw_reply.strip()

        if not payload:
            await utils.answer(m, self.strings("qr_payload_missing"))
            return

        if len(payload) > 1500:
            await utils.answer(m, self.strings("qr_payload_too_long"))
            return

        status = await utils.answer(m, self.strings("generating_qr"))
        png_bytes, err = await self._generate_qr_bytes(payload, invert=invert)
        if not png_bytes:
            await utils.answer(status, f"❌ <b>{err}</b>")
            return

        buf = io.BytesIO(png_bytes)
        buf.name = "qrcode.png"
        preview = payload if len(payload) <= 200 else payload[:197] + "…"
        caption = f"{self.strings('qr_caption')}\n<code>{utils.escape_html(preview)}</code>"
        try:
            await self._client.send_file(
                utils.get_chat_id(m),
                buf,
                caption=caption,
                reply_to=getattr(m, "reply_to_msg_id", None),
            )
            try:
                status_msg = status[0] if isinstance(status, list) else status
                await status_msg.delete()
            except Exception:
                pass
        except Exception as exc:
            await utils.answer(
                status,
                self.strings("qr_send_failed").format(error=utils.escape_html(str(exc)[:140])),
            )

    @loader.command(
        ru_doc="(ответ на фото/статичный стикер/файл) — декодировать QR-код и проанализировать содержимое",
        de_doc="(Antwort auf Bild/statischen Sticker) — QR-Code dekodieren und Inhalt analysieren",
        ua_doc="(відповідь на фото/статичний стикер/файл) — декодувати QR-код та проаналізувати вміст",
        alias="readqr",
    )
    async def qrscan(self, m: Message):
        """(reply to image/static sticker) — decode QR code and inspect extracted content"""
        reply = await m.get_reply_message()
        if not reply:
            await utils.answer(m, self.strings("no_image"))
            return

        has_photo = bool(getattr(reply, "photo", None))
        doc = getattr(reply, "document", None)
        mime = str(getattr(doc, "mime_type", "") or "").lower() if doc else ""

        if getattr(reply, "sticker", None) and mime and not mime.startswith("image/"):
            await utils.answer(m, self.strings("qr_animated_sticker"))
            return

        is_img_doc = bool(doc and mime.startswith("image/"))
        if not has_photo and not is_img_doc:
            await utils.answer(m, self.strings("no_image"))
            return

        if doc and getattr(doc, "size", 0) and doc.size > MAX_QR_IMAGE_BYTES:
            await utils.answer(m, self.strings("img_too_big"))
            return

        status = await utils.answer(m, self.strings("scanning_qr"))
        tmpdir = tempfile.mkdtemp(prefix="lt_qr_")
        try:
            filepath = await self._client.download_media(reply, tmpdir)
            if not filepath or not os.path.exists(filepath):
                await utils.answer(status, self.strings("download_failed"))
                return
            if os.path.getsize(filepath) > MAX_QR_IMAGE_BYTES:
                await utils.answer(status, self.strings("img_too_big"))
                return

            results, err, engine = await self._scan_qr_file(filepath)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

        if err:
            await utils.answer(status, f"❌ <b>{err}</b>")
            return
        if not results:
            await utils.answer(status, self.strings("qr_not_found"))
            return

        first = results[0]
        eng_badge = (
            self.strings("qr_engine_local")
            if engine == "local"
            else self.strings("qr_engine_cloud")
        )

        # 1. URL payload
        norm_url = _normalize_input_url(first)
        if norm_url:
            warnings = self._analyze_url_security(norm_url)
            cleaned, rem = _clean_tracking_url(norm_url)
            lines = [
                self.strings("qr_decoded_title").format(engine=eng_badge) + "\n",
                f"▪ <b>{self.strings('lbl_url')}:</b>\n<code>{utils.escape_html(norm_url)}</code>",
            ]
            if warnings:
                lines.append("\n" + self.strings("hdr_sec_check"))
                for w in warnings:
                    lines.append(f"▪ {w}")
            if rem:
                lines.append("\n" + self.strings("qr_trackers_note").format(count=len(rem)))
            if len(results) > 1:
                lines.append("\n" + self.strings("qr_more_codes").format(count=len(results) - 1))

            state = {
                "final_url": norm_url,
                "cleaned_url": cleaned,
                "orig_url": norm_url,
                "chat_id": utils.get_chat_id(m),
            }
            skey = self._state_put(state)
            kb = [
                [
                    {"text": self.strings("btn_unshort"), "callback": self._cb_unshort_state, "args": (skey, "final")},
                    {"text": self.strings("btn_shorten"), "callback": self._cb_shorten_from_state, "args": (skey, "final")},
                ],
            ]
            row2: List[dict] = []
            btn_url = _safe_button_url(norm_url)
            if btn_url:
                row2.append({"text": self.strings("btn_open"), "url": btn_url})
            if rem:
                row2.append({"text": self.strings("btn_clean_short"), "callback": self._cb_show_clean, "args": (skey,)})
            if row2:
                kb.append(row2)
            kb.append([{"text": self.strings("btn_close"), "action": "close"}])

            await self._send_form(status, "\n".join(lines), kb)
            return

        # 2. Wi-Fi payload
        wifi_info = _parse_wifi_qr(first)
        if wifi_info:
            lines = [
                self.strings("qr_wifi_title").format(engine=eng_badge) + "\n",
                f"▪ <b>{self.strings('lbl_ssid')}:</b> <code>{utils.escape_html(wifi_info.get('S', '—'))}</code>",
                f"▪ <b>{self.strings('lbl_auth')}:</b> <code>{utils.escape_html(wifi_info.get('T', 'Open'))}</code>",
            ]
            if wifi_info.get("P"):
                lines.append(
                    f"▪ <b>{self.strings('lbl_password')}:</b> <code>{utils.escape_html(wifi_info['P'])}</code>"
                )
            if wifi_info.get("H", "").lower() == "true":
                lines.append(
                    f"▪ <b>{self.strings('lbl_hidden_net')}:</b> {self.strings('val_yes')}"
                )
            await utils.answer(status, "\n".join(lines))
            return

        # 3. 2FA / OTPAuth payload
        otp_info = _parse_otpauth_qr(first)
        if otp_info:
            lines = [
                self.strings("qr_otp_title").format(engine=eng_badge) + "\n",
                f"▪ <b>{self.strings('lbl_otp_type')}:</b> <code>{utils.escape_html(otp_info['type'])}</code>",
                f"▪ <b>{self.strings('lbl_otp_issuer')}:</b> <code>{utils.escape_html(otp_info['issuer'])}</code>",
                f"▪ <b>{self.strings('lbl_otp_account')}:</b> <code>{utils.escape_html(otp_info['account'])}</code>",
                f"▪ <b>{self.strings('lbl_otp_secret')}:</b> <tg-spoiler><code>{utils.escape_html(otp_info['secret'])}</code></tg-spoiler>",
            ]
            await utils.answer(status, "\n".join(lines))
            return

        # 4. vCard contact payload
        vcard_info = _parse_vcard_qr(first)
        if vcard_info:
            lines = [self.strings("qr_vcard_title").format(engine=eng_badge) + "\n"]
            if vcard_info.get("name"):
                lines.append(
                    f"▪ <b>{self.strings('lbl_contact_name')}:</b> <code>{utils.escape_html(vcard_info['name'])}</code>"
                )
            if vcard_info.get("org"):
                lines.append(
                    f"▪ <b>{self.strings('lbl_org')}:</b> <code>{utils.escape_html(vcard_info['org'])}</code>"
                )
            for phone in vcard_info.get("phones", [])[:3]:
                lines.append(
                    f"▪ <b>{self.strings('lbl_phone')}:</b> <code>{utils.escape_html(phone)}</code>"
                )
            for email in vcard_info.get("emails", [])[:3]:
                lines.append(
                    f"▪ <b>{self.strings('lbl_email')}:</b> <code>{utils.escape_html(email)}</code>"
                )
            if vcard_info.get("url"):
                lines.append(
                    f"▪ <b>{self.strings('lbl_url')}:</b> <code>{utils.escape_html(vcard_info['url'])}</code>"
                )
            await utils.answer(status, "\n".join(lines))
            return

        # 5. Geo coordinates payload
        geo_info = _parse_geo_qr(first)
        if geo_info:
            lat, lon = geo_info
            map_url = f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=16/{lat}/{lon}"
            text = (
                self.strings("qr_geo_title").format(engine=eng_badge) + "\n\n"
                f"▪ <b>{self.strings('lbl_coords')}:</b> <code>{lat}, {lon}</code>"
            )
            await self._send_form(
                status,
                text,
                [
                    [{"text": self.strings("btn_open_map"), "url": map_url}],
                    [{"text": self.strings("btn_close"), "action": "close"}],
                ],
            )
            return

        # 6. mailto / tel payloads
        mailto_info = _parse_mailto_qr(first)
        if mailto_info:
            lines = [
                self.strings("qr_mailto_title").format(engine=eng_badge) + "\n",
                f"▪ <b>{self.strings('lbl_email')}:</b> <code>{utils.escape_html(mailto_info['email'])}</code>",
            ]
            if mailto_info.get("subject"):
                lines.append(
                    f"▪ <b>{self.strings('lbl_subject')}:</b> <code>{utils.escape_html(mailto_info['subject'])}</code>"
                )
            await utils.answer(status, "\n".join(lines))
            return

        tel_num = _parse_tel_qr(first)
        if tel_num:
            text = (
                self.strings("qr_tel_title").format(engine=eng_badge) + "\n\n"
                f"▪ <b>{self.strings('lbl_phone')}:</b> <code>{utils.escape_html(tel_num)}</code>"
            )
            await utils.answer(status, text)
            return

        # 7. Plain text fallback
        lines = [self.strings("qr_decoded_title").format(engine=eng_badge) + "\n"]
        for idx, txt in enumerate(results[:5], 1):
            prefix_num = f"<b>#{idx}:</b>\n" if len(results) > 1 else ""
            escaped = utils.escape_html(txt[:1500])
            block = (
                f"<blockquote expandable><code>{escaped}</code></blockquote>"
                if len(txt) > 180
                else f"<code>{escaped}</code>"
            )
            lines.append(f"{prefix_num}{block}")
        await utils.answer(status, "\n\n".join(lines))

    @loader.command(
        ru_doc="<короткий url> — получить статистику переходов (spoo.me, is.gd, v.gd)",
        de_doc="<Kurz-URL> — Klickstatistiken abrufen (spoo.me, is.gd, v.gd)",
        ua_doc="<короткий url> — отримати статистику переходів (spoo.me, is.gd, v.gd)",
        alias="linkstats",
    )
    async def shortstats(self, m: Message):
        """<short url> — retrieve click statistics (spoo.me, is.gd, v.gd)"""
        urls, _ = await self._collect_input_urls(m, utils.get_args_raw(m))
        if not urls:
            await utils.answer(m, self.strings("no_url").format(prefix=self.get_prefix()))
            return

        status = await utils.answer(m, self.strings("loading_stats"))
        text, err = await self._fetch_short_stats(urls[0])
        if err or not text:
            await utils.answer(status, f"⚠️ <b>{err or self.strings('stats_unavailable')}</b>")
            return
        await utils.answer(status, text)

    @loader.command(
        ru_doc="[поиск] — открыть журнал сокращённых ссылок",
        de_doc="[Suchbegriff] — Protokoll gekürzter URLs öffnen",
        ua_doc="[пошук] — відкрити журнал скорочених посилань",
        alias="shorthistory",
    )
    async def linkhistory(self, m: Message):
        """[query] — inspect, search, and manage shortened URL journal"""
        if not self._history:
            await utils.answer(m, self.strings("history_empty"))
            return
        q = utils.get_args_raw(m).strip()[:50]
        chat_id = utils.get_chat_id(m)
        text, kb = self._render_history_page(0, q, chat_id)
        await self._send_form(m, text, kb)

    @loader.command(
        ru_doc="Вывести справочное руководство по командам и параметрам LinkTools",
        de_doc="Referenzhandbuch für Befehle und Optionen von LinkTools anzeigen",
        ua_doc="Вивести довідкове керівництво з команд та параметрів LinkTools",
    )
    async def linkhelp(self, m: Message):
        """Display LinkTools reference documentation"""
        p = self.get_prefix()
        local_gen = self.strings("help_engine_local") if qrcode else self.strings("help_engine_cloud")
        local_scan = self.strings("help_engine_local") if (cv2 or pyzbar_decode) else self.strings("help_engine_cloud")
        text = self.strings("help_text").format(
            prefix=p,
            gen_engine=local_gen,
            scan_engine=local_scan,
        )
        await utils.answer(m, text)

    # ─── Callbacks (Single-Answer Safe) ─────────────────────

    async def _cb_reshorten(self, call: InlineCall, skey: str, provider: str):
        state = self._state_get(skey)
        if not state:
            await call.edit(text=self.strings("session_expired"))
            return
        if provider not in PROVIDERS:
            await self._safe_cb_answer(
                call,
                self.strings("err_unknown_provider").format(provider=provider),
                show_alert=True,
            )
            return

        await call.edit(
            text=self.strings("cb_reshortening").format(provider=PROVIDERS[provider]["name"])
        )
        short_url, used_prov, err = await self._shorten_smart(
            state["orig_url"], provider=provider, allow_fallback=False
        )
        if not short_url:
            await self._safe_cb_answer(
                call,
                self.strings("cb_error").format(error=err or "unknown"),
                show_alert=True,
            )
            await call.edit(
                text=self._render_short_card(state),
                reply_markup=self._short_markup(skey, state["provider"], state["short_url"]),
            )
            return

        state["short_url"] = short_url
        state["provider"] = used_prov
        state["has_password"] = False
        state["max_clicks"] = None
        self._history_add(short_url, state["orig_url"], used_prov)
        await call.edit(
            text=self._render_short_card(state),
            reply_markup=self._short_markup(skey, used_prov, short_url),
        )

    async def _cb_shorten_from_state(self, call: InlineCall, skey: str, field: str):
        state = self._state_get(skey)
        if not state:
            await call.edit(text=self.strings("session_expired"))
            return
        target = state.get("final_url") if field == "final" else state.get("orig_url")
        if not target:
            await self._safe_cb_answer(call, self.strings("url_not_found"), show_alert=True)
            return

        await call.edit(text=self.strings("cb_shortening"))
        clean_target, rem = (
            _clean_tracking_url(target) if self.config["auto_clean_trackers"] else (target, [])
        )
        short_url, used_prov, err = await self._shorten_smart(clean_target)
        if not short_url:
            await self._safe_cb_answer(
                call,
                self.strings("cb_error").format(error=err or "unknown"),
                show_alert=True,
            )
            await call.edit(
                text=self.strings("shorten_failed").format(error=utils.escape_html(err or "unknown")),
                reply_markup=[[{"text": self.strings("btn_close"), "action": "close"}]],
            )
            return

        self._history_add(short_url, clean_target, used_prov)
        new_state = {
            "short_url": short_url,
            "orig_url": clean_target,
            "provider": used_prov,
            "removed_trackers": rem,
            "chat_id": state.get("chat_id"),
        }
        new_key = self._state_put(new_state)
        await call.edit(
            text=self._render_short_card(new_state),
            reply_markup=self._short_markup(new_key, used_prov, short_url),
        )

    async def _cb_unshort_state(self, call: InlineCall, skey: str, field: str):
        state = self._state_get(skey)
        if not state:
            await call.edit(text=self.strings("session_expired"))
            return
        target = state.get("short_url") if field == "short" else state.get("final_url")
        if not target:
            await self._safe_cb_answer(call, self.strings("url_not_found"), show_alert=True)
            return

        await call.edit(text=self.strings("unshorting"))
        info = await self._trace_redirects(target)
        state["unshort_info"] = info
        state["final_url"] = info.final_url
        state["cleaned_url"] = info.cleaned_final
        await call.edit(
            text=self._render_unshort_card(info),
            reply_markup=self._unshort_markup(skey, info),
        )

    async def _cb_stats_state(self, call: InlineCall, skey: str):
        state = self._state_get(skey)
        if not state or not state.get("short_url"):
            await call.edit(text=self.strings("session_expired"))
            return

        await call.edit(text=self.strings("loading_stats"))
        text, err = await self._fetch_short_stats(state["short_url"])
        if err or not text:
            await self._safe_cb_answer(
                call,
                err or self.strings("stats_unavailable"),
                show_alert=True,
            )
            await call.edit(
                text=self._render_short_card(state),
                reply_markup=self._short_markup(skey, state["provider"], state["short_url"]),
            )
            return

        await call.edit(
            text=text,
            reply_markup=[[
                {"text": self.strings("btn_back"), "callback": self._cb_back_to_short, "args": (skey,)},
                {"text": self.strings("btn_close"), "action": "close"},
            ]],
        )

    async def _cb_back_to_short(self, call: InlineCall, skey: str):
        state = self._state_get(skey)
        if not state or not state.get("short_url"):
            await call.edit(text=self.strings("session_expired"))
            return
        await call.edit(
            text=self._render_short_card(state),
            reply_markup=self._short_markup(skey, state["provider"], state["short_url"]),
        )

    async def _cb_show_clean(self, call: InlineCall, skey: str):
        state = self._state_get(skey)
        if not state or not state.get("cleaned_url"):
            await self._safe_cb_answer(call, self.strings("session_expired"), show_alert=True)
            return
        cleaned = state["cleaned_url"]
        state["final_url"] = cleaned
        state["orig_url"] = cleaned
        await call.edit(
            text=f"{self.strings('clean_view_title')}\n\n<code>{utils.escape_html(cleaned)}</code>",
            reply_markup=[
                [
                    {"text": self.strings("btn_shorten"), "callback": self._cb_shorten_from_state, "args": (skey, "final")},
                    {"text": self.strings("btn_qr"), "callback": self._cb_send_qr, "args": (skey, "final")},
                ],
                [{"text": self.strings("btn_close"), "action": "close"}],
            ],
        )

    async def _cb_send_qr(self, call: InlineCall, skey: str, field: str):
        state = self._state_get(skey)
        if not state:
            await self._safe_cb_answer(call, self.strings("session_expired"), show_alert=True)
            return
        payload = state.get("short_url") if field == "short" else state.get("final_url")
        chat_id = state.get("chat_id")
        if not payload or not chat_id:
            await self._safe_cb_answer(call, self.strings("no_qr_data"), show_alert=True)
            return

        png_bytes, err = await self._generate_qr_bytes(payload)
        if not png_bytes:
            await self._safe_cb_answer(
                call,
                self.strings("cb_error").format(error=err or "QR"),
                show_alert=True,
            )
            return

        buf = io.BytesIO(png_bytes)
        buf.name = "qrcode.png"
        try:
            await self._client.send_file(
                chat_id,
                buf,
                caption=f"{self.strings('qr_caption')}\n<code>{utils.escape_html(payload[:250])}</code>",
            )
            await self._safe_cb_answer(call, self.strings("qr_sent"))
        except Exception as exc:
            await self._safe_cb_answer(
                call,
                self.strings("cb_error").format(error=str(exc)[:100]),
                show_alert=True,
            )

    # ─── Audit Log ──────────────────────────────────────────

    def _filtered_history(self, query: str) -> List[Dict[str, Any]]:
        q = (query or "").strip().lower()
        if not q:
            return self._history
        return [
            h
            for h in self._history
            if q in str(h.get("short", "")).lower()
            or q in str(h.get("orig", "")).lower()
            or q in str(h.get("provider", "")).lower()
        ]

    def _render_history_page(
        self, page: int, query: str, chat_id: Optional[int] = None
    ) -> Tuple[str, List[List[dict]]]:
        items = self._filtered_history(query)
        hdr = self.strings("hist_title") + (
            f" · 🔍 <code>{utils.escape_html(query)}</code>" if query else ""
        )
        if not items:
            return (
                hdr + "\n\n" + self.strings("history_not_found"),
                [[{"text": self.strings("btn_close"), "action": "close"}]],
            )

        per_page = 6
        total_pages = max(1, math.ceil(len(items) / per_page))
        page = page % total_pages
        chunk = items[page * per_page : (page + 1) * per_page]

        page_label = self.strings("hist_page").format(page=page + 1, total=total_pages)
        lines = [f"{hdr} (<code>{len(items)}</code> · {page_label})\n"]
        kb: List[List[dict]] = []
        for idx, h in enumerate(chunk, page * per_page + 1):
            host = (urlsplit(h["orig"]).hostname or h["orig"])[:30]
            lines.append(
                f"{idx}. <code>{utils.escape_html(h['short'])}</code> → <i>{utils.escape_html(host)}</i> "
                f"({utils.escape_html(h.get('ts', ''))})"
            )
            kb.append([
                {
                    "text": f"🔗 {idx}. {h['short'].replace('https://', '')[:32]}",
                    "callback": self._cb_hist_open,
                    "args": (h["id"], page, query, chat_id),
                }
            ])

        if total_pages > 1:
            kb.append([
                {"text": "◀️", "callback": self._cb_hist_page, "args": (page - 1, query, chat_id)},
                {"text": f"{page + 1}/{total_pages}", "callback": self._cb_noop},
                {"text": "▶️", "callback": self._cb_hist_page, "args": (page + 1, query, chat_id)},
            ])
        kb.append([
            {"text": self.strings("btn_clear_all"), "callback": self._cb_hist_clear_confirm, "args": (query, chat_id)},
            {"text": self.strings("btn_close"), "action": "close"},
        ])
        return "\n".join(lines), kb

    async def _cb_noop(self, call: InlineCall):
        await self._safe_cb_answer(call)

    async def _cb_hist_page(self, call: InlineCall, page: int, query: str, chat_id: Optional[int]):
        text, kb = self._render_history_page(page, query, chat_id)
        await call.edit(text=text, reply_markup=kb)

    async def _cb_hist_open(
        self, call: InlineCall, item_id: str, back_page: int, query: str, chat_id: Optional[int]
    ):
        item = next((h for h in self._history if h.get("id") == item_id), None)
        if not item:
            await self._safe_cb_answer(call, self.strings("record_not_found"), show_alert=True)
            return

        prov_name = PROVIDERS.get(item.get("provider", ""), {}).get("name", item.get("provider", ""))
        text = (
            self.strings("hist_entry_title").format(provider=utils.escape_html(prov_name)) + "\n\n"
            f"▪ <b>{self.strings('lbl_short_url')}:</b> <code>{utils.escape_html(item['short'])}</code>\n"
            f"▪ <b>{self.strings('lbl_orig_url')}:</b> <code>{utils.escape_html(item['orig'][:350])}</code>\n"
            f"▪ <b>{self.strings('lbl_created')}:</b> <code>{utils.escape_html(item.get('ts', '—'))}</code>"
        )

        row1: List[dict] = []
        btn_url = _safe_button_url(item["short"])
        if btn_url:
            row1.append({"text": self.strings("btn_open"), "url": btn_url})
        if chat_id:
            skey = self._state_put({"short_url": item["short"], "chat_id": chat_id})
            row1.append({"text": self.strings("btn_qr"), "callback": self._cb_send_qr, "args": (skey, "short")})
        if self._supports_stats(item["short"]):
            row1.append({
                "text": self.strings("btn_stats"),
                "callback": self._cb_hist_stats,
                "args": (item_id, back_page, query, chat_id),
            })

        kb: List[List[dict]] = []
        if row1:
            kb.append(row1)
        kb.append([
            {"text": self.strings("btn_back"), "callback": self._cb_hist_page, "args": (back_page, query, chat_id)},
            {"text": self.strings("btn_delete"), "callback": self._cb_hist_del, "args": (item_id, back_page, query, chat_id)},
            {"text": self.strings("btn_close"), "action": "close"},
        ])
        await call.edit(text=text, reply_markup=kb)

    async def _cb_hist_stats(
        self, call: InlineCall, item_id: str, back_page: int, query: str, chat_id: Optional[int]
    ):
        item = next((h for h in self._history if h.get("id") == item_id), None)
        if not item:
            await self._safe_cb_answer(call, self.strings("record_not_found"), show_alert=True)
            return

        await call.edit(text=self.strings("loading_stats"))
        text, err = await self._fetch_short_stats(item["short"])
        if err or not text:
            await self._safe_cb_answer(call, err or self.strings("stats_unavailable"), show_alert=True)
            await self._cb_hist_open(call, item_id, back_page, query, chat_id)
            return

        await call.edit(
            text=text,
            reply_markup=[[
                {"text": self.strings("btn_back"), "callback": self._cb_hist_open, "args": (item_id, back_page, query, chat_id)},
                {"text": self.strings("btn_close"), "action": "close"},
            ]],
        )

    async def _cb_hist_del(
        self, call: InlineCall, item_id: str, back_page: int, query: str, chat_id: Optional[int]
    ):
        self._history = [h for h in self._history if h.get("id") != item_id]
        self.set("history", self._history)
        await self._safe_cb_answer(call, self.strings("record_deleted"))
        text, kb = self._render_history_page(back_page, query, chat_id)
        await call.edit(text=text, reply_markup=kb)

    async def _cb_hist_clear_confirm(self, call: InlineCall, query: str, chat_id: Optional[int]):
        await call.edit(
            text=self.strings("hist_clear_confirm"),
            reply_markup=[[
                {"text": self.strings("btn_confirm_yes"), "callback": self._cb_hist_clear_yes},
                {"text": self.strings("btn_confirm_no"), "callback": self._cb_hist_page, "args": (0, query, chat_id)},
            ]],
        )

    async def _cb_hist_clear_yes(self, call: InlineCall):
        self._history.clear()
        self.set("history", self._history)
        await self._safe_cb_answer(call, self.strings("history_cleared"))
        await call.edit(
            text=self.strings("history_empty"),
            reply_markup=[[{"text": self.strings("btn_close"), "action": "close"}]],
        )
