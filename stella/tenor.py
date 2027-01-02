"""Official Tenor v2 GIF search and bounded native-media downloads for Stella."""
from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from stella.images import validate_avatar_image_bytes

TENOR_SEARCH_URL = "https://tenor.googleapis.com/v2/search"
TENOR_REGISTER_SHARE_URL = "https://tenor.googleapis.com/v2/registershare"
TENOR_CLIENT_KEY = "stella_anarchy"
TENOR_LOCALE = "es_CL"
TENOR_COUNTRY = "CL"
TENOR_CONTENT_FILTER = "medium"
TIMEOUT_SECONDS = 8.0
MAX_MEDIA_BYTES = 512 * 1024
MIN_API_INTERVAL_SECONDS = 1.1
MAX_RESULTS = 8

_ALLOWED_MEDIA_HOSTS = frozenset({"media.tenor.com", "c.tenor.com"})
_ALLOWED_ITEM_HOSTS = frozenset({"tenor.com", "www.tenor.com"})
_FORMAT_PREFERENCE = ("tinygif", "gif", "nanogif")
_API_LOCK = asyncio.Lock()
_LAST_API_REQUEST_AT = 0.0

_ACTION_SEARCH_TERMS: dict[str, str] = {
    "abrazo": "hug", "beso": "kiss", "patada": "kick", "golpe": "punch",
    "cachetada": "slap", "acariciar": "pat", "mimar": "cuddle",
    "morder": "bite", "consolar": "comfort hug", "felicitar": "clap",
    "saludar": "wave hello", "bailar": "dance", "cosquillas": "tickle",
    "chocar": "high five", "acompanar": "handhold", "asustar": "shocked",
    "cargar": "carry", "empujar": "push", "admirar": "smile",
    "apoyar": "support hug", "dormir": "sleep", "mirar": "stare",
    "tomarmano": "holding hands", "animar": "cheer up", "aplaudir": "clap",
    "sonreir": "smile", "guinar": "wink", "cocinar": "cooking",
    "compartir": "sharing", "arropar": "cuddle", "peinar": "hair pat",
    "sorprender": "surprise", "brindar": "cheers", "rescatar": "rescue",
    "bromear": "laugh", "masajear": "massage", "acurrucar": "cuddle",
    "despeinar": "hair pat", "despedir": "wave goodbye", "recibir": "welcome",
    "agradecer": "thank you", "dedicar": "smile", "ayudar": "helping",
    "proteger": "protecting", "regalar": "gift", "curar": "healing",
    "reganar": "angry", "ignorar": "ignore", "invitar": "invite",
    "pasear": "walking together", "escuchar": "listening", "disculparse": "apology",
    "cantar": "singing",
}


def tenor_is_configured() -> bool:
    """Return whether a real Tenor API key is configured; never use demo keys."""
    return bool(os.getenv("TENOR_API_KEY", "").strip())


def _content_filter() -> str:
    value = os.getenv("TENOR_CONTENT_FILTER", TENOR_CONTENT_FILTER).strip().casefold()
    return value if value in {"high", "medium", "low", "off"} else TENOR_CONTENT_FILTER


def _valid_media_url(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 2000:
        return None
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname not in _ALLOWED_MEDIA_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.query
        or parsed.fragment
        or not parsed.path.lower().endswith(".gif")
    ):
        return None
    return value


def _valid_item_url(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 1000:
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    if (
        parsed.scheme != "https"
        or parsed.hostname not in _ALLOWED_ITEM_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
    ):
        return ""
    return value


async def _api_get(client: Any, endpoint: str, params: dict[str, Any]) -> Any:
    """Serialize API calls to stay below Tenor's documented 1 request/second cap."""
    global _LAST_API_REQUEST_AT
    async with _API_LOCK:
        wait = MIN_API_INTERVAL_SECONDS - (time.monotonic() - _LAST_API_REQUEST_AT)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            return await client.get(endpoint, params=params)
        finally:
            _LAST_API_REQUEST_AT = time.monotonic()


async def _download_gif(client: Any, media_url: str) -> bytes | None:
    try:
        async with client.stream(
            "GET",
            media_url,
            headers={"Accept": "image/gif, application/octet-stream"},
        ) as response:
            if response.status_code != 200:
                return None
            mime = str(response.headers.get("content-type") or "")
            mime = mime.split(";", 1)[0].strip().casefold()
            if mime not in {"image/gif", "application/octet-stream"}:
                return None
            try:
                declared_size = int(response.headers.get("content-length") or 0)
            except (TypeError, ValueError):
                declared_size = 0
            if declared_size > MAX_MEDIA_BYTES:
                return None

            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > MAX_MEDIA_BYTES:
                    return None
                chunks.append(chunk)

        payload = b"".join(chunks)
        if not payload.startswith((b"GIF87a", b"GIF89a")):
            return None
        image_info = validate_avatar_image_bytes(
            payload, "image/gif", max_bytes=MAX_MEDIA_BYTES
        )
        if int(image_info.get("frames") or 1) < 2:
            return None
        return payload
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError, OSError):
        return None


async def fetch_tenor_gif(query: str) -> dict[str, Any] | None:
    """Search Tenor and return an animated GIF that fits Anarchy's upload cap."""
    api_key = os.getenv("TENOR_API_KEY", "").strip()
    search_query = " ".join(str(query or "").split())[:120]
    if not api_key or not search_query:
        return None

    params = {
        "key": api_key,
        "client_key": os.getenv("TENOR_CLIENT_KEY", TENOR_CLIENT_KEY).strip() or TENOR_CLIENT_KEY,
        "q": search_query,
        "locale": os.getenv("TENOR_LOCALE", TENOR_LOCALE).strip() or TENOR_LOCALE,
        "country": os.getenv("TENOR_COUNTRY", TENOR_COUNTRY).strip() or TENOR_COUNTRY,
        "contentfilter": _content_filter(),
        "media_filter": "gif,tinygif,nanogif",
        "limit": MAX_RESULTS,
    }

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(TIMEOUT_SECONDS),
            follow_redirects=False,
            trust_env=False,
            headers={"Accept": "application/json", "User-Agent": "Stella-Anarchy/1.0"},
        ) as client:
            response = await _api_get(client, TENOR_SEARCH_URL, params)
            if response.status_code not in {200, 202}:
                return None
            payload = response.json()
            results = payload.get("results") if isinstance(payload, dict) else None
            if not isinstance(results, list):
                return None

            for result in results[:MAX_RESULTS]:
                if not isinstance(result, dict):
                    continue
                flags = {
                    value.strip().casefold()
                    for value in str(result.get("flags") or "").split(",")
                    if value.strip()
                }
                if "sticker" in flags or "static" in flags:
                    continue

                media_formats = result.get("media_formats")
                if not isinstance(media_formats, dict):
                    continue
                for format_name in _FORMAT_PREFERENCE:
                    media_format = media_formats.get(format_name)
                    if not isinstance(media_format, dict):
                        continue
                    media_url = _valid_media_url(media_format.get("url"))
                    if not media_url:
                        continue
                    try:
                        expected_size = int(media_format.get("size") or 0)
                    except (TypeError, ValueError):
                        expected_size = 0
                    if expected_size > MAX_MEDIA_BYTES:
                        continue

                    gif_bytes = await _download_gif(client, media_url)
                    if not gif_bytes:
                        continue

                    tenor_id = str(result.get("id") or "").strip()
                    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", tenor_id):
                        continue
                    item_url = _valid_item_url(result.get("itemurl"))
                    attribution = "Via Tenor"
                    if item_url:
                        attribution += f" · {item_url}"
                    return {
                        "bytes": gif_bytes,
                        "content_type": "image/gif",
                        "provider": "Tenor",
                        "tenor_id": tenor_id,
                        "query": search_query,
                        "item_url": item_url,
                        "attribution": attribution,
                        "format": format_name,
                    }
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError, OSError):
        # Never log an exception containing a request URL: it may contain the API key.
        return None
    return None


async def fetch_tenor_action_gif(action: str) -> dict[str, Any] | None:
    """Resolve a roleplay action to the same official Tenor GIF search."""
    term = _ACTION_SEARCH_TERMS.get(str(action or "").strip().casefold())
    return await fetch_tenor_gif(term) if term else None


async def register_tenor_share(tenor_id: str, query: str) -> bool:
    """Register a share only after Stella has actually posted the GIF to Anarchy."""
    api_key = os.getenv("TENOR_API_KEY", "").strip()
    safe_id = str(tenor_id or "").strip()
    search_query = " ".join(str(query or "").split())[:120]
    if (
        not api_key
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", safe_id)
        or not search_query
    ):
        return False

    params = {
        "key": api_key,
        "client_key": os.getenv("TENOR_CLIENT_KEY", TENOR_CLIENT_KEY).strip() or TENOR_CLIENT_KEY,
        "id": safe_id,
        "q": search_query,
        "locale": os.getenv("TENOR_LOCALE", TENOR_LOCALE).strip() or TENOR_LOCALE,
        "country": os.getenv("TENOR_COUNTRY", TENOR_COUNTRY).strip() or TENOR_COUNTRY,
    }
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(TIMEOUT_SECONDS),
            follow_redirects=False,
            trust_env=False,
            headers={"Accept": "application/json", "User-Agent": "Stella-Anarchy/1.0"},
        ) as client:
            response = await _api_get(client, TENOR_REGISTER_SHARE_URL, params)
            return response.status_code in {200, 202}
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError, OSError):
        return False
