from __future__ import annotations

import re
import unicodedata
from typing import Any


MAX_MENTION_TARGETS = 20
MAX_MENTION_DEPTH = 4
MAX_UID_LENGTH = 160
MAX_NICKNAME_LENGTH = 80

_UID_FIELDS = (
    "uid", "userid", "id",
)
_NAME_FIELDS = frozenset({
    "nickname", "username", "displayname", "name",
})
_COLLECTION_FIELDS = (
    "mentions", "users", "items", "targets", "members",
    "data", "results", "values",
)
_NESTED_IDENTITY_FIELDS = (
    "user", "member", "profile", "account", "author",
    "sender", "target", "participant",
)


def _key(value: Any) -> str:
    return "".join(
        character for character in str(value or "").casefold()
        if character.isalnum()
    )


def normalize_uid(value: Any) -> str:
    """Return a safe account identifier from Anarchy's accepted JSON scalar types."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return ""
    uid = str(value).strip()
    if not uid or len(uid) > MAX_UID_LENGTH:
        return ""
    if isinstance(value, int) and value <= 0:
        return ""
    if uid.isdecimal() and int(uid) <= 0:
        return ""
    return uid


def normalize_member_label(value: Any) -> str:
    """Normalize decorated Unicode nicknames without fuzzy or substring matching."""
    normalized = unicodedata.normalize(
        "NFKD", unicodedata.normalize("NFKC", str(value or "")).casefold()
    )
    return "".join(
        character for character in normalized
        if unicodedata.category(character) not in {"Mn", "Cf", "Cc"}
        and character.isalnum()
    )


def _clean_name(value: Any) -> str:
    name = " ".join(str(value or "").split())
    name = re.sub(r"[\x00-\x1f\x7f@<>]", "", name)
    return name.strip()[:MAX_NICKNAME_LENGTH]


def normalize_mention_object(value: Any, *, depth: int = 0) -> dict[str, str] | None:
    """Normalize the account object used by Anarchy across known webhook variants.

    Katheryne accepts uid/userId/id plus nickname/username/displayName/name.
    Stella accepts the same aliases and nested user/member wrappers, but never
    treats a free-form string as an account identity.
    """
    if not isinstance(value, dict) or depth > MAX_MENTION_DEPTH:
        return None

    keyed = {_key(field): raw for field, raw in value.items()}
    uid = ""
    for field in _UID_FIELDS:
        uid = normalize_uid(keyed.get(field))
        if uid:
            break

    name = ""
    for field in _NAME_FIELDS:
        candidate = _clean_name(keyed.get(field))
        if candidate:
            name = candidate
            break

    if not uid or not name:
        for field in _NESTED_IDENTITY_FIELDS:
            nested = keyed.get(field)
            if not isinstance(nested, dict):
                continue
            nested_target = normalize_mention_object(nested, depth=depth + 1)
            if not nested_target:
                continue
            uid = uid or nested_target.get("uid", "")
            name = name or nested_target.get("name", "")
            if uid and name:
                break

    if not uid and not name:
        return None
    return {"uid": uid, "name": name or "usuario"}


def mention_payload_shape(raw: Any, *, maximum: int = 5) -> str:
    """Describe webhook mention structure without logging any account values."""
    shapes: list[str] = []

    def visit(value: Any, depth: int = 0) -> None:
        if len(shapes) >= maximum or depth > 3:
            return
        if isinstance(value, dict):
            keys = sorted({_key(key) for key in value.keys()})
            shapes.append("dict:" + ",".join(keys[:12]))
            for field in (*_COLLECTION_FIELDS, *_NESTED_IDENTITY_FIELDS):
                nested = value.get(field)
                if isinstance(nested, (dict, list)):
                    visit(nested, depth + 1)
                    if len(shapes) >= maximum:
                        return
        elif isinstance(value, list):
            shapes.append("list:" + str(len(value)))
            for item in value[:maximum]:
                if isinstance(item, (dict, list)):
                    visit(item, depth + 1)
                    if len(shapes) >= maximum:
                        return
        elif value is None:
            shapes.append("null")
        else:
            shapes.append(type(value).__name__)

    visit(raw)
    return "|".join(shapes)[:300]


def collect_mention_items(
    raw: Any,
    *,
    maximum: int = MAX_MENTION_TARGETS,
) -> list[dict[str, str]]:
    """Flatten known Anarchy mentions envelopes into bounded canonical records."""
    items: list[dict[str, str]] = []
    seen: dict[str, int] = {}

    def add(target: dict[str, str]) -> None:
        uid = target.get("uid", "")
        name = target.get("name", "")
        key = "uid:" + uid if uid else "name:" + normalize_member_label(name)
        if not key or key == "name:":
            return
        if key in seen:
            index = seen[key]
            if items[index].get("name") in {"", "usuario"} and name not in {"", "usuario"}:
                items[index]["name"] = name
            return
        if len(items) >= maximum:
            return
        seen[key] = len(items)
        items.append({"uid": uid, "name": name or "usuario"})

    def visit(value: Any, depth: int = 0) -> None:
        if len(items) >= maximum or depth > MAX_MENTION_DEPTH:
            return
        if isinstance(value, list):
            for entry in value:
                if isinstance(entry, (dict, list)):
                    visit(entry, depth + 1)
                    if len(items) >= maximum:
                        return
            return
        if not isinstance(value, dict):
            return

        target = normalize_mention_object(value, depth=depth)
        if target:
            add(target)
            # A direct mention object is one record. Nested identity fields have
            # already been considered by normalize_mention_object.
            return

        keyed = {_key(field): nested for field, nested in value.items()}
        for field in (*_COLLECTION_FIELDS, *_NESTED_IDENTITY_FIELDS):
            nested = keyed.get(field)
            if isinstance(nested, (dict, list)):
                visit(nested, depth + 1)
                if len(items) >= maximum:
                    return

    visit(raw)
    return items


class MentionResolver:
    """One shared parser and exact-name resolver for all recipient commands."""

    def __init__(self, store: Any, excluded_uids: set[str] | None = None):
        self.store = store
        self.excluded_uids = {str(uid).strip() for uid in (excluded_uids or set()) if str(uid).strip()}

    @staticmethod
    def collect(raw: Any) -> list[dict[str, str]]:
        return collect_mention_items(raw)

    @staticmethod
    def normalize_object(value: Any) -> dict[str, str] | None:
        return normalize_mention_object(value)

    def structured_targets(
        self, message: dict[str, Any], sender_uid: str = ""
    ) -> list[dict[str, str]]:
        excluded = self.excluded_uids | {str(sender_uid or "").strip()}
        targets: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in self.collect(message.get("mentions")):
            target_uid = str(item.get("uid") or "").strip()
            if not target_uid or target_uid in excluded or target_uid in seen:
                continue
            target_name = str(item.get("name") or "usuario").strip()[:MAX_NICKNAME_LENGTH]
            if target_name == "usuario":
                getter = getattr(self.store, "get_profile", None)
                if callable(getter):
                    try:
                        profile = getter(target_uid)
                    except Exception:
                        profile = None
                    if isinstance(profile, dict):
                        target_name = str(
                            profile.get("nickname") or profile.get("displayName")
                            or profile.get("name") or target_name
                        ).strip()[:MAX_NICKNAME_LENGTH] or "usuario"
            targets.append({"uid": target_uid, "name": target_name})
            seen.add(target_uid)
            if len(targets) >= MAX_MENTION_TARGETS:
                break
        return targets

    def native_labels(self, message: dict[str, Any]) -> list[str]:
        """Names actually supplied by Anarchy, excluding arbitrary typed @text."""
        return [
            item["name"] for item in self.collect(message.get("mentions"))
            if not item.get("uid") and item.get("name") and item["name"] != "usuario"
        ]

    def _resolve_visible_mention(
        self,
        value: Any,
        sender_uid: str = "",
        *,
        allow_sender: bool = False,
        allow_cached_fallback: bool = True,
        allow_inline_uid: bool = True,
    ) -> dict[str, str] | None:
        raw = "".join(
            char for char in str(value or "")
            if unicodedata.category(char) not in {"Cf", "Cc"}
        ).strip()
        id_match = re.fullmatch(r"<@!?([A-Za-z0-9_.:-]{1,160})>", raw)
        if id_match:
            if not allow_inline_uid:
                return None
            target_uid = id_match.group(1)
            if target_uid in self.excluded_uids:
                return None
            if not allow_sender and target_uid == str(sender_uid or "").strip():
                return None
            getter = getattr(self.store, "get_profile", None)
            profile = None
            if callable(getter):
                try:
                    profile = getter(target_uid)
                except Exception:
                    profile = None
            target_name = (
                profile.get("nickname") or profile.get("displayName") or profile.get("name")
                if isinstance(profile, dict) else ""
            )
            return {"uid": target_uid, "name": str(target_name or target_uid)[:MAX_NICKNAME_LENGTH]}

        if not raw.startswith("@") or not allow_cached_fallback:
            return None
        visible = raw[1:].strip().strip(".,;:!?¡¿()[]{}")
        if not visible:
            return None
        finder = getattr(self.store, "find_user_by_normalized_nickname", None)
        if not callable(finder):
            return None
        try:
            matches = finder(visible)
        except Exception:
            return None
        unique: dict[str, dict[str, str]] = {}
        for candidate in matches or []:
            if not isinstance(candidate, dict):
                continue
            target_uid = normalize_uid(candidate.get("uid"))
            if (
                not target_uid
                or target_uid in self.excluded_uids
                or (not allow_sender and target_uid == str(sender_uid or "").strip())
            ):
                continue
            target_name = str(
                candidate.get("nickname") or candidate.get("displayName")
                or candidate.get("name") or visible
            ).strip()[:MAX_NICKNAME_LENGTH]
            unique[target_uid] = {"uid": target_uid, "name": target_name or visible[:MAX_NICKNAME_LENGTH]}
        return next(iter(unique.values())) if len(unique) == 1 else None

    def resolve_visible_mentions(
        self,
        content: Any,
        sender_uid: str = "",
        *,
        allow_sender: bool = False,
        structured_targets: list[dict[str, str]] | None = None,
        native_labels: list[str] | None = None,
        allow_cached_fallback: bool = True,
        allow_inline_uid: bool = True,
    ) -> list[dict[str, str]]:
        """Resolve @labels exactly against event UIDs or a unique allowed profile."""
        text = "".join(
            char for char in str(content or "")
            if unicodedata.category(char) not in {"Cf", "Cc"} or char.isspace()
        )
        starts: list[int] = []
        for index, char in enumerate(text):
            if char != "@":
                continue
            if index and (text[index - 1].isalnum() or text[index - 1] in {"_", "@"}):
                continue
            starts.append(index)

        structured = [
            target for target in (structured_targets or [])
            if isinstance(target, dict) and str(target.get("uid") or "").strip()
        ]
        labels_only = [
            label for label in (native_labels or []) if normalize_member_label(label)
        ]
        resolved: dict[str, dict[str, str]] = {}
        finder = getattr(self.store, "find_user_by_normalized_nickname", None)

        for position, start in enumerate(starts):
            end = starts[position + 1] if position + 1 < len(starts) else len(text)
            segment = text[start + 1:end]
            for delimiter in ("+", "|", ",", ";", "\n", "<"):
                if delimiter in segment:
                    segment = segment.split(delimiter, 1)[0]
            words = segment.split()
            # Native mention renderers may place punctuation or decorative marks
            # between the @ token and the displayed nickname.
            while words and not normalize_member_label(words[0]):
                words.pop(0)
            if not words:
                continue

            for count in range(len(words), 0, -1):
                label = " ".join(words[:count]).strip(" \t.,;:!?¡¿()[]{}")
                normalized = normalize_member_label(label)
                if not normalized:
                    continue

                if structured:
                    matches = [
                        target for target in structured
                        if normalized in {
                            normalize_member_label(target.get("name")),
                            normalize_member_label(target.get("uid")),
                        }
                        and (
                            allow_sender
                            or str(target.get("uid") or "").strip() != str(sender_uid or "").strip()
                        )
                        and str(target.get("uid") or "").strip() not in self.excluded_uids
                    ]
                    if len(matches) == 1:
                        target = matches[0]
                        resolved[str(target["uid"])] = {
                            "uid": str(target["uid"]),
                            "name": str(target.get("name") or label)[:MAX_NICKNAME_LENGTH],
                        }
                        break
                    if len(matches) > 1:
                        break
                    continue

                native_matches = [
                    native for native in labels_only
                    if normalized == normalize_member_label(native)
                ]
                native_fallback = bool(native_matches) and len(set(map(normalize_member_label, native_matches))) == 1
                target = self._resolve_visible_mention(
                    "@" + label,
                    sender_uid,
                    allow_sender=allow_sender,
                    allow_cached_fallback=allow_cached_fallback or native_fallback,
                    allow_inline_uid=allow_inline_uid,
                )
                if target:
                    resolved[target["uid"]] = target
                    break

                # If an exact label is ambiguous, never fall back to a shorter
                # prefix which could select a different member.
                if callable(finder):
                    try:
                        matches = finder(label)
                    except Exception:
                        matches = []
                    if len(matches or []) > 1:
                        break

        return list(resolved.values())[:MAX_MENTION_TARGETS]

    def resolve_recipients(
        self,
        message: dict[str, Any],
        sender_uid: str,
        *,
        content: Any | None = None,
        reply_target: dict[str, Any] | None = None,
        reply_references: list[dict[str, Any]] | None = None,
        allow_cached_fallback: bool | None = None,
        allow_native_name_fallback: bool = True,
        multiple: bool = False,
        allow_inline_uid: bool = True,
    ) -> tuple[list[dict[str, str]], str]:
        """Resolve all recipient inputs in one precedence chain."""
        structured = self.structured_targets(message, sender_uid)
        native_labels = self.native_labels(message) if allow_native_name_fallback else []
        source_text = (
            str(content) if content is not None
            else str(message.get("content") or message.get("text") or message.get("body") or "")
        )
        if allow_cached_fallback is None:
            allow_cached_fallback = "mentions" not in message

        visible = self.resolve_visible_mentions(
            source_text, sender_uid, structured_targets=structured,
            native_labels=native_labels,
            allow_cached_fallback=allow_cached_fallback,
            allow_inline_uid=allow_inline_uid,
        )
        if visible:
            if not multiple and len(visible) > 1:
                return [], "ambiguous_visible_targets"
            return (visible if multiple else visible[:1]), "visible_mention"
        if multiple and len(structured) > 1 and source_text.count("@") == len(structured):
            # Anarchy's native mention list preserves order. Retain that order
            # only for a multi-target command with one native UID per @ token.
            return structured[:MAX_MENTION_TARGETS], "ordered_structured_mentions"
        if (
            len(structured) == 1
            and source_text.count("@") == 1
            and normalize_member_label(structured[0].get("name")) == "usuario"
        ):
            # If Anarchy supplies one authoritative UID but omits the nickname,
            # the sole visible @ token can still refer to that account.
            return structured, "single_uid_without_nickname"

        if isinstance(reply_target, dict):
            target = normalize_mention_object(reply_target)
            if target and target.get("uid") and target["uid"] not in self.excluded_uids:
                if target["uid"] != str(sender_uid or "").strip():
                    return [target], "verified_reply"
                return [], "self_reply"

        for reference in reply_references or []:
            if not isinstance(reference, dict):
                continue
            target_source = next(
                (
                    reference.get(key) for key in ("author", "sender", "user", "member", "from", "participant")
                    if isinstance(reference.get(key), dict)
                ),
                reference,
            )
            target = normalize_mention_object(target_source)
            if (
                target and target.get("uid")
                and target["uid"] not in self.excluded_uids
                and target["uid"] != str(sender_uid or "").strip()
            ):
                return [target], "reply_reference"

        if "@" in source_text:
            # A visible @ that conflicts with all native identities must fail closed.
            return [], "explicit_mention_unmatched"

        if structured:
            if multiple:
                return structured[:MAX_MENTION_TARGETS], "structured_mentions"
            if len(structured) == 1:
                return structured, "single_structured_target"
            return [], "ambiguous_structured_targets"
        return [], "no_unambiguous_target"
