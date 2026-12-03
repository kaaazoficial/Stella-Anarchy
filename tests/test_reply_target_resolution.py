from __future__ import annotations

import asyncio
from types import SimpleNamespace

from stella.bot import StellaBot


def test_reply_target_resolves_author_from_reply_to_user_wrapper():
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot"})

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {
                "replyMessage": {
                    "author": {
                        "uid": "member-42",
                        "nickname": "Canelita",
                    }
                }
            },
            "sender-7",
        )
        assert target == {"uid": "member-42", "name": "Canelita"}

    asyncio.run(scenario())


def test_reply_target_resolves_nested_quoted_author_without_api_lookup():
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot"})

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {
                "replyMessage": {
                    "message": {
                        "author": {
                            "uid": "member-99",
                            "nickname": "Miwako",
                        }
                    }
                }
            },
            "sender-7",
        )
        assert target == {"uid": "member-99", "name": "Miwako"}

    asyncio.run(scenario())


def test_reply_target_does_not_resolve_the_command_sender_or_stella():
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot"})

    async def scenario():
        sender = await bot._resolve_reply_target(
            "room-1", {"replyAuthor": {"uid": "sender-7", "name": "Sender"}}, "sender-7"
        )
        stella = await bot._resolve_reply_target(
            "room-1", {"replyAuthor": {"uid": "stella-bot", "name": "Stella"}}, "sender-7"
        )
        assert sender is None
        assert stella is None

    asyncio.run(scenario())



def test_reply_target_uses_anarchy_author_uid_and_nickname():
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot"})

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {
                "replyMessage": {
                    "author": {
                        "uid": "member-42",
                        "nickname": "Canelita",
                    }
                }
            },
            "sender-7",
        )
        assert target == {"uid": "member-42", "name": "Canelita"}

    asyncio.run(scenario())



def test_reply_target_diagnostics_never_include_message_ids_or_account_uids(monkeypatch):
    import stella.bot as bot_module

    events = []
    monkeypatch.setattr(
        bot_module,
        "audit_event",
        lambda event, **fields: events.append((event, fields)),
    )
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(
        identity={"uid": "stella-bot"},
        get_message=lambda *_args: None,
    )

    async def scenario():
        result = await bot._resolve_reply_target(
            "room-1",
            {"replyMessageId": "opaque-message-ref-12345"},
            "requester-7",
        )
        assert result is None

    asyncio.run(scenario())
    diagnostic = next(
        fields for event, fields in events if event == "chat.reply_target.resolution"
    )
    assert diagnostic["outcome"] == "unresolved"
    assert diagnostic["source"] == "opaque_reply_id"
    rendered = repr(diagnostic)
    assert "opaque-message-ref-12345" not in rendered
    assert "requester-7" not in rendered
    assert "stella-bot" not in rendered


def test_reply_target_reads_numeric_message_id_and_anarchy_author_shape():
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot"})

    async def get_message(_room, message_id):
        assert message_id == "12345"
        return {
            "message": {
                "author": {"uid": "member-api", "nickname": "API Sender"}
            }
        }

    bot.platform.get_message = get_message

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {"replyMessageId": "12345"},
            "requester-7",
        )
        assert target == {"uid": "member-api", "name": "API Sender"}

    asyncio.run(scenario())


def test_reply_wrapper_numeric_message_id_is_lookup_only_not_a_user_uid():
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot"})
    calls = []

    async def get_message(room_id, message_id):
        calls.append((room_id, message_id))
        return None

    bot.platform.get_message = get_message

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {"replyMessage": {"id": "12345"}},
            "sender-uid",
        )
        assert target is None

    asyncio.run(scenario())
    assert calls == [("room-1", "12345")]


def test_reply_wrapper_opaque_message_id_is_not_treated_as_author_uid():
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot"})
    calls = []

    async def get_message(*_args):
        calls.append(True)
        return {"author": {"uid": "should-not-be-read"}}

    bot.platform.get_message = get_message

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {"replyMessage": {"id": "opaque-message-reference"}},
            "sender-uid",
        )
        assert target is None

    asyncio.run(scenario())
    assert calls == []
