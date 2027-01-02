from stella.help import build_admin_commands_help_text, build_commands_help_text


def test_admin_help_catalog_contains_registered_admin_commands():
    text = build_admin_commands_help_text("!")
    for command in (
        "!admin", "!estado", "!fuentes", "!metricas", "!autotest",
        "!advertir", "!advertencias", "!quitaradvertencia",
        "!antispam", "!filtros", "!respuestas", "!perfilbot", "!avatarbot",
        "!eliminarmensajes", "!silenciarchat", "!hablarchat", "!automejora",
    ):
        assert command in text


def test_public_help_does_not_expose_admin_catalog():
    text = build_commands_help_text("!")
    assert "!admin" not in text
    assert "!advertir" not in text
    assert "!silenciarchat" not in text



def test_economy_help_lists_all_room_access_aliases_and_no_room_191_lock():
    text = build_commands_help_text("!")
    for command in (
        "!puntos", "!saldo", "!cartera", "!daily", "!diario", "!recompensadiaria",
        "!trabajar", "!trabajo", "!movimientos", "!historialpuntos",
    ):
        assert command in text
    assert "disponible en todas las salas" in text
    assert "desactivados en la sala 191" not in text


def test_economy_storage_diagnostics_is_owner_only_help():
    public_text = build_commands_help_text("!")
    admin_text = build_admin_commands_help_text("!")
    assert "!estadoeconomia" not in public_text
    assert "!estadoeconomia" in admin_text
    assert "nunca muestra credenciales" in admin_text
