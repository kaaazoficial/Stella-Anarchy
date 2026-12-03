from __future__ import annotations

from stella import mentions


def test_native_mentions_accept_numeric_scalar_uids_but_not_display_strings():
    assert mentions.mention_payload_items(["display-label", "12345"]) == [
        {"uid": "12345"},
    ]
    assert mentions.structured_targets({
        "mentions": ["display-label", "12345"],
    }) == [
        {"uid": "12345", "name": "usuario"},
    ]


def test_native_scalar_uid_mentions_unwrap_nested_containers():
    message = {
        "mentions": {
            "items": [
                "12345",
                {"user": {"uid": "second-uid", "nickname": "Second"}},
            ]
        }
    }
    assert mentions.structured_targets(message) == [
        {"uid": "12345", "name": "usuario"},
        {"uid": "second-uid", "name": "Second"},
    ]


def test_native_scalar_mentions_reject_zero_boolean_and_empty_values():
    assert mentions.mention_payload_items(["", "0", 0, False, None, "valid-uid", "12345"]) == [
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
        {"mentions": ["stella-uid"]},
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
