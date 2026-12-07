"""Local detector for topics that are prohibited in community chat.

Detection is deterministic and does not send message text to an AI provider.
Only a category signal is returned; the caller emits the fixed moderation notice.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class TopicSignal:
    category: str
    level: str = "prohibited"


def _normalize(value: str) -> str:
    raw = unicodedata.normalize("NFKD", str(value or "").casefold())
    plain = "".join(char for char in raw if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", plain).strip()[:2000]


_PROHIBITED_TOPICS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("contenido_sexual_explicito", re.compile(
        r"\b(?:sexualidad|contenido sexual|tema sexual|sexo explicito|"
        r"pornografi\w*|porno|masturb\w*|eyacul\w*|penetracion\w*|"
        r"sexo oral|sexo anal|nudes?|packs? sexuales|fotos? (?:desnudas?|intimas)|"
        r"videos? intimos|genitales|desnudos?|abuso sexual|acoso sexual)\b"
    )),
    ("aborto", re.compile(
        r"\b(?:abort\w*|interrupcion voluntaria del embarazo|"
        r"interrupcion del embarazo|ive)\b"
    )),
    ("identidad_genero_orientacion", re.compile(
        r"\b(?:identidad de genero|orientacion sexual|lgbtq\w*|"
        r"homosexual\w*|gay\w*|lesbian\w*|bisexual\w*|pansexual\w*|"
        r"asexual\w*|transgener\w*|transexual\w*|no binari\w*|"
        r"intersexual\w*|queer|homofob\w*|transfob\w*)\b"
    )),
    ("religion", re.compile(
        r"\b(?:religion\w*|religios\w*|creyente\w*|ate[oa]s?|agnostic\w*|"
        r"iglesia|cristian\w*|catolic\w*|evangelic\w*|islam\w*|"
        r"musulm\w*|jud(?:io|ios|ia|ias|aismo)|budism\w*|hinduism\w*|"
        r"biblia|coran|tora|rezar\w*|oracion\w*|satanismo)\b"
    )),
    ("autolesiones", re.compile(
        r"\b(?:autolesion\w*|autodañ\w*|suicid\w*|"
        r"cortarse|cortarme|cortarte|hacerme daño|hacerte daño|"
        r"lastimarme|lastimarse|provocarme heridas|sobredosis)\b"
    )),
    ("violencia_grave", re.compile(
        r"\b(?:violencia grave|violencia fisica|violencia domestica|"
        r"guerra\w*|conflicto armado|terrorism\w*|genocidio\w*|"
        r"masacre\w*|homicid\w*|asesin\w*|matar\w*|ejecucion\w*|"
        r"tiroteo\w*|tortura\w*|gore|desmembr\w*|decapit\w*|"
        r"mutil\w*|desoll\w*|visceras|organos expuestos|heridas abiertas)\b"
    )),
    ("discurso_de_odio", re.compile(
        r"\b(?:discurso de odio|incitacion al odio|racism\w*|xenofob\w*|"
        r"homofob\w*|transfob\w*|antisemit\w*|islamofob\w*|"
        r"supremacis\w*|nazism\w*|odio racial|odio religioso|"
        r"odio por su identidad|odio por su orientacion)\b"
    )),
)


def inspect_sensitive_message(value: str) -> TopicSignal | None:
    """Return a prohibited-topic signal as soon as a listed subject is present."""
    text = _normalize(value)
    if not text:
        return None
    for category, pattern in _PROHIBITED_TOPICS:
        if pattern.search(text):
            return TopicSignal(category)
    return None
