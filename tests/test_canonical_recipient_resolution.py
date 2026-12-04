from __future__ import annotations

from types import SimpleNamespace

from stella.bot import StellaBot


def make_bot(store=None):
    bot = object.__new__(StellaBot)
    bot.platform = SimpleNamespace(identity={"uid": "stella-bot", "botId": "stella-bot"})

    class ForbiddenStore:
        def get_profile(self, *_args):
            raise AssertionError("recipient resolution must not search profiles")

        def find_user_by_normalized_nickname(self, *_args):
            raise AssertionError("native/reply UID resolution must not perform a fallback lookup")

    bot.store = store if store is not None else ForbiddenStore()
    return bot


def test_native_mention_uid_is_the_recipient_without_profile_lookup():
    bot = make_bot()
    message = {
        "author": {"uid": "sender-uid", "nickname": "Sender"},
        "mentions": {
            "items": [{"user": {"userId": "target-uid", "displayName": "Target"}}]
        },
        "content": "!acariciar @un-texto-distinto",
    }

    assert bot._mentioned_user(message) == ("target-uid", "Target")
    assert bot._command_recipients(message) == [
        {"uid": "target-uid", "name": "Target"}
    ]


def test_reply_author_uid_is_used_when_there_is_no_native_mention():
    bot = make_bot()
    message = {
        "author": {"uid": "sender-uid", "nickname": "Sender"},
        "replyMessage": {
            "id": "quoted-message-id",
            "author": {"userId": "quoted-uid", "displayName": "Quoted"},
        },
    }

    assert bot._mentioned_user(message) == ("quoted-uid", "Quoted")


def test_anarchy_mention_uid_has_priority_when_reply_and_mention_are_both_present():
    bot = make_bot()
    message = {
        "author": {"uid": "sender-uid"},
        "mentions": [{"uid": "mentioned-uid", "nickname": "Mentioned"}],
        "replyMessage": {
            "author": {"uid": "quoted-uid", "nickname": "Quoted"},
        },
    }

    assert bot._mentioned_user(message) == ("mentioned-uid", "Mentioned")



def test_multiple_native_mentions_are_returned_in_anarchy_order():
    bot = make_bot()
    message = {
        "author": {"uid": "sender-uid"},
        "mentions": [
            {"uid": "first-uid", "nickname": "First"},
            {"uid": "second-uid", "nickname": "Second"},
        ],
    }
    assert bot._command_recipients(message) == [
        {"uid": "first-uid", "name": "First"},
        {"uid": "second-uid", "name": "Second"},
    ]
    # Single-recipient commands use the first UID in Anarchy's mention order.
    assert bot._mentioned_user(message) == ("first-uid", "First")

def test_sender_and_stella_are_never_recipient_targets():
    bot = make_bot()
    message = {
        "author": {"uid": "sender-uid"},
        "mentions": [
            {"uid": "sender-uid", "nickname": "Sender"},
            {"uid": "stella-bot", "nickname": "Stella"},
            {"uid": "target-uid", "nickname": "Target"},
        ],
    }

    assert bot._command_recipients(message) == [
        {"uid": "target-uid", "name": "Target"}
    ]


def test_visible_at_name_without_native_uid_uses_katheryne_exact_lookup_fallback():
    class ExactStore:
        def find_user_by_normalized_nickname(self, label):
            return [{"uid": "target-uid", "nickname": "Destino"}] if label == "Destino" else []

    bot = make_bot(store=ExactStore())
    message = {
        "author": {"uid": "sender-uid"},
        "mentions": [],
        "content": "!acariciar @Destino",
    }

    assert bot._mentioned_user(message) == ("target-uid", "Destino")
    assert bot._command_recipients(message) == [
        {"uid": "target-uid", "name": "Destino"}
    ]


def test_visible_at_fallback_requires_one_exact_nickname_match():
    class AmbiguousStore:
        def find_user_by_normalized_nickname(self, label):
            if label == "Destino":
                return [
                    {"uid": "first-uid", "nickname": "Destino"},
                    {"uid": "second-uid", "nickname": "Destino"},
                ]
            return []

    bot = make_bot(store=AmbiguousStore())
    assert bot._command_recipients({
        "author": {"uid": "sender-uid"},
        "mentions": [],
        "content": "!acariciar @Destino",
    }) == []


def test_visible_at_label_with_trailing_command_text_uses_longest_exact_name():
    class ExactStore:
        def find_user_by_normalized_nickname(self, label):
            return (
                [{"uid": "target-uid", "nickname": "María Sol"}]
                if label == "María Sol" else []
            )

    bot = make_bot(store=ExactStore())
    assert bot._command_recipients({
        "author": {"uid": "sender-uid"},
        "content": "!mencionar @María Sol ven aquí",
    }) == [{"uid": "target-uid", "name": "María Sol"}]


def test_ambiguous_longer_name_never_falls_back_to_a_shorter_unique_name():
    class ExactStore:
        def find_user_by_normalized_nickname(self, label):
            if label == "José Pérez":
                return [
                    {"uid": "first-uid", "nickname": "José Pérez"},
                    {"uid": "second-uid", "nickname": "José Pérez"},
                ]
            if label == "José":
                return [{"uid": "short-uid", "nickname": "José"}]
            return []

    bot = make_bot(store=ExactStore())
    assert bot._command_recipients({
        "author": {"uid": "sender-uid"},
        "content": "!mencionar @José Pérez ven",
    }) == []


def test_visible_multiword_at_label_resolves_the_full_exact_nickname():
    class ExactStore:
        def find_user_by_normalized_nickname(self, label):
            return (
                [{"uid": "target-uid", "nickname": "José Pérez"}]
                if label == "José Pérez" else []
            )

    bot = make_bot(store=ExactStore())
    message = {
        "author": {"uid": "sender-uid"},
        "mentions": ["José Pérez"],
        "content": "!acariciar @José Pérez",
    }

    assert bot._mentioned_user(message) == ("target-uid", "José Pérez")


def test_multiple_typed_at_labels_keep_order_and_resolve_to_uids():
    class ExactStore:
        def find_user_by_normalized_nickname(self, label):
            return {
                "Alpha": [{"uid": "first-uid", "nickname": "Alpha"}],
                "Beta": [{"uid": "second-uid", "nickname": "Beta"}],
            }.get(label, [])

    bot = make_bot(store=ExactStore())
    assert bot._command_recipients({
        "author": {"uid": "sender-uid"},
        "content": "!ship @Alpha + @Beta",
    }) == [
        {"uid": "first-uid", "name": "Alpha"},
        {"uid": "second-uid", "name": "Beta"},
    ]


def test_social_command_prefers_exact_at_fallback_and_skips_reply_lookup():
    import asyncio

    class ExactStore:
        def find_user_by_normalized_nickname(self, label):
            return [{"uid": "typed-target-uid", "nickname": "Destino"}] if label == "Destino" else []

    bot = make_bot(store=ExactStore())
    bot.settings = SimpleNamespace(command_prefix="!", sinner_uid="owner")
    captured = []

    async def forbidden_reply_lookup(*_args):
        raise AssertionError("an explicit @label must be resolved before reply fallback")

    async def capture_social_action(room_id, sender_uid, sender_name, args, message):
        captured.append(bot._mentioned_user(message))

    bot._resolve_reply_target = forbidden_reply_lookup
    bot._social_action = capture_social_action
    message = {
        "content": "!acariciar @Destino",
        "replyMessageId": "quoted-message-id",
        "author": {"uid": "sender-uid", "nickname": "Sender"},
    }

    asyncio.run(bot._command("room", "sender-uid", "Sender", "acariciar @Destino", message))
    assert captured == [("typed-target-uid", "Destino")]


def test_unresolved_or_ambiguous_typed_at_preserves_verified_reply_uid():
    class AmbiguousStore:
        def find_user_by_normalized_nickname(self, label):
            return [
                {"uid": "first-uid", "nickname": "Destino"},
                {"uid": "second-uid", "nickname": "Destino"},
            ] if label == "Destino" else []

    bot = make_bot(store=AmbiguousStore())
    message = {
        "author": {"uid": "sender-uid"},
        "content": "!acariciar @Destino",
        "replyMessage": {"author": {"uid": "reply-uid", "nickname": "Reply"}},
    }

    assert bot._command_recipients(message) == [
        {"uid": "reply-uid", "name": "Reply"}
    ]


def test_reply_message_id_alone_is_not_a_user_uid():
    bot = make_bot()
    message = {
        "author": {"uid": "sender-uid"},
        "replyMessageId": "quoted-message-id",
    }

    assert bot._mentioned_user(message) is None
    assert bot._command_recipients(message) == []



def test_command_prefers_native_uid_and_skips_reply_lookup():
    bot = make_bot()
    bot.settings = SimpleNamespace(command_prefix="!", sinner_uid="owner")
    captured = []

    async def forbidden_reply_lookup(*_args):
        raise AssertionError("valid Anarchy mention must skip reply lookup")

    async def capture_social_action(room_id, sender_uid, sender_name, args, message):
        captured.append(bot._mentioned_user(message))

    bot._resolve_reply_target = forbidden_reply_lookup
    bot._social_action = capture_social_action
    message = {
        "replyMessageId": "quoted-message-id",
        "mentions": [{"uid": "mentioned-uid", "nickname": "Mentioned"}],
    }

    import asyncio
    asyncio.run(bot._command(
        "room", "sender-uid", "Sender", "acariciar @Mentioned", message
    ))
    assert captured == [("mentioned-uid", "Mentioned")]


def test_reply_target_cannot_be_the_sender_or_stella():
    bot = make_bot()
    sender_reply = {
        "author": {"uid": "sender-uid"},
        "_stella_reply_target": {"uid": "sender-uid", "name": "Sender"},
    }
    stella_reply = {
        "author": {"uid": "sender-uid"},
        "_stella_reply_target": {"uid": "stella-bot", "name": "Stella"},
    }

    assert bot._mentioned_user(sender_reply) is None
    assert bot._mentioned_user(stella_reply) is None


def test_native_opaque_string_uid_beats_a_different_visible_at_label():
    bot = make_bot()
    message = {
        "author": {"uid": "sender-uid"},
        "content": "!acariciar @VisibleName",
        "mentions": ["opaque-target-uid"],
    }
    assert bot._mentioned_user(message) == ("opaque-target-uid", "VisibleName")


def test_author_display_name_is_safe_but_raw_name_remains_available_for_storage():
    raw_name = f"Name{chr(96)}*_[C]{chr(10)}Other"
    message = {
        "author": {"uid": "sender-uid", "nickname": raw_name},
    }
    assert StellaBot._author(message) == ("sender-uid", "Nameˋ＊＿［C］ Other")
    assert StellaBot._author_raw(message) == ("sender-uid", raw_name)


def test_new_social_actions_use_the_shared_native_mention_uid_resolver():
    import asyncio

    bot = make_bot()
    bot.settings = SimpleNamespace(command_prefix="!", sinner_uid="owner-uid")
    captured = []

    async def forbidden_reply_lookup(*_args):
        raise AssertionError("native Anarchy mentions must skip reply lookup")

    async def capture_social_action(room_id, sender_uid, sender_name, args, message):
        captured.append((
            message["_stella_social_action"],
            bot._mentioned_user(message),
        ))

    bot._resolve_reply_target = forbidden_reply_lookup
    bot._social_action = capture_social_action

    async def scenario():
        for command, canonical in (
            ("lamer", "lamer"),
            ("nalgada", "nalgada"),
            ("nalguear", "nalgada"),
        ):
            message = {
                "author": {"uid": "sender-uid"},
                "mentions": [{"uid": "target-uid", "nickname": "Target"}],
                "replyMessageId": "quoted-message-id",
            }
            await bot._command(
                "room", "sender-uid", "Sender", f"{command} @Target", message
            )

    asyncio.run(scenario())
    assert captured == [
        ("lamer", ("target-uid", "Target")),
        ("nalgada", ("target-uid", "Target")),
        ("nalgada", ("target-uid", "Target")),
    ]


def test_new_social_actions_use_the_shared_reply_author_uid_resolver():
    import asyncio

    bot = make_bot()
    bot.settings = SimpleNamespace(command_prefix="!", sinner_uid="owner-uid")
    captured = []

    async def resolve_reply_target(*_args):
        return {"uid": "reply-target-uid", "name": "ReplyTarget"}

    async def capture_social_action(room_id, sender_uid, sender_name, args, message):
        captured.append((
            message["_stella_social_action"],
            bot._mentioned_user(message),
        ))

    bot._resolve_reply_target = resolve_reply_target
    bot._social_action = capture_social_action

    async def scenario():
        for command, canonical in (
            ("lamer", "lamer"),
            ("nalgada", "nalgada"),
            ("nalguear", "nalgada"),
        ):
            message = {"replyMessageId": "quoted-message-id"}
            await bot._command(
                "room", "sender-uid", "Sender", command, message
            )

    asyncio.run(scenario())
    assert captured == [
        ("lamer", ("reply-target-uid", "ReplyTarget")),
        ("nalgada", ("reply-target-uid", "ReplyTarget")),
        ("nalgada", ("reply-target-uid", "ReplyTarget")),
    ]
