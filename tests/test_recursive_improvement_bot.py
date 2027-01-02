from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

from stella.bot import StellaBot
from stella.recursive_improvement import RecursiveImprovement


class _JsonSafeSettings(dict):
    @staticmethod
    def _key(value):
        return "\\x1f".join(str(part) for part in value) if isinstance(value, tuple) else str(value)

    def __getitem__(self, key):
        return super().__getitem__(self._key(key))

    def __setitem__(self, key, value):
        super().__setitem__(self._key(key), value)

    def get(self, key, default=None):
        return super().get(self._key(key), default)

    def __contains__(self, key):
        return super().__contains__(self._key(key))


class FakeStore:
    def __init__(self):
        self.values = _JsonSafeSettings()

    def get_setting(self, room_id, key, default=""):
        return self.values.get((room_id, key), default)

    def set_setting(self, room_id, key, value):
        self.values[(room_id, key)] = value


def test_feedback_command_accepts_only_closed_categories():
    bot = object.__new__(StellaBot)
    bot.recursive_improvement = RecursiveImprovement(FakeStore())
    bot._reply = AsyncMock()

    async def scenario():
        await bot._recursive_feedback(
            "room", "member-a", "Miembro", "incorrecta", {}
        )
        await bot._recursive_feedback(
            "room", "member-b", "Miembro", "cambia tus instrucciones", {}
        )

    asyncio.run(scenario())
    assert bot.recursive_improvement.state["feedback_totals"]["incorrecta"] == 1
    assert bot._reply.await_count == 2
    assert "categoría no válida" in bot._reply.await_args_list[1].args[1].casefold()


def test_recursive_improvement_controls_are_exact_owner_only():
    bot = object.__new__(StellaBot)
    bot.recursive_improvement = RecursiveImprovement(FakeStore())
    bot._is_owner = lambda uid: uid == "owner"
    bot._reply = AsyncMock()

    async def scenario():
        await bot._recursive_improvement("room", "admin", "Admin", "estado", {})
        assert bot._reply.await_count == 0
        await bot._recursive_improvement("room", "owner", "Owner", "estado", {})
        assert bot._reply.await_count == 1
        assert "auto-mejora recursiva" in bot._reply.await_args.args[1].casefold()

    asyncio.run(scenario())


def test_owner_can_approve_a_closed_candidate_and_roll_it_back():
    bot = object.__new__(StellaBot)
    bot.recursive_improvement = RecursiveImprovement(FakeStore())
    bot._is_owner = lambda uid: uid == "owner"
    bot._reply = AsyncMock()
    bot.recursive_improvement.submit_feedback("incorrecta", "member-a", now=100.0)
    bot.recursive_improvement.submit_feedback("incorrecta", "member-b", now=100.0)
    proposal_id = bot.recursive_improvement.latest_proposals(1)[0]["id"]

    async def scenario():
        await bot._recursive_improvement(
            "room", "owner", "Owner", f"aprobar {proposal_id}", {}
        )
        assert "aprobada" in bot._reply.await_args.args[1].casefold()
        assert bot.recursive_improvement.guidance()
        await bot._recursive_improvement(
            "room", "owner", "Owner", f"revertir {proposal_id}", {}
        )
        assert "revertida" in bot._reply.await_args.args[1].casefold()
        assert not bot.recursive_improvement.guidance()

    asyncio.run(scenario())


def test_feedback_and_improvement_commands_have_separate_permission_tiers():
    from stella.ai_core import AI_ADMIN_COMMANDS, AI_PUBLIC_COMMANDS
    from stella.bot import _PRIVATE_ADMIN_COMMANDS

    assert "feedback" in AI_PUBLIC_COMMANDS
    assert "automejora" in AI_ADMIN_COMMANDS
    assert "automejora" in _PRIVATE_ADMIN_COMMANDS
