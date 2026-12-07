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


# Clear joking markers prevent false positives in casual banter. Explicit
# serious framing always takes priority (for example, "no es broma, en serio").
_CLEAR_JOKE_CONTEXT = re.compile(
    r"(?<!\w)(?:j+a+(?:j+a+)+|j+e+(?:j+e+)+|j+i+(?:j+i+)+|x+d+|lmao|lol|rofl)(?!\w)|"
    r"\b(?:era broma|era una broma|es broma|es una broma|en broma|"
    r"de broma|estoy bromeando|solo bromeo|solo era un chiste|"
    r"es un chiste|era un chiste|sarcasmo|sarcastic\w*|ironia|"
    r"ironico|ironica|meme|shitpost|no te lo tomes en serio)\b|"
    r"[😂🤣😅😆💀]"
)
_SERIOUS_CONTEXT = re.compile(
    r"\b(?:hablando en serio|en serio|es en serio|de verdad|"
    r"seriamente|no es broma|no es una broma|fuera de broma|"
    r"sin bromas|lo digo en serio|hablo en serio|seriamente hablando)\b"
)

_PROHIBITED_TOPICS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("discurso_de_odio", re.compile(
        r"\b(?:discurso de odio|incitacion al odio|racism\w*|xenofob\w*|"
        r"antisemit\w*|islamofob\w*|supremacis\w*|nazism\w*|"
        r"odio racial|odio religioso|odio por su identidad|"
        r"odio por su orientacion|odio a (?:los|las) "
        r"(?:gays|homosexuales|lesbianas|bisexuales|trans|inmigrantes|"
        r"extranjeros|musulmanes|judios|negros|mujeres))\b"
    )),

    ("contenido_sexual_explicito", re.compile(
        r"\b(?:sexualidad|contenido sexual|tema sexual|sexo|pornografi\w*|porno|"
        r"masturb\w*|eyacul\w*|penetracion\w*|nudes?|packs? sexuales|"
        r"fotos? (?:desnudas?|intimas)|videos? intimos|genitales|desnudos?|"
        r"abuso sexual|acoso sexual)\b"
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
        r"\b(?:autolesion\w*|autodan\w*|suicid\w*|"
        r"cortarse|cortarme|cortarte|cortar(?:me|se|te) las venas|"
        r"hacerme dano|hacerte dano|me hago dano|me hice dano|lastimarme|lastimarse|"
        r"provocarme heridas|quitarme la vida|sobredosis)\b"
    )),
    ("violencia_grave", re.compile(
        r"\b(?:violencia grave|violencia fisica|violencia domestica|"
        r"guerra\w*|conflicto armado|terrorism\w*|genocidio\w*|"
        r"masacre\w*|homicid\w*|asesin\w*|matar\w*|amenaza de muerte|"
        r"ejecucion\w*|tiroteo\w*|tortura\w*|agresion fisica|"
        r"gore|desmembr\w*|decapit\w*|mutil\w*|desoll\w*|"
        r"visceras|organos expuestos|heridas abiertas)\b"
    )),
)


def inspect_sensitive_message(value: str) -> TopicSignal | None:
    """Return a prohibited-topic signal, ignoring clearly joking comments."""
    text = _normalize(value)
    if not text:
        return None

    # A clear joke, meme, ironic aside or playful laugh is not treated as a
    # serious discussion. Explicit serious framing takes precedence.
    joking = bool(_CLEAR_JOKE_CONTEXT.search(text))
    serious = bool(_SERIOUS_CONTEXT.search(text))
    denied_serious = bool(re.search(
        r"\bno (?:estoy |estaba |estuve )?(?:hablando|hablaba|diciendo|hablo) en serio\b",
        text,
    ))
    if joking and (not serious or denied_serious):
        return None

    for category, pattern in _PROHIBITED_TOPICS:
        if pattern.search(text):
            return TopicSignal(category)
    return None
