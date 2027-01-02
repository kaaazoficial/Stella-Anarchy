from __future__ import annotations

import asyncio
from types import SimpleNamespace

import stella.reaction_media as reaction_media
from stella.reaction_media import (
    MAX_GIF_BYTES,
    _download_gif,
    _license_metadata,
    _valid_media_url,
    fetch_action_gif,
    gif_category_for_action,
)


def test_social_actions_map_only_to_searchable_gif_categories():
    assert gif_category_for_action("abrazo") == "hug"
    assert gif_category_for_action("acariciar") == "pat"
    assert gif_category_for_action("patada") == "kick"
    assert gif_category_for_action("golpe") == "punch"
    assert gif_category_for_action("cachetada") == "slap"
    assert gif_category_for_action("ayudar") == "helping"
    assert gif_category_for_action("curar") == "healing"
    assert gif_category_for_action("disculparse") == "apology"
    assert gif_category_for_action("ignorar") == "ignore"
    assert gif_category_for_action("pasear") == "walking"
    assert gif_category_for_action("cantar") == "singing"
    assert gif_category_for_action("nalgada") is None
    assert gif_category_for_action("unsupported-action") is None


def test_commons_media_urls_must_be_direct_https_gif_files():
    valid = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Example.gif"
    assert _valid_media_url(valid) == valid
    assert _valid_media_url("http://upload.wikimedia.org/wikipedia/commons/a/ab/Example.gif") is None
    assert _valid_media_url("https://evil.example/wikipedia/commons/a/ab/Example.gif") is None
    assert _valid_media_url("https://upload.wikimedia.org/wikipedia/commons/a/ab/Example.png") is None
    assert _valid_media_url("https://upload.wikimedia.org.evil.test/wikipedia/commons/a/ab/Example.gif") is None


def test_only_redistributable_cc0_pd_cc_by_and_cc_by_sa_licenses_are_accepted():
    assert _license_metadata({
        "LicenseShortName": {"value": "CC BY-SA 4.0"},
        "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"},
    }) == ("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/")
    assert _license_metadata({
        "LicenseShortName": {"value": "CC0 1.0"},
        "LicenseUrl": {"value": "https://creativecommons.org/publicdomain/zero/1.0/"},
    }) is not None
    assert _license_metadata({
        "LicenseShortName": {"value": "CC BY-SA 4.0"},
        "LicenseUrl": {
            "value": '<a href="https://creativecommons.org/licenses/by-sa/4.0/">Creative Commons</a>'
        },
    }) == ("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/")
    assert _license_metadata({
        "LicenseShortName": {"value": "All rights reserved"},
        "LicenseUrl": {"value": ""},
    }) is None
    assert _license_metadata({
        "LicenseShortName": {"value": "CC BY-NC 4.0"},
        "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-nc/4.0/"},
    }) is None
    assert _license_metadata({
        "LicenseShortName": {"value": "CC BY-ND 4.0"},
        "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-nd/4.0/"},
    }) is None
    assert _license_metadata({
        "LicenseShortName": {"value": "CC BY 4.0"},
        "LicenseUrl": {"value": "http://evil.example/license"},
    }) is None


def test_download_gif_checks_mime_magic_and_size_limit():
    gif = b"GIF89a" + b"0" * 64

    class FakeResponse:
        def __init__(self, body, content_type="image/gif", content_length=None):
            self.headers = {
                "content-type": content_type,
                "content-length": str(content_length if content_length is not None else len(body)),
            }
            self.body = body

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            return None

        async def aiter_bytes(self):
            for start in range(0, len(self.body), 16):
                yield self.body[start:start + 16]

    class FakeClient:
        def __init__(self, response):
            self.response = response
            self.calls = []

        def stream(self, method, url, *, headers):
            self.calls.append((method, url, headers))
            return self.response

    url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Example.gif"

    async def scenario():
        client = FakeClient(FakeResponse(gif))
        assert await _download_gif(client, url) == gif
        assert client.calls[0][0:2] == ("GET", url)

        wrong_mime = FakeClient(FakeResponse(gif, content_type="text/html"))
        assert await _download_gif(wrong_mime, url) is None

        wrong_magic = FakeClient(FakeResponse(b"not a gif"))
        assert await _download_gif(wrong_magic, url) is None

        oversized = FakeClient(FakeResponse(gif, content_length=MAX_GIF_BYTES + 1))
        assert await _download_gif(oversized, url) is None

        streaming_oversized = FakeClient(FakeResponse(b"GIF89a" + b"x" * MAX_GIF_BYTES))
        assert await _download_gif(streaming_oversized, url) is None

    asyncio.run(scenario())


def test_fetch_action_gif_skips_unlicensed_candidates_and_returns_attribution(monkeypatch):
    gif = b"GIF89a" + b"x" * 48
    media_url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Hug.gif"

    class SearchResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "query": {
                    "pages": {
                        "1": {
                            "title": "File:Unlicensed.gif",
                            "imageinfo": [{
                                "url": media_url, "mime": "image/gif", "size": len(gif),
                                "extmetadata": {
                                    "LicenseShortName": {"value": "All rights reserved"},
                                    "Artist": {"value": "Unknown"},
                                },
                            }],
                        },
                        "2": {
                            "title": "File:Hug.gif",
                            "imageinfo": [{
                                "url": media_url, "mime": "image/gif", "size": len(gif),
                                "extmetadata": {
                                    "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                    "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"},
                                    "Artist": {"value": "<a href='/wiki/User:Artist'>Artist One</a>"},
                                },
                            }],
                        },
                    }
                }
            }

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, *, params):
            assert url == reaction_media.COMMONS_API
            assert params["gsrnamespace"] == 6
            assert params["gsrlimit"] == 20
            assert "hug" in params["gsrsearch"]
            return SearchResponse()

        def stream(self, method, url, *, headers):
            class StreamResponse:
                headers = {"content-type": "image/gif", "content-length": str(len(gif))}

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *_args):
                    return None

                def raise_for_status(self):
                    return None

                async def aiter_bytes(self):
                    yield gif

            return StreamResponse()

    monkeypatch.setattr(
        reaction_media.httpx, "AsyncClient", lambda **_kwargs: FakeClient()
    )

    async def scenario():
        media = await fetch_action_gif("abrazo")
        assert media is not None
        assert media["bytes"] == gif
        assert media["content_type"] == "image/gif"
        assert media["artist"] == "Artist One"
        assert media["license"] == "CC BY-SA 4.0"
        assert "commons.wikimedia.org/wiki/File:Hug.gif" in media["source_url"]
        assert "creativecommons.org/licenses/by-sa/4.0/" in media["attribution"]

    asyncio.run(scenario())


def test_social_action_uploads_native_gif_then_sends_licensing_attribution(monkeypatch):
    from stella.bot import StellaBot

    captured_images = []
    captured_text = []

    async def fake_fetch(action):
        assert action == "abrazo"
        return {
            "bytes": b"GIF89a" + b"fake-animation",
            "content_type": "image/gif",
            "attribution": (
                "Autor: Artist One · Licencia: CC BY-SA 4.0 · "
                "Fuente: https://commons.wikimedia.org/wiki/File:Hug.gif · "
                "Licencia: https://creativecommons.org/licenses/by-sa/4.0/"
            ),
        }

    async def fake_send_image(room_id, image_bytes, content_type, **kwargs):
        captured_images.append((room_id, image_bytes, content_type, kwargs))
        return True

    async def fake_send_message(room_id, content, **kwargs):
        captured_text.append((room_id, content, kwargs))
        return True

    monkeypatch.setattr("stella.bot.fetch_action_gif", fake_fetch)
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(send_message=fake_send_message)
    bot.anarchy_api = SimpleNamespace(send_image=fake_send_image)

    asyncio.run(bot._send_social_action_reply(
        "room-1", "Ana abraza a @Luis.", "abrazo",
        {"messageId": "90210", "eventId": "event-1"},
    ))

    assert len(captured_images) == 1
    room_id, image_bytes, content_type, image_kwargs = captured_images[0]
    assert room_id == "room-1"
    assert image_bytes.startswith(b"GIF89a")
    assert content_type == "image/gif"
    assert image_kwargs["reply_id"] == "90210"
    assert image_kwargs["idempotency_key"].startswith("social-")

    assert len(captured_text) == 1
    text_room, text_content, text_kwargs = captured_text[0]
    assert text_room == "room-1"
    assert "Ana abraza a @Luis." in text_content
    assert "Artist One" in text_content
    assert "CC BY-SA 4.0" in text_content
    assert "creativecommons.org/licenses/by-sa/4.0/" in text_content
    assert text_kwargs["reply_id"] == "90210"
    assert text_kwargs["idempotency_key"].startswith("social-text-")


def test_social_action_falls_back_to_text_when_native_upload_fails(monkeypatch):
    from stella.bot import StellaBot

    sent = []

    async def fake_fetch(_action):
        return {"bytes": b"GIF89a" + b"fake-animation", "content_type": "image/gif"}

    async def failed_send_image(*_args, **_kwargs):
        return False

    async def fake_send_message(room_id, content, **kwargs):
        sent.append((room_id, content, kwargs))
        return True

    monkeypatch.setattr("stella.bot.fetch_action_gif", fake_fetch)
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(send_message=fake_send_message)
    bot.anarchy_api = SimpleNamespace(send_image=failed_send_image)

    asyncio.run(bot._send_social_action_reply(
        "room-1", "Ana abraza a @Luis.", "abrazo", {"messageId": "90210"}
    ))

    assert len(sent) == 1
    assert "Ana abraza a @Luis." in sent[0][1]
