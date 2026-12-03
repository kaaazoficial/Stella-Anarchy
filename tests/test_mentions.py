from __future__ import annotations

from types import SimpleNamespace

from stella import mentions


def exact_store(records=()):
    def find_exact(value):
        normalized = mentions.normalize_member_label(value)
        return [
            {"uid": uid, "nickname": nickname}
            for uid, nickname in records
            if mentions.normalize_member_label(nickname) == normalized
        ]

    return SimpleNamespace(
        find_user_by_normalized_nickname=find_exact,
        get_profile=lambda _uid: None,
    )


def test_anarchy_structured_mentions_accept_uid_aliases_and_common_wrapper():
    message = {
        "mentions": {
            "items": [
                {"user": {"userId": "target-uid", "displayName": "Target"}}
            ]
        }
    }

    assert mentions.structured_targets(message) == [
        {"uid": "target-uid", "name": "Target"}
    ]


def test_anarchy_structured_mentions_use_native_uid_and_nickname_directly():
    message = {
        "mentions": [
            {"uid": "first-uid", "nickname": "First"},
            {"userId": "second-uid", "username": "Second"},
            {"id": "third-uid", "displayName": "Third"},
        ]
    }

    assert mentions.structured_targets(message) == [
        {"uid": "first-uid", "name": "First"},
        {"uid": "second-uid", "name": "Second"},
        {"uid": "third-uid", "name": "Third"},
    ]


def test_structured_mentions_exclude_sender_and_stella():
    message = {
        "mentions": [
            {"uid": "sender-uid", "nickname": "Sender"},
            {"uid": "stella-uid", "nickname": "Stella"},
            {"uid": "target-uid", "nickname": "Target"},
        ]
    }

    assert mentions.structured_targets(
        message,
        sender_uid="sender-uid",
        excluded_uids={"stella-uid"},
    ) == [{"uid": "target-uid", "name": "Target"}]


def test_zero_and_boolean_mention_uids_are_rejected():
    assert mentions.structured_targets({
        "mentions": [
            {"uid": 0, "nickname": "Nobody"},
            {"uid": False, "nickname": "Nobody"},
        ]
    }) == []


def test_structured_mention_takes_priority_over_visible_nickname():
    store = exact_store([("other-uid", "Visible Name")])
    message = {
        "mentions": [{"uid": "actual-uid", "nickname": "Different Name"}],
        "content": "!acariciar @Visible Name",
    }

    assert mentions.targets_from_message(
        message, message["content"], store, sender_uid="sender-uid"
    ) == [{"uid": "actual-uid", "name": "Different Name"}]


def test_visible_multiword_nickname_matches_one_exact_profile():
    store = exact_store([("target-uid", "Míembro Uno")])
    message = {"author": {"uid": "sender-uid"}, "mentions": []}

    assert mentions.target_from_message(
        message, "!acariciar @Miembro Uno", store, sender_uid="sender-uid"
    ) == {"uid": "target-uid", "name": "Míembro Uno"}


def test_visible_nickname_fallback_rejects_ambiguous_accounts():
    store = exact_store([
        ("target-one", "Destino"),
        ("target-two", "Ｄｅｓｔｉｎｏ"),
    ])

    assert mentions.target_from_message(
        {"mentions": []}, "!besar @Destino", store, sender_uid="sender-uid"
    ) is None


def test_visible_nickname_fallback_never_uses_partial_matches():
    store = exact_store([("target-uid", "Alpha Member")])

    assert mentions.resolve_visible_mentions(
        "@Alpha", store, sender_uid="sender-uid"
    ) == []


def test_visible_nickname_fallback_can_be_disabled_for_sensitive_commands():
    store = exact_store([("target-uid", "Destino")])

    assert mentions.targets_from_message(
        {"mentions": []},
        "!regalarpuntos @Destino 10000",
        store,
        sender_uid="sender-uid",
        allow_name_lookup=False,
    ) == []


def test_uid_only_native_mention_is_not_lost_when_name_is_missing():
    assert mentions.targets_from_message(
        {"mentions": [{"uid": "target-uid"}]},
        "!acariciar @Decorated User",
        exact_store(),
        sender_uid="sender-uid",
    ) == [{"uid": "target-uid", "name": "usuario"}]


def test_multiple_native_mentions_keep_anarchy_order_for_ship():
    message = {
        "mentions": [
            {"uid": "first-uid", "nickname": "First"},
            {"uid": "second-uid", "nickname": "Second"},
        ]
    }

    assert mentions.targets_from_message(
        message, "!ship @First + @Second", exact_store(), sender_uid="sender-uid"
    ) == [
        {"uid": "first-uid", "name": "First"},
        {"uid": "second-uid", "name": "Second"},
    ]


def test_multiple_visible_multiword_nicknames_resolve_in_text_order():
    store = exact_store([
        ("first-uid", "Jose Antonio"),
        ("second-uid", "Maria Sol"),
    ])

    assert mentions.resolve_visible_mentions(
        "!ship @Jose Antonio + @Maria Sol", store, sender_uid="sender-uid"
    ) == [
        {"uid": "first-uid", "name": "Jose Antonio"},
        {"uid": "second-uid", "name": "Maria Sol"},
    ]


def test_email_address_is_not_treated_as_an_at_mention():
    store = exact_store([("target-uid", "persona")])

    assert mentions.resolve_visible_mentions(
        "contacto persona@example.com", store, sender_uid="sender-uid"
    ) == []


def test_wrapped_uid_mention_requires_a_known_profile():
    store = SimpleNamespace(
        get_profile=lambda uid: (
            {"uid": uid, "nickname": "Known User"} if uid == "known-uid" else None
        ),
        find_user_by_normalized_nickname=lambda _label: [],
    )

    assert mentions.target_from_message(
        {"mentions": []}, "!perfil <@known-uid>", store, sender_uid="sender-uid"
    ) == {"uid": "known-uid", "name": "Known User"}

    assert mentions.target_from_message(
        {"mentions": []}, "!perfil <@unknown-uid>", store, sender_uid="sender-uid"
    ) is None


def test_bot_can_be_addressed_by_exact_visible_name_or_structured_uid():
    assert mentions.identity_mentioned(
        {"mentions": []}, "@Stella, ¿puedes ayudar?", {"stella-uid"}, {"Stella"}
    )
    assert mentions.identity_mentioned(
        {"mentions": [{"user": {"userId": "stella-uid"}}]},
        "hola", {"stella-uid"}, {"Stella"}
    )
    assert not mentions.identity_mentioned(
        {"mentions": []}, "@NotStella", {"stella-uid"}, {"Stella"}
    )


def test_reply_wrapper_message_id_is_never_author_uid():
    reference = {"replyMessage": {"id": "quoted-message-id"}}

    assert mentions.author_from_reply_objects(reference) is None
    assert mentions.reply_message_ids(reference) == ["quoted-message-id"]


def test_reply_author_uid_is_extracted_from_embedded_author_object():
    reference = {
        "replyMessage": {
            "id": "quoted-message-id",
            "author": {"userId": "target-uid", "nickname": "Target"},
        }
    }

    assert mentions.author_from_reply_objects(reference) == {
        "uid": "target-uid", "name": "Target"
    }


def test_message_read_response_returns_author_uid_not_message_id():
    record = {
        "message": {
            "id": "quoted-message-id",
            "sender": {"uid": "target-uid", "nickname": "Target"},
        }
    }

    assert mentions.author_from_message_record(record) == {
        "uid": "target-uid", "name": "Target"
    }


def test_nested_mention_user_uid_wins_over_generic_wrapper_id():
    message = {
        "mentions": [{
            "id": "mention-record-id",
            "nickname": "Wrapper",
            "user": {"uid": "actual-user-uid", "nickname": "Actual User"},
        }]
    }

    assert mentions.structured_targets(message) == [
        {"uid": "actual-user-uid", "name": "Actual User"}
    ]



def test_native_mentions_accept_scalar_uid_entries_without_treating_names_as_uids():
    store = exact_store()
    message = {"mentions": ["target-uid", 123456789, True, 0, ""]}

    assert mentions.structured_targets(
        message, store, sender_uid="sender-uid"
    ) == [
        {"uid": "target-uid", "name": "usuario"},
        {"uid": "123456789", "name": "usuario"},
    ]


def test_scalar_native_uid_is_paired_with_one_visible_mention_label():
    store = exact_store()
    message = {
        "mentions": ["target-uid"],
        "content": "!acariciar @Quimera",
    }

    assert mentions.targets_from_message(
        message, message["content"], store, sender_uid="sender-uid"
    ) == [{"uid": "target-uid", "name": "Quimera"}]


def test_scalar_native_uid_lists_preserve_order_for_multiple_visible_mentions():
    store = exact_store()
    message = {
        "mentions": ["first-uid", "second-uid"],
        "content": "!ship @Primero + @Segundo",
    }

    assert mentions.targets_from_message(
        message, message["content"], store, sender_uid="sender-uid"
    ) == [
        {"uid": "first-uid", "name": "Primero"},
        {"uid": "second-uid", "name": "Segundo"},
    ]


def test_scalar_native_mention_can_activate_stella_by_authenticated_uid():
    assert mentions.identity_mentioned(
        {"mentions": ["stella-uid"]},
        "",
        {"stella-uid"},
        set(),
    )


def test_scalar_name_values_in_native_mentions_are_not_accepted_as_account_uids():
    # Native scalar entries are UID-bearing fields, not visible nicknames.
    # A free-form name is never looked up or promoted to an identity.
    store = exact_store([("actual-uid", "Quimera")])
    message = {"mentions": ["Quimera"]}

    assert mentions.structured_targets(message, store) == [
        {"uid": "Quimera", "name": "usuario"}
    ]
    assert mentions.targets_from_message(
        message, "!acariciar @Quimera", store, sender_uid="sender-uid"
    ) == [{"uid": "Quimera", "name": "Quimera"}]


def test_bang_wrapped_uid_mention_is_supported_when_profile_is_known():
    store = SimpleNamespace(
        get_profile=lambda uid: (
            {"uid": uid, "nickname": "Known User"} if uid == "known-uid" else None
        ),
        find_user_by_normalized_nickname=lambda _label: [],
    )

    assert mentions.target_from_message(
        {"mentions": []}, "!perfil <@!known-uid>", store, sender_uid="sender-uid"
    ) == {"uid": "known-uid", "name": "Known User"}
