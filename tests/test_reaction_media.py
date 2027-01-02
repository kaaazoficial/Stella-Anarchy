from __future__ import annotations

import asyncio
from types import SimpleNamespace

from stella.reaction_media import (
    ACTION_GIF_CATEGORIES,
    fetch_action_gif,
    gif_category_for_action,
)


def _animated_gif() -> bytes:
    from io import BytesIO
    from PIL import Image

    frames = [
        Image.new("RGBA", (24, 24), (255, 0, 0, 255)),
        Image.new("RGBA", (24, 24), (0, 0, 255, 255)),
    ]
    output = BytesIO()
    frames[0].save(
        output, format="GIF", save_all=True, append_images=frames[1:],
        duration=[100, 120], loop=0,
    )
    for frame in frames:
        frame.close()
    return output.getvalue()


def _animated_webp() -> bytes:
    from io import BytesIO
    from PIL import Image

    frames = [
        Image.new("RGBA", (24, 24), (255, 0, 0, 255)),
        Image.new("RGBA", (24, 24), (0, 0, 255, 255)),
    ]
    output = BytesIO()
    frames[0].save(
        output, format="WEBP", save_all=True, append_images=frames[1:],
        duration=[100, 120], loop=0, quality=75,
    )
    for frame in frames:
        frame.close()
    return output.getvalue()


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
        "bytes": _animated_gif(),
        "content_type": "image/gif",
        "provider": "Wikimedia Commons",
        "attribution": "Autor: Artist · Licencia: CC BY-SA 4.0",
    }

    async def fake_fetch(query, *, kind):
        calls.append((query, kind))
        return expected

    async def no_gifukai(_action):
        return None

    monkeypatch.setattr("stella.reaction_media._fetch_gifukai_action_gif", no_gifukai)
    monkeypatch.setattr("stella.reaction_media.fetch_open_media", fake_fetch)

    result = asyncio.run(fetch_action_gif("abrazo"))

    assert calls == [("hug", "gif")]
    assert result["bytes"].startswith(b"RIFF")
    assert result["bytes"][8:12] == b"WEBP"
    assert result["content_type"] == "image/webp"
    assert result["kind"] == "webp"
    assert result["category"] == "hug"


def test_social_action_sends_text_before_native_gif_as_separate_messages(monkeypatch):
    from stella.bot import StellaBot

    events = []
    captured_images = []
    captured_text = []

    async def fake_fetch(action):
        assert action == "abrazo"
        return {
            "bytes": _animated_webp(),
            "content_type": "image/webp",
            "attribution": (
                "Autor: Artist One · Licencia: CC BY-SA 4.0 · "
                "Fuente: https://commons.wikimedia.org/wiki/File:Hug.gif · "
                "Licencia: https://creativecommons.org/licenses/by-sa/4.0/"
            ),
        }

    async def fake_send_image(room_id, image_bytes, content_type, **kwargs):
        events.append("image")
        captured_images.append((room_id, image_bytes, content_type, kwargs))
        return True

    async def fake_send_message(room_id, content, **kwargs):
        events.append("text")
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

    assert events == ["text", "image"]
    assert len(captured_text) == 1
    text_room, text_content, text_kwargs = captured_text[0]
    assert text_room == "room-1"
    assert "Ana abraza a @Luis." in text_content
    assert "Artist One" in text_content
    assert "CC BY-SA 4.0" in text_content
    assert "creativecommons.org/licenses/by-sa/4.0/" in text_content
    assert text_kwargs["reply_id"] == "90210"
    assert text_kwargs["idempotency_key"].startswith("social-text-")

    assert len(captured_images) == 1
    room_id, image_bytes, content_type, image_kwargs = captured_images[0]
    assert room_id == "room-1"
    assert image_bytes.startswith(b"RIFF")
    assert image_bytes[8:12] == b"WEBP"
    assert content_type == "image/webp"
    assert image_kwargs["reply_id"] == "90210"
    assert image_kwargs["idempotency_key"].startswith("social-")


def test_social_action_falls_back_to_text_when_native_upload_fails(monkeypatch):
    from stella.bot import StellaBot

    sent = []

    async def fake_fetch(_action):
        return {"bytes": _animated_webp(), "content_type": "image/webp"}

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



def test_gifukai_is_preferred_for_anime_interactions(monkeypatch):
    from stella import reaction_media

    expected = {
        "bytes": _animated_gif(),
        "content_type": "image/gif",
        "provider": "Gifukai",
        "anime": "Kobayashi-san Chi no Maid Dragon",
        "attribution": "Anime: Kobayashi-san Chi no Maid Dragon · GIF: Gifukai",
    }
    calls = []

    async def fake_gifukai(action):
        calls.append(("gifukai", action))
        return expected

    async def forbidden_commons(*_args, **_kwargs):
        calls.append(("commons", None))
        return None

    monkeypatch.setattr(reaction_media, "_fetch_gifukai_action_gif", fake_gifukai)
    monkeypatch.setattr(reaction_media, "fetch_open_media", forbidden_commons)

    result = asyncio.run(reaction_media.fetch_action_gif("abrazo"))

    assert result["provider"] == "Gifukai"
    assert result["anime"] == expected["anime"]
    assert result["category"] == "hug"
    assert calls == [("gifukai", "abrazo")]


def test_action_gif_falls_back_to_commons_when_gifukai_has_no_eligible_file(monkeypatch):
    from stella import reaction_media

    calls = []

    async def no_gifukai(action):
        calls.append(("gifukai", action))
        return None

    async def commons(query, *, kind):
        calls.append(("commons", query, kind))
        return {"bytes": _animated_gif(), "content_type": "image/gif", "provider": "Wikimedia Commons"}

    monkeypatch.setattr(reaction_media, "_fetch_gifukai_action_gif", no_gifukai)
    monkeypatch.setattr(reaction_media, "fetch_open_media", commons)

    result = asyncio.run(reaction_media.fetch_action_gif("abrazo"))

    assert result["provider"] == "Wikimedia Commons"
    assert calls == [("gifukai", "abrazo"), ("commons", "hug", "gif")]


def test_gifukai_cdn_url_validation_rejects_external_and_lookalike_hosts():
    from stella.reaction_media import _safe_gifukai_url

    assert _safe_gifukai_url("https://cdn.gifukai.com/hug/abc.gif")
    assert _safe_gifukai_url("https://cdn.gifukai.com/hug/abc.gif?x=1") is None
    assert _safe_gifukai_url("https://cdn.gifukai.com.evil.test/hug/abc.gif") is None
    assert _safe_gifukai_url("http://cdn.gifukai.com/hug/abc.gif") is None
    assert _safe_gifukai_url("https://example.com/hug/abc.gif") is None


def test_gifukai_action_aliases_cover_common_social_actions():
    from stella.reaction_media import _GIFUKAI_ACTIONS

    assert _GIFUKAI_ACTIONS["hug"] == "hug"
    assert _GIFUKAI_ACTIONS["kiss"] == "kiss"
    assert _GIFUKAI_ACTIONS["petting"] == "pat"
    assert _GIFUKAI_ACTIONS["high five"] == "high-five"



def test_gif_conversion_preserves_animation_and_returns_webp_under_limit():
    from stella.reaction_media import _convert_animated_gif_to_webp
    from stella.images import validate_avatar_image_bytes
    from stella.media_search import MAX_MEDIA_BYTES

    result = _convert_animated_gif_to_webp(_animated_gif())

    assert result is not None
    assert result.startswith(b"RIFF") and result[8:12] == b"WEBP"
    assert len(result) <= MAX_MEDIA_BYTES
    info = validate_avatar_image_bytes(result, "image/webp", max_bytes=MAX_MEDIA_BYTES)
    assert info["frames"] == 2


def test_gif_conversion_rejects_static_images_and_invalid_data():
    from stella.reaction_media import _convert_animated_gif_to_webp

    assert _convert_animated_gif_to_webp(b"not-an-image") is None



def test_gif_search_results_are_converted_to_webp_before_native_upload(monkeypatch):
    from stella.bot import StellaBot

    captured = []

    async def fake_fetch(query, *, kind):
        assert query == "abrazo"
        assert kind == "gif"
        return {
            "bytes": _animated_gif(),
            "content_type": "image/gif",
            "attribution": "",
            "provider": "Wikimedia Commons",
        }

    async def fake_send(room_id, image_bytes, content_type, **kwargs):
        captured.append((room_id, image_bytes, content_type, kwargs))
        return True

    monkeypatch.setattr("stella.bot.fetch_open_media", fake_fetch)
    bot = object.__new__(StellaBot)
    bot._send_native_image = fake_send

    asyncio.run(bot._search_and_send_media(
        "room-1", "abrazo", "gif", {"messageId": "12345"}
    ))

    assert len(captured) == 1
    room, payload, mime, options = captured[0]
    assert room == "room-1"
    assert payload.startswith(b"RIFF") and payload[8:12] == b"WEBP"
    assert mime == "image/webp"
    assert len(payload) <= 512 * 1024
    assert options["reply_id"] == "12345"
