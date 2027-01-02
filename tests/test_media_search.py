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
    def __init__(self, payload, media_bytes: bytes, mime: str, *, payloads=None):
        self.payload = payload
        self.payloads = payloads or {}
        self.media_bytes = media_bytes
        self.mime = mime
        self.search_params = []
        self.downloads = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def get(self, url, *, params):
        if url == media_search.COMMONS_API:
            self.search_params.append(params)
            payload = self.payloads.get(params.get("gsrsearch"), self.payload)
            return _SearchResponse(payload)
        assert url == media_search.OPENVERSE_API
        return _SearchResponse({"results": []})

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
    assert client.search_params[0]["iiurlwidth"] == 320
    assert client.search_params[0]["gsrsearch"] == "gatos"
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
    assert client.search_params[0]["gsrsearch"] == "dancing cats"
    assert client.search_params[0]["formatversion"] == 2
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


def test_spanish_gif_search_falls_back_to_english_terms(monkeypatch):
    gif_bytes = _image_bytes("GIF", animated=True)
    gif_url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Petting_dog.gif"
    found_payload = {
        "query": {
            "pages": [{
                "title": "File:Petting dog.gif",
                "imageinfo": [{
                    "mime": "image/gif",
                    "size": len(gif_bytes),
                    "url": gif_url,
                    "extmetadata": _license_metadata("CC BY-SA 4.0"),
                }],
            }]
        }
    }
    empty_payload = {"query": {"pages": []}}
    client = _CommonsClient(
        empty_payload,
        gif_bytes,
        "image/gif",
        payloads={"dog": found_payload},
    )
    monkeypatch.setattr(media_search.httpx, "AsyncClient", lambda **_kwargs: client)

    result = asyncio.run(media_search.fetch_open_media("gifs de perro", kind="gif"))

    assert result is not None
    assert result["provider"] == "Wikimedia Commons"
    assert result["content_type"] == "image/gif"
    assert [params["gsrsearch"] for params in client.search_params] == ["perro", "dog"]
    assert "Petting_dog.gif" in result["source_url"]
    with Image.open(BytesIO(result["bytes"])) as downloaded:
        assert downloaded.n_frames == 2


def test_gif_search_rejects_static_gif_files(monkeypatch):
    static_gif = _image_bytes("GIF", animated=False)
    gif_url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Static.gif"
    payload = {
        "query": {
            "pages": [{
                "title": "File:Static.gif",
                "imageinfo": [{
                    "mime": "image/gif",
                    "size": len(static_gif),
                    "url": gif_url,
                    "extmetadata": _license_metadata("CC0 1.0"),
                }],
            }]
        }
    }
    client = _CommonsClient(payload, static_gif, "image/gif")
    monkeypatch.setattr(media_search.httpx, "AsyncClient", lambda **_kwargs: client)

    assert asyncio.run(media_search.fetch_open_media("static cat", kind="gif")) is None
    assert len(client.downloads) == 1


def test_search_terms_remove_command_prefixes_and_expand_common_actions():
    assert media_search._search_terms("gifs de baile") == ["baile", "dance", "dancing"]
    assert media_search._search_terms("imagen de gatos") == ["gatos", "cats", "cat"]
    assert media_search._search_terms("perro feliz") == ["perro feliz", "dog happy", "puppy happy"]


def test_image_search_uses_openverse_when_commons_has_no_match(monkeypatch):
    image_bytes = _image_bytes("PNG")
    identifier = "4bc43a04-ef46-4544-a0c1-63c63f56e276"
    payload = {
        "results": [{
            "id": identifier,
            "title": "Dog picture",
            "creator": "Test Artist",
            "license": "cc0",
            "license_version": "1.0",
            "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "foreign_landing_url": "https://stocksnap.io/photo/example",
            "mature": False,
        }]
    }

    class OpenverseClient:
        def __init__(self):
            self.searches = []
            self.downloads = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, *, params):
            self.searches.append((url, params))
            if url == media_search.COMMONS_API:
                return _SearchResponse({"query": {"pages": []}})
            assert url == media_search.OPENVERSE_API
            return _SearchResponse(payload)

        def stream(self, method, url, *, headers):
            self.downloads.append((method, url, headers))
            return _StreamResponse(image_bytes, "image/png")

    client = OpenverseClient()
    monkeypatch.setattr(media_search.httpx, "AsyncClient", lambda **_kwargs: client)

    result = asyncio.run(media_search.fetch_open_media("perro", kind="image"))

    assert result is not None
    assert result["provider"] == "Openverse"
    assert result["bytes"] == image_bytes
    assert result["content_type"] == "image/png"
    assert result["license"] == "CC0 1.0"
    assert "Catálogo Openverse" in result["attribution"]
    assert "no afiliado ni avalado" in result["attribution"]
    assert "stocksnap.io/photo/example" in result["source_url"]
    openverse_search = next(call for call in client.searches if call[0] == media_search.OPENVERSE_API)
    assert openverse_search[1]["license"] == "cc0,pdm,by,by-sa"
    assert openverse_search[1]["page_size"] == 10
    assert client.downloads == [(
        "GET",
        f"https://api.openverse.org/v1/images/{identifier}/thumb/",
        {"Accept": "image/jpeg, image/png, image/webp"},
    )]



def test_openverse_fallback_tries_translated_spanish_search_terms(monkeypatch):
    image_bytes = _image_bytes("PNG")
    identifier = "4bc43a04-ef46-4544-a0c1-63c63f56e276"
    payload = {
        "results": [{
            "id": identifier,
            "title": "Cat picture",
            "creator": "Test Artist",
            "license": "cc0",
            "license_version": "1.0",
            "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
            "foreign_landing_url": "https://example.org/cat",
            "mature": False,
        }]
    }

    class OpenverseClient:
        def __init__(self):
            self.queries = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, *, params):
            if url == media_search.COMMONS_API:
                return _SearchResponse({"query": {"pages": []}})
            self.queries.append(params["q"])
            return _SearchResponse(payload if params["q"] == "cat" else {"results": []})

        def stream(self, method, url, *, headers):
            return _StreamResponse(image_bytes, "image/png")

    client = OpenverseClient()
    monkeypatch.setattr(media_search.httpx, "AsyncClient", lambda **_kwargs: client)

    result = asyncio.run(media_search.fetch_open_media("gato", kind="image"))

    assert result is not None
    assert result["provider"] == "Openverse"
    assert result["query"] == "cat"
    assert client.queries == ["gato", "cat"]


def test_openverse_fallback_rejects_non_commercial_and_uncredited_licenses(monkeypatch):
    payload = {
        "results": [
            {
                "id": "4bc43a04-ef46-4544-a0c1-63c63f56e276",
                "title": "Non-commercial",
                "creator": "Artist",
                "license": "by-nc",
                "license_version": "4.0",
                "license_url": "https://creativecommons.org/licenses/by-nc/4.0/",
                "foreign_landing_url": "https://example.org/noncommercial",
            },
            {
                "id": "4bc43a04-ef46-4544-a0c1-63c63f56e277",
                "title": "No attribution",
                "creator": "",
                "license": "by",
                "license_version": "4.0",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "foreign_landing_url": "https://example.org/uncredited",
            },
        ]
    }

    class OpenverseClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, *, params):
            if url == media_search.COMMONS_API:
                return _SearchResponse({"query": {"pages": []}})
            return _SearchResponse(payload)

        def stream(self, *_args, **_kwargs):
            raise AssertionError("Unlicensed or uncredited results must not be downloaded")

    monkeypatch.setattr(media_search.httpx, "AsyncClient", lambda **_kwargs: OpenverseClient())

    assert asyncio.run(media_search.fetch_open_media("portrait", kind="image")) is None


def test_gif_candidate_allows_large_source_for_later_webp_conversion():
    url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Large_animated.gif"
    candidate = media_search._candidate({
        "mime": "image/gif",
        "size": media_search.MAX_MEDIA_BYTES + 100_000,
        "url": url,
    }, "gif")
    assert candidate == (url, "image/gif")
    assert media_search.MAX_SOURCE_GIF_BYTES > media_search.MAX_MEDIA_BYTES
