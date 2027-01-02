"""Resolve roleplay actions to openly licensed GIFs for native Anarchy posts.

The actual search, licensing checks, animated-file validation, bounded download,
and attribution are centralized in stella.media_search to keep command GIFs
and social-action GIFs on exactly the same safe provider path.
"""
from __future__ import annotations

import re
from typing import Any

import httpx

from stella.images import validate_avatar_image_bytes
from stella.media_search import MAX_MEDIA_BYTES, MAX_SOURCE_GIF_BYTES, fetch_open_media

# Explicit action-to-search mapping. Unsupported actions remain text-only.
ACTION_GIF_CATEGORIES: dict[str, str] = {
    "abrazo": "hug", "beso": "kiss", "patada": "kick", "golpe": "punch",
    "cachetada": "slap", "acariciar": "petting", "mimar": "cuddle",
    "morder": "bite", "consolar": "hug", "felicitar": "clap",
    "saludar": "wave", "bailar": "dance", "cosquillas": "tickle",
    "chocar": "high five", "acompanar": "holding hands", "asustar": "shocked",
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


def gif_category_for_action(action: str) -> str | None:
    return ACTION_GIF_CATEGORIES.get(str(action or "").strip().casefold())


GIFUKAI_API = "https://api.gifukai.com/v1"
GIFUKAI_CDN_HOST = "cdn.gifukai.com"
GIFUKAI_MAX_ATTEMPTS = 4

# Only map actions that have a close semantic equivalent in Gifukai's
# documented anime-reaction catalogue. Unsupported gestures retain Commons.
_GIFUKAI_ACTIONS: dict[str, str] = {
    "hug": "hug", "kiss": "kiss", "kick": "kick", "punch": "punch",
    "slap": "slap", "petting": "pat", "cuddle": "cuddle", "bite": "bite",
    "clap": "clap", "wave": "wave", "dance": "dance", "tickle": "tickle",
    "high five": "high-five", "shocked": "shocked", "carry": "carry",
    "sleep": "sleep", "stare": "stare", "smile": "smile", "wink": "wink",
    "angry": "angry", "laugh": "laugh", "cry": "cry", "run": "run",
    "handshake": "handshake", "hand holding": "hand-hold",
    "holding hands": "hand-hold", "facepalm": "facepalm",
    "blush": "blush", "pout": "pout", "peek": "peek", "poke": "poke",
    "nod": "nod", "nope": "nope", "salute": "salute", "shrug": "shrug",
    "yawn": "yawn", "yeet": "yeet", "bonk": "bonk",
    "wall slam": "wall-slam", "lap pillow": "lap-pillow",
}


def _safe_gifukai_url(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 2000:
        return None
    try:
        from urllib.parse import urlsplit
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname != GIFUKAI_CDN_HOST
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.query
        or parsed.fragment
        or not parsed.path.startswith("/")
        or not parsed.path.lower().endswith(".gif")
    ):
        return None
    return value


def _safe_anime_name(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    value = " ".join(value.split())
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    return value[:120].strip()


async def _download_gifukai_gif(
    client: httpx.AsyncClient, url: str
) -> bytes | None:
    try:
        async with client.stream(
            "GET", url, headers={"Accept": "image/gif"}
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
            if declared_size > MAX_SOURCE_GIF_BYTES:
                return None
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > MAX_SOURCE_GIF_BYTES:
                    return None
                chunks.append(chunk)
        payload = b"".join(chunks)
        if not payload.startswith((b"GIF87a", b"GIF89a")):
            return None
        image_info = validate_avatar_image_bytes(
            payload, "image/gif", max_bytes=MAX_SOURCE_GIF_BYTES
        )
        if int(image_info.get("frames") or 1) < 2:
            return None
        return payload
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError, OSError):
        return None


async def _fetch_gifukai_action_gif(action: str) -> dict[str, Any] | None:
    """Fetch a curated anime reaction GIF without persisting media or URLs."""
    category = gif_category_for_action(action)
    if not category:
        return None
    endpoint = _GIFUKAI_ACTIONS.get(category.casefold())
    if not endpoint:
        return None

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(8.0),
            follow_redirects=False,
            trust_env=False,
            headers={"Accept": "application/json", "User-Agent": "Stella-Anarchy/1.0"},
        ) as client:
            for _ in range(GIFUKAI_MAX_ATTEMPTS):
                try:
                    response = await client.get(f"{GIFUKAI_API}/{endpoint}")
                    response.raise_for_status()
                    data = response.json()
                except (httpx.HTTPError, ValueError, TypeError):
                    continue
                if not isinstance(data, dict):
                    continue
                if str(data.get("content_type") or "").casefold() != "image/gif":
                    continue
                try:
                    declared_size = int(data.get("size_bytes") or 0)
                except (TypeError, ValueError):
                    declared_size = 0
                if declared_size > MAX_SOURCE_GIF_BYTES:
                    continue
                media_url = _safe_gifukai_url(data.get("url"))
                if not media_url:
                    continue
                media_bytes = await _download_gifukai_gif(client, media_url)
                if not media_bytes:
                    continue
                anime = _safe_anime_name(data.get("anime"))
                attribution_parts = ["GIF: Gifukai"]
                if anime:
                    attribution_parts.insert(0, f"Anime: {anime}")
                return {
                    "bytes": media_bytes,
                    "content_type": "image/gif",
                    "kind": "gif",
                    "title": anime or "Anime reaction",
                    "anime": anime,
                    "artist": "",
                    "license": "Third-party anime content; rights remain with respective owners",
                    "license_url": "",
                    "source_url": "https://gifukai.com/",
                    "attribution": " · ".join(attribution_parts),
                    "provider": "Gifukai",
                    "query": category,
                }
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError, OSError):
        return None
    return None



def _convert_animated_gif_to_webp(payload: bytes) -> bytes | None:
    """Convert a validated animated GIF to bounded animated WebP in memory."""
    from io import BytesIO
    import warnings
    from PIL import Image, ImageSequence

    frames: list[Image.Image] = []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(payload)) as source:
                if str(source.format or "").upper() != "GIF":
                    return None
                frame_count = int(getattr(source, "n_frames", 1) or 1)
                if frame_count < 2 or frame_count > 60:
                    return None
                width, height = source.size
                if width <= 0 or height <= 0 or width * height > 4_000_000:
                    return None
                durations: list[int] = []
                total_pixels = 0
                for frame in ImageSequence.Iterator(source):
                    total_pixels += width * height
                    if total_pixels > 40_000_000:
                        return None
                    rgba = frame.convert("RGBA")
                    durations.append(max(20, min(10_000, int(frame.info.get("duration", 100) or 100))))
                    frames.append(rgba.copy())
                loop = int(source.info.get("loop", 0) or 0)

        for scale, quality in (
            (1.0, 78), (1.0, 68), (0.85, 65),
            (0.70, 62), (0.55, 58), (0.45, 52),
        ):
            encoded_frames: list[Image.Image] = []
            try:
                for frame in frames:
                    if scale == 1.0:
                        encoded_frames.append(frame.copy())
                    else:
                        size = (max(1, int(frame.width * scale)), max(1, int(frame.height * scale)))
                        encoded_frames.append(frame.resize(size, Image.Resampling.LANCZOS))
                output = BytesIO()
                encoded_frames[0].save(
                    output, format="WEBP", save_all=True,
                    append_images=encoded_frames[1:], duration=durations,
                    loop=loop, quality=quality, method=6, lossless=False,
                    minimize_size=True,
                )
                result = output.getvalue()
                if len(result) <= MAX_MEDIA_BYTES and result.startswith(b"RIFF") and result[8:12] == b"WEBP":
                    info = validate_avatar_image_bytes(result, "image/webp", max_bytes=MAX_MEDIA_BYTES)
                    if int(info.get("frames") or 1) >= 2:
                        return result
            finally:
                for frame in encoded_frames:
                    frame.close()
        return None
    except (ImportError, OSError, ValueError, TypeError, RuntimeError, SyntaxError):
        return None
    finally:
        for frame in frames:
            try:
                frame.close()
            except Exception:
                pass


async def as_animated_webp(media: dict[str, Any]) -> dict[str, Any] | None:
    payload = media.get("bytes")
    if not isinstance(payload, bytes) or not payload.startswith((b"GIF87a", b"GIF89a")):
        return None
    converted = _convert_animated_gif_to_webp(payload)
    if converted is None:
        return None
    return {
        **media, "bytes": converted, "content_type": "image/webp",
        "kind": "webp", "format": "animated-webp",
    }


async def fetch_action_gif(action: str) -> dict[str, Any] | None:
    """Return animated WebP, preferring anime reactions and licensed fallback."""
    category = gif_category_for_action(action)
    if not category:
        return None
    gifukai_media = await _fetch_gifukai_action_gif(action)
    if gifukai_media is not None:
        converted = await as_animated_webp(gifukai_media)
        if converted is not None:
            return {**converted, "category": category}
    media = await fetch_open_media(category, kind="gif")
    if not isinstance(media, dict):
        return None
    converted = await _as_animated_webp(media)
    if converted is None:
        return None
    return {**converted, "category": category}
