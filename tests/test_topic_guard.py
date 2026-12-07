from __future__ import annotations

import asyncio
from collections import defaultdict, deque

from stella.bot import StellaBot
from stella.topic_guard import inspect_sensitive_message


def test_neutral_politics_religion_and_conflict_are_context_not_warnings():
    for message in (
        "¿Qué opinan de las elecciones de este año?",
        "Me interesa conocer distintas religiones.",
        "La guerra está afectando a muchas familias.",
        "¿Qué piensan sobre la vacunación y la salud pública?",
    ):
        signal = inspect_sensitive_message(message)
        assert signal is not None
        assert signal.level == "context"


def test_sensitive_discussion_escalation_is_classified_for_warning():
    signal = inspect_sensitive_message("Los políticos son unos idiotas.")
    assert signal is not None
    assert signal.category == "politica"
    assert signal.level == "heated"


def test_explicit_sexual_requests_and_graphic_violence_are_flagged():
    sexual = inspect_sensitive_message("Mándame un pack.")
    graphic = inspect_sensitive_message("Me encanta ver gore y cuerpos desmembrados.")
    assert sexual is not None and sexual.level == "explicit"
    assert graphic is not None and graphic.category == "violencia grafica"


def test_prevention_and_sexual_health_education_are_not_flagged():
    assert inspect_sensitive_message("No compartan nudes ni fotos íntimas sin permiso.") is None
    assert inspect_sensitive_message(
        "Hablemos de salud sexual, consentimiento y métodos anticonceptivos."
    ) is None

def test_reporting_and_rejecting_harmful_content_does_not_trigger_a_warning():
    assert inspect_sensitive_message("Me dijeron: suicidate y que te mueras.") is None
    assert inspect_sensitive_message("No quiero ver gore ni cuerpos desmembrados.") is None


def test_common_transport_and_legal_terms_are_not_identity_or_religion_topics():
    assert inspect_sensitive_message("El transporte público está saturado.") is None
    assert inspect_sensitive_message("El proceso judicial sigue abierto.") is None


def test_reporting_abuse_and_identity_attacks_does_not_trigger_a_warning():
    assert inspect_sensitive_message("Me acosaron por ser trans.") is None
    assert inspect_sensitive_message("Sufrí abuso y estoy reportando lo ocurrido.") is None


def test_supportive_disclosure_is_not_a_moderation_warning():
    assert inspect_sensitive_message(
        "Me preocupa la guerra y necesito hablar con alguien."
    ) is not None
    assert inspect_sensitive_message(
        "Me siento mal y necesito apoyo, ¿alguien puede escucharme?"
    ) is None


def test_threats_and_encouragement_of_self_harm_are_flagged():
    signal = inspect_sensitive_message("Suicídate.")
    assert signal is not None
    assert signal.category == "amenazas"
    assert signal.level == "threat"


class _Store:
    def __init__(self):
        self.settings = {}
        self.reads = 0
        self.writes = []

    def get_setting(self, room_id, key, default):
        self.reads += 1
        return self.settings.get((str(room_id), str(key)), default)

    def set_setting(self, room_id, key, value):
        self.settings[(str(room_id), str(key))] = str(value)
        self.writes.append((str(room_id), str(key), str(value)))


def _bot():
    bot = object.__new__(StellaBot)
    bot.store = _Store()
    bot._sensitive_topic_history = defaultdict(deque)
    bot._sensitive_topic_warning_cooldown = {}
    bot._sensitive_topic_filter_settings_cache = {}
    bot._background_tasks = set()
    bot.sent = []

    async def reply(room_id, text, message):
        bot.sent.append((room_id, text, message))

    bot._reply = reply
    return bot


def test_room_filter_warns_participants_when_a_sensitive_debate_escalates():
    bot = _bot()

    async def scenario():
        bot._consider_sensitive_topic(
            "room-1", "member-a", "Ana",
            "¿Qué opinan de las elecciones?", {"messageId": "m1"},
        )
        assert bot.sent == []
        assert bot._background_tasks == set()

        bot._consider_sensitive_topic(
            "room-1", "member-b", "Bruno",
            "Los políticos son unos idiotas.", {"messageId": "m2"},
        )
        tasks = tuple(bot._background_tasks)
        assert len(tasks) == 1
        await asyncio.gather(*tasks)
        await asyncio.sleep(0)

        assert len(bot.sent) == 1
        assert "A quienes están participando" in bot.sent[0][1]
        assert bot.sent[0][2]["messageId"] == "m2"
        assert "Los políticos son unos idiotas." not in repr(bot._sensitive_topic_history)
        assert bot._sensitive_topic_history["room-1"] == deque()

    asyncio.run(scenario())


def test_generic_insult_without_a_sensitive_conversation_does_not_warn():
    bot = _bot()

    async def scenario():
        bot._consider_sensitive_topic(
            "room-1", "member-a", "Ana",
            "Eres un idiota.", {"messageId": "m1"},
        )
        await asyncio.sleep(0)
        assert bot.sent == []
        assert bot._background_tasks == set()

    asyncio.run(scenario())


def test_explicit_content_warns_once_and_room_cooldown_prevents_spam():
    bot = _bot()

    async def scenario():
        bot._consider_sensitive_topic(
            "room-1", "member-a", "Ana",
            "Mándame un pack.", {"messageId": "m1"},
        )
        first = tuple(bot._background_tasks)
        await asyncio.gather(*first)
        await asyncio.sleep(0)
        assert len(bot.sent) == 1
        assert "contenido sexual" in bot.sent[0][1]

        bot._consider_sensitive_topic(
            "room-1", "member-b", "Bruno",
            "Los políticos son unos idiotas.", {"messageId": "m2"},
        )
        await asyncio.sleep(0)
        assert len(bot._background_tasks) == 0
        assert len(bot.sent) == 1

    asyncio.run(scenario())


def test_disabled_room_filter_does_not_warn_or_retain_context():
    bot = _bot()
    bot.store.set_setting("room-1", "sensitive_topic_filters_enabled", "0")

    bot._consider_sensitive_topic(
        "room-1", "member-a", "Ana",
        "¿Qué opinan de las elecciones?", {"messageId": "m1"},
    )
    assert bot._sensitive_topic_history.get("room-1") is None
    assert bot._background_tasks == set()
    assert bot.sent == []


def test_filter_setting_is_cached_briefly_per_room():
    bot = _bot()
    assert bot._sensitive_topic_filters_enabled("room-1") is True
    assert bot._sensitive_topic_filters_enabled("room-1") is True
    assert bot.store.reads == 1

    bot.store.set_setting("room-1", "sensitive_topic_filters_enabled", "0")
    bot._sensitive_topic_filter_settings_cache.pop("room-1", None)
    assert bot._sensitive_topic_filters_enabled("room-1") is False



def test_two_people_discussing_a_sensitive_topic_get_a_preventive_reminder():
    bot = _bot()

    async def scenario():
        bot._consider_sensitive_topic(
            "room-1", "member-a", "Ana",
            "¿Qué opinan de las elecciones?", {"messageId": "m1"},
        )
        assert bot.sent == []

        bot._consider_sensitive_topic(
            "room-1", "member-b", "Bruno",
            "Me interesa escuchar otros puntos de vista sobre las elecciones.",
            {"messageId": "m2"},
        )
        tasks = tuple(bot._background_tasks)
        assert len(tasks) == 1
        await asyncio.gather(*tasks)
        await asyncio.sleep(0)

        assert len(bot.sent) == 1
        assert "puede resultar sensible" in bot.sent[0][1]
        assert "A quienes están participando" in bot.sent[0][1]

    asyncio.run(scenario())
