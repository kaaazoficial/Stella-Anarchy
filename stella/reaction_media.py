"""Resolve roleplay actions to openly licensed GIFs for native Anarchy posts.

The actual search, licensing checks, animated-file validation, bounded download,
and attribution are centralized in stella.media_search to keep command GIFs
and social-action GIFs on exactly the same safe provider path.
"""
from __future__ import annotations

from typing import Any

from stella.media_search import fetch_open_media

# Explicit action-to-search mapping. Unsupported actions remain text-only.
ACTION_GIF_CATEGORIES: dict[str, str] = {
    "abrazo": "hug", "beso": "kiss", "patada": "kick", "golpe": "punch",
    "cachetada": "slap", "acariciar": "petting", "mimar": "cuddle",
    "morder": "bite", "consolar": "hug", "felicitar": "clap",
    "saludar": "wave", "bailar": "dance", "cosquillas": "tickle",
    "chocar": "high five", "acompanar": "holding hands", "asustar": "shocked",
    "cargar": "carry", "empujar": "push", "admirar": "smile",
    "apoyar": "support hug", "dormir": "sleep", "mirar": "stare",
    "tomarmano": "holding hands", "animar": "cheer up", "aplaudir": "clap",
    "sonreir": "smile", "guinar": "wink", "cocinar": "cooking",
    "compartir": "sharing", "arropar": "cuddle", "peinar": "hair pat",
    "sorprender": "surprise", "brindar": "cheers", "rescatar": "rescue",
    "bromear": "laugh", "masajear": "massage", "acurrucar": "cuddle",
    "despeinar": "hair pat", "despedir": "wave goodbye", "recibir": "welcome",
    "agradecer": "thank you", "dedicar": "smile", "ayudar": "helping",
    "proteger": "protecting", "regalar": "gift", "curar": "healing",
    "reganar": "angry", "ignorar": "ignore", "invitar": "invite",
    "pasear": "walking together", "escuchar": "listening", "disculparse": "apology",
    "cantar": "singing",
}


def gif_category_for_action(action: str) -> str | None:
    return ACTION_GIF_CATEGORIES.get(str(action or "").strip().casefold())


async def fetch_action_gif(action: str) -> dict[str, Any] | None:
    """Return an eligible Wikimedia Commons GIF for a supported social action."""
    category = gif_category_for_action(action)
    if not category:
        return None
    media = await fetch_open_media(category, kind="gif")
    if not isinstance(media, dict):
        return None
    return {**media, "category": category}
