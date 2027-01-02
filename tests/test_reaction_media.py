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
