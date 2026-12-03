from __future__ import annotations

from stella import mentions


def test_native_mentions_accept_scalar_string_and_numeric_uids():
    assert mentions.mention_payload_items(["uid-a", 12345]) == [
        {"uid": "uid-a"},
        {"uid": "12345"},
    ]
    assert mentions.structured_targets({
        "mentions": ["uid-a", 12345],
    }) == [
        {"uid": "uid-a", "name": "usuario"},
        {"uid": "12345", "name": "usuario"},
    ]


def test_native_scalar_uid_mentions_unwrap_nested_containers():
    message = {
        "mentions": {
            "items": [
                "first-uid",
                {"user": {"uid": "second-uid", "nickname": "Second"}},
            ]
        }
    }
    assert mentions.structured_targets(message) == [
        {"uid": "first-uid", "name": "usuario"},
        {"uid": "second-uid", "name": "Second"},
    ]


def test_native_scalar_mentions_reject_zero_boolean_and_empty_values():
    assert mentions.mention_payload_items(["", "0", 0, False, None, "valid-uid"]) == [
        {"uid": "valid-uid"},
    ]


def test_native_scalar_mentions_are_not_confused_with_reply_message_ids():
    message = {
        "mentions": ["target-uid"],
        "replyMessageId": "987654",
    }
    assert mentions.structured_targets(message) == [
        {"uid": "target-uid", "name": "usuario"},
    ]
    assert mentions.reply_message_ids(message) == ["987654"]


def test_native_scalar_uid_mention_can_activate_stella_by_uid():
    assert mentions.identity_mentioned(
        {"mentions": ["stella-uid"]},
        "hola",
        {"stella-uid"},
        set(),
    )


def test_native_scalar_mentions_keep_order_and_deduplicate_by_uid():
    assert mentions.structured_targets({
        "mentions": ["first-uid", "second-uid", "first-uid"],
    }) == [
        {"uid": "first-uid", "name": "usuario"},
        {"uid": "second-uid", "name": "usuario"},
    ]


def test_native_uid_list_can_pair_with_same_count_of_visible_labels():
    targets = mentions.resolve_visible_mentions(
        "!ship @Primera + @Segunda",
        store=None,
        structured=[
            {"uid": "first-uid", "name": "usuario"},
            {"uid": "second-uid", "name": "usuario"},
        ],
    )
    assert targets == [
        {"uid": "first-uid", "name": "Primera"},
        {"uid": "second-uid", "name": "Segunda"},
    ]


def test_native_uid_list_does_not_pair_when_visible_target_count_differs():
    targets = mentions.resolve_visible_mentions(
        "!acariciar @Primera + @Otra",
        store=None,
        structured=[{"uid": "first-uid", "name": "usuario"}],
    )
    assert targets == []
