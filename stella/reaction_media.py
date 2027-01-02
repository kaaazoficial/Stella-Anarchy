"""Find openly licensed SFW GIFs and prepare them for native Anarchy messages.

Only Wikimedia Commons files with explicit CC0, Public Domain, CC BY or
CC BY-SA metadata are eligible. Stella downloads at most a few matching files
per command, never caches them, and keeps author/license/source attribution
with the resulting chat message.
"""
from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from stella.tenor import fetch_tenor_action_gif

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
COMMONS_PAGE_BASE = "https://commons.wikimedia.org/wiki/"
USER_AGENT = "Stella-Anarchy/1.0 (https://github.com/kaaazoficial/Stella-Anarchy)"
TIMEOUT_SECONDS = 7.0
MAX_GIF_BYTES = 512 * 1024
_ALLOWED_DOWNLOAD_TYPES = frozenset({"image/gif", "application/octet-stream"})
_LICENSE_RE = re.compile(
    r"^(?:CC0 1\.0|Public domain|CC BY(?:-SA)? (?:2\.0|2\.5|3\.0|4\.0))$",
    re.IGNORECASE,
)

# Explicit action-to-search mapping. Unsupported actions remain text-only.
ACTION_GIF_CATEGORIES: dict[str, str] = {
    "abrazo": "hug", "beso": "kiss", "patada": "kick", "golpe": "punch",
    "cachetada": "slap", "acariciar": "pat", "mimar": "cuddle",
    "morder": "bite", "consolar": "hug", "felicitar": "clap",
    "saludar": "wave", "bailar": "dance", "cosquillas": "tickle",
    "chocar": "highfive", "acompanar": "handhold", "asustar": "shocked",
    "cargar": "carry", "empujar": "throw", "admirar": "smile",
    "apoyar": "hug", "dormir": "sleep", "mirar": "stare",
    "tomarmano": "handhold", "animar": "happy", "aplaudir": "clap",
    "sonreir": "smile", "guinar": "wink", "cocinar": "cooking",
    "compartir": "sharing", "arropar": "cuddle", "peinar": "hair pat",
    "sorprender": "surprise", "brindar": "cheers", "rescatar": "rescue",
    "bromear": "laugh", "masajear": "massage", "acurrucar": "cuddle",
    "despeinar": "hair pat", "despedir": "wave goodbye", "recibir": "welcome",
    "agradecer": "smile", "dedicar": "smile", "ayudar": "helping",
    "proteger": "protecting", "regalar": "gift", "curar": "healing",
    "reganar": "angry", "ignorar": "ignore", "invitar": "invite",
    "pasear": "walking", "escuchar": "listening", "disculparse": "apology",
    "cantar": "singing",
}

# Wikimedia Commons file-description metadata is HTML-formatted.
def _metadata_text(metadata: Any) -> str:
    if isinstance(metadata, dict):
        metadata = metadata.get("value", "")
    if not isinstance(metadata, str):
        return ""
    plain = re.sub(r"<[^>]*>", " ", metadata)
    plain = html.unescape(plain)
    return " ".join(plain.split())[:300]


def _safe_artist_text(metadata: Any) -> str:
    plain = _metadata_text(metadata)
    plain = re.sub(r"[\x00-\x1f\x7f]", " ", plain)
    return re.sub(r"[@*_\x60~\[\]{}|]", "", plain)[:200]

def _metadata_url(metadata: Any) -> str:
    if isinstance(metadata, dict):
        metadata = metadata.get("value", "")
    if not isinstance(metadata, str):
        return ""
    match = re.search(r"""href\s*=\s*["']([^"']+)["']""", metadata, re.IGNORECASE)
    candidate = html.unescape(match.group(1) if match else metadata.strip())
    return candidate if candidate.startswith("https://") else ""


def _license_metadata(extmetadata: Any) -> tuple[str, str] | None:
    if not isinstance(extmetadata, dict):
        return None
    short_name = _metadata_text(extmetadata.get("LicenseShortName"))
    if not _LICENSE_RE.fullmatch(short_name):
        return None
    license_url = _metadata_url(extmetadata.get("LicenseUrl"))
    if license_url:
        parsed = urlsplit(license_url)
        if parsed.scheme != "https" or parsed.hostname not in {
            "creativecommons.org", "www.creativecommons.org"
        }:
            return None
    elif short_name.casefold() != "public domain":
        return None
    return short_name, license_url


def gif_category_for_action(action: str) -> str | None:
    return ACTION_GIF_CATEGORIES.get(str(action or "").strip().casefold())


def _valid_media_url(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 2000:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname != "upload.wikimedia.org"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or not parsed.path.startswith("/wikipedia/commons/")
        or not parsed.path.lower().endswith(".gif")
    ):
        return None
    return value


async def _download_gif(client: Any, media_url: str) -> bytes | None:
    """Stream a Commons GIF only when the file is a real GIF within 512 KiB."""
    try:
        async with client.stream(
            "GET", media_url, headers={"Accept": "image/gif, application/octet-stream"}
        ) as response:
            response.raise_for_status()
            content_type = str(response.headers.get("content-type") or "")
            content_type = content_type.split(";", 1)[0].strip().casefold()
            if content_type not in _ALLOWED_DOWNLOAD_TYPES:
                return None
            try:
                content_length = int(response.headers.get("content-length") or 0)
            except (TypeError, ValueError):
                content_length = 0
            if content_length > MAX_GIF_BYTES:
                return None
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > MAX_GIF_BYTES:
                    return None
                chunks.append(chunk)
        payload = b"".join(chunks)
        if not payload.startswith((b"GIF87a", b"GIF89a")):
            return None
        return payload
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError):
        return None


async def fetch_action_gif(action: str) -> dict[str, Any] | None:
    """Find one small, openly licensed Commons GIF with complete attribution."""
    category = gif_category_for_action(action)
    if not category:
        return None

    # Prefer Tenor's official GIF catalogue; Commons remains a keyless fallback.
    tenor_media = await fetch_tenor_action_gif(action)
    if tenor_media:
        return tenor_media

    search_term = f"animated GIF {category}"
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": search_term,
        "gsrnamespace": 6,
        "gsrlimit": 20,
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(TIMEOUT_SECONDS),
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        ) as client:
            response = await client.get(COMMONS_API, params=params)
            response.raise_for_status()
            payload = response.json()
            pages = payload.get("query", {}).get("pages", {})
            if not isinstance(pages, dict):
                return None

            # Search returns ranked results. Inspect metadata first and download
            # at most three compliant candidates to tolerate stale/broken files.
            attempts = 0
            for page in pages.values():
                if not isinstance(page, dict):
                    continue
                title = str(page.get("title") or "")
                image_info = page.get("imageinfo")
                if not title.startswith("File:") or not isinstance(image_info, list) or not image_info:
                    continue
                info = image_info[0]
                if not isinstance(info, dict) or info.get("mime") != "image/gif":
                    continue
                try:
                    size = int(info.get("size") or 0)
                except (TypeError, ValueError):
                    continue
                if size <= 0 or size > MAX_GIF_BYTES:
                    continue
                media_url = _valid_media_url(info.get("url"))
                if not media_url:
                    continue
                license_info = _license_metadata(info.get("extmetadata"))
                if not license_info:
                    continue
                license_name, license_url = license_info
                extmetadata = info.get("extmetadata") or {}
                artist = (
                    _safe_artist_text(extmetadata.get("Artist"))
                    or _safe_artist_text(extmetadata.get("Credit"))
                )
                if not artist:
                    continue

                attempts += 1
                gif_bytes = await _download_gif(client, media_url)
                if not gif_bytes:
                    if attempts >= 3:
                        break
                    continue

                page_url = COMMONS_PAGE_BASE + quote(title.replace(" ", "_"), safe=":/()")
                attribution_parts = [
                    f"Autor: {artist}",
                    f"Licencia: {license_name}",
                    f"Fuente: {page_url}",
                ]
                if license_url:
                    attribution_parts.append(f"Licencia: {license_url}")
                return {
                    "bytes": gif_bytes,
                    "content_type": "image/gif",
                    "category": category,
                    "artist": artist,
                    "license": license_name,
                    "license_url": license_url,
                    "source_url": page_url,
                    "attribution": " · ".join(attribution_parts),
                    "provider": "Wikimedia Commons",
                }
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError):
        return None
    return None
