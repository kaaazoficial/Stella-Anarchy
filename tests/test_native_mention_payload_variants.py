from __future__ import annotations

from stella import mentions


def test_native_mentions_accept_opaque_uid_strings_but_not_display_labels():
    assert mentions.mention_payload_items(["display label", "opaque-target-uid", "12345"]) == [
        {"uid": "opaque-target-uid"},
        {"uid": "12345"},
    ]
    assert mentions.structured_targets({
        "mentions": ["display label", "opaque-target-uid", "12345"],
    }) == [
        {"uid": "opaque-target-uid", "name": "usuario"},
        {"uid": "12345", "name": "usuario"},
    ]


def test_native_scalar_uid_mentions_unwrap_nested_containers():
    message = {
        "mentions": {
            "items": [
                "opaque-target-uid",
                {"user": {"uid": "second-uid", "nickname": "Second"}},
            ]
        }
    }
    assert mentions.structured_targets(message) == [
        {"uid": "opaque-target-uid", "name": "usuario"},
        {"uid": "second-uid", "name": "Second"},
    ]


def test_native_scalar_mentions_reject_zero_boolean_and_empty_values():
    assert mentions.mention_payload_items([
        "", "0", 0, False, None, "valid-uid", "12345"
    ]) == [
        {"uid": "valid-uid"},
        {"uid": "12345"},
    ]


def test_native_scalar_mentions_are_not_confused_with_reply_message_ids():
    message = {
        "mentions": ["12345"],
        "replyMessageId": "987654",
    }
    assert mentions.structured_targets(message) == [
        {"uid": "12345", "name": "usuario"},
    ]
    assert mentions.reply_message_ids(message) == ["987654"]


def test_native_scalar_uid_mention_can_activate_stella_by_uid():
    assert mentions.identity_mentioned(
        {"mentions": ["12345"]},
        "hola",
        {"12345"},
        set(),
    )


def test_native_scalar_mentions_keep_order_and_deduplicate_by_uid():
    assert mentions.structured_targets({
        "mentions": ["111", "222", "111"],
    }) == [
        {"uid": "111", "name": "usuario"},
        {"uid": "222", "name": "usuario"},
    ]


def test_native_uid_list_is_preserved_without_display_name_guessing():
    targets = mentions.structured_targets({
        "mentions": ["first-uid", "second-uid"],
    })
    assert targets == [
        {"uid": "first-uid", "name": "usuario"},
        {"uid": "second-uid", "name": "usuario"},
    ]
