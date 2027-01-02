from __future__ import annotations

import asyncio
from io import BytesIO

from PIL import Image

import stella.tenor as tenor


def _animated_gif() -> bytes:
    output = BytesIO()
    first = Image.new("RGB", (4, 4), (220, 30, 30))
    second = Image.new("RGB", (4, 4), (20, 40, 220))
    first.save(output, format="GIF", save_all=True, append_images=[second], duration=100, loop=0)
    return output.getvalue()


class _Response:
    def __init__(self, payload=None, *, status=200, body=b"", headers=None):
        self._payload = payload
        self.status_code = status
        self.body = body
        self.headers = headers or {"content-type": "application/json"}

    def json(self):
        return self._payload


class _StreamResponse:
    def __init__(self, body: bytes):
        self.status_code = 200
        self.headers = {
            "content-type": "image/gif",
            "content-length": str(len(body)),
        }
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def aiter_bytes(self):
        yield self.body


class _TenorClient:
    def __init__(self, gif_bytes: bytes, payload: dict | None = None):
        self.gif_bytes = gif_bytes
        self.payload = payload or {
            "results": [{
                "id": "gif-123",
                "flags": "",
                "itemurl": "https://tenor.com/view/example-gif-123",
                "media_formats": {
                    "tinygif": {
                        "url": "https://media.tenor.com/example/tenor.gif",
                        "size": len(gif_bytes),
                        "dims": [220, 180],
                    }
                },
            }]
        }
        self.requests = []
        self.downloads = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def get(self, url, *, params):
        self.requests.append((url, params))
        return _Response(self.payload)

    def stream(self, method, url, *, headers):
        self.downloads.append((method, url, headers))
        return _StreamResponse(self.gif_bytes)


def test_tenor_search_uses_v2_and_returns_real_animated_gif(monkeypatch):
    gif_bytes = _animated_gif()
    client = _TenorClient(gif_bytes)
    monkeypatch.setenv("TENOR_API_KEY", "test-key")
    monkeypatch.setattr(tenor.httpx, "AsyncClient", lambda **_kwargs: client)
    monkeypatch.setattr(tenor, "_LAST_API_REQUEST_AT", 0.0)

    result = asyncio.run(tenor.fetch_tenor_gif("perro feliz"))

    assert result is not None
    assert result["bytes"] == gif_bytes
    assert result["content_type"] == "image/gif"
    assert result["provider"] == "Tenor"
    assert result["tenor_id"] == "gif-123"
    assert result["format"] == "tinygif"
    assert result["attribution"].startswith("Via Tenor")
    assert client.requests[0][0] == tenor.TENOR_SEARCH_URL
    params = client.requests[0][1]
    assert params["q"] == "perro feliz"
    assert params["locale"] == "es_CL"
    assert params["country"] == "CL"
    assert params["contentfilter"] == "medium"
    assert params["media_filter"] == "gif,tinygif,nanogif"
    assert client.downloads[0][1] == "https://media.tenor.com/example/tenor.gif"


def test_tenor_search_requires_a_real_api_key(monkeypatch):
    monkeypatch.delenv("TENOR_API_KEY", raising=False)
    monkeypatch.setattr(
        tenor.httpx,
        "AsyncClient",
        lambda **_kwargs: (_ for _ in ()).throw(AssertionError("network must not be used")),
    )
    assert asyncio.run(tenor.fetch_tenor_gif("cat")) is None
    assert tenor.tenor_is_configured() is False


def test_tenor_rejects_untrusted_media_hosts_before_download(monkeypatch):
    client = _TenorClient(_animated_gif(), {
        "results": [{
            "id": "gif-123",
            "flags": "",
            "media_formats": {
                "tinygif": {
                    "url": "https://evil.example/tenor.gif",
                    "size": 100,
                }
            },
        }]
    })
    monkeypatch.setenv("TENOR_API_KEY", "test-key")
    monkeypatch.setattr(tenor.httpx, "AsyncClient", lambda **_kwargs: client)
    monkeypatch.setattr(tenor, "_LAST_API_REQUEST_AT", 0.0)

    assert asyncio.run(tenor.fetch_tenor_gif("cat")) is None
    assert client.downloads == []


def test_tenor_skips_static_results_and_files_over_the_anarchy_limit(monkeypatch):
    client = _TenorClient(_animated_gif(), {
        "results": [
            {
                "id": "static-1",
                "flags": "static",
                "media_formats": {
                    "tinygif": {
                        "url": "https://media.tenor.com/static/tenor.gif",
                        "size": 100,
                    }
                },
            },
            {
                "id": "too-large",
                "flags": "",
                "media_formats": {
                    "tinygif": {
                        "url": "https://media.tenor.com/large/tenor.gif",
                        "size": tenor.MAX_MEDIA_BYTES + 1,
                    }
                },
            },
        ]
    })
    monkeypatch.setenv("TENOR_API_KEY", "test-key")
    monkeypatch.setattr(tenor.httpx, "AsyncClient", lambda **_kwargs: client)
    monkeypatch.setattr(tenor, "_LAST_API_REQUEST_AT", 0.0)

    assert asyncio.run(tenor.fetch_tenor_gif("cat")) is None
    assert client.downloads == []


def test_register_share_uses_the_same_client_key_and_gif_id(monkeypatch):
    client = _TenorClient(_animated_gif())
    monkeypatch.setenv("TENOR_API_KEY", "test-key")
    monkeypatch.setattr(tenor.httpx, "AsyncClient", lambda **_kwargs: client)
    monkeypatch.setattr(tenor, "_LAST_API_REQUEST_AT", 0.0)

    result = asyncio.run(tenor.register_tenor_share("gif-123", "perro feliz"))

    assert result is True
    url, params = client.requests[0]
    assert url == tenor.TENOR_REGISTER_SHARE_URL
    assert params["id"] == "gif-123"
    assert params["q"] == "perro feliz"
    assert params["client_key"] == "stella_anarchy"
    assert params["locale"] == "es_CL"
    assert params["country"] == "CL"
