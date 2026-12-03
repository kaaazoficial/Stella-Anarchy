"""Small Katheryne-style mention resolver plus separate reply-author helpers.

Anarchy's structured mentions are the source of truth for recipients. Visible
@nicknames are only an exact compatibility fallback when no structured UID is
present. Reply message IDs are lookup keys, never account identities.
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
    "items", "users", "mentions", "user", "member", "account",
    "participant", "data", "targets", "recipients", "target", "recipient",
    "entities", "entity", "mentionedUsers", "mentioned_users",
    "mentionUsers", "mention_users", "mentionTargets", "mention_targets",
)
_AUTHOR_FIELDS = (
    "author", "sender", "user", "member", "from", "participant", "account",
    "replyAuthor", "reply_author", "replyUser", "reply_user",
    "replySender", "reply_sender", "replyToUser", "reply_to_user",
    "replyToAuthor", "reply_to_author", "quotedAuthor", "quoted_author",
    "quotedUser", "quoted_user", "parentAuthor", "parent_author",
    "parentUser", "parent_user",
)
_REPLY_REFERENCE_FIELDS = (
    "replyMessage", "reply_message", "replyTo", "reply_to",
    "replyToMessage", "reply_to_message", "parentMessage", "parent_message",
    "replyContext", "reply_context", "messageReply", "message_reply",
    "reference", "messageReference", "message_reference",
    "referenceMessage", "reference_message", "referencedMessage",
    "referenced_message", "quotedMessage", "quoted_message", "quoted",
    "quote", "replyInfo", "reply_info", "reply", "replyAuthor",
    "reply_author", "replyUser", "reply_user", "replySender",
    "reply_sender", "replyToUser", "reply_to_user", "replyToAuthor",
    "reply_to_author", "quotedAuthor", "quoted_author", "quotedUser",
    "quoted_user", "parentAuthor", "parent_author", "parentUser",
    "parent_user",
)
_REPLY_ID_FIELDS = (
    "replyMessageId", "reply_message_id", "replyToMessageId",
    "reply_to_message_id", "replyToId", "reply_to_id", "replyId",
    "reply_id", "parentMessageId", "parent_message_id",
    "quotedMessageId", "quoted_message_id", "referencedMessageId",
    "referenced_message_id",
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
    """Normalize a display label for exact matching, never fuzzy matching."""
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
    return name.strip()[:80] or fallback


def identity_from_object(
    value: Any, *, allow_generic_id: bool = True
) -> dict[str, str] | None:
    """Read a user UID from an account object, not an arbitrary scalar."""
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
    if not uid or uid == "0" or len(uid) > 160:
        return None
    if isinstance(raw_uid, int) and raw_uid <= 0:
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
    """Read Anarchy mention entries, unwrapping only common payload containers."""
    items: list[dict[str, Any]] = []
    seen: set[int] = set()

    def collect(value: Any, depth: int = 0) -> None:
        if len(items) >= MAX_MENTION_TARGETS or depth > MAX_MENTION_DEPTH:
            return
        # Numeric scalar UIDs are accepted in native mention arrays. Arbitrary
        # strings are not: they may be display labels, and must never become
        # account identities merely because they appear in a mentions field.
        if isinstance(value, int) and not isinstance(value, bool):
            if 0 < value and len(str(value)) <= 160:
                items.append({"uid": str(value)})
            return
        if isinstance(value, str):
            uid = value.strip()
            if uid.isdigit() and uid.strip("0") and len(uid) <= 160:
                items.append({"uid": uid})
            return
        if isinstance(value, list):
            marker = id(value)
            if marker in seen:
                return
            seen.add(marker)
            for entry in value:
                collect(entry, depth + 1)
                if len(items) >= MAX_MENTION_TARGETS:
                    break
            return
        if not isinstance(value, dict):
            return

        marker = id(value)
        if marker in seen:
            return
        seen.add(marker)

        # A real UID field wins over any wrapper ID.
        if identity_from_object(value, allow_generic_id=False):
            items.append(value)
            return

        nested = [
            value[key] for key in _MENTION_WRAPPERS
            if isinstance(value.get(key), (dict, list))
        ]
        if nested:
            for child in nested:
                collect(child, depth + 1)
                if len(items) >= MAX_MENTION_TARGETS:
                    break
            return

        # Accept "id" only on a leaf mention object.
        if identity_from_object(value):
            items.append(value)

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
    """Return Anarchy's explicit mention UIDs, preserving platform order."""
    excluded = {str(uid).strip() for uid in (excluded_uids or set()) if str(uid).strip()}
    sender = str(sender_uid or "").strip()
    targets: list[dict[str, str]] = []
    seen: set[str] = set()

    raw = message.get("mentions") if isinstance(message, dict) else None
    native_items = mention_payload_items(raw)

    # Some Anarchy webhook variants serialize native mention UIDs as opaque
    # strings instead of account objects. Numeric strings are already handled
    # above. Accept a non-numeric scalar only when the local profile store
    # independently confirms that the exact string is an account UID.
    raw_entries = raw if isinstance(raw, list) else [raw]
    getter = getattr(store, "get_profile", None)
    for entry in raw_entries[:MAX_MENTION_TARGETS]:
        if not isinstance(entry, str):
            continue
        candidate = entry.strip()
        if (
            not candidate or candidate.isdigit() or len(candidate) > 160
            or candidate in excluded or (not allow_sender and candidate == sender)
            or not callable(getter)
        ):
            continue
        try:
            profile = getter(candidate)
        except Exception:
            profile = None
        if not isinstance(profile, dict):
            continue
        verified = identity_from_object(profile, allow_generic_id=False)
        if not verified or verified["uid"] != candidate:
            continue
        native_items.append({
            "uid": candidate,
            "nickname": (
                profile.get("nickname") or profile.get("displayName")
                or profile.get("name") or "usuario"
            ),
        })

    for item in native_items:
        target = identity_from_object(item)
        if not target:
            continue
        uid = target["uid"]
        if uid in seen or uid in excluded or (not allow_sender and uid == sender):
            continue
        if target["name"] == "usuario":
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
    return targets


def recipient_input_text(message: dict[str, Any], content: Any | None = None) -> str:
    """Prefer command arguments containing @; otherwise use the original event."""
    candidates = (
        str(content or ""),
        str(message.get("_stella_original_content") or ""),
        str(message.get("content") or ""),
        str(message.get("text") or message.get("body") or ""),
    )
    seen: set[str] = set()
    for candidate in candidates:
        candidate = candidate.strip()
        if candidate and candidate not in seen:
            seen.add(candidate)
            if "@" in candidate:
                return candidate
    return next(iter(seen), "")


def visible_mention_labels(content: Any) -> list[str]:
    """Extract explicit @labels while ignoring email addresses and plain text."""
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
        wrapped_uid = re.match(r"^(!?)([A-Za-z0-9_.:-]{1,160})>", segment)
        if start > 0 and text[start - 1] == "<" and wrapped_uid:
            labels.append(f"<@{wrapped_uid.group(1)}{wrapped_uid.group(2)}>")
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
    """Return a profile only when the complete normalized nickname is unique."""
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
        if not uid or uid in excluded_uids or (not allow_sender and uid == sender_uid):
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
    """Accept a typed <@uid> only if that UID has a known profile."""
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
    """Resolve explicit @labels by UID metadata or one exact registered nickname."""
    sender = str(sender_uid or "").strip()
    excluded = {str(uid).strip() for uid in (excluded_uids or set()) if str(uid).strip()}
    native = [
        item for item in (structured or [])
        if isinstance(item, dict) and str(item.get("uid") or "").strip()
        and str(item.get("uid") or "").strip() not in excluded
        and (allow_sender or str(item.get("uid") or "").strip() != sender)
    ]
    labels = visible_mention_labels(content)
    resolved: dict[str, dict[str, str]] = {}

    for index, label in enumerate(labels):
        target = _verified_text_uid(
            label, store, sender_uid=sender, excluded_uids=excluded,
            allow_sender=allow_sender,
        )
        if target:
            resolved[target["uid"]] = target
            continue

        words = label.split()
        if native:
            normalized = normalize_member_label(label)
            matches = [
                item for item in native
                if normalized in {
                    normalize_member_label(item.get("name")),
                    normalize_member_label(item.get("uid")),
                }
            ]
            if len(matches) == 1:
                target = matches[0]
                resolved[str(target["uid"])] = {
                    "uid": str(target["uid"]),
                    "name": _clean_name(target.get("name"), label),
                }
            elif len(labels) == len(native) and all(
                normalize_member_label(item.get("name")) == "usuario" for item in native
            ):
                # Anarchy's ordered native UID list is authoritative. Pairing
                # labels is safe only when every native target lacks a name and
                # the number of labels exactly matches the number of UIDs. The
                # visible label supplies display text only; it never creates or
                # changes an account UID.
                target = native[index]
                resolved[str(target["uid"])] = {
                    "uid": str(target["uid"]),
                    "name": _clean_name(label, fallback="usuario"),
                }
            # Never redirect a structured Anarchy mention to a different cached profile.
            continue

        if not allow_name_lookup:
            continue
        for count in range(len(words), 0, -1):
            candidate = " ".join(words[:count]).strip(" \t.,;:!?¡¿()[]{}")
            if not normalize_member_label(candidate):
                continue
            target, ambiguous = _lookup_exact_profiles(
                store, candidate, sender_uid=sender,
                excluded_uids=excluded, allow_sender=allow_sender,
            )
            if target:
                resolved[target["uid"]] = target
                break
            if ambiguous:
                break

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
    """Resolve native Anarchy mentions first, then exact @nickname fallback."""
    native = structured_targets(
        message, store, sender_uid=sender_uid, excluded_uids=excluded_uids
    )
    if native:
        source_text = recipient_input_text(message, args)
        labels = visible_mention_labels(source_text)
        # When Anarchy supplies ordered numeric UIDs without display names,
        # pair them with visible labels only if the cardinality is identical.
        # This does not derive UIDs from labels; the native UID list remains the
        # sole source of account identity.
        raw_mentions = message.get("mentions")
        has_numeric_scalar_uid = isinstance(raw_mentions, list) and any(
            (
                isinstance(item, int) and not isinstance(item, bool) and item > 0
            ) or (
                isinstance(item, str)
                and item.strip().isdigit()
                and bool(item.strip().strip("0"))
            )
            for item in raw_mentions
        )
        if (
            has_numeric_scalar_uid
            and labels
            and len(labels) == len(native)
            and all(normalize_member_label(item.get("name")) == "usuario" for item in native)
        ):
            paired = resolve_visible_mentions(
                source_text,
                store,
                sender_uid=sender_uid,
                excluded_uids=excluded_uids,
                structured=native,
                allow_name_lookup=False,
            )
            if paired:
                return paired
        return native
    if not allow_name_lookup:
        return []
    return resolve_visible_mentions(
        recipient_input_text(message, args),
        store,
        sender_uid=sender_uid,
        excluded_uids=excluded_uids,
        allow_name_lookup=True,
    )


def target_from_message(
    message: dict[str, Any],
    args: Any | None,
    store: Any,
    *,
    sender_uid: str = "",
    excluded_uids: set[str] | None = None,
    allow_name_lookup: bool = True,
) -> dict[str, str] | None:
    """Return one recipient only when the event resolves to exactly one account."""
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
    """Detect this bot by structured UID or exact visible @name."""
    for item in mention_payload_items(message.get("mentions", []) if isinstance(message, dict) else []):
        target = identity_from_object(item)
        if target and target["uid"] in identity_uids:
            return True

    names = {normalize_member_label(name) for name in identity_names}
    names.discard("")
    for label in visible_mention_labels(content):
        match = re.fullmatch(r"<@!?([A-Za-z0-9_.:-]{1,160})>", label.strip())
        if match and match.group(1) in identity_uids:
            return True
        words = label.split()
        for count in range(len(words), 0, -1):
            if normalize_member_label(" ".join(words[:count])) in names:
                return True
    return False


def reply_reference_objects(*sources: dict[str, Any]) -> list[dict[str, Any]]:
    """Unwrap reply objects so an embedded quoted author can be inspected."""
    queue: list[dict[str, Any]] = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        queue.extend(
            value for key in _REPLY_REFERENCE_FIELDS
            if isinstance((value := source.get(key)), dict)
        )

    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    while queue and len(result) < 32:
        item = queue.pop(0)
        if id(item) in seen:
            continue
        seen.add(id(item))
        result.append(item)
        queue.extend(
            child for key in _REPLY_NESTED_FIELDS
            if isinstance((child := item.get(key)), dict)
        )
    return result


def reply_message_ids(*sources: dict[str, Any]) -> list[str]:
    """Extract quoted message IDs for lookup; these are never recipient UIDs."""
    values: list[str] = []
    scalar_fields = (*_REPLY_ID_FIELDS, "reply", "replyTo", "reply_to")
    for source in sources:
        if not isinstance(source, dict):
            continue
        for key in scalar_fields:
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
    """Extract the quoted author's UID, never the reply wrapper's message ID."""
    author_fields = {key.casefold() for key in _AUTHOR_FIELDS}
    for reference in reply_reference_objects(*sources):
        for key, value in reference.items():
            if key.casefold() in author_fields and isinstance(value, dict):
                target = identity_from_object(value)
                if target:
                    return target
        # A UID on the reply object is safe; its generic "id" is not.
        target = identity_from_object(reference, allow_generic_id=False)
        if target:
            return target
    return None


def author_from_message_record(value: Any) -> dict[str, str] | None:
    """Extract an author UID from the response to Anarchy's message-read API."""
    if not isinstance(value, dict):
        return None
    queue = [value]
    seen: set[int] = set()
    while queue and len(seen) < 32:
        candidate = queue.pop(0)
        if id(candidate) in seen:
            continue
        seen.add(id(candidate))
        for key in ("author", "sender", "user", "member", "from", "participant", "account"):
            author = candidate.get(key)
            if isinstance(author, dict):
                target = identity_from_object(author)
                if target:
                    return target
        queue.extend(
            nested for key in ("message", "item", "result", "data", "payload")
            if isinstance((nested := candidate.get(key)), dict)
        )
    return None
