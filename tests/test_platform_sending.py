import asyncio

from stella.platform import AnarchyClient
from stella.anarchy_api import AnarchyCommunityAPI


def _client_with_responses(responses):
    client = object.__new__(AnarchyClient)
    client._message_send_lock = asyncio.Lock()
    client._last_message_send_at = 0.0
    client._message_min_interval = 1.0
    client._message_max_attempts = 5
    client._message_rate_limit_attempts = 3
    client._message_failure_cooldown = 10.0
    client._message_thread_min_interval = 2.05
    client._message_last_sent_by_thread = {}
    client._message_backoff_until = 0.0
    calls = []
    idempotency_keys = []

    async def request(method, path, *, json_body=None, idempotency_key=None):
        calls.append((method, path, json_body))
        idempotency_keys.append(idempotency_key)
        return responses.pop(0)

    client.request = request
    client._test_idempotency_keys = idempotency_keys
    client._remember_sent_message = lambda *args: None
    return client, calls


def test_send_message_retries_http_429_and_then_succeeds(monkeypatch):
    async def scenario():
        sleeps = []

        async def fake_sleep(delay):
            sleeps.append(delay)

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": False, "status": 429, "retry_after": "2", "data": {}},
            {"ok": True, "status": 200, "data": {}},
        ])
        result = await client.send_message("room", "page 4")

        assert result is True
        assert len(calls) == 2
        assert any(delay >= 2 for delay in sleeps)
        assert calls[0][2] == {"content": "page 4"}

    asyncio.run(scenario())


def test_send_message_stops_after_bounded_rate_limit_retries(monkeypatch):
    async def scenario():
        sleeps = []

        async def fake_sleep(delay):
            sleeps.append(delay)

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": False, "status": 429, "retry_after": None, "data": {}}
            for _ in range(3)
        ])
        result = await client.send_message("room", "page 6")

        assert result is False
        assert len(calls) == 3
        assert len(sleeps) >= 2
        assert 2.0 in sleeps and 4.0 in sleeps

    asyncio.run(scenario())





def test_send_message_retries_transient_server_failure_with_same_idempotency_key(monkeypatch):
    async def scenario():
        sleeps = []

        async def fake_sleep(delay):
            sleeps.append(delay)

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {
                "ok": False, "status": 500, "error_code": "internal",
                "anarchy_status_code": 500, "data": {},
            },
            {"ok": True, "status": 200, "data": {"message": {"messageId": "90211"}}},
        ])

        result = await client.send_message("48213", "Respuesta de prueba")

        assert result is True
        assert len(calls) == 2
        assert calls[0][1] == "/threads/48213/messages"
        assert calls[0][2] == calls[1][2]
        keys = client._test_idempotency_keys
        assert len(keys) == 2
        assert keys[0] == keys[1]
        assert isinstance(keys[0], str) and len(keys[0]) == 48
        assert sleeps and 0 < sleeps[0] <= 1

    asyncio.run(scenario())



def test_send_message_retries_five_transient_server_failures_with_one_idempotency_key(monkeypatch):
    async def scenario():
        sleeps = []

        async def fake_sleep(delay):
            sleeps.append(delay)

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        failures = [
            {
                "ok": False,
                "status": 500,
                "error_code": "internal",
                "anarchy_status_code": 500,
                "anarchy_timestamp": "2026-12-15T22:44:15.929Z",
                "anarchy_duration": "4",
                "data": {},
            }
            for _ in range(4)
        ]
        client, calls = _client_with_responses(
            failures + [{"ok": True, "status": 200, "data": {}}]
        )

        assert await client.send_message("48213", "Respuesta recuperada") is True
        assert len(calls) == 5
        assert len(client._test_idempotency_keys) == 5
        assert len(set(client._test_idempotency_keys)) == 1
        assert all(call[2] == {"content": "Respuesta recuperada"} for call in calls)
        assert any(delay >= 4.0 for delay in sleeps)
        assert any(delay >= 8.0 for delay in sleeps)

    asyncio.run(scenario())



def test_send_message_applies_global_cooldown_after_exhausted_server_errors(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {
                "ok": False,
                "status": 500,
                "error_code": "internal",
                "anarchy_status_code": 500,
                "data": {},
            }
            for _ in range(5)
        ])

        assert await client.send_message("48213", "No perder la respuesta") is False
        assert len(calls) == 5
        assert len(set(client._test_idempotency_keys)) == 1
        assert client._message_backoff_until > __import__("time").monotonic()

    asyncio.run(scenario())


def test_send_message_keeps_rate_limit_retry_budget_at_three(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": False, "status": 429, "retry_after": None, "data": {}}
            for _ in range(5)
        ])

        assert await client.send_message("48213", "Rate limited") is False
        assert len(calls) == 3

    asyncio.run(scenario())


def test_send_message_retries_transport_failure_with_same_idempotency_key(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": False, "status": 502, "error_code": "transport_error", "data": {}},
            {"ok": True, "status": 200, "data": {}},
        ])

        result = await client.send_message("48213", "Respuesta de prueba")

        assert result is True
        assert len(calls) == 2
        assert client._test_idempotency_keys[0] == client._test_idempotency_keys[1]

    asyncio.run(scenario())


def test_send_message_does_not_retry_non_rate_limited_client_errors(monkeypatch):
    async def scenario():
        client, calls = _client_with_responses([
            {"ok": False, "status": 400, "error_code": "invalid_request", "data": {}},
            {"ok": True, "status": 200, "data": {}},
        ])

        result = await client.send_message("48213", "Respuesta de prueba")

        assert result is False
        assert len(calls) == 1

    asyncio.run(scenario())


def test_anarchy_error_envelope_preserves_safe_status_code_and_field():
    from stella.platform import _extract_error_metadata

    metadata = _extract_error_metadata(
        {
            "anarchy:statuscode": 3212,
            "anarchy:error": "invalid_content",
            "anarchy:field": "content",
            "anarchy:message": "Private response text is intentionally not logged",
        },
        {},
    )

    assert metadata == {
        "error_code": "invalid_content",
        "error_fields": ["content"],
        "anarchy_status_code": 3212,
    }



def test_anarchy_error_metadata_preserves_provider_timestamp_and_duration():
    from stella.platform import _extract_error_metadata

    metadata = _extract_error_metadata(
        {
            "anarchy:statuscode": 500,
            "anarchy:error": "internal",
            "anarchy:timestamp": "2026-12-15T22:44:15.929Z",
            "anarchy:duration": "4",
            "anarchy:message": "Free-form provider text is never persisted",
        },
        {},
    )

    assert metadata == {
        "error_code": "internal",
        "anarchy_status_code": 500,
        "anarchy_timestamp": "2026-12-15T22:44:15.929Z",
        "anarchy_duration": "4",
    }


def test_send_message_includes_valid_anarchy_buttons_and_returns_message_id(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": True, "status": 200, "data": {"message": {"messageId": "90211"}}},
        ])
        result = await client.send_message(
            "room", "Selecciona una pista",
            buttons=[{"id": "play_1", "label": "▶ 1. Instrumental"}],
            return_message_id=True,
        )
        assert result == "90211"
        assert calls[0][2]["buttons"] == [{"id": "play_1", "label": "▶ 1. Instrumental"}]

    asyncio.run(scenario())


def test_send_message_rejects_more_than_five_or_invalid_buttons():
    async def scenario():
        client, calls = _client_with_responses([])
        too_many = [{"id": f"p{i}", "label": f"Pista {i}"} for i in range(6)]
        invalid_id = [{"id": "bad id", "label": "Pista"}]
        assert await client.send_message("room", "menu", buttons=too_many) is False
        assert await client.send_message("room", "menu", buttons=invalid_id) is False
        assert calls == []

    asyncio.run(scenario())


def test_edit_message_removes_buttons_using_documented_patch_route():
    async def scenario():
        client = object.__new__(AnarchyClient)
        calls = []

        async def request(method, path, *, json_body=None, idempotency_key=None):
            calls.append((method, path, json_body))
            return {"ok": True, "status": 200, "data": {}}

        client.request = request
        assert await client.edit_message("room", "90211", remove_buttons=True)
        assert calls == [(
            "PATCH",
            "/threads/room/messages/90211",
            {"removeButtons": True},
        )]

    asyncio.run(scenario())


def test_send_message_converts_escaped_newlines_before_posting(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": True, "status": 200, "data": {}},
        ])

        result = await client.send_message(
            "room",
            r"Primera línea\\nSegunda línea\\r\\nTercera línea",
        )

        assert result is True
        assert calls[0][2]["content"] == "Primera línea\nSegunda línea\nTercera línea"
        assert r"\\n" not in calls[0][2]["content"]

    asyncio.run(scenario())



def test_retry_after_accepts_http_date_and_respects_long_server_wait():
    from datetime import datetime, timezone, timedelta
    from email.utils import format_datetime

    future = datetime.now(timezone.utc) + timedelta(seconds=75)
    value = format_datetime(future, usegmt=True)
    delay = AnarchyClient._retry_after_seconds(value, 2.0)
    assert 70 <= delay <= 76
    assert AnarchyClient._retry_after_seconds("240", 2.0) == 240
    assert AnarchyClient._retry_after_seconds("999", 2.0) == 300



def test_rate_limit_cooldown_is_shared_with_following_messages(monkeypatch):
    async def scenario():
        sleeps = []
        async def fake_sleep(delay):
            sleeps.append(delay)
        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": False, "status": 429, "retry_after": "2", "data": {}}
            for _ in range(3)
        ])
        assert await client.send_message("room", "first") is False
        assert len(calls) == 3
        cooldown = client._message_backoff_until
        assert cooldown > 0
        # A second send must respect the server cooldown even after the first
        # send exhausted its retry budget.
        client.request = _request_success = async_success
        assert await client.send_message("room", "second") is True
        assert any(delay >= 1.9 for delay in sleeps)

    async def async_success(method, path, *, json_body=None, idempotency_key=None):
        return {"ok": True, "status": 200, "data": {}}

    asyncio.run(scenario())



def test_send_message_uses_only_documented_anarchy_body_fields(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": True, "status": 200, "data": {}},
        ])
        sent = await client.send_message(
            "room", "@Persona mira esto", reply_id="90210",
            buttons=[{"id": "ok", "label": "OK"}],
        )
        assert sent is True
        assert calls[0][2] == {
            "content": "@Persona mira esto",
            "replyMessageId": "90210",
            "buttons": [{"id": "ok", "label": "OK"}],
        }
        assert calls[0][1] == "/threads/room/messages"

    asyncio.run(scenario())



def test_get_message_uses_documented_anarchy_read_route(monkeypatch):
    async def scenario():
        client = AnarchyClient("https://api.anarchyapps.org/bot-api/v1", "test-token")
        calls = []

        async def fake_request(method, path, *, json_body=None, idempotency_key=None):
            calls.append((method, path, json_body))
            return {
                "ok": True,
                "status": 200,
                "data": {
                    "message": {
                        "messageId": "90210",
                        "content": "hola",
                        "author": {"uid": "target-uid", "nickname": "Persona X"},
                        "own": False,
                    }
                },
            }

        client.request = fake_request
        message = await client.get_message("48213", "90210")
        assert message["author"]["uid"] == "target-uid"
        assert calls == [("GET", "/threads/48213/messages/90210", None)]
        await client.close()

    asyncio.run(scenario())




def test_get_message_accepts_sender_user_and_member_author_envelopes():
    async def scenario():
        for field in ("sender", "user", "member"):
            client = AnarchyClient("https://api.anarchyapps.org/bot-api/v1", "test-token")

            async def fake_request(method, path, *, json_body=None, idempotency_key=None):
                return {
                    "ok": True,
                    "status": 200,
                    "data": {
                        "messageId": "90210",
                        "type": "sticker",
                        field: {"userId": "target-uid", "nickname": "Persona X"},
                    },
                }

            client.request = fake_request
            message = await client.get_message("48213", "90210")
            assert message is not None
            assert message[field]["userId"] == "target-uid"
            await client.close()

    asyncio.run(scenario())


def test_get_message_unwraps_data_envelope_with_sender_metadata():
    async def scenario():
        client = AnarchyClient("https://api.anarchyapps.org/bot-api/v1", "test-token")

        async def fake_request(method, path, *, json_body=None, idempotency_key=None):
            return {
                "ok": True,
                "status": 200,
                "data": {
                    "data": {
                        "messageId": "90210",
                        "text": "",
                        "sender": {"uid": "target-uid", "nickname": "Persona X"},
                    }
                },
            }

        client.request = fake_request
        message = await client.get_message("48213", "90210")
        assert message is not None
        assert message["sender"]["uid"] == "target-uid"
        await client.close()

    asyncio.run(scenario())


def test_get_message_rejects_non_numeric_message_ids_without_api_call():
    async def scenario():
        client = AnarchyClient("https://api.anarchyapps.org/bot-api/v1", "test-token")
        calls = []

        async def fake_request(*args, **kwargs):
            calls.append((args, kwargs))
            return {"ok": False, "status": 404, "data": {}}

        client.request = fake_request
        assert await client.get_message("48213", "../other") is None
        assert calls == []
        await client.close()

    asyncio.run(scenario())


def test_successful_outgoing_message_is_archived_with_reply_and_author(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": True, "status": 200, "data": {"message": {"messageId": "out-123"}}},
        ])
        client.identity = {"uid": "stella-uid", "name": "Stella"}
        recorded = []

        class Archive:
            async def record_event(self, room_id, event_type, **fields):
                recorded.append((room_id, event_type, fields))
                return True

        client.room_archive = Archive()

        sent = await client.send_message("room-191", "Respuesta de Stella", reply_id="122")

        assert sent is True
        assert len(recorded) == 1
        room_id, event_type, fields = recorded[0]
        assert room_id == "room-191"
        assert event_type == "chat.message.out"
        assert fields["actor_uid"] == "stella-uid"
        assert fields["actor_name"] == "Stella"
        assert fields["message_id"] == "out-123"
        assert fields["reply_to_message_id"] == "122"
        assert fields["content"] == "Respuesta de Stella"

    asyncio.run(scenario())


def test_split_message_content_preserves_all_text_and_respects_limit():
    from stella.platform import split_message_content, MAX_MESSAGE_CHARS

    original = ("Párrafo con contenido importante.\\n" * 180) + ("x" * 2400)
    chunks = split_message_content(original)

    assert len(chunks) > 1
    assert all(0 < len(chunk) <= MAX_MESSAGE_CHARS <= 2000 for chunk in chunks)
    from stella.text import normalize_message_text
    assert "".join(chunks) == normalize_message_text(original)


def test_send_message_splits_long_text_in_order_and_replies_only_on_first_chunk(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        content = ("Primera parte con información.\\n" * 180) + ("final" * 500)
        from stella.platform import split_message_content
        expected = split_message_content(content)
        responses = [
            {"ok": True, "status": 200, "data": {"message": {"messageId": f"out-{i}"}}}
            for i in range(len(expected))
        ]
        client, calls = _client_with_responses(responses)

        result = await client.send_message("room", content, reply_id="1")

        assert result is True
        assert [call[2]["content"] for call in calls] == expected
        assert all(len(call[2]["content"]) <= 2000 for call in calls)
        assert calls[0][2]["replyMessageId"] == "1"
        assert all("replyMessageId" not in call[2] for call in calls[1:])

    asyncio.run(scenario())


def test_send_message_returns_last_chunk_id_and_attaches_buttons_to_final_chunk(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        from stella.platform import split_message_content
        chunks = split_message_content("texto " * 800)
        responses = [
            {"ok": True, "status": 200, "data": {"message": {"messageId": f"id-{i}"}}}
            for i in range(len(chunks))
        ]
        client, calls = _client_with_responses(responses)

        result = await client.send_message(
            "room", "texto " * 800,
            buttons=[{"id": "continue", "label": "Continuar"}],
            return_message_id=True,
        )

        assert result == f"id-{len(chunks) - 1}"
        assert all("buttons" not in call[2] for call in calls[:-1])
        assert calls[-1][2]["buttons"] == [{"id": "continue", "label": "Continuar"}]

    asyncio.run(scenario())


def test_send_message_stops_remaining_chunks_after_non_rate_limit_failure(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": True, "status": 200, "data": {}},
            {"ok": False, "status": 400, "data": {}},
            {"ok": True, "status": 200, "data": {}},
        ])

        result = await client.send_message("room", "z" * 5000)

        assert result is False
        assert len(calls) == 2

    asyncio.run(scenario())

def test_error_metadata_extracts_safe_code_fields_and_request_id():
    from stella.platform import _extract_error_metadata

    metadata = _extract_error_metadata(
        {
            "error": {
                "code": "invalid_payload",
                "field": "buttons",
                "message": "Rejected private message text",
            }
        },
        {"x-request-id": "req-abc123"},
    )

    assert metadata == {
        "error_code": "invalid_payload",
        "error_fields": ["buttons"],
        "request_id": "req-abc123",
    }
    assert "message" not in metadata


def test_error_metadata_ignores_untrusted_values_and_unsafe_headers():
    from stella.platform import _extract_error_metadata

    metadata = _extract_error_metadata(
        {
            "error": {
                "code": "invalid payload with spaces",
                "field": "Authorization: Bearer secret",
            }
        },
        {"x-request-id": "req id with spaces"},
    )

    assert metadata == {}


def test_send_message_logs_api_diagnostics_without_chat_content(monkeypatch, caplog):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {
                "ok": False,
                "status": 400,
                "data": {"error": {"code": "invalid_payload", "field": "buttons"}},
                "error_code": "invalid_payload",
                "error_fields": ["buttons"],
                "request_id": "req-400-abc",
            },
        ])
        private_content = "CHAT-CONTENT-MUST-NOT-ENTER-LOGS"
        result = await client.send_message("room", private_content)

        assert result is False
        assert len(calls) == 1

    import logging
    with caplog.at_level(logging.ERROR, logger="stella.platform"):
        asyncio.run(scenario())

    assert "invalid_payload" in caplog.text
    assert "buttons" in caplog.text
    assert "req-400-abc" in caplog.text
    assert "CHAT-CONTENT-MUST-NOT-ENTER-LOGS" not in caplog.text

def test_send_message_drops_non_numeric_reply_id_without_rejecting_message(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": True, "status": 200, "data": {"message": {"messageId": "out-1"}}},
        ])

        result = await client.send_message("room", "Respuesta válida", reply_id="opaque-id")

        assert result is True
        assert calls[0][2] == {"content": "Respuesta válida"}

    asyncio.run(scenario())


def test_send_message_keeps_numeric_reply_id(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": True, "status": 200, "data": {}},
        ])

        result = await client.send_message("room", "Respuesta", reply_id=90210)

        assert result is True
        assert calls[0][2] == {"content": "Respuesta", "replyMessageId": "90210"}

    asyncio.run(scenario())


def test_send_message_refuses_empty_content_without_calling_anarchy():
    async def scenario():
        client, calls = _client_with_responses([])
        assert await client.send_message("room", "   ") is False
        assert calls == []

    asyncio.run(scenario())


def test_send_message_retries_invalid_reply_reference_without_reply_link(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": False, "status": 400, "error_code": "invalid_content", "data": {}},
            {"ok": True, "status": 200, "data": {}},
        ])

        result = await client.send_message("room", "Mismo contenido", reply_id="90210")

        assert result is True
        assert calls == [
            ("POST", "/threads/room/messages",
             {"content": "Mismo contenido", "replyMessageId": "90210"}),
            ("POST", "/threads/room/messages", {"content": "Mismo contenido"}),
        ]

    asyncio.run(scenario())


def test_send_message_does_not_retry_other_http_400_errors(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": False, "status": 400, "error_code": "invalid_room", "data": {}},
        ])

        result = await client.send_message("room", "Contenido", reply_id="90210")

        assert result is False
        assert len(calls) == 1
        assert calls[0][2] == {
            "content": "Contenido", "replyMessageId": "90210"
        }

    asyncio.run(scenario())


def test_get_message_result_distinguishes_http_error_from_missing_author():
    async def scenario():
        client = AnarchyClient("https://api.anarchyapps.org/bot-api/v1", "test-token")
        responses = [
            {"ok": False, "status": 403, "error_code": "forbidden", "data": {"error": "hidden"}},
            {"ok": True, "status": 200, "data": {"message": {"messageId": "90210", "content": "private text"}}},
            {"ok": True, "status": 200, "data": {"message": {"sender": {"uid": "target-uid"}}}},
            {"ok": True, "status": 200, "data": {"message": {"account": {"uid": "account-author-uid"}}}},
        ]

        async def fake_request(method, path, *, json_body=None, idempotency_key=None):
            return responses.pop(0)

        client.request = fake_request
        forbidden = await client.get_message_result("room", "90210")
        missing = await client.get_message_result("room", "90210")
        found = await client.get_message_result("room", "90210")
        account_found = await client.get_message_result("room", "90210")

        assert forbidden["reason"] == "http_error"
        assert forbidden["status"] == 403
        assert forbidden["error_code"] == "forbidden"
        assert missing["reason"] == "author_missing"
        assert "content" in missing["response_keys"]
        assert "private text" not in str(missing)
        assert found["reason"] == "author_found"
        assert found["author_field"] == "sender"
        assert found["message"]["sender"]["uid"] == "target-uid"
        assert account_found["reason"] == "author_found"
        assert account_found["author_field"] == "account"
        assert account_found["message"]["account"]["uid"] == "account-author-uid"
        await client.close()

    asyncio.run(scenario())


def test_send_diagnostics_compare_payload_shape_without_logging_private_content(monkeypatch, caplog):
    import json
    import logging

    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {
                "ok": False, "status": 400, "error_code": "invalid_content",
                "data": {"error": "private provider response"},
                "error_fields": ["content"], "request_id": "req-rejected-1",
            },
            {
                "ok": False, "status": 400, "error_code": "invalid_content",
                "data": {"error": "private provider response"},
                "error_fields": ["content"], "request_id": "req-rejected-2",
            },
        ])
        client.token = "private-test-token"
        private_content = "CHAT-CONTENT-MUST-NOT-ENTER-DIAGNOSTICS <@private-target-uid> 😀\n[C]"
        result = await client.send_message(
            "private-room-id", private_content, reply_id="987654321"
        )
        assert result is False
        assert len(calls) == 2

    with caplog.at_level(logging.INFO, logger="stella.audit"):
        asyncio.run(scenario())

    records = [
        json.loads(record.message)
        for record in caplog.records
        if record.name == "stella.audit"
        and '"event":"chat.message.send_attempt"' in record.message
    ]
    assert len(records) == 2
    assert records[0]["outcome"] == "rejected"
    assert records[0]["body_variant"] == "with_reply_reference"
    assert records[1]["body_variant"] == "without_reply_reference"
    assert records[0]["payload_fingerprint"] != records[1]["payload_fingerprint"]
    assert records[0]["content_profile"]["mention_token_count"] == 1
    assert records[0]["content_profile"]["stella_format_tag_count"] == 1
    assert records[0]["content_profile"]["newline_count"] == 1
    assert records[0]["reply_reference_numeric"] is True
    rendered = "\n".join(record.message for record in caplog.records)
    for private_value in (
        "CHAT-CONTENT-MUST-NOT-ENTER-DIAGNOSTICS",
        "private-target-uid",
        "987654321",
        "private-room-id",
        "private-test-token",
        "private provider response",
    ):
        assert private_value not in rendered


def test_reply_lookup_diagnostics_correlate_read_request_without_private_ids(caplog):
    import json
    import logging

    async def scenario():
        client = AnarchyClient(
            "https://api.anarchyapps.org/bot-api/v1", "private-test-token"
        )
        calls = []
        responses = [
            {
                "ok": False,
                "status": 404,
                "data": {"anarchy:error": "message_not_found", "message": "private body"},
                "error_code": "message_not_found",
                "error_fields": [],
                "request_id": "req-read-404",
            },
            {
                "ok": True,
                "status": 200,
                "data": {
                    "message": {
                        "messageId": "private-message-id",
                        "author": {"uid": "private-author-uid", "nickname": "Private Nickname"},
                    }
                },
                "request_id": "req-read-200",
            },
        ]

        async def fake_request(method, path, *, json_body=None, idempotency_key=None):
            calls.append((method, path))
            return responses.pop(0)

        client.request = fake_request
        not_found = await client.get_message_result("private-thread-id", "90210")
        found = await client.get_message_result("private-thread-id", "90211")

        assert calls == [
            ("GET", "/threads/private-thread-id/messages/90210"),
            ("GET", "/threads/private-thread-id/messages/90211"),
        ]
        assert not_found["reason"] == "http_error"
        assert not_found["status"] == 404
        assert not_found["error_code"] == "message_not_found"
        assert not_found["request_id"] == "req-read-404"
        assert found["reason"] == "author_found"
        assert found["author_field"] == "author"
        assert found["request_id"] == "req-read-200"
        await client.close()

    with caplog.at_level(logging.INFO, logger="stella.audit"):
        asyncio.run(scenario())

    records = [
        json.loads(record.message)
        for record in caplog.records
        if record.name == "stella.audit"
        and '"event":"chat.reply_target.api_lookup"' in record.message
    ]
    assert len(records) == 2
    assert records[0]["outcome"] == "http_error"
    assert records[0]["http_status"] == 404
    assert records[0]["api_code"] == "message_not_found"
    assert records[0]["request_id"] == "req-read-404"
    assert records[1]["outcome"] == "author_found"
    assert records[1]["http_status"] == 200
    assert records[1]["author_field"] == "author"
    assert records[0]["thread_fingerprint"] == records[1]["thread_fingerprint"]
    assert records[0]["message_fingerprint"] != records[1]["message_fingerprint"]
    rendered = "\\n".join(record.message for record in caplog.records)
    for private_value in (
        "private-thread-id",
        "90210",
        "90211",
        "private-message-id",
        "private-author-uid",
        "Private Nickname",
        "private body",
        "private-test-token",
    ):
        assert private_value not in rendered


def test_client_rejects_unsafe_message_route_templates():
    for path in (
        "https://api.example.test/threads/{thread_id}/messages",
        "//other-host/threads/{thread_id}/messages",
        "/threads/messages",
        "/threads/{thread_id}/{extra}/messages",
        "/threads/{thread_id}/messages?redirect=1",
        "/threads/{thread_id}\n/messages",
    ):
        try:
            AnarchyClient("https://api.example.test", "token", path)
        except ValueError:
            continue
        raise AssertionError(f"Unsafe message route was accepted: {path!r}")



def test_send_message_uses_configured_route_and_encodes_room_id(monkeypatch):
    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, calls = _client_with_responses([
            {"ok": True, "status": 200, "data": {}},
        ])
        client.send_message_path = "/threads/{thread_id}/messages"

        result = await client.send_message("room/with space", "Hola")

        assert result is True
        assert calls[0][1] == "/threads/room%2Fwith%20space/messages"

    asyncio.run(scenario())


def test_send_message_audit_uses_the_configured_endpoint_template(monkeypatch, caplog):
    import json
    import logging

    async def scenario():
        async def fake_sleep(_delay):
            return None

        monkeypatch.setattr("stella.platform.asyncio.sleep", fake_sleep)
        client, _calls = _client_with_responses([
            {"ok": True, "status": 200, "data": {}},
        ])
        client.send_message_path = "/threads/{thread_id}/messages"
        await client.send_message("room-1", "hola")

    with caplog.at_level(logging.INFO, logger="stella.audit"):
        asyncio.run(scenario())

    records = [
        json.loads(record.message)
        for record in caplog.records
        if record.name == "stella.audit"
        and '"event":"chat.message.send_attempt"' in record.message
    ]
    assert len(records) == 1
    assert records[0]["endpoint_template"] == "/threads/{thread_id}/messages"



def test_send_embed_uses_official_message_route_and_idempotency():
    async def scenario():
        client, calls = _client_with_responses([
            {"ok": True, "status": 200, "data": {"message": {"messageId": "90211"}}}
        ])
        result = await AnarchyCommunityAPI(client).send_embed(
            "48213",
            {"title": "Resultado", "description": "Ganó Ana"},
            content="Partida terminada",
            buttons=[{"id": "otra", "label": "Otra partida"}],
        )
        assert result["ok"] is True
        assert calls[0][0] == ("POST")
        assert calls[0][1] == "/threads/48213/messages"
        assert calls[0][2]["embed"]["title"] == "Resultado"
        assert calls[0][2]["content"] == "Partida terminada"
    asyncio.run(scenario())



def test_send_rich_message_sends_embed_with_stable_idempotency_key():
    async def scenario():
        sleeps = []
        async def fake_sleep(delay):
            sleeps.append(delay)
        monkeypatch = None
        client = object.__new__(AnarchyClient)
        client._message_send_lock = asyncio.Lock()
        client._last_message_send_at = 0.0
        client._message_min_interval = 0.0
        client._message_thread_min_interval = 0.0
        client._message_last_sent_by_thread = {}
        client._message_backoff_until = 0.0
        client._message_max_attempts = 5
        client._message_rate_limit_attempts = 3
        client._sent_message_ids = {}
        client._sent_message_ttl = 604800
        client._sent_message_limit = 500
        calls = []
        responses = [
            {"ok": False, "status": 503, "error_code": "internal", "data": {}},
            {"ok": True, "status": 200, "data": {"message": {"messageId": "90212"}}},
        ]
        async def request(method, path, *, json_body=None, idempotency_key=None):
            calls.append((method, path, json_body, idempotency_key))
            return responses.pop(0)
        client.request = request
        client._remember_sent_message = lambda *args: None
        result = await client.send_rich_message(
            "48213", content="Resultado", embed={"title": "Final"},
            buttons=[{"id": "again", "label": "Otra"}],
            idempotency_key="event-2027-002", return_message_id=True,
        )
        assert result == "90212"
        assert len(calls) == 2
        assert calls[0][1] == "/threads/48213/messages"
        assert calls[0][2]["embed"]["title"] == "Final"
        assert calls[0][3] == calls[1][3] == "event-2027-002"
    asyncio.run(scenario())


def test_edit_message_can_update_text_and_remove_buttons():
    async def scenario():
        client = object.__new__(AnarchyClient)
        calls = []
        async def request(method, path, *, json_body=None):
            calls.append((method, path, json_body))
            return {"ok": True, "status": 200, "data": {}}
        client.request = request
        assert await client.edit_message("48213", "90211", content="Cerrada", remove_buttons=True)
        assert calls == [("PATCH", "/threads/48213/messages/90211", {
            "content": "Cerrada", "removeButtons": True
        })]
    asyncio.run(scenario())


def test_delete_message_uses_official_route():
    async def scenario():
        client = object.__new__(AnarchyClient)
        calls = []
        async def request(method, path, *, json_body=None):
            calls.append((method, path))
            return {"ok": True, "status": 200, "data": {}}
        client.request = request
        assert await client.delete_message("48213", "90211")
        assert calls == [("DELETE", "/threads/48213/messages/90211")]
    asyncio.run(scenario())
