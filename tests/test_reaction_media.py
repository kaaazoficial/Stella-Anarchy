from __future__ import annotations

import asyncio
from types import SimpleNamespace

from stella.reaction_media import (
    ACTION_GIF_CATEGORIES,
    fetch_action_gif,
    gif_category_for_action,
)


def test_social_actions_map_to_searchable_categories():
    assert gif_category_for_action("abrazo") == "hug"
    assert gif_category_for_action("acariciar") == "petting"
    assert gif_category_for_action("patada") == "kick"
    assert gif_category_for_action("golpe") == "punch"
    assert gif_category_for_action("cachetada") == "slap"
    assert gif_category_for_action("ayudar") == "helping"
    assert gif_category_for_action("curar") == "healing"
    assert gif_category_for_action("disculparse") == "apology"
    assert gif_category_for_action("ignorar") == "ignore"
    assert gif_category_for_action("pasear") == "walking together"
    assert gif_category_for_action("cantar") == "singing"
    assert gif_category_for_action("nalgada") is None
    assert gif_category_for_action("unsupported-action") is None
    assert "abrazo" in ACTION_GIF_CATEGORIES


def test_action_gif_uses_the_shared_commons_search(monkeypatch):
    calls = []
    expected = {
        "bytes": b"GIF89a-animated",
        "content_type": "image/gif",
        "provider": "Wikimedia Commons",
        "attribution": "Autor: Artist · Licencia: CC BY-SA 4.0",
    }

    async def fake_fetch(query, *, kind):
        calls.append((query, kind))
        return expected

    monkeypatch.setattr("stella.reaction_media.fetch_open_media", fake_fetch)

    result = asyncio.run(fetch_action_gif("abrazo"))

    assert calls == [("hug", "gif")]
    assert result["bytes"] == expected["bytes"]
    assert result["category"] == "hug"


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
