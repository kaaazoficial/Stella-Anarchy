from __future__ import annotations

from types import SimpleNamespace

from stella.bot import StellaBot


def make_bot(directory=None):
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(
        identity={"uid": "stella-bot", "botId": "stella-bot"}
    )

    def find_exact(label):
        if directory is None:
            return []
        normalized = bot._normalize_member_label(label)
        return [
            {"uid": uid, "nickname": nickname}
            for uid, nickname in directory
            if bot._normalize_member_label(nickname) == normalized
        ]

    bot.store = SimpleNamespace(
        find_user_by_normalized_nickname=find_exact,
        get_profile=lambda _uid: None,
    )
    return bot


def test_social_command_recovers_native_visible_label_from_original_event_when_args_are_empty():
    bot = make_bot([("target-uid", "Kíri☆")])
    message = {
        "author": {"uid": "sender-uid"},
        "mentions": [],
        "_stella_command": "acariciar",
        "_stella_original_content": "!acariciar @Kíri☆",
    }

    assert bot._mentioned_user(message, content="") == ("target-uid", "Kíri☆")


def test_economy_command_never_uses_unverified_name_only_fallback():
    bot = make_bot([("target-uid", "Destino")])
    message = {
        "author": {"uid": "owner-uid"},
        "mentions": [],
        "_stella_command": "regalarpuntos",
        "_stella_original_content": "!regalarpuntos @Destino 10000",
    }

    assert bot._mentioned_user(message, content="@Destino 10000") is None


def test_sensitive_command_accepts_nested_anarchy_uid_aliases():
    bot = make_bot()
    message = {
        "_stella_command": "regalarpuntos",
        "mentions": {
            "items": [
                {"user": {"userId": "target-uid", "displayName": "Destino"}}
            ]
        },
    }

    assert bot._mentioned_user(message, content="10000") == ("target-uid", "Destino")


def test_sensitive_command_accepts_verified_reply_author():
    bot = make_bot()
    message = {
        "_stella_command": "pagar",
        "_stella_reply_target": {"uid": "target-uid", "name": "Destino"},
    }

    assert bot._mentioned_user(message, content="250") == ("target-uid", "Destino")


def test_visible_name_fallback_rejects_ambiguous_exact_matches():
    bot = make_bot([
        ("target-one", "Destino"),
        ("target-two", "Ｄｅｓｔｉｎｏ"),
    ])
    message = {
        "_stella_command": "acariciar",
        "_stella_original_content": "!acariciar @Destino",
    }

    assert bot._mentioned_user(message, content="") is None
