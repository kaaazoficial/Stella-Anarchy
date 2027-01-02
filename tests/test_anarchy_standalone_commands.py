from __future__ import annotations

import asyncio
from types import SimpleNamespace

from stella.bot import StellaBot


def test_public_anarchy_profile_is_a_standalone_command(monkeypatch):
    async def scenario():
        bot = object.__new__(StellaBot)
        bot.settings = SimpleNamespace(command_prefix="!")
        replies = []
        calls = []

        async def reply(room_id, text, message):
            replies.append((room_id, text))

        async def user_profile(uid):
            calls.append(uid)
            return {
                "ok": True,
                "data": {
                    "user": {
                        "uid": uid,
                        "nickname": "Miembro",
                        "role": 100,
                        "level": 8,
                        "reputation": 12,
                        "titles": [],
                        "isMember": True,
                        "followersCount": 3,
                        "postsCount": 4,
                        "content": "Perfil de prueba",
                    }
                },
            }

        bot._reply = reply
        bot._structured_mention_targets = lambda *_args: []
        bot._recipient_mention_labels = lambda *_args: []
        bot._has_other_user_mention_payload = lambda *_args: False
        bot._command_recipients = lambda *_args: None
        bot._mentioned_user = lambda *_args, **_kwargs: None
        bot._is_admin = lambda _uid: False
        bot.anarchy_api = SimpleNamespace(user_profile=user_profile)
        bot.community_api = SimpleNamespace()

        handled = await bot._command(
            "room-1", "uid-123", "Miembro", "perfilcomunidad", {}
        )

        assert handled is True
        assert calls == ["uid-123"]
        assert len(replies) == 1
        assert "PERFIL DE ANARCHY" in replies[0][1]
        assert "!anarchy" not in replies[0][1].casefold()

    asyncio.run(scenario())


def test_public_help_lists_standalone_anarchy_commands():
    from stella.help import build_commands_help_text, build_admin_commands_help_text

    public_help = build_commands_help_text("!")
    admin_help = build_admin_commands_help_text("!")

    assert "!perfilcomunidad" in public_help
    assert "!murocomunidad" in public_help
    assert "!anarchy" not in public_help.casefold()
    assert "!wallet" in admin_help
    assert "!webhookanarchy" in admin_help
    assert "!botperfil" in admin_help
    assert "!anarchy" not in admin_help.casefold()
