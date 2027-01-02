from __future__ import annotations

import asyncio
import time
from io import BytesIO
from collections import deque
from types import SimpleNamespace

from PIL import Image

from stella.bot import StellaBot


def _animated_gif_bytes():
    frames = [Image.new("RGBA", (24, 24), (255, 0, 0, 255)), Image.new("RGBA", (24, 24), (0, 0, 255, 255))]
    output = BytesIO()
    frames[0].save(output, format="GIF", save_all=True, append_images=frames[1:], duration=[100, 120], loop=0)
    for frame in frames:
        frame.close()
    return output.getvalue()


def _bot(monkeypatch, media, *, result=True):
    sent_images = []
    sent_text = []
    replies = []

    async def fetch_media(query, *, kind):
        if kind == "image":
            assert query == "gatos"
        else:
            assert query == "gifs de baile"
            assert kind == "gif"
        return media


    async def send_image(room, payload, content_type, **kwargs):
        sent_images.append((room, payload, content_type, kwargs))
        return result

    async def send_text(room, content, **kwargs):
        sent_text.append((room, content, kwargs))
        return True

    async def reply(room, content, message):
        replies.append((room, content, message))

    monkeypatch.setattr("stella.bot.fetch_open_media", fetch_media)
    bot = object.__new__(StellaBot)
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
        "bytes": _animated_gif_bytes(),
        "content_type": "image/gif",
        "provider": "Wikimedia Commons",
        "attribution": "Autor: Test Artist · Licencia: CC BY-SA 4.0 · Fuente: https://commons.wikimedia.org/wiki/File:Dance.gif",
    }
    bot, images, texts, replies = _bot(monkeypatch, media)

    asyncio.run(bot._gif_search(
        "room-2", "member", "Miembro", "gifs de baile",
        {"messageId": "90211", "_stella_event_id": "event-2"},
    ))

    assert len(images) == 1
    assert images[0][2] == "image/webp"
    assert images[0][1].startswith(b"RIFF") and images[0][1][8:12] == b"WEBP"
    assert len(texts) == 1
    assert "CC BY-SA 4.0" in texts[0][1]
    assert "commons.wikimedia.org/wiki/File:Dance.gif" in texts[0][1]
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


def test_gif_command_uses_keyless_commons_search(monkeypatch):
    media = {
        "bytes": _animated_gif_bytes(),
        "content_type": "image/gif",
        "attribution": "Licencia: CC0 1.0 · Fuente: https://commons.wikimedia.org/wiki/File:Dog.gif",
    }
    bot, images, texts, replies = _bot(monkeypatch, media)

    asyncio.run(bot._gif_search(
        "room-3", "member", "Miembro", "gifs de baile",
        {"messageId": "90214", "_stella_event_id": "event-3"},
    ))

    assert len(images) == 1
    assert images[0][2] == "image/webp"
    assert images[0][1].startswith(b"RIFF")
    assert images[0][1][8:12] == b"WEBP"
    assert len(texts) == 1
    assert replies == []
