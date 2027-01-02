from __future__ import annotations

import asyncio
from io import BytesIO

from PIL import Image

import stella.media_search as media_search


def _image_bytes(image_format: str, *, animated: bool = False) -> bytes:
    output = BytesIO()
    first = Image.new("RGB", (3, 3), (220, 30, 30))
    if animated:
        second = Image.new("RGB", (3, 3), (20, 40, 220))
        first.save(output, format=image_format, save_all=True, append_images=[second], duration=100, loop=0)
    else:
        first.save(output, format=image_format)
    return output.getvalue()


class _SearchResponse:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class _StreamResponse:
    status_code = 200

    def __init__(self, payload: bytes, mime: str):
        self.payload = payload
        self.headers = {
            "content-type": mime,
            "content-length": str(len(payload)),
        }

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def aiter_bytes(self):
        for offset in range(0, len(self.payload), 64):
            yield self.payload[offset:offset + 64]


class _CommonsClient:
    def __init__(self, payload, media_bytes: bytes, mime: str):
        self.payload = payload
        self.media_bytes = media_bytes
        self.mime = mime
        self.search_params = None
        self.downloads = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def get(self, url, *, params):
        assert url == media_search.COMMONS_API
        self.search_params = params
        return _SearchResponse(self.payload)

    def stream(self, method, url, *, headers):
        self.downloads.append((method, url, headers))
        return _StreamResponse(self.media_bytes, self.mime)


def _license_metadata(name: str = "CC BY 4.0"):
    return {
        "LicenseShortName": {"value": name},
        "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"},
        "Artist": {"value": "<span>Test Artist</span>"},
    }


def test_image_search_downloads_and_validates_a_commons_thumbnail(monkeypatch):
    image_bytes = _image_bytes("PNG")
    thumb_url = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Test.png/1000px-Test.png"
    payload = {
        "query": {
            "pages": [{
                "title": "File:Test.png",
                "imageinfo": [{
                    "mime": "image/png",
                    "size": 900_000,
                    "url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Test.png",
                    "thumbmime": "image/png",
                    "thumbsize": len(image_bytes),
                    "thumburl": thumb_url,
                    "extmetadata": _license_metadata(),
                }],
            }]
        }
    }
    client = _CommonsClient(payload, image_bytes, "image/png")
    monkeypatch.setattr(media_search.httpx, "AsyncClient", lambda **_kwargs: client)

    result = asyncio.run(media_search.fetch_open_media("gatos", kind="image"))

    assert result is not None
    assert result["bytes"] == image_bytes
    assert result["content_type"] == "image/png"
    assert result["kind"] == "image"
    assert result["artist"] == "Test Artist"
    assert "CC BY 4.0" in result["attribution"]
    assert "commons.wikimedia.org/wiki/File:Test.png" in result["source_url"]
    assert client.search_params["iiurlwidth"] == 1000
    assert client.search_params["gsrsearch"] == "gatos"
    assert client.downloads == [("GET", thumb_url, {"Accept": "image/png, application/octet-stream"})]


def test_gif_search_preserves_animated_gif_bytes(monkeypatch):
    gif_bytes = _image_bytes("GIF", animated=True)
    gif_url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Animated.gif"
    payload = {
        "query": {
            "pages": [{
                "title": "File:Animated.gif",
                "imageinfo": [{
                    "mime": "image/gif",
                    "size": len(gif_bytes),
                    "url": gif_url,
                    "extmetadata": _license_metadata("CC BY-SA 4.0"),
                }],
            }]
        }
    }
    client = _CommonsClient(payload, gif_bytes, "image/gif")
    monkeypatch.setattr(media_search.httpx, "AsyncClient", lambda **_kwargs: client)

    result = asyncio.run(media_search.fetch_open_media("dancing cats", kind="gif"))

    assert result is not None
    assert result["bytes"] == gif_bytes
    assert result["content_type"] == "image/gif"
    assert result["kind"] == "gif"
    assert client.search_params["gsrsearch"] == "animated GIF dancing cats"
    with Image.open(BytesIO(result["bytes"])) as downloaded:
        assert downloaded.n_frames == 2


def test_media_search_rejects_non_redistributable_files_before_download(monkeypatch):
    image_bytes = _image_bytes("JPEG")
    payload = {
        "query": {
            "pages": [{
                "title": "File:Restricted.jpg",
                "imageinfo": [{
                    "mime": "image/jpeg",
                    "size": len(image_bytes),
                    "url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Restricted.jpg",
                    "extmetadata": _license_metadata("CC BY-NC 4.0"),
                }],
            }]
        }
    }
    client = _CommonsClient(payload, image_bytes, "image/jpeg")
    monkeypatch.setattr(media_search.httpx, "AsyncClient", lambda **_kwargs: client)

    assert asyncio.run(media_search.fetch_open_media("restricted photo", kind="image")) is None
    assert client.downloads == []


def test_media_url_must_be_https_and_hosted_by_commons():
    valid = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Photo.jpg"
    assert media_search._valid_commons_url(valid, "image") == valid
    assert media_search._valid_commons_url(
        "https://evil.example/wikipedia/commons/a/ab/Photo.jpg", "image"
    ) is None
    assert media_search._valid_commons_url(
        "http://upload.wikimedia.org/wikipedia/commons/a/ab/Photo.jpg", "image"
    ) is None
    assert media_search._valid_commons_url(
        "https://upload.wikimedia.org/wikipedia/commons/a/ab/Photo.gif", "image"
    ) is None
