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


def test_verified_reply_author_wins_over_incidental_mention_metadata():
    bot = make_bot()
    message = {
        "author": {"uid": "sender-uid", "nickname": "Sender"},
        "_stella_command": "acariciar",
        "_stella_reply_target": {"uid": "quoted-uid", "name": "Quoted Author"},
        "mentions": [{"uid": "incidental-uid", "nickname": "Incidental"}],
    }

    assert bot._mentioned_user(message, content="!acariciar") == (
        "quoted-uid", "Quoted Author"
    )


def test_explicit_at_mention_wins_over_reply_author():
    bot = make_bot([("explicit-uid", "Explicit Target")])
    message = {
        "author": {"uid": "sender-uid"},
        "_stella_command": "acariciar",
        "_stella_reply_target": {"uid": "quoted-uid", "name": "Quoted Author"},
        "mentions": [],
    }

    assert bot._mentioned_user(
        message, content="!acariciar @Explicit Target"
    ) == ("explicit-uid", "Explicit Target")


def test_unverified_explicit_at_mention_uses_verified_reply_author():
    bot = make_bot()
    message = {
        "author": {"uid": "sender-uid"},
        "_stella_command": "acariciar",
        "_stella_reply_target": {"uid": "quoted-uid", "name": "Quoted Author"},
        "mentions": [],
    }

    assert bot._mentioned_user(
        message, content="!acariciar @Unknown Account"
    ) == ("quoted-uid", "Quoted Author")


def test_economy_explicit_unverified_name_does_not_fall_back_to_reply_target():
    bot = make_bot([("name-uid", "Visible Name")])
    message = {
        "author": {"uid": "sender-uid"},
        "_stella_command": "regalarpuntos",
        "_stella_reply_target": {"uid": "quoted-uid", "name": "Quoted Author"},
        "mentions": [],
    }

    assert bot._mentioned_user(
        message, content="!regalarpuntos @Visible Name 1000"
    ) is None


def test_structured_anarchy_mention_wins_over_verified_reply_target():
    bot = make_bot()
    message = {
        "author": {"uid": "sender-uid"},
        "_stella_command": "acariciar",
        "_stella_reply_target": {"uid": "quoted-uid", "name": "Quoted Author"},
        "mentions": [{"uid": "explicit-uid", "nickname": "Explicit Target"}],
    }

    assert bot._mentioned_user(
        message, content="!acariciar @Explicit Target"
    ) == ("explicit-uid", "Explicit Target")
