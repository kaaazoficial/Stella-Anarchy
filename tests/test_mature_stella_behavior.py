from __future__ import annotations

import asyncio

from stella.ai_core import StellaAICore, build_ai_instructions
from stella.persona import STELLA_CHARACTER_GUIDANCE, STELLA_RESPONSE_QUALITY_GUIDANCE


def test_stella_uses_a_mature_voice_with_independent_judgment():
    guidance = STELLA_CHARACTER_GUIDANCE.casefold()

    assert "interlocutora adulta" in guidance
    assert "puede discrepar" in guidance
    assert "corregir premisas falsas" in guidance
    assert "humor seco" in guidance
    assert "no adules" in guidance
    assert "jerga forzada" in guidance


def test_stella_checks_coherence_without_exposing_private_reasoning():
    guidance = STELLA_RESPONSE_QUALITY_GUIDANCE.casefold()

    assert "comprueba que la conclusión sea coherente" in guidance
    assert "separa hechos, estimaciones e interpretaciones" in guidance
    assert "no muestres razonamiento privado" in guidance
    assert "corrige con tacto las premisas falsas" in guidance
    assert "una sola pregunta concreta" in guidance


def test_all_general_instruction_modes_include_the_improved_judgment():
    for mode in ("conversation", "action", "research", "multi_action"):
        prompt = build_ai_instructions(frozenset(), mode).casefold()
        assert "interlocutora adulta" in prompt
        assert "comprueba que la conclusión sea coherente" in prompt


def test_playful_insult_response_does_not_force_profane_counterattacks(monkeypatch):
    core = StellaAICore()
    captured = {}

    async def fake_request(instructions, messages, request_func, **kwargs):
        captured["instructions"] = instructions
        return {"kind": "answer", "answer": "Qué comentario tan elaborado."}

    monkeypatch.setattr(core, "_request_json", fake_request)

    answer = asyncio.run(
        core.generate_playful_response(
            "Stella, eres una idiota",
            "room:member",
            object(),
            kind="insult",
        )
    )

    instructions = captured["instructions"].casefold()
    assert answer == "Qué comentario tan elaborado."
    assert "no estás obligada a devolver insultos ni groserías" in instructions
    assert "al menos una grosería" not in instructions
