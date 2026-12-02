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
                "replyToUser": {
                    "uid": "member-42",
                    "displayName": "Canelita",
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
                "quotedMessage": {
                    "message": {
                        "author": {
                            "user_uid": "member-99",
                            "sender_name": "Miwako",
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
