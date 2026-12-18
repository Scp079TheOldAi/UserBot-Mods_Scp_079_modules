# License: MIT - You can modify this file but must keep author credit
# meta banner: https://raw.githubusercontent.com/Scp079TheOldAi/UserBot-Mods_Scp_079_modules/main/assets/WebShot_banner.jpeg
# meta developer: @Scp079Modules
# scope: hikka_min 1.6.2
__version__ = (1, 0, 0)

import asyncio
import io
import re
from typing import Optional, Tuple
from urllib.parse import quote, urlencode, urlparse

import aiohttp
from telethon.tl.types import Message

from .. import loader, utils

URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+(?::\d+)?(?:/[^\s<>\"']*)?"
)

DESKTOP_DEFAULT = (1920, 1080)
MOBILE_DEFAULT = (390, 844)


@loader.tds
class WebShotMod(loader.Module):
    """Делает скриншоты сайтов по ссылке или реплаю."""

    strings = {
        "name": "WebShot",
        "cfg_timeout": "Request timeout in seconds",
        "cfg_send_doc": "Send screenshot as uncompressed document by default",
        "cfg_check_url": "Check HTTP status and final redirect URL before taking a screenshot",
        "cfg_width": "Default desktop viewport width",
        "cfg_height": "Default desktop viewport height",
        "no_url": (
            "❌ No URL found.\n"
            "Usage: <code>{prefix}ws [-m] [-f] [-d] &lt;url&gt;</code> or reply to a message with a link.\n\n"
            "Flags:\n"
            "• <code>-m</code> — mobile viewport (390×844)\n"
            "• <code>-f</code> — full-page screenshot\n"
            "• <code>-d</code> — send as document (no compression)"
        ),
        "loading": "📸 <b>Capturing screenshot...</b>\n<code>{url}</code>",
        "failed": "❌ <b>Failed to capture screenshot.</b>\nAll providers returned an error or timed out.",
        "caption_base": "🌐 <b>WebShot</b> ({mode})\n🔗 <code>{url}</code>",
        "caption_redirect": "\n↪️ <b>Final URL:</b> <code>{final}</code>",
        "caption_status": "\n📡 <b>HTTP:</b> <code>{status}</code>",
        "caption_provider": "\n⚙️ <b>API:</b> <code>{provider}</code>",
    }

    strings_ru = {
        "cfg_timeout": "Таймаут запроса в секундах",
        "cfg_send_doc": "Отправлять скриншот документом (без сжатия) по умолчанию",
        "cfg_check_url": "Проверять HTTP-статус и финальный URL (редиректы)",
        "cfg_width": "Ширина окна для десктопного скриншота",
        "cfg_height": "Высота окна для десктопного скриншота",
        "no_url": (
            "❌ Ссылка не найдена.\n"
            "Использование: <code>{prefix}ws [-m] [-f] [-d] &lt;ссылка&gt;</code> или реплай на сообщение со ссылкой.\n\n"
            "Флаги:\n"
            "• <code>-m</code> — мобильная версия (390×844)\n"
            "• <code>-f</code> — вся страница целиком\n"
            "• <code>-d</code> — отправить документом (без сжатия)"
        ),
        "loading": "📸 <b>Делаю скриншот...</b>\n<code>{url}</code>",
        "failed": "❌ <b>Не удалось сделать скриншот.</b>\nВсе доступные сервисы вернули ошибку или не ответили вовремя.",
        "caption_base": "🌐 <b>WebShot</b> ({mode})\n🔗 <code>{url}</code>",
        "caption_redirect": "\n↪️ <b>Финальный URL:</b> <code>{final}</code>",
        "caption_status": "\n📡 <b>HTTP:</b> <code>{status}</code>",
        "caption_provider": "\n⚙️ <b>API:</b> <code>{provider}</code>",
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "timeout",
                25,
                doc=lambda: self.strings("cfg_timeout"),
                validator=loader.validators.Integer(minimum=5, maximum=90),
            ),
            loader.ConfigValue(
                "send_doc",
                False,
                doc=lambda: self.strings("cfg_send_doc"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "check_url",
                True,
                doc=lambda: self.strings("cfg_check_url"),
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "width",
                DESKTOP_DEFAULT[0],
                doc=lambda: self.strings("cfg_width"),
                validator=loader.validators.Integer(minimum=320, maximum=3840),
            ),
            loader.ConfigValue(
                "height",
                DESKTOP_DEFAULT[1],
                doc=lambda: self.strings("cfg_height"),
                validator=loader.validators.Integer(minimum=320, maximum=2160),
            ),
        )

    async def client_ready(self, client, db):
        self._client = client

    # --- URL & inspection helpers ---

    @staticmethod
    def _extract_url(text: str) -> Optional[str]:
        match = URL_RE.search(text)
        if not match:
            return None
        raw = match.group(0).rstrip(".,);:!?")
        if not raw.startswith(("http://", "https://")):
            raw = "https://" + raw
        parsed = urlparse(raw)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        return raw

    async def _probe_url(
        self,
        session: aiohttp.ClientSession,
        url: str,
    ) -> Tuple[Optional[int], Optional[str]]:
        """Check HTTP status and final URL after redirects."""
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        }
        probe_timeout = aiohttp.ClientTimeout(total=8)
        try:
            async with session.head(
                url,
                allow_redirects=True,
                headers=headers,
                timeout=probe_timeout,
            ) as resp:
                return resp.status, str(resp.url)
        except Exception:
            try:
                async with session.get(
                    url,
                    allow_redirects=True,
                    headers=headers,
                    timeout=probe_timeout,
                ) as resp:
                    return resp.status, str(resp.url)
            except Exception:
                return None, None

    # --- Screenshot providers ---

    async def _fetch_microlink(
        self,
        session: aiohttp.ClientSession,
        url: str,
        width: int,
        height: int,
        mobile: bool,
        full_page: bool,
    ) -> Optional[bytes]:
        params = {
            "url": url,
            "screenshot": "true",
            "meta": "false",
            "embed": "screenshot.url",
            "viewport.width": str(width),
            "viewport.height": str(height),
            "viewport.isMobile": "true" if mobile else "false",
            "screenshot.fullPage": "true" if full_page else "false",
        }
        api_url = f"https://api.microlink.io/?{urlencode(params)}"
        async with session.get(api_url) as resp:
            if resp.status != 200:
                return None
            ctype = resp.headers.get("Content-Type", "")
            if not ctype.startswith("image/"):
                return None
            data = await resp.read()
            return data if len(data) > 2048 else None

    async def _fetch_thumio(
        self,
        session: aiohttp.ClientSession,
        url: str,
        width: int,
        height: int,
        mobile: bool,
        full_page: bool,
    ) -> Optional[bytes]:
        if full_page:
            api_url = f"https://image.thum.io/get/width/{width}/fullpage/noanimate/{url}"
        else:
            api_url = f"https://image.thum.io/get/width/{width}/crop/{height}/noanimate/{url}"
        async with session.get(api_url) as resp:
            if resp.status != 200:
                return None
            ctype = resp.headers.get("Content-Type", "")
            if not ctype.startswith("image/"):
                return None
            data = await resp.read()
            return data if len(data) > 2048 else None

    async def _fetch_mshots(
        self,
        session: aiohttp.ClientSession,
        url: str,
        width: int,
        height: int,
        mobile: bool,
        full_page: bool,
    ) -> Optional[bytes]:
        encoded = quote(url, safe="")
        api_url = f"https://s0.wp.com/mshots/v1/{encoded}?w={width}&h={height}"
        for attempt in range(2):
            async with session.get(api_url, allow_redirects=True) as resp:
                if resp.status != 200:
                    return None
                ctype = resp.headers.get("Content-Type", "")
                if ctype.startswith("image/jpeg") or ctype.startswith("image/png"):
                    data = await resp.read()
                    if len(data) > 4096:
                        return data
            if attempt == 0:
                await asyncio.sleep(2.5)
        return None

    async def _capture(
        self,
        session: aiohttp.ClientSession,
        url: str,
        width: int,
        height: int,
        mobile: bool,
        full_page: bool,
    ) -> Tuple[Optional[bytes], Optional[str]]:
        providers = (
            ("microlink.io", self._fetch_microlink),
            ("thum.io", self._fetch_thumio),
            ("wp.com/mshots", self._fetch_mshots),
        )
        for name, fetcher in providers:
            try:
                data = await fetcher(session, url, width, height, mobile, full_page)
                if data:
                    return data, name
            except Exception:
                continue
        return None, None

    # --- Command ---

    @loader.command(
        ru_doc=(
            "[-m] [-f] [-d] <ссылка | реплай> — сделать скриншот сайта "
            "(-m: мобильная версия, -f: вся страница целиком, -d: отправить документом без сжатия)"
        ),
        alias="webshot",
    )
    async def ws(self, message: Message):
        """[-m] [-f] [-d] <url | reply> — screenshot a website (-m: mobile, -f: full page, -d: send as document)"""
        tokens = utils.get_args(message)
        reply = await message.get_reply_message()

        mobile = False
        full_page = False
        as_doc = self.config["send_doc"]
        url_parts = []

        for tok in tokens:
            low = tok.lower()
            if low in ("-m", "--mobile"):
                mobile = True
            elif low in ("-f", "--full"):
                full_page = True
            elif low in ("-d", "--doc"):
                as_doc = True
            else:
                url_parts.append(tok)

        source_text = " ".join(url_parts).strip()
        if not source_text and reply:
            source_text = reply.raw_text or ""

        url = self._extract_url(source_text)
        if not url:
            await utils.answer(
                message,
                self.strings("no_url").format(prefix=self.get_prefix()),
            )
            return

        status_msg = await utils.answer(
            message,
            self.strings("loading").format(url=utils.escape_html(url)),
        )

        width, height = (
            MOBILE_DEFAULT
            if mobile
            else (self.config["width"], self.config["height"])
        )
        timeout = aiohttp.ClientTimeout(total=self.config["timeout"])

        http_status: Optional[int] = None
        final_url: Optional[str] = None
        image_bytes: Optional[bytes] = None
        provider_name: Optional[str] = None

        async with aiohttp.ClientSession(timeout=timeout) as session:
            if self.config["check_url"]:
                http_status, final_url = await self._probe_url(session, url)

            target_url = final_url or url
            image_bytes, provider_name = await self._capture(
                session,
                target_url,
                width,
                height,
                mobile,
                full_page,
            )

        if not image_bytes:
            await utils.answer(status_msg, self.strings("failed"))
            return

        mode_parts = ["mobile" if mobile else f"{width}×{height}"]
        if full_page:
            mode_parts.append("full")
        mode_str = ", ".join(mode_parts)

        caption = self.strings("caption_base").format(
            mode=mode_str,
            url=utils.escape_html(url),
        )
        if final_url and final_url.rstrip("/") != url.rstrip("/"):
            caption += self.strings("caption_redirect").format(
                final=utils.escape_html(final_url)
            )
        if http_status is not None:
            caption += self.strings("caption_status").format(status=http_status)
        if provider_name:
            caption += self.strings("caption_provider").format(provider=provider_name)

        domain = urlparse(url).netloc.replace(":", "_") or "webshot"
        buf = io.BytesIO(image_bytes)
        buf.name = f"{domain}.png"

        await self._client.send_file(
            message.chat_id,
            buf,
            caption=caption,
            force_document=as_doc,
            reply_to=reply.id if reply else None,
        )
        await status_msg.delete()
