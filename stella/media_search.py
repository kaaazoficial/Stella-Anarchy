"""Search and fetch small, openly licensed images/GIFs for native Anarchy chat posts.

Only Wikimedia Commons media with redistribution-friendly licenses is accepted.
Files are streamed without redirects, bounded to Anarchy's 512 KiB upload limit,
and decoded before the bot uploads them to Anarchy's own media endpoint.
"""
from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from stella.images import validate_avatar_image_bytes

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
COMMONS_PAGE_BASE = "https://commons.wikimedia.org/wiki/"
USER_AGENT = "Stella-Anarchy/1.0 (https://github.com/kaaazoficial/Stella-Anarchy)"
TIMEOUT_SECONDS = 8.0
MAX_MEDIA_BYTES = 512 * 1024
MAX_CANDIDATES = 5

_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp"})
_GIF_MIMES = frozenset({"image/gif"})
_LICENSE_RE = re.compile(
    r"^(?:CC0 1\.0|Public domain|CC BY(?:-SA)? (?:2\.0|2\.5|3\.0|4\.0))$",
    re.IGNORECASE,
)


def _plain_metadata(value: Any, limit: int = 300) -> str:
    if isinstance(value, dict):
        value = value.get("value", "")
    if not isinstance(value, str):
        return ""
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", value)).split())[:limit]


def _license(extmetadata: Any) -> tuple[str, str] | None:
    if not isinstance(extmetadata, dict):
        return None
    short_name = _plain_metadata(extmetadata.get("LicenseShortName"))
    if not _LICENSE_RE.fullmatch(short_name):
        return None
    raw_url = extmetadata.get("LicenseUrl")
    if isinstance(raw_url, dict):
        raw_url = raw_url.get("value", "")
    raw_url = str(raw_url or "").strip()
    match = re.search(r"""href\s*=\s*["']([^"']+)["']""", raw_url, re.IGNORECASE)
    license_url = html.unescape(match.group(1) if match else raw_url)
    if license_url:
        parsed = urlsplit(license_url)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in {"creativecommons.org", "www.creativecommons.org"}
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
    elif short_name.casefold() not in {"public domain", "cc0 1.0"}:
        return None
    return short_name, license_url


def _safe_artist(extmetadata: Any) -> str:
    if not isinstance(extmetadata, dict):
        return ""
    value = _plain_metadata(extmetadata.get("Artist")) or _plain_metadata(extmetadata.get("Credit"))
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    return re.sub(r"[@*_\x60~\[\]{}|]", "", value)[:160].strip()


def _valid_commons_url(value: Any, kind: str) -> str | None:
    if not isinstance(value, str) or len(value) > 2000:
        return None
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    allowed_suffixes = {".gif"} if kind == "gif" else {".jpg", ".jpeg", ".png", ".webp"}
    if (
        parsed.scheme != "https"
        or parsed.hostname != "upload.wikimedia.org"
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.query
        or parsed.fragment
        or not parsed.path.startswith("/wikipedia/commons/")
        or not parsed.path.lower().endswith(tuple(allowed_suffixes))
    ):
        return None
    return value


def _candidate(info: dict[str, Any], kind: str) -> tuple[str, str] | None:
    if kind == "gif":
        if info.get("mime") != "image/gif":
            return None
        try:
            size = int(info.get("size") or 0)
        except (TypeError, ValueError):
            return None
        if size <= 0 or size > MAX_MEDIA_BYTES:
            return None
        url = _valid_commons_url(info.get("url"), kind)
        return (url, "image/gif") if url else None

    # Ask Commons for a bounded-size thumbnail instead of rejecting every
    # useful photograph whose original file exceeds Anarchy's upload limit.
    mime = str(info.get("thumbmime") or "").casefold()
    url_value = info.get("thumburl")
    try:
        size = int(info.get("thumbsize") or 0)
    except (TypeError, ValueError):
        size = 0
    if mime in _IMAGE_MIMES and url_value and (not size or size <= MAX_MEDIA_BYTES):
        url = _valid_commons_url(url_value, kind)
        if url:
            return url, mime

    # If Commons did not provide a usable thumbnail, allow a small original.
    mime = str(info.get("mime") or "").casefold()
    try:
        size = int(info.get("size") or 0)
    except (TypeError, ValueError):
        return None
    if mime not in _IMAGE_MIMES or size <= 0 or size > MAX_MEDIA_BYTES:
        return None
    url = _valid_commons_url(info.get("url"), kind)
    return (url, mime) if url else None


async def _download(client: Any, url: str, expected_mime: str) -> bytes | None:
    try:
        async with client.stream(
            "GET",
            url,
            headers={"Accept": f"{expected_mime}, application/octet-stream"},
        ) as response:
            if response.status_code != 200:
                return None
            header_mime = str(response.headers.get("content-type") or "")
            header_mime = header_mime.split(";", 1)[0].strip().casefold()
            if header_mime not in {expected_mime, "application/octet-stream"}:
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
        if expected_mime == "image/gif" and not payload.startswith((b"GIF87a", b"GIF89a")):
            return None
        validate_avatar_image_bytes(payload, expected_mime, max_bytes=MAX_MEDIA_BYTES)
        return payload
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError):
        return None


async def fetch_open_media(query: str, kind: str = "image") -> dict[str, Any] | None:
    """Find one real image or animated GIF suitable for native Anarchy upload."""
    normalized_kind = str(kind or "").strip().casefold()
    if normalized_kind not in {"image", "gif"}:
        return None
    search_text = " ".join(str(query or "").split())[:120]
    if not search_text:
        return None
    search_term = f"animated GIF {search_text}" if normalized_kind == "gif" else search_text
    params = {
        "action": "query",
        "format": "json",
        "formatversion": 2,
        "generator": "search",
        "gsrsearch": search_term,
        "gsrnamespace": 6,
        "gsrlimit": 40,
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
    }
    if normalized_kind == "image":
        params["iiurlwidth"] = 1000
    allowed_mimes = _GIF_MIMES if normalized_kind == "gif" else _IMAGE_MIMES
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(TIMEOUT_SECONDS),
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        ) as client:
            response = await client.get(COMMONS_API, params=params)
            response.raise_for_status()
            payload = response.json()
            pages = (payload.get("query") or {}).get("pages") if isinstance(payload, dict) else None
            if not isinstance(pages, list):
                return None

            checked = 0
            for page in pages:
                if not isinstance(page, dict) or not str(page.get("title") or "").startswith("File:"):
                    continue
                image_info = page.get("imageinfo")
                if not isinstance(image_info, list) or not image_info or not isinstance(image_info[0], dict):
                    continue
                info = image_info[0]
                media_candidate = _candidate(info, normalized_kind)
                if not media_candidate:
                    continue
                media_url, content_type = media_candidate
                if content_type not in allowed_mimes:
                    continue
                extmetadata = info.get("extmetadata") or {}
                license_info = _license(extmetadata)
                if not license_info:
                    continue
                license_name, license_url = license_info
                artist = _safe_artist(extmetadata)
                if license_name.casefold().startswith("cc by") and not artist:
                    continue

                checked += 1
                media_bytes = await _download(client, media_url, content_type)
                if not media_bytes:
                    if checked >= MAX_CANDIDATES:
                        break
                    continue

                title = _plain_metadata(page.get("title"), 180)
                source_url = COMMONS_PAGE_BASE + quote(str(page.get("title")).replace(" ", "_"), safe=":()/")
                attribution = []
                if artist:
                    attribution.append(f"Autor: {artist}")
                attribution.extend((f"Licencia: {license_name}", f"Fuente: {source_url}"))
                if license_url:
                    attribution.append(f"Licencia: {license_url}")
                return {
                    "bytes": media_bytes,
                    "content_type": content_type,
                    "kind": normalized_kind,
                    "title": title,
                    "artist": artist,
                    "license": license_name,
                    "license_url": license_url,
                    "source_url": source_url,
                    "attribution": " · ".join(attribution),
                    "provider": "Wikimedia Commons",
                }
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError):
        return None
    return None
