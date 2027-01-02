from __future__ import annotations

from stella.reaction_media import (
    _valid_media_url,
    gif_category_for_action,
)


def test_social_actions_map_only_to_published_sfw_gif_categories():
    assert gif_category_for_action("abrazo") == "hug"
    assert gif_category_for_action("acariciar") == "pat"
    assert gif_category_for_action("patada") == "kick"
    assert gif_category_for_action("golpe") == "punch"
    assert gif_category_for_action("cachetada") == "slap"
    assert gif_category_for_action("ayudar") == "hug"
    assert gif_category_for_action("curar") == "hug"
    assert gif_category_for_action("disculparse") == "shrug"
    assert gif_category_for_action("ignorar") == "lurk"
    assert gif_category_for_action("pasear") == "run"
    assert gif_category_for_action("cantar") == "dance"
    assert gif_category_for_action("nalgada") is None
    assert gif_category_for_action("lamer") is None
    assert gif_category_for_action("unsupported-action") is None


def test_gif_urls_must_be_direct_https_files_from_nekosbest():
    valid = "https://nekos.best/api/v2/hug/00000000-0000-0000-0000-000000000000.gif"
    assert _valid_media_url(valid) == valid
    assert _valid_media_url("http://nekos.best/api/v2/hug/example.gif") is None
    assert _valid_media_url("https://evil.example/api/v2/hug/example.gif") is None
    assert _valid_media_url("https://nekos.best/api/v2/hug") is None
    assert _valid_media_url("https://nekos.best.evil.test/api/v2/hug/example.gif") is None



def test_social_action_uses_provider_gif_in_anarchy_embed(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    from stella.bot import StellaBot

    captured = []

    async def fake_fetch(action):
        assert action == "abrazo"
        return {
            "url": "https://nekos.best/api/v2/hug/example.gif",
            "category": "hug",
            "anime_name": "Example Anime",
            "provider": "NEKOSBEST",
            "provider_url": "https://nekos.best/",
        }

    async def fake_send_embed(room_id, embed, **kwargs):
        captured.append((room_id, embed, kwargs))
        return True

    async def unused_rich_sender(*_args, **_kwargs):
        raise AssertionError("send_embed should own the rich-message send")

    monkeypatch.setattr("stella.bot.fetch_action_gif", fake_fetch)
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(send_rich_message=unused_rich_sender)
    bot.anarchy_api = SimpleNamespace(send_embed=fake_send_embed)

    asyncio.run(bot._send_social_action_reply(
        "room-1",
        "Ana abraza a @Luis.",
        "abrazo",
        {"messageId": "90210", "eventId": "event-1"},
    ))

    assert len(captured) == 1
    room_id, embed, kwargs = captured[0]
    assert room_id == "room-1"
    assert embed["imageUrl"] == "https://nekos.best/api/v2/hug/example.gif"
    assert embed["url"] == "https://nekos.best/"
    assert "Example Anime" in embed["footer"]["text"]
    assert kwargs["reply_id"] == "90210"
    assert kwargs["idempotency_key"].startswith("social-")
