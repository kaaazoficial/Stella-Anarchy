"""Single UID-first mention and recipient resolver for Anarchy.

Structured account mentions take priority, exact visible profile matches form
the compatibility path, and replies resolve the quoted author's UID separately.
A message ID is only a lookup key and is never a recipient identity.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

MAX_MENTION_TARGETS = 20
MAX_MENTION_DEPTH = 3

_UID_FIELDS = ("uid", "userId", "user_id", "userID")
_MENTION_ID_FIELDS = (*_UID_FIELDS, "id")
_NAME_FIELDS = ("nickname", "username", "displayName", "display_name", "name")
_MENTION_WRAPPERS = (
    "users", "mentions", "items", "user", "member",
    "account", "participant", "data",
)
_AUTHOR_FIELDS = (
    "author", "sender", "user", "member", "from",
    "participant", "account", "replyAuthor", "reply_author",
    "replyUser", "reply_user", "replySender", "reply_sender",
    "replyToUser", "reply_to_user", "replyToAuthor", "reply_to_author",
    "quotedAuthor", "quoted_author", "quotedUser", "quoted_user",
    "parentAuthor", "parent_author", "parentUser", "parent_user",
)
_REPLY_REFERENCE_FIELDS = (
    "replyMessage", "reply_message", "replyTo", "reply_to",
    "replyToMessage", "reply_to_message", "parentMessage", "parent_message",
    "replyContext", "reply_context", "messageReply", "message_reply",
    "reference", "messageReference", "message_reference",
    "referenceMessage", "reference_message",
    "referencedMessage", "referenced_message", "quotedMessage",
    "quoted_message", "quoted", "quote", "replyInfo", "reply_info", "reply",
    "replyAuthor", "reply_author", "replyUser", "reply_user",
    "replySender", "reply_sender", "replyToUser", "reply_to_user",
    "replyToAuthor", "reply_to_author", "quotedAuthor", "quoted_author",
    "quotedUser", "quoted_user", "parentAuthor", "parent_author",
    "parentUser", "parent_user",
)
_REPLY_ID_FIELDS = (
    "replyMessageId", "reply_message_id", "replyToMessageId",
    "reply_to_message_id", "replyToId", "reply_to_id", "replyId",
    "reply_id", "parentMessageId", "parent_message_id",
    "quotedMessageId", "quoted_message_id",
    "referencedMessageId", "referenced_message_id",
)
_MESSAGE_ID_FIELDS = ("messageId", "message_id", "targetMessageId", "id")
_REPLY_NESTED_FIELDS = (
    "message", "quoted", "quotedMessage", "quoted_message",
    "replyMessage", "reply_message", "replyToMessage", "reply_to_message",
    "parentMessage", "parent_message", "replyContext", "reply_context",
    "messageReply", "message_reply", "reference", "referencedMessage",
    "referenced_message", "replyAuthor", "reply_author", "replyUser",
    "reply_user", "replySender", "reply_sender", "replyToUser",
    "reply_to_user", "replyToAuthor", "reply_to_author", "quotedAuthor",
    "quoted_author", "quotedUser", "quoted_user", "parentAuthor",
    "parent_author", "parentUser", "parent_user", "data", "result", "item",
)
_TEXT_DELIMITERS = ("+", "|", ",", ";", "\n", "<", ">")


def normalize_member_label(value: Any) -> str:
    """Normalize a display label without using fuzzy or substring matching."""
    normalized = unicodedata.normalize("NFKD", str(value or "")).casefold()
    normalized = "".join(
        char for char in normalized
        if unicodedata.category(char) not in {"Mn", "Cf", "Cc"}
    )
    return "".join(char for char in normalized if char.isalnum())


def _clean_name(value: Any, fallback: str = "usuario") -> str:
    name = "".join(
        char for char in str(value or "")
        if unicodedata.category(char) not in {"Cf", "Cc"}
    )
    name = re.sub(r"[\x00-\x1f\x7f@<>]", "", " ".join(name.split()))
    name = name.strip()[:80]
    return name or fallback


def identity_from_object(
    value: Any, *, allow_generic_id: bool = True
) -> dict[str, str] | None:
    """Read a user UID from an identity object, never from an arbitrary scalar."""
    if not isinstance(value, dict):
        return None
    fields = _MENTION_ID_FIELDS if allow_generic_id else _UID_FIELDS
    raw_uid = next(
        (
            value.get(key) for key in fields
            if value.get(key) is not None and str(value.get(key)).strip()
        ),
        None,
    )
    if isinstance(raw_uid, bool) or not isinstance(raw_uid, (str, int)):
        return None
    uid = str(raw_uid).strip()
    if (
        not uid
        or uid == "0"
        or len(uid) > 160
        or (isinstance(raw_uid, int) and raw_uid <= 0)
    ):
        return None
    raw_name = next(
        (
            value.get(key) for key in _NAME_FIELDS
            if value.get(key) is not None and str(value.get(key)).strip()
        ),
        None,
    )
    return {"uid": uid, "name": _clean_name(raw_name)}


def mention_payload_items(raw: Any) -> list[dict[str, Any]]:
    """Unwrap Anarchy mention objects with strict depth and item limits."""
    items: list[dict[str, Any]] = []
    seen: set[int] = set()

    def collect(value: Any, depth: int = 0) -> None:
        if len(items) >= MAX_MENTION_TARGETS or depth > MAX_MENTION_DEPTH:
            return
        if isinstance(value, dict):
            marker = id(value)
            if marker in seen:
                return
            seen.add(marker)
            explicit_identity = identity_from_object(value, allow_generic_id=False)
            if explicit_identity:
                items.append(value)
                return
            nested_values = [
                value.get(key) for key in _MENTION_WRAPPERS
                if isinstance(value.get(key), (dict, list))
            ]
            if nested_values:
                for nested in nested_values:
                    collect(nested, depth + 1)
                    if len(items) >= MAX_MENTION_TARGETS:
                        return
                return
            # A generic "id" is accepted only at a leaf mention object. If the
            # object wraps a user/member payload, its own id belongs to wrapper.
            if identity_from_object(value, allow_generic_id=True):
                items.append(value)
                return
        elif isinstance(value, list):
            marker = id(value)
            if marker in seen:
                return
            seen.add(marker)
            for entry in value:
                if isinstance(entry, (dict, list)):
                    collect(entry, depth + 1)
                    if len(items) >= MAX_MENTION_TARGETS:
                        return

    collect(raw)
    return items


def structured_targets(
    message: dict[str, Any],
    store: Any = None,
    *,
    sender_uid: str = "",
    excluded_uids: set[str] | None = None,
    allow_sender: bool = False,
) -> list[dict[str, str]]:
    """Return only unique UIDs explicitly supplied in Anarchy mention metadata."""
    excluded = {str(item).strip() for item in (excluded_uids or set()) if str(item).strip()}
    sender = str(sender_uid or "").strip()
    targets: list[dict[str, str]] = []
    seen: set[str] = set()
    raw = message.get("mentions") if isinstance(message, dict) else None
    for item in mention_payload_items(raw):
        target = identity_from_object(item)
        if not target:
            continue
        uid = target["uid"]
        if uid in seen or uid in excluded or (not allow_sender and uid == sender):
            continue
        if target["name"] == "usuario":
            getter = getattr(store, "get_profile", None)
            if callable(getter):
                try:
                    profile = getter(uid)
                except Exception:
                    profile = None
                if isinstance(profile, dict):
                    target["name"] = _clean_name(
                        profile.get("nickname") or profile.get("displayName")
                        or profile.get("name")
                    )
        seen.add(uid)
        targets.append(target)
    return targets[:MAX_MENTION_TARGETS]


def recipient_input_text(message: dict[str, Any], content: Any | None = None) -> str:
    """Use command arguments when they carry @; otherwise recover original event text."""
    candidates = (
        str(content or ""),
        str(message.get("_stella_original_content") or ""),
        str(message.get("content") or ""),
        str(message.get("text") or message.get("body") or ""),
    )
    ordered: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        candidate = candidate.strip()
        if candidate and candidate not in seen:
            ordered.append(candidate)
            seen.add(candidate)
    return next((item for item in ordered if "@" in item), ordered[0] if ordered else "")


def visible_mention_labels(content: Any) -> list[str]:
    """Extract bounded visible @labels; preserve spaces and decorated nicknames."""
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

    labels: list[str] = []
    for position, start in enumerate(starts[:MAX_MENTION_TARGETS]):
        end = starts[position + 1] if position + 1 < len(starts) else len(text)
        segment = text[start + 1:end]
        # Preserve the full <@UID> token so it can be checked against a real
        # profile rather than being reduced to an unverified visible label.
        wrapped_uid = re.match(r"^(!?)([A-Za-z0-9_.:-]{1,160})>", segment)
        if start > 0 and text[start - 1] == "<" and wrapped_uid:
            labels.append("<@" + wrapped_uid.group(1) + wrapped_uid.group(2) + ">")
            continue
        for delimiter in _TEXT_DELIMITERS:
            if delimiter in segment:
                segment = segment.split(delimiter, 1)[0]
        label = segment.strip(" \t\r\n.,;:!?¡¿()[]{}")
        if label:
            labels.append(label)
    return labels


def _lookup_exact_profiles(
    store: Any,
    label: str,
    *,
    sender_uid: str,
    excluded_uids: set[str],
    allow_sender: bool,
) -> tuple[dict[str, str] | None, bool]:
    """Return (unique target, ambiguous); no substring or fuzzy lookup."""
    finder = getattr(store, "find_user_by_normalized_nickname", None)
    if not callable(finder):
        return None, False
    try:
        matches = finder(label) or []
    except Exception:
        return None, False
    unique: dict[str, dict[str, str]] = {}
    for item in matches:
        if not isinstance(item, dict):
            continue
        uid = str(item.get("uid") or "").strip()
        if (
            not uid
            or uid in excluded_uids
            or (not allow_sender and uid == sender_uid)
        ):
            continue
        name = _clean_name(
            item.get("nickname") or item.get("displayName") or item.get("name"),
            fallback=label,
        )
        unique[uid] = {"uid": uid, "name": name}
    if len(unique) == 1:
        return next(iter(unique.values())), False
    return None, len(unique) > 1


def _verified_text_uid(
    label: str,
    store: Any,
    *,
    sender_uid: str,
    excluded_uids: set[str],
    allow_sender: bool,
) -> dict[str, str] | None:
    match = re.fullmatch(r"<@!?([A-Za-z0-9_.:-]{1,160})>", label.strip())
    if not match:
        return None
    uid = match.group(1)
    if uid in excluded_uids or (not allow_sender and uid == sender_uid):
        return None
    getter = getattr(store, "get_profile", None)
    if not callable(getter):
        return None
    try:
        profile = getter(uid)
    except Exception:
        return None
    if not isinstance(profile, dict):
        return None
    name = _clean_name(
        profile.get("nickname") or profile.get("displayName") or profile.get("name"),
        fallback=uid,
    )
    return {"uid": uid, "name": name}


def resolve_visible_mentions(
    content: Any,
    store: Any,
    *,
    sender_uid: str = "",
    excluded_uids: set[str] | None = None,
    structured: list[dict[str, str]] | None = None,
    allow_name_lookup: bool = True,
    allow_sender: bool = False,
) -> list[dict[str, str]]:
    """Resolve visible @labels to structured UIDs or one exact stored account."""
    sender = str(sender_uid or "").strip()
    excluded = {str(item).strip() for item in (excluded_uids or set()) if str(item).strip()}
    structured_targets = [
        item for item in (structured or [])
        if isinstance(item, dict) and str(item.get("uid") or "").strip()
    ]
    labels = visible_mention_labels(content)
    resolved: dict[str, dict[str, str]] = {}

    for label in labels:
        uid_match = _verified_text_uid(
            label, store, sender_uid=sender, excluded_uids=excluded,
            allow_sender=allow_sender,
        )
        if uid_match:
            resolved[uid_match["uid"]] = uid_match
            continue

        words = label.split()
        matched = False
        for count in range(len(words), 0, -1):
            candidate_label = " ".join(words[:count]).strip(" \t.,;:!?¡¿()[]{}")
            normalized = normalize_member_label(candidate_label)
            if not normalized:
                continue

            if structured_targets:
                matches = [
                    item for item in structured_targets
                    if normalized in {
                        normalize_member_label(item.get("name")),
                        normalize_member_label(item.get("uid")),
                    }
                    and item.get("uid") not in excluded
                    and (allow_sender or item.get("uid") != sender)
                ]
                if len(matches) == 1:
                    target = matches[0]
                    resolved[str(target["uid"])] = {
                        "uid": str(target["uid"]),
                        "name": _clean_name(target.get("name"), candidate_label),
                    }
                    matched = True
                    break
                if len(matches) > 1:
                    matched = True
                    break
                continue

            if allow_name_lookup:
                target, ambiguous = _lookup_exact_profiles(
                    store, candidate_label, sender_uid=sender,
                    excluded_uids=excluded, allow_sender=allow_sender,
                )
                if target:
                    resolved[target["uid"]] = target
                    matched = True
                    break
                if ambiguous:
                    matched = True
                    break

        # If Anarchy supplies exactly one UID but omits its label, that UID is
        # still authoritative for one explicit @ slot. Never apply this to
        # multiple visible labels or to two different structured targets.
        if (
            not matched
            and len(structured_targets) == 1
            and len(labels) == 1
            and normalize_member_label(structured_targets[0].get("name")) == "usuario"
        ):
            target = structured_targets[0]
            resolved[str(target["uid"])] = dict(target)

    # When Anarchy omits every nickname but provides one verified UID per
    # visible @ slot, preserve the platform's mention order as the mapping.
    # Do not do this for partial lists or for mismatched named identities.
    if (
        not resolved
        and len(labels) > 1
        and len(labels) == len(structured_targets)
        and all(normalize_member_label(item.get("name")) == "usuario" for item in structured_targets)
    ):
        return [dict(item) for item in structured_targets[:MAX_MENTION_TARGETS]]

    return list(resolved.values())[:MAX_MENTION_TARGETS]


def targets_from_message(
    message: dict[str, Any],
    args: Any | None,
    store: Any,
    *,
    sender_uid: str = "",
    excluded_uids: set[str] | None = None,
    allow_name_lookup: bool = True,
) -> list[dict[str, str]]:
    """Canonical Katheryne-style resolver for one or many explicit recipients."""
    source_text = recipient_input_text(message, args)
    structured = structured_targets(
        message, store, sender_uid=sender_uid,
        excluded_uids=excluded_uids,
    )
    labels = visible_mention_labels(source_text)
    visible = resolve_visible_mentions(
        source_text, store, sender_uid=sender_uid,
        excluded_uids=excluded_uids, structured=structured,
        allow_name_lookup=allow_name_lookup,
    )
    if visible:
        return visible
    if structured and not labels:
        return structured
    return []


def target_from_message(
    message: dict[str, Any],
    args: Any | None,
    store: Any,
    *,
    sender_uid: str = "",
    excluded_uids: set[str] | None = None,
    allow_name_lookup: bool = True,
) -> dict[str, str] | None:
    """Return a recipient only when the event identifies exactly one person."""
    targets = targets_from_message(
        message, args, store, sender_uid=sender_uid,
        excluded_uids=excluded_uids, allow_name_lookup=allow_name_lookup,
    )
    return targets[0] if len(targets) == 1 else None


def identity_mentioned(
    message: dict[str, Any],
    content: Any,
    identity_uids: set[str],
    identity_names: set[str],
) -> bool:
    """Detect an explicit mention of this bot from UID metadata or exact @label."""
    raw = message.get("mentions") if isinstance(message, dict) else None
    for item in mention_payload_items(raw):
        target = identity_from_object(item)
        if target and target["uid"] in identity_uids:
            return True
    normalized_names = {
        normalize_member_label(item) for item in identity_names if normalize_member_label(item)
    }
    for label in visible_mention_labels(content):
        match = re.fullmatch(r"<@!?([A-Za-z0-9_.:-]{1,160})>", label.strip())
        if match and match.group(1) in identity_uids:
            return True
        words = label.split()
        for count in range(len(words), 0, -1):
            candidate = normalize_member_label(" ".join(words[:count]))
            if candidate in normalized_names:
                return True
    return False


def reply_reference_objects(*sources: dict[str, Any]) -> list[dict[str, Any]]:
    """Unwrap reply wrappers while keeping the outer object and its author fields."""
    queue: list[dict[str, Any]] = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key in _REPLY_REFERENCE_FIELDS:
            value = source.get(key)
            if isinstance(value, dict):
                queue.append(value)

    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    while queue and len(result) < 32:
        item = queue.pop(0)
        marker = id(item)
        if marker in seen:
            continue
        seen.add(marker)
        result.append(item)
        for key in _REPLY_NESTED_FIELDS:
            child = item.get(key)
            if isinstance(child, dict):
                queue.append(child)
    return result


def reply_message_ids(*sources: dict[str, Any]) -> list[str]:
    """Extract message references for lookup; returned values are never user IDs."""
    values: list[str] = []
    scalar_reference_fields = (*_REPLY_ID_FIELDS, "reply", "replyTo", "reply_to")
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key in scalar_reference_fields:
            value = source.get(key)
            if isinstance(value, (str, int)) and not isinstance(value, bool):
                candidate = str(value).strip()
                if candidate and candidate not in values:
                    values.append(candidate)
    for reference in reply_reference_objects(*sources):
        for key in (*_REPLY_ID_FIELDS, *_MESSAGE_ID_FIELDS):
            value = reference.get(key)
            if isinstance(value, (str, int)) and not isinstance(value, bool):
                candidate = str(value).strip()
                if candidate and candidate not in values:
                    values.append(candidate)
    return values[:8]


def author_from_reply_objects(*sources: dict[str, Any]) -> dict[str, str] | None:
    """Extract UID from a quoted author; never mistake the wrapper message id for UID."""
    author_fields = {key.casefold() for key in _AUTHOR_FIELDS}
    for reference in reply_reference_objects(*sources):
        for key, value in reference.items():
            if key.casefold() not in author_fields or not isinstance(value, dict):
                continue
            target = identity_from_object(value, allow_generic_id=True)
            if target:
                return target
        # Some Anarchy payloads place an author UID directly on the wrapper.
        # Deliberately disallow a bare id here: it normally identifies the
        # referenced message, not the person who wrote it.
        target = identity_from_object(reference, allow_generic_id=False)
        if target:
            return target
    return None


def author_from_message_record(value: Any) -> dict[str, str] | None:
    """Extract an author from a GET-message response, where id fields are contextual."""
    if not isinstance(value, dict):
        return None
    queue = [value]
    seen: set[int] = set()
    while queue and len(seen) < 32:
        candidate = queue.pop(0)
        marker = id(candidate)
        if marker in seen:
            continue
        seen.add(marker)
        for key in ("author", "sender", "user", "member", "from", "participant", "account"):
            author = candidate.get(key)
            if isinstance(author, dict):
                target = identity_from_object(author, allow_generic_id=True)
                if target:
                    return target
        for key in ("message", "item", "result", "data", "payload"):
            nested = candidate.get(key)
            if isinstance(nested, dict):
                queue.append(nested)
    return None
