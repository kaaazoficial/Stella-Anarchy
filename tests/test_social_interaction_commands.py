from __future__ import annotations

import asyncio
from types import SimpleNamespace

from stella.bot import SOCIAL_ACTION_COMMANDS, StellaBot


def test_interaction_alias_catalogue_has_direct_verbs():
    assert SOCIAL_ACTION_COMMANDS["golpear"] == "golpe"
    assert SOCIAL_ACTION_COMMANDS["patear"] == "patada"
    assert SOCIAL_ACTION_COMMANDS["abofetear"] == "cachetada"


def test_interaction_aliases_route_to_canonical_actions():
    bot = object.__new__(StellaBot)
    bot.settings = SimpleNamespace(command_prefix="!")
    called = []

    async def capture(room_id, uid, name, args, message):
        called.append((message["_stella_social_action"], args))

    bot._social_action = capture
    bot._mentioned_user = lambda _message: None

    async def scenario():
        await bot._command("room", "member", "Miembro", "golpear @Destino", {})
        await bot._command("room", "member", "Miembro", "patear @Destino", {})

    asyncio.run(scenario())
    assert called == [("golpe", "@Destino"), ("patada", "@Destino")]
