from __future__ import annotations

import asyncio
from types import SimpleNamespace

from stella.bot import StellaBot


def make_bot(archive=None):
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot"})
    if archive is not None:
        bot.room_archive = archive
    return bot


def test_reply_target_resolves_author_from_reply_to_user_wrapper():
    bot = make_bot()

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {"replyMessage": {"author": {"uid": "member-42", "nickname": "Canelita"}}},
            "sender-7",
        )
        assert target == {"uid": "member-42", "name": "Canelita"}

    asyncio.run(scenario())


def test_reply_target_resolves_nested_quoted_author_without_api_lookup():
    bot = make_bot()

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {"replyMessage": {"message": {"author": {
                "uid": "member-99", "nickname": "Miwako"
            }}}},
            "sender-7",
        )
        assert target == {"uid": "member-99", "name": "Miwako"}

    asyncio.run(scenario())


def test_reply_target_does_not_resolve_the_command_sender_or_stella():
    bot = make_bot()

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


def test_reply_target_diagnostics_never_include_message_ids_or_account_uids(monkeypatch):
    import stella.bot as bot_module

    events = []
    monkeypatch.setattr(
        bot_module, "audit_event",
        lambda event, **fields: events.append((event, fields)),
    )
    bot = make_bot()

    async def scenario():
        result = await bot._resolve_reply_target(
            "room-1", {"replyMessageId": "opaque-message-ref-12345"}, "requester-7"
        )
        assert result is None

    asyncio.run(scenario())
    diagnostic = next(
        fields for event, fields in events
        if event == "chat.reply_target.resolution"
    )
    assert diagnostic["outcome"] == "unresolved"
    assert diagnostic["source"] == "reply_author_not_in_event"
    assert diagnostic["lookup_attempted"] is False
    assert diagnostic["reply_message_reference"] == "opaque-message-ref-12345"
    assert "requester-7" not in repr(diagnostic)
    assert "stella-bot" not in repr(diagnostic)


def test_reply_target_does_not_call_anarchy_for_opaque_non_numeric_message_id():
    calls = []

    async def forbidden_read(*args):
        calls.append(args)
        raise AssertionError("the Anarchy message endpoint accepts numeric references only")

    bot = make_bot()
    bot.platform.get_message_result = forbidden_read

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1", {"replyMessageId": "opaque-message-ref"}, "requester-7"
        )
        assert target is None

    asyncio.run(scenario())
    assert calls == []


def test_reply_target_prefers_anarchy_api_as_authoritative_source():
    archive_calls = []
    api_calls = []

    class Archive:
        async def find_message(self, room_id, message_id):
            archive_calls.append((room_id, message_id))
            return {"actor_uid": "stale-archive-author", "actor_name": "Stale"}

    async def read_message(room_id, message_id):
        api_calls.append((room_id, message_id))
        return {
            "reason": "author_found",
            "message": {
                "author": {"uid": "synthetic-api-author", "nickname": "Persona API"}
            },
        }

    bot = make_bot(Archive())
    bot.platform.get_message_result = read_message

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {"messageId": "command-message-ref", "replyMessageId": "4696392"},
            "requester-uid",
        )
        assert target == {"uid": "synthetic-api-author", "name": "Persona API"}

    asyncio.run(scenario())
    assert api_calls == [("room-1", "4696392")]
    assert archive_calls == []


def test_reply_target_uses_archive_only_when_anarchy_api_cannot_return_author():
    archive_calls = []
    api_calls = []

    class Archive:
        async def find_message(self, room_id, message_id):
            archive_calls.append((room_id, message_id))
            return {
                "actor_uid": "synthetic-archive-author",
                "actor_name": "Persona archivada",
            }

    async def read_message(room_id, message_id):
        api_calls.append((room_id, message_id))
        return {
            "reason": "http_error",
            "message": None,
            "status": 503,
        }

    bot = make_bot(Archive())
    bot.platform.get_message_result = read_message

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {"messageId": "command-message-ref", "replyMessageId": "4696392"},
            "requester-uid",
        )
        assert target == {
            "uid": "synthetic-archive-author",
            "name": "Persona archivada",
        }

    asyncio.run(scenario())
    assert api_calls == [("room-1", "4696392")]
    assert archive_calls == [("room-1", "4696392")]


def test_reply_target_does_not_use_archive_to_override_api_confirmed_excluded_author():
    archive_calls = []

    class Archive:
        async def find_message(self, room_id, message_id):
            archive_calls.append((room_id, message_id))
            return {
                "actor_uid": "synthetic-other-author",
                "actor_name": "Incorrect archive identity",
            }

    async def read_sender(room_id, message_id):
        return {
            "reason": "author_found",
            "message": {
                "author": {"uid": "requester-uid", "nickname": "Requester"}
            },
        }

    bot = make_bot(Archive())
    bot.platform.get_message_result = read_sender

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1", {"replyMessageId": "4696392"}, "requester-uid"
        )
        assert target is None

    asyncio.run(scenario())
    assert archive_calls == []


def test_reply_target_never_uses_anarchy_api_to_target_sender_or_stella():
    async def read_sender(room_id, message_id):
        return {
            "reason": "author_found",
            "message": {"author": {"uid": "requester-uid", "nickname": "Requester"}},
        }

    bot = make_bot()
    bot.platform.get_message_result = read_sender

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1", {"replyMessageId": "4696392"}, "requester-uid"
        )
        assert target is None

    asyncio.run(scenario())


def test_reply_wrapper_numeric_message_id_is_lookup_only_not_an_author_uid():
    bot = make_bot()

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1", {"replyMessage": {"id": "12345"}}, "sender-uid"
        )
        assert target is None

    asyncio.run(scenario())


def test_reply_wrapper_opaque_message_id_is_not_treated_as_author_uid():
    bot = make_bot()

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1", {"replyMessage": {"id": "opaque-message-reference"}}, "sender-uid"
        )
        assert target is None

    asyncio.run(scenario())


def test_reply_target_resolves_author_from_exact_room_archive_message_id():
    calls = []

    class Archive:
        async def find_message(self, room_id, message_id):
            calls.append((room_id, message_id))
            return {
                "actor_uid": "quoted-uid",
                "actor_name": "Quoted Author",
            }

    bot = make_bot(Archive())

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1", {"replyMessageId": "quoted-message-id"}, "sender-uid"
        )
        assert target == {"uid": "quoted-uid", "name": "Quoted Author"}

    asyncio.run(scenario())
    assert calls == [("room-1", "quoted-message-id")]


def test_reply_archive_lookup_is_room_scoped():
    calls = []

    class Archive:
        async def find_message(self, room_id, message_id):
            calls.append((room_id, message_id))
            return {
                "actor_uid": f"{room_id}-author",
                "actor_name": room_id,
            }

    bot = make_bot(Archive())

    async def scenario():
        first = await bot._resolve_reply_target(
            "room-a", {"replyMessageId": "same-message-id"}, "sender"
        )
        second = await bot._resolve_reply_target(
            "room-b", {"replyMessageId": "same-message-id"}, "sender"
        )
        assert first == {"uid": "room-a-author", "name": "room-a"}
        assert second == {"uid": "room-b-author", "name": "room-b"}

    asyncio.run(scenario())
    assert calls == [
        ("room-a", "same-message-id"),
        ("room-b", "same-message-id"),
    ]


def test_resolved_reply_diagnostics_include_target_uid_and_both_message_ids(monkeypatch):
    import stella.bot as bot_module

    events = []
    monkeypatch.setattr(
        bot_module, "audit_event",
        lambda event, **fields: events.append((event, fields)),
    )

    class Archive:
        async def find_message(self, room_id, message_id):
            assert room_id == "room-1"
            assert message_id == "quoted-message-ref"
            return {
                "actor_uid": "synthetic-target-uid",
                "actor_name": "Persona de prueba",
            }

    bot = make_bot(Archive())

    async def scenario():
        target = await bot._resolve_reply_target(
            "room-1",
            {
                "messageId": "command-message-ref",
                "replyMessageId": "quoted-message-ref",
            },
            "requester-uid",
        )
        assert target == {"uid": "synthetic-target-uid", "name": "Persona de prueba"}

    asyncio.run(scenario())
    diagnostic = next(
        fields for event, fields in events
        if event == "chat.reply_target.resolution"
    )
    assert diagnostic["resolved_target_uid"] == "synthetic-target-uid"
    assert diagnostic["reply_message_reference"] == "quoted-message-ref"
    assert diagnostic["message_reference"] == "command-message-ref"
    assert "requester-uid" not in repr(diagnostic)
