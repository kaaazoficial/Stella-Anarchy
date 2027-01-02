from __future__ import annotations

from stella.bot import ECONOMY_COMMANDS, economy_command_blocked


def test_economy_commands_are_enabled_in_room_191():
    expected = {
        "puntos", "saldo", "cartera", "ranking", "top", "banco", "movimientos",
        "historialpuntos", "diario", "daily", "recompensadiaria", "trabajar",
        "trabajo", "pagar", "transferir", "tienda", "titulo", "ruleta", "apostar",
        "estadoeconomia",
    }
    assert expected <= ECONOMY_COMMANDS
    for command in ECONOMY_COMMANDS:
        assert not economy_command_blocked("191", command)
        assert not economy_command_blocked(191, command)


def test_economy_compatibility_gate_never_blocks_roleplay_or_other_rooms():
    assert not economy_command_blocked("191", "regalar")
    assert not economy_command_blocked("192", "puntos")
    assert not economy_command_blocked("other-room", "trabajar")
