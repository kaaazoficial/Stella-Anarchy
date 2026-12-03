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
    assert diagnostic["source"] == "reply_author_not_in_event"
    assert diagnostic["lookup_attempted"] is False
    rendered = repr(diagnostic)
    assert "opaque-message-ref-12345" not in rendered
    assert "requester-7" not in rendered
    assert "stella-bot" not in rendered


def test_reply_target_does_not_read_anarchy_when_event_has_only_message_id():
    bot = object.__new__(StellaBot)
    calls = []

    async def forbidden_read(*args):
        calls.append(args)
        raise AssertionError("reply recipient resolution must not call Anarchy")

    bot.platform = SimpleNamespace(
        identity={"uid": "stella-bot"},
        get_message=forbidden_read,
        get_message_result=forbidden_read,
    )

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1", {"replyMessageId": "12345"}, "requester-7"
        )
        assert target is None

    asyncio.run(scenario())
    assert calls == []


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
    assert calls == []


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


def test_reply_target_uses_pr137_recent_author_index_when_webhook_has_only_reply_id():
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot"})
    bot._reply_author_cache = {}
    bot._remember_reply_author("room-1", "opaque-message-ref", "member-42", "Canelita")

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {"replyMessageId": "opaque-message-ref"},
            "sender-7",
        )
        assert target == {"uid": "member-42", "name": "Canelita"}

    asyncio.run(scenario())


def test_recent_reply_author_index_is_room_scoped():
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot"})
    bot._reply_author_cache = {}
    bot._remember_reply_author("room-a", "same-message-id", "member-a", "A")
    bot._remember_reply_author("room-b", "same-message-id", "member-b", "B")

    async def scenario():
        target_a = await bot._resolve_reply_target(
            "room-a", {"replyMessageId": "same-message-id"}, "sender"
        )
        target_b = await bot._resolve_reply_target(
            "room-b", {"replyMessageId": "same-message-id"}, "sender"
        )
        assert target_a == {"uid": "member-a", "name": "A"}
        assert target_b == {"uid": "member-b", "name": "B"}

    asyncio.run(scenario())


def test_reply_target_cache_is_filled_by_incoming_message_event():
    # Use the full bot fixture from test_addressed_messages through its
    # production event path: a normal incoming message is indexed before
    # the next webhook that refers to it arrives.
    from tests.test_addressed_messages import bot as make_bot

    instance = make_bot()
    asyncio.run(instance.handle_event({
        "type": "message",
        "threadId": "room-1",
        "message": {
            "messageId": "incoming-90210",
            "content": "Hola, ¿cómo estás?",
            "author": {"uid": "quoted-uid", "nickname": "Miwa"},
        },
    }))

    assert instance._reply_author_cache[("room-1", "incoming-90210")][1:] == (
        "quoted-uid", "Miwa"
    )

    async def scenario():
        target = await instance._resolve_reply_target(
            "room-1",
            {"replyMessageId": "incoming-90210"},
            "sender-uid",
        )
        assert target == {"uid": "quoted-uid", "name": "Miwa"}

    asyncio.run(scenario())
