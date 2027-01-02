from __future__ import annotations

import asyncio
import time
from collections import deque
from types import SimpleNamespace

from stella.bot import StellaBot


def _bot(monkeypatch, media, *, result=True):
    sent_images = []
    sent_text = []
    replies = []

    async def fetch_image(query, *, kind):
        assert query == "gatos"
        assert kind == "image"
        return media

    async def fetch_gif(query):
        assert query == "gifs de baile"
        return media


    async def send_image(room, payload, content_type, **kwargs):
        sent_images.append((room, payload, content_type, kwargs))
        return result

    async def send_text(room, content, **kwargs):
        sent_text.append((room, content, kwargs))
        return True

    async def reply(room, content, message):
        replies.append((room, content, message))

    monkeypatch.setattr("stella.bot.fetch_open_media", fetch_image)
    monkeypatch.setattr("stella.bot.fetch_tenor_gif", fetch_gif)
    monkeypatch.setattr("stella.bot.tenor_is_configured", lambda: True)
    bot = object.__new__(StellaBot)
    bot._tenor_shares = []

    async def register_share(tenor_id, query):
        bot._tenor_shares.append((tenor_id, query))
        return True

    monkeypatch.setattr("stella.bot.register_tenor_share", register_share)
    bot.anarchy_api = SimpleNamespace(send_image=send_image)
    bot.platform = SimpleNamespace(send_message=send_text)
    bot._media_upload_lock = asyncio.Lock()
    bot._media_upload_last_at = 0.0
    bot._reply = reply
    return bot, sent_images, sent_text, replies


def test_imagen_command_uploads_and_posts_native_image(monkeypatch):
    media = {
        "bytes": b"real-png-bytes",
        "content_type": "image/png",
        "attribution": "Autor: Test · Licencia: CC BY 4.0 · Fuente: https://commons.wikimedia.org/wiki/File:Cat.png",
    }
    bot, images, texts, replies = _bot(monkeypatch, media)

    asyncio.run(bot._image_search(
        "room-1", "member", "Miembro", "gatos",
        {"messageId": "90210", "_stella_event_id": "event-1"},
    ))

    assert len(images) == 1
    room, payload, mime, kwargs = images[0]
    assert (room, payload, mime) == ("room-1", b"real-png-bytes", "image/png")
    assert kwargs["reply_id"] == "90210"
    assert kwargs["idempotency_key"].startswith("media-")
    assert len(texts) == 1
    assert "CC BY 4.0" in texts[0][1]
    assert "commons.wikimedia.org/wiki/File:Cat.png" in texts[0][1]
    assert replies == []


def test_gif_command_uploads_as_animated_media_without_link_fallback(monkeypatch):
    media = {
        "bytes": b"GIF89a-animation",
        "content_type": "image/gif",
        "provider": "Tenor",
        "tenor_id": "gif-90211",
        "query": "gifs de baile",
        "attribution": "Via Tenor · https://tenor.com/view/dance-gif-90211",
    }
    bot, images, texts, replies = _bot(monkeypatch, media)

    asyncio.run(bot._gif_search(
        "room-2", "member", "Miembro", "gifs de baile",
        {"messageId": "90211", "_stella_event_id": "event-2"},
    ))

    assert len(images) == 1
    assert images[0][2] == "image/gif"
    assert images[0][1].startswith(b"GIF89a")
    assert len(texts) == 1
    assert "Via Tenor" in texts[0][1]
    assert "tenor.com/view/dance-gif-90211" in texts[0][1]
    assert bot._tenor_shares == [("gif-90211", "gifs de baile")]
    assert replies == []


def test_image_command_reports_anarchy_upload_rejection(monkeypatch):
    media = {
        "bytes": b"real-png-bytes",
        "content_type": "image/png",
        "attribution": "Fuente: https://commons.wikimedia.org/wiki/File:Cat.png",
    }
    bot, images, texts, replies = _bot(
        monkeypatch,
        media,
        result={"ok": False, "status": 413, "error_code": "payload_too_large"},
    )

    asyncio.run(bot._image_search(
        "room-1", "member", "Miembro", "gatos", {"messageId": "90212"}
    ))

    assert len(images) == 1
    assert texts == []
    assert len(replies) == 1
    assert "HTTP 413" in replies[0][1]
    assert "payload_too_large" in replies[0][1]


def test_multimedia_image_kind_uses_native_media_publisher(monkeypatch):
    media = {
        "bytes": b"real-png-bytes",
        "content_type": "image/png",
        "attribution": "Fuente: https://commons.wikimedia.org/wiki/File:Cat.png",
    }
    bot, images, texts, replies = _bot(monkeypatch, media)
    bot.services = SimpleNamespace(multimedia=lambda *_args: "should not be called")

    asyncio.run(bot._multimedia(
        "room-1", "member", "Miembro", "imagen gatos", {"messageId": "90213"}
    ))

    assert len(images) == 1
    assert len(texts) == 1
    assert replies == []


def test_native_media_sender_enforces_anarchy_hourly_upload_limit():
    calls = []

    async def send_image(*args, **kwargs):
        calls.append((args, kwargs))
        return True

    bot = object.__new__(StellaBot)
    bot.anarchy_api = SimpleNamespace(send_image=send_image)
    bot._media_upload_lock = asyncio.Lock()
    bot._media_upload_last_at = time.monotonic()
    bot._media_upload_times = deque([time.monotonic() - 10 for _ in range(100)])

    result = asyncio.run(bot._send_native_image(
        "room-1", b"image-bytes", "image/png", idempotency_key="media-test"
    ))

    assert result["ok"] is False
    assert result["status"] == 429
    assert result["error_code"] == "media_hourly_limit"
    assert result["retry_after"] > 0
    assert calls == []


def test_gif_command_explains_existing_tenor_key_requirement(monkeypatch):
    uploads = []
    replies = []

    async def fetch_gif(_query):
        raise AssertionError("Tenor search must not run without an API key")

    async def reply(room, content, message):
        replies.append((room, content, message))

    monkeypatch.setattr("stella.bot.tenor_is_configured", lambda: False)
    monkeypatch.setattr("stella.bot.fetch_tenor_gif", fetch_gif)
    bot = object.__new__(StellaBot)
    bot._reply = reply
    bot.anarchy_api = SimpleNamespace(
        send_image=lambda *args, **kwargs: uploads.append((args, kwargs))
    )

    asyncio.run(bot._gif_search(
        "room-3", "member", "Miembro", "perro", {"messageId": "90214"}
    ))

    assert uploads == []
    assert len(replies) == 1
    assert "TENOR_API_KEY" in replies[0][1]
    assert "clave existente" in replies[0][1]
