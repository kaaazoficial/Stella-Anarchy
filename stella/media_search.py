"""Search small, openly licensed images/GIFs for native Anarchy chat posts.

Wikimedia Commons is the direct source: no API key, redistributable licensing
metadata, and media files downloaded to Stella before native Anarchy upload.
Search tries the user's original Spanish query and a small English synonym
fallback, rather than requiring a literal "animated GIF" phrase in the title.
"""
from __future__ import annotations

import html
import logging
import re
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from stella.images import validate_avatar_image_bytes

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
COMMONS_PAGE_BASE = "https://commons.wikimedia.org/wiki/"
USER_AGENT = "Stella-Anarchy/1.0 (https://github.com/kaaazoficial/Stella-Anarchy)"
log = logging.getLogger("stella.media_search")
TIMEOUT_SECONDS = 9.0
MAX_MEDIA_BYTES = 512 * 1024
# Source GIFs may be larger than Anarchy's upload cap: Stella converts them
# to animated WebP before upload, so only the encoded output must fit 512 KiB.
MAX_SOURCE_GIF_BYTES = 8 * 1024 * 1024
MAX_CANDIDATES = 8
MAX_SEARCH_TERMS = 4
RESULTS_PER_QUERY = 35

_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp"})
_GIF_MIMES = frozenset({"image/gif"})
_LICENSE_RE = re.compile(
    r"^(?:CC0 1\.0|Public domain|CC BY(?:-SA)? (?:2\.0|2\.5|3\.0|4\.0))$",
    re.IGNORECASE,
)
_QUERY_PREFIX_RE = re.compile(
    r"^(?:gifs?|im[aá]gen(?:es)?|fotos?)(?:\s+de)?\s+",
    re.IGNORECASE,
)

# Small, predictable translations for common Spanish media searches. Unknown
# words are preserved; this is a search expansion, not machine translation.
_SEARCH_SYNONYMS: dict[str, tuple[str, ...]] = {
    "perro": ("dog", "puppy"),
    "perros": ("dogs", "dog"),
    "perrito": ("puppy", "dog"),
    "perrita": ("puppy", "dog"),
    "gato": ("cat", "kitten"),
    "gatos": ("cats", "cat"),
    "gatito": ("kitten", "cat"),
    "gatita": ("kitten", "cat"),
    "baile": ("dance", "dancing"),
    "bailar": ("dance", "dancing"),
    "abrazo": ("hug", "hugging"),
    "abrazar": ("hug", "hugging"),
    "beso": ("kiss", "kissing"),
    "besar": ("kiss", "kissing"),
    "acariciar": ("petting", "pet"),
    "mimar": ("cuddle", "cuddling"),
    "feliz": ("happy", "joy"),
    "triste": ("sad", "crying"),
    "llorar": ("crying", "cry"),
    "risa": ("laugh", "laughter"),
    "reir": ("laugh", "laughing"),
    "reír": ("laugh", "laughing"),
    "riendo": ("laughing", "laugh"),
    "corriendo": ("running", "run"),
    "saltar": ("jump", "jumping"),
    "dormir": ("sleep", "sleeping"),
    "sorpresa": ("surprise", "shocked"),
    "enojado": ("angry", "mad"),
    "enojada": ("angry", "mad"),
    "amor": ("love", "romance"),
    "corazon": ("heart", "love"),
    "corazón": ("heart", "love"),
    "amigos": ("friends", "friendship"),
    "amigo": ("friend", "friendship"),
    "amiga": ("friend", "friendship"),
    "gente": ("people", "person"),
    "persona": ("person", "people"),
    "personas": ("people", "person"),
    "naturaleza": ("nature", "wildlife"),
    "paisaje": ("landscape", "scenery"),
    "mar": ("ocean", "sea"),
    "playa": ("beach", "shore"),
    "flores": ("flowers", "flower"),
    "flor": ("flower", "flowers"),
    "dragones": ("dragons", "dragon"),
    "dragon": ("dragon", "dragons"),
    "dragón": ("dragon", "dragons"),
    "guerra": ("battle", "war"),
    "espada": ("sword", "swords"),
    "caballo": ("horse", "horses"),
    "caballos": ("horses", "horse"),
    "pat": ("petting", "patting"),
    "highfive": ("high five", "highfive"),
    "handhold": ("holding hands", "hand holding"),
    "wave": ("waving", "wave hello"),
}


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
        try:
            parsed = urlsplit(license_url)
            port = parsed.port
        except ValueError:
            return None
        if (
            parsed.scheme != "https"
            or parsed.hostname not in {"creativecommons.org", "www.creativecommons.org"}
            or parsed.username is not None
            or parsed.password is not None
            or port not in (None, 443)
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
        if str(info.get("mime") or "").casefold() != "image/gif":
            return None
        try:
            size = int(info.get("size") or 0)
        except (TypeError, ValueError):
            return None
        if size <= 0 or size > MAX_SOURCE_GIF_BYTES:
            return None
        url = _valid_commons_url(info.get("url"), kind)
        return (url, "image/gif") if url else None

    # 500 px previews usually fit Anarchy's strict 512 KiB media upload cap.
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

    # If the thumbnail is unavailable, allow a small original file.
    mime = str(info.get("mime") or "").casefold()
    try:
        size = int(info.get("size") or 0)
    except (TypeError, ValueError):
        return None
    if mime not in _IMAGE_MIMES or size <= 0 or size > MAX_MEDIA_BYTES:
        return None
    url = _valid_commons_url(info.get("url"), kind)
    return (url, mime) if url else None


def _normalized_search_query(query: str) -> str:
    value = " ".join(str(query or "").split())[:120]
    value = _QUERY_PREFIX_RE.sub("", value).strip()
    return value[:120]


def _search_terms(query: str) -> list[str]:
    """Build a bounded list of original and translated Commons search terms."""
    original = _normalized_search_query(query)
    if not original:
        return []

    terms: list[str] = [original]
    tokens = original.casefold().split()
    translated_tokens = [
        (_SEARCH_SYNONYMS.get(token) or (token,))[0]
        for token in tokens
    ]
    translated = " ".join(translated_tokens).strip()
    if translated and translated.casefold() != original.casefold():
        terms.append(translated)

    # Try alternate translations of the first useful token while preserving
    # the rest of a multi-word query (e.g. "perro feliz" -> "puppy happy").
    for index, token in enumerate(tokens):
        alternatives = _SEARCH_SYNONYMS.get(token, ())
        for alternative in alternatives[1:]:
            candidate_tokens = list(translated_tokens)
            candidate_tokens[index] = alternative
            candidate = " ".join(candidate_tokens).strip()
            if candidate and candidate.casefold() not in {term.casefold() for term in terms}:
                terms.append(candidate)
                if len(terms) >= MAX_SEARCH_TERMS:
                    return terms
        if alternatives:
            break

    return terms[:MAX_SEARCH_TERMS]


def _pages_from_payload(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    pages = (payload.get("query") or {}).get("pages")
    if isinstance(pages, list):
        return [page for page in pages if isinstance(page, dict)]
    if isinstance(pages, dict):
        return [page for page in pages.values() if isinstance(page, dict)]
    return []


async def _download(client: Any, url: str, expected_mime: str) -> bytes | None:
    max_bytes = MAX_SOURCE_GIF_BYTES if expected_mime == "image/gif" else MAX_MEDIA_BYTES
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
            if declared_size > max_bytes:
                return None
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    return None
                chunks.append(chunk)
        payload = b"".join(chunks)
        if expected_mime == "image/gif" and not payload.startswith((b"GIF87a", b"GIF89a")):
            return None
        image_info = validate_avatar_image_bytes(
            payload, expected_mime, max_bytes=max_bytes
        )
        if expected_mime == "image/gif" and int(image_info.get("frames") or 1) < 2:
            return None
        return payload
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError, OSError):
        return None


OPENVERSE_API = "https://api.openverse.org/v1/images/"
OPENVERSE_ALLOWED_LICENSES = frozenset({"cc0", "pdm", "by", "by-sa"})
_OPENVERSE_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _safe_source_page(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 2000:
        return ""
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return ""
    if (
        parsed.scheme not in {"https", "http"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 80, 443)
    ):
        return ""
    return value


def _openverse_license(result: dict[str, Any]) -> tuple[str, str] | None:
    """Accept only verified-looking CC0/PDM/BY/BY-SA declarations."""
    slug = str(result.get("license") or "").strip().casefold()
    version = str(result.get("license_version") or "").strip()
    license_url = str(result.get("license_url") or "").strip()
    if slug not in OPENVERSE_ALLOWED_LICENSES or not license_url:
        return None
    try:
        parsed = urlsplit(license_url)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"creativecommons.org", "www.creativecommons.org"}
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.query
        or parsed.fragment
    ):
        return None

    if slug == "cc0":
        if version != "1.0" or parsed.path.rstrip("/") != "/publicdomain/zero/1.0":
            return None
        return "CC0 1.0", license_url
    if slug == "pdm":
        if version not in {"", "1.0"} or parsed.path.rstrip("/") != "/publicdomain/mark/1.0":
            return None
        return "Public Domain Mark 1.0", license_url
    if version not in {"2.0", "2.5", "3.0", "4.0"}:
        return None
    expected = f"/licenses/{'by-sa' if slug == 'by-sa' else 'by'}/{version}"
    if parsed.path.rstrip("/") != expected:
        return None
    return ("CC BY-SA " if slug == "by-sa" else "CC BY ") + version, license_url


async def _download_openverse_thumbnail(client: Any, identifier: str) -> tuple[bytes, str] | None:
    """Download only the Openverse-hosted 600px thumbnail, never a third-party URL."""
    if not _OPENVERSE_UUID_RE.fullmatch(identifier):
        return None
    thumbnail_url = f"https://api.openverse.org/v1/images/{identifier}/thumb/"
    try:
        async with client.stream(
            "GET", thumbnail_url,
            headers={"Accept": "image/jpeg, image/png, image/webp"},
        ) as response:
            if response.status_code != 200:
                return None
            mime = str(response.headers.get("content-type") or "")
            mime = mime.split(";", 1)[0].strip().casefold()
            if mime not in _IMAGE_MIMES:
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
        validate_avatar_image_bytes(payload, mime, max_bytes=MAX_MEDIA_BYTES)
        return payload, mime
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError, OSError):
        return None


async def _fetch_openverse_image(client: Any, query: str) -> dict[str, Any] | None:
    """Use Openverse only as a low-volume fallback for still images."""
    search_query = " ".join(str(query or "").split())[:120]
    if not search_query:
        return None
    params = {
        "q": search_query,
        "license": "cc0,pdm,by,by-sa",
        "extension": "jpg,jpeg,png,webp",
        "mature": "false",
        "page_size": 10,
        "filter_dead": "true",
    }
    try:
        response = await client.get(OPENVERSE_API, params=params)
        response.raise_for_status()
        payload = response.json()
        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            return None

        for item in results[:10]:
            if not isinstance(item, dict) or item.get("mature") is True:
                continue
            license_info = _openverse_license(item)
            if not license_info:
                continue
            license_name, license_url = license_info
            source_url = _safe_source_page(item.get("foreign_landing_url"))
            if not source_url:
                continue
            artist = re.sub(
                r"[\x00-\x1f\x7f]", " ",
                " ".join(str(item.get("creator") or "").split()),
            )[:160].strip()
            if license_name.startswith("CC BY") and not artist:
                continue

            identifier = str(item.get("id") or "").strip()
            downloaded = await _download_openverse_thumbnail(client, identifier)
            if not downloaded:
                continue
            image_bytes, content_type = downloaded
            title = _plain_metadata(item.get("title"), 180) or "Imagen"
            attribution = []
            if artist:
                attribution.append(f"Autor: {artist}")
            attribution.extend((
                f"Licencia: {license_name}",
                f"Fuente: {source_url}",
                "Catálogo Openverse (no afiliado ni avalado por Openverse)",
                f"Licencia: {license_url}",
            ))
            return {
                "bytes": image_bytes,
                "content_type": content_type,
                "kind": "image",
                "title": title,
                "artist": artist,
                "license": license_name,
                "license_url": license_url,
                "source_url": source_url,
                "attribution": " · ".join(attribution),
                "provider": "Openverse",
                "query": search_query,
            }
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError, OSError) as exc:
        log.warning("Openverse image search failed (%s).", type(exc).__name__)
        return None
    return None


async def fetch_open_media(query: str, kind: str = "image") -> dict[str, Any] | None:
    """Find a real image or animated GIF and prepare it for native Anarchy upload."""
    normalized_kind = str(kind or "").strip().casefold()
    if normalized_kind not in {"image", "gif"}:
        return None
    search_terms = _search_terms(query)
    if not search_terms:
        return None

    allowed_mimes = _GIF_MIMES if normalized_kind == "gif" else _IMAGE_MIMES
    params_base = {
        "action": "query",
        "format": "json",
        "formatversion": 2,
        "generator": "search",
        "gsrnamespace": 6,
        "gsrlimit": RESULTS_PER_QUERY,
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
    }
    if normalized_kind == "image":
        params_base["iiurlwidth"] = 320

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(TIMEOUT_SECONDS),
            follow_redirects=False,
            trust_env=False,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        ) as client:
            checked = 0
            seen_titles: set[str] = set()
            for search_term in search_terms:
                params = {**params_base, "gsrsearch": search_term}
                try:
                    response = await client.get(COMMONS_API, params=params)
                    response.raise_for_status()
                    pages = _pages_from_payload(response.json())
                except (httpx.HTTPError, ValueError, TypeError) as exc:
                    log.warning("Wikimedia %s search failed (%s).", normalized_kind, type(exc).__name__)
                    # A transient failure for one language/query should not
                    # prevent trying the next safe search variant.
                    continue

                for page in pages:
                    title = str(page.get("title") or "")
                    if not title.startswith("File:") or title in seen_titles:
                        continue
                    seen_titles.add(title)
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

                    source_url = COMMONS_PAGE_BASE + quote(title.replace(" ", "_"), safe=":()/")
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
                        "title": _plain_metadata(title, 180),
                        "artist": artist,
                        "license": license_name,
                        "license_url": license_url,
                        "source_url": source_url,
                        "attribution": " · ".join(attribution),
                        "provider": "Wikimedia Commons",
                        "query": search_term,
                    }
                if checked >= MAX_CANDIDATES:
                    break
            if normalized_kind == "image":
                # Openverse often indexes English titles better than Spanish
                # queries. Reuse the same bounded synonym expansion as Commons.
                for fallback_term in search_terms:
                    fallback_media = await _fetch_openverse_image(client, fallback_term)
                    if fallback_media is not None:
                        return fallback_media
    except (httpx.HTTPError, ValueError, TypeError, RuntimeError, OSError):
        return None
    return None
