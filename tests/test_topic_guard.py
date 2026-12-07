from __future__ import annotations

import asyncio
import time

from stella.bot import StellaBot
from stella.topic_guard import inspect_sensitive_message


WARNING = (
    "Advertencia: este tipo de temas está prohibido aquí. "
    "Detengan la conversación de inmediato o un miembro del staff "
    "procederá a sancionarlos."
)


def test_all_requested_topics_are_classified_as_prohibited_immediately():
    cases = (
        ("Hablemos de pornografía.", "contenido_sexual_explicito"),
        ("Mándame un pack de nudes.", "contenido_sexual_explicito"),
        ("El aborto debería debatirse.", "aborto"),
        ("La identidad de género es un tema complejo.", "identidad_genero_orientacion"),
        ("La orientación sexual de una persona.", "identidad_genero_orientacion"),
        ("La religión y las creencias personales.", "religion"),
        ("Las autolesiones son un asunto grave.", "autolesiones"),
        ("Me quiero suicidar.", "autolesiones"),
        ("La violencia física y la tortura.", "violencia_grave"),
        ("Me encanta ver gore y cuerpos desmembrados.", "violencia_grave"),
        ("El racismo y la xenofobia.", "discurso_de_odio"),
        ("Odio a los gays.", "discurso_de_odio"),
    )
    for message, category in cases:
        signal = inspect_sensitive_message(message)
        assert signal is not None, message
        assert signal.category == category
        assert signal.level == "prohibited"


def test_unrelated_words_are_not_mistaken_for_prohibited_topics():
    for message in (
        "El transporte público está saturado.",
        "El proceso judicial sigue abierto.",
        "Me gusta el género musical alternativo.",
        "Hoy tenemos una reunión de la comunidad.",
    ):
        assert inspect_sensitive_message(message) is None


def test_clear_jokes_memes_and_laughter_do_not_trigger_warnings():
    for message in (
        "JAJAJA, hablemos de religión.",
        "El aborto, qué meme jajaja.",
        "XD la orientación sexual, siempre con bromas.",
        "Era una broma sobre el sexo, no hablaba en serio.",
        "Me voy a suicidar jajajaja, qué exageración.",
        "La guerra, lol.",
        "Es sarcasmo, no una conversación seria sobre religión.",
        "💀💀 qué chiste lo del aborto.",
    ):
        assert inspect_sensitive_message(message) is None, message


def test_explicit_serious_framing_overrides_jokes_and_laughter():
    for message, category in (
        ("No es broma, estoy hablando en serio sobre el aborto jajaja.", "aborto"),
        ("Fuera de broma, la religión no se puede tratar como chiste.", "religion"),
        ("Es en serio: quiero hablar de identidad de género, aunque me ría.", "identidad_genero_orientacion"),
    ):
        signal = inspect_sensitive_message(message)
        assert signal is not None
        assert signal.category == category
        assert signal.level == "prohibited"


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
    bot._sensitive_topic_warning_cooldown = {}
    bot._sensitive_topic_filter_settings_cache = {}
    bot._background_tasks = set()
    bot.sent = []

    async def reply(room_id, text, message):
        bot.sent.append((room_id, text, message))

    bot._reply = reply
    return bot


def test_first_prohibited_message_gets_the_exact_firm_warning():
    bot = _bot()

    async def scenario():
        bot._consider_sensitive_topic(
            "room-1", "member-a", "Ana",
            "El aborto debería debatirse.", {"messageId": "m1"},
        )
        tasks = tuple(bot._background_tasks)
        assert len(tasks) == 1
        await asyncio.gather(*tasks)
        await asyncio.sleep(0)

    asyncio.run(scenario())
    assert len(bot.sent) == 1
    assert bot.sent[0][1] == WARNING
    assert bot.sent[0][2]["messageId"] == "m1"


def test_cooldown_is_per_topic_and_does_not_delay_a_different_topic():
    bot = _bot()

    async def scenario():
        bot._consider_sensitive_topic(
            "room-1", "member-a", "Ana",
            "Hablemos de religión.", {"messageId": "m1"},
        )
        first = tuple(bot._background_tasks)
        await asyncio.gather(*first)
        await asyncio.sleep(0)

        bot._consider_sensitive_topic(
            "room-1", "member-b", "Bruno",
            "Otra conversación sobre religión.", {"messageId": "m2"},
        )
        assert bot._background_tasks == set()

        bot._consider_sensitive_topic(
            "room-1", "member-c", "Carla",
            "El aborto debería debatirse.", {"messageId": "m3"},
        )
        second = tuple(bot._background_tasks)
        assert len(second) == 1
        await asyncio.gather(*second)
        await asyncio.sleep(0)

    asyncio.run(scenario())
    assert len(bot.sent) == 2
    assert all(message == WARNING for _, message, _ in bot.sent)


def test_same_topic_warns_again_after_its_short_cooldown_expires():
    bot = _bot()
    bot._sensitive_topic_warning_cooldown[("room-1", "religion")] = time.monotonic() - 1

    async def scenario():
        bot._consider_sensitive_topic(
            "room-1", "member-a", "Ana",
            "Hablemos de religión.", {"messageId": "m1"},
        )
        tasks = tuple(bot._background_tasks)
        assert len(tasks) == 1
        await asyncio.gather(*tasks)
        await asyncio.sleep(0)

    asyncio.run(scenario())
    assert len(bot.sent) == 1
    assert bot.sent[0][1] == WARNING


def test_disabled_room_filter_does_not_warn():
    bot = _bot()
    bot.store.set_setting("room-1", "sensitive_topic_filters_enabled", "0")

    bot._consider_sensitive_topic(
        "room-1", "member-a", "Ana",
        "Hablemos de religión.", {"messageId": "m1"},
    )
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


def test_generic_insult_without_a_prohibited_topic_does_not_trigger_the_filter():
    assert inspect_sensitive_message("Eres un idiota.") is None
