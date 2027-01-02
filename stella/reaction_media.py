"""Allowlisted SFW GIF lookup and native Anarchy media upload support.

NEKOSBEST supplies the animation. Stella downloads only verified GIF bytes
from its allowlisted host, enforces Anarchy's 512 KiB limit, and hands those
bytes to Anarchy's /media endpoint. The chat never hotlinks the provider URL.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx

API_BASE = "https://nekos.best/api/v2"
USER_AGENT = "Stella-Anarchy (https://github.com/kaaazoficial/Stella-Anarchy)"
TIMEOUT_SECONDS = 5.0
MAX_GIF_BYTES = 512 * 1024
_ALLOWED_DOWNLOAD_TYPES = frozenset({"image/gif", "application/octet-stream"})

# Explicit action-to-category mapping. Unsupported actions remain text-only;
# they are never mapped to an unrelated or suggestive animation.
ACTION_GIF_CATEGORIES: dict[str, str] = {
    "abrazo": "hug",
    "beso": "kiss",
    "patada": "kick",
    "golpe": "punch",
    "cachetada": "slap",
    "acariciar": "pat",
    "mimar": "cuddle",
    "morder": "bite",
    "consolar": "hug",
    "felicitar": "clap",
    "saludar": "wave",
    "bailar": "dance",
    "cosquillas": "tickle",
    "chocar": "highfive",
    "acompanar": "handhold",
    "asustar": "shocked",
    "cargar": "carry",
    "empujar": "yeet",
    "admirar": "smile",
    "apoyar": "hug",
    "dormir": "sleep",
    "mirar": "stare",
    "tomarmano": "handhold",
    "animar": "happy",
    "aplaudir": "clap",
    "sonreir": "smile",
    "guinar": "wink",
    "cocinar": "feed",
    "compartir": "feed",
    "arropar": "cuddle",
    "peinar": "pat",
    "sorprender": "shocked",
    "brindar": "sip",
    "rescatar": "carry",
    "bromear": "laugh",
    "masajear": "pat",
    "acurrucar": "cuddle",
    "despeinar": "pat",
    "despedir": "wave",
    "recibir": "wave",
    "agradecer": "smile",
    "dedicar": "smile",
    "ayudar": "hug",
    "proteger": "carry",
    "regalar": "happy",
    "curar": "hug",
    "reganar": "angry",
    "ignorar": "lurk",
    "invitar": "wave",
    "pasear": "run",
    "escuchar": "nod",
    "disculparse": "shrug",
    "cantar": "dance",
}

# Categories documented by NEKOSBEST's current v2 GIF catalogue.
_ALLOWED_CATEGORIES = frozenset({
    "angry", "baka", "bite", "bleh", "blowkiss", "blush", "bonk",
    "bored", "carry", "clap", "confused", "cry", "cuddle", "dance",
    "facepalm", "feed", "handhold", "handshake", "happy", "highfive",
    "hug", "kabedon", "kick", "kiss", "lappillow", "laugh", "lurk",
    "nod", "nom", "nope", "nya", "pat", "peck", "poke", "pout",
    "punch", "run", "salute", "shake", "shoot", "shocked", "shrug",
    "sip", "slap", "sleep", "smile", "smug", "spin", "stare",
    "tableflip", "teehee", "think", "thumbsup", "tickle", "wag",
    "wave", "wink", "yawn", "yeet",
})


def gif_category_for_action(action: str) -> str | None:
    category = ACTION_GIF_CATEGORIES.get(str(action or "").strip().casefold())
    return category if category in _ALLOWED_CATEGORIES else None


def _valid_media_url(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 1000:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname != "nekos.best"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port not in (None, 443)
        or not parsed.path.startswith("/api/v2/")
        or not parsed.path.lower().endswith(".gif")
    ):
        return None
    return value


async def _download_gif(client: Any, media_url: str) -> bytes | None:
    """Download a GIF without redirects and stop as soon as it exceeds 512 KiB."""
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
    """Fetch one allowlisted animated GIF as verified bytes, not an external URL."""
    category = gif_category_for_action(action)
    if not category:
        return None
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(TIMEOUT_SECONDS),
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        ) as client:
            response = await client.get(f"{API_BASE}/{category}")
            response.raise_for_status()
            payload = response.json()

            results = payload.get("results") if isinstance(payload, dict) else None
            if not isinstance(results, list) or not results or not isinstance(results[0], dict):
                return None
            item = results[0]
            media_url = _valid_media_url(item.get("url"))
            if not media_url:
                return None

            gif_bytes = await _download_gif(client, media_url)
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError):
        return None

    if not gif_bytes:
        return None
    return {
        "url": media_url,
        "bytes": gif_bytes,
        "content_type": "image/gif",
        "category": category,
        "anime_name": str(item.get("anime_name") or "").strip()[:100],
        "provider": "NEKOSBEST",
        "provider_url": "https://nekos.best/",
    }
