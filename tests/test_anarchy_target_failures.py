from __future__ import annotations

import asyncio
from types import SimpleNamespace

from stella.bot import StellaBot


def _make_bot():
    bot = object.__new__(StellaBot)
    bot.settings = SimpleNamespace(command_prefix="!")
    bot.anarchy_api = SimpleNamespace()
    bot.community_api = SimpleNamespace()
    bot._is_admin = lambda _uid: False
    bot._is_community_staff = lambda _uid, _message: True
    bot._has_recipient_target_intent = lambda message: bool(message.get("recipient_intent"))
    bot._mentioned_user = lambda message: None
    bot._reply = None
    return bot


def test_profile_and_wall_fail_closed_on_unresolved_target():
    async def scenario():
        bot = _make_bot()
        replies = []
        calls = []

        async def reply(room_id, text, message):
            replies.append(text)

        async def user_profile(uid):
            calls.append(("profile", uid))
            return {"ok": True, "data": {"user": {"uid": uid, "nickname": "Me"}}}

        async def wall(uid, limit=10):
            calls.append(("wall", uid))
            return {"ok": True, "data": {"commentList": []}}

        bot._reply = reply
        bot.anarchy_api.user_profile = user_profile
        bot.community_api.wall = wall
        bot._has_recipient_target_intent = lambda _message: True

        await bot._anarchy_tools(
            "room", "caller-uid", "Caller", "", {"_stella_command": "perfilcomunidad"}
        )
        await bot._anarchy_tools(
            "room", "caller-uid", "Caller", "", {"_stella_command": "murocomunidad"}
        )

        assert calls == []
        assert len(replies) == 2
        assert all("No pude verificar" in reply_text for reply_text in replies)

    asyncio.run(scenario())


def test_dm_standalone_accepts_canonical_and_legacy_prefix_forms():
    async def scenario():
        bot = _make_bot()
        sent = []
        replies = []

        async def reply(room_id, text, message):
            replies.append(text)

        async def start_direct_chat(uid, *, content=None, embed=None):
            sent.append((uid, content))
            return {"ok": True, "data": {"threadId": "dm-thread"}}

        bot._reply = reply
        bot._mentioned_user = lambda message: ("target-uid", "Target")
        bot.community_api.start_direct_chat = start_direct_chat

        canonical = {"_stella_command": "dmcomunidad"}
        await bot._anarchy_tools(
            "room", "staff-uid", "Staff", "@Target | Hola", canonical
        )
        legacy = {"_stella_command": "dmcomunidad"}
        await bot._anarchy_tools(
            "room", "staff-uid", "Staff", "dm @Target | Hola otra vez", legacy
        )

        assert sent == [("target-uid", "Hola"), ("target-uid", "Hola otra vez")]
        assert len(replies) == 2
        assert all("Conversación privada abierta" in item for item in replies)

    asyncio.run(scenario())
