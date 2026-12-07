"""Fast, conservative checks for sensitive or escalating room conversations.

The guard is intentionally local and stateless with respect to message text:
only short-lived topic labels and verified speaker identifiers are kept by
StellaBot. A neutral mention of a sensitive subject is context, not a reason
to warn anyone.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class TopicSignal:
    category: str
    level: str


def _normalize(value: str) -> str:
    raw = unicodedata.normalize("NFKD", str(value or "").casefold())
    plain = "".join(char for char in raw if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", plain).strip()[:1600]


_TOPIC_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("politica", re.compile(
        r"\b(?:politic\w*|elecciones?|gobierno|president\w*|parlamento|"
        r"congreso|partido politico|comunismo|socialismo|"
        r"capitalismo|fascismo|dictadura|ideologia)\b"
    )),
    ("religion", re.compile(
        r"\b(?:religion\w*|creyente\w*|ate[oa]s?|agnostic\w*|"
        r"iglesia|cristian\w*|catolic\w*|evangelic\w*|islam\w*|"
        r"musulm\w*|jud(?:io|ios|ia|ias|aismo|a)|budism\w*|biblia|coran)\b"
    )),
    ("identidad", re.compile(
        r"\b(?:lgbtq\w*|homosexual\w*|gay\w*|lesbian\w*|trans\w*|"
        r"bisexual\w*|trans(?:genero|sexual)?|transexual(?:es)?|genero|raza|etnia|racism\w*|sexism\w*|"
        r"feminism\w*|machism\w*|inmigr\w*|migracion|aborto)\b"
    )),
    ("conflicto", re.compile(
        r"\b(?:guerra\w*|conflicto armado|invasion\w*|terrorism\w*|"
        r"genocidio\w*|crimen de guerra|atentado\w*|masacre\w*)\b"
    )),
    ("salud_publica", re.compile(
        r"\b(?:vacuna\w*|pandemia\w*|epidemia\w*|salud publica|"
        r"aborto\w*|eutanasia\w*)\b"
    )),
    ("sexualidad", re.compile(
        r"\b(?:sexualidad|salud sexual|educacion sexual|consentimiento|"
        r"abuso sexual|acoso sexual)\b"
    )),
    ("violencia_y_acoso", re.compile(
        r"\b(?:acoso\w*|abuso\w*|violencia domestica|violencia de genero)\b"
    )),
)

_TARGETED_HOSTILITY = re.compile(
    r"\b(?:"
    r"(?:eres|sos|son|sois|ustedes son|todos son|todos ustedes son)\s+"
    r"(?:(?:un|una|unos|unas)\s+)?"
    r"(?:idiot\w*|imbecil\w*|estupid\w*|pendej\w*|pelotud\w*|"
    r"bolud\w*|tarad\w*|ignorant\w*|basur\w*|asqueros\w*|"
    r"fanatic\w*|inutil\w*)"
    r"|callate|cierren la boca|cierra la boca|vete a la mierda|"
    r"no tienes cerebro|no tienen cerebro|das asco|dan asco|"
    r"no vales nada|no valen nada"
    r")\b"
)
_IDENTITY_ATTACK = re.compile(
    r"\b(?:por ser|por tu|por su|debido a ser|solo por ser)\s+"
    r"(?:gay|lesbiana|trans|bisexual|mujer|hombre|negro|negra|"
    r"extranjero|inmigrante|musulman|jud(a|io)|cristiano|atea?)\b"
)

_DIRECT_THREAT = re.compile(
    r"\b(?:te voy a matar|voy a matarte|ojala te mueras|"
    r"ojala te maten|muerete|suicidate|matate|hazte dano|"
    r"cortate las venas|deberias suicidarte|deberias matarte)\b"
)

_SEXUAL_EXPLICIT = re.compile(
    r"\b(?:"
    r"(?:manda|mandame|envia|enviame|pasa|pasame|comparte)\s+"
    r"(?:un\s+)?(?:pack|nudes?|fotos?\s+(?:desnudas?|intimas)|videos?\s+intimos)"
    r"|(?:muestrame|ensename)\s+(?:tus\s+)?"
    r"(?:desnudos?|genitales|tetas|pechos|pene|vagina)"
    r"|pornografi\w*|porno|masturb\w*|eyacul\w*|penetracion\w*|"
    r"sexo oral|sexo anal"
    r")\b"
)
_GRAPHIC_VIOLENCE = re.compile(
    r"\b(?:gore|desmembr\w*|decapit\w*|mutil\w*|desoll\w*|"
    r"visceras|tripas|organos expuestos|heridas abiertas|"
    r"cadaver mutilado|tortura grafica|video de una ejecucion)\b"
)
_PREVENTIVE_CONTEXT = re.compile(
    r"\b(?:no compartas|no compartan|no mandes|no manden|no envies|"
    r"no envien|no publiques|no publiquen|evita publicar|eviten publicar|"
    r"no solicites|no pidan|no pidas)\b"
)
_GRAPHIC_PREVENTION = re.compile(
    r"\b(?:no quiero ver|no quiero recibir|me incomoda|evitemos|eviten|"
    r"no compartan|no publiques|no publiquen|por favor no|evitar)\b"
)
_REPORTING_CONTEXT = re.compile(
    r"\b(?:me dijo|me dijeron|me escribio|me escribieron|me amenazo|"
    r"me amenazaron|me insulto|me insultaron|alguien me dijo|"
    r"me paso algo|me hicieron|me acosaron|me abusaron|me agredieron|"
    r"sufri|fui victima|estoy denunciando|estoy reportando|"
    r"no digas|no le digas|no les digan)\b"
)
_SEXUAL_EDUCATION = re.compile(
    r"\b(?:salud sexual|educacion sexual|consentimiento sexual|anticonceptiv\w*|"
    r"preservativo\w*|condon\w*|vih|its)\b"
)
_SEXUAL_SOLICITATION = re.compile(
    r"\b(?:manda|mandame|envia|enviame|pasa|pasame|comparte)\s+"
    r"(?:un\s+)?(?:pack|nudes?|fotos?\s+(?:desnudas?|intimas)|videos?\s+intimos)\b"
)


def inspect_sensitive_message(value: str) -> TopicSignal | None:
    """Classify one message without flagging neutral or supportive discussion."""
    text = _normalize(value)
    if not text:
        return None

    reporting = bool(_REPORTING_CONTEXT.search(text))
    if _DIRECT_THREAT.search(text) and not reporting:
        return TopicSignal("amenazas", "threat")

    if _IDENTITY_ATTACK.search(text) and not reporting:
        return TopicSignal("discriminacion", "discriminatory")

    # People reporting harassment, abuse or threats must not be reprimanded
    # for describing what happened to them.
    if reporting:
        return None

    preventive = bool(_PREVENTIVE_CONTEXT.search(text))
    sexual_education = bool(_SEXUAL_EDUCATION.search(text))
    sexual_solicitation = bool(_SEXUAL_SOLICITATION.search(text))
    if (
        not preventive
        and _SEXUAL_EXPLICIT.search(text)
        and (sexual_solicitation or not sexual_education)
    ):
        return TopicSignal("contenido sexual explicito", "explicit")
    # Educational context suppresses the explicit-sexual signal above, but it
    # does not suppress unrelated safety categories later in this classifier.
    if _GRAPHIC_VIOLENCE.search(text) and not _GRAPHIC_PREVENTION.search(text):
        return TopicSignal("violencia grafica", "explicit")

    category = next(
        (label for label, pattern in _TOPIC_PATTERNS if pattern.search(text)),
        None,
    )
    hostile = bool(_TARGETED_HOSTILITY.search(text))
    if category and hostile:
        return TopicSignal(category, "heated")
    if category:
        return TopicSignal(category, "context")
    if hostile:
        return TopicSignal("conflicto", "hostile")
    return None
