from stella.help import build_admin_commands_help_text, build_commands_help_text


def test_admin_help_catalog_contains_registered_admin_commands():
    text = build_admin_commands_help_text("!")
    for command in (
        "!admin", "!estado", "!fuentes", "!metricas", "!autotest",
        "!advertir", "!advertencias", "!quitaradvertencia",
        "!antispam", "!respuestas", "!perfilbot", "!avatarbot",
        "!eliminarmensajes", "!silenciarchat", "!hablarchat",
        "!pruebaenvio", "!estadocolas", "!revisarsala", "!aviso", "!estadoproveedores",
    ):
        assert command in text


def test_public_help_does_not_expose_admin_catalog():
    text = build_commands_help_text("!")
    assert "!admin" not in text
    assert "!advertir" not in text
    assert "!silenciarchat" not in text


def test_new_admin_tools_are_private_and_hidden_from_public_help():
    from stella.bot import _PRIVATE_ADMIN_COMMANDS

    admin_help = build_admin_commands_help_text("!")
    public_help = build_commands_help_text("!")
    commands = ("pruebaenvio", "estadocolas", "revisarsala", "aviso", "estadoproveedores")
    for command in commands:
        assert command in _PRIVATE_ADMIN_COMMANDS
        assert f"!{command}" in admin_help
        assert f"!{command}" not in public_help


def test_admin_announcement_is_limited_to_the_invoking_room():
    from stella.bot import StellaBot
    import asyncio

    bot = object.__new__(StellaBot)
    bot._is_admin = lambda uid: uid == "admin-test-uid"
    sent = []

    async def reply(room_id, content, message):
        sent.append((room_id, content))

    bot._reply = reply
    asyncio.run(bot._announce(
        "current-test-room", "admin-test-uid", "Administrador",
        "Mantenimiento programado", {},
    ))
    assert len(sent) == 1
    assert sent[0][0] == "current-test-room"
    assert "Mantenimiento programado" in sent[0][1]

