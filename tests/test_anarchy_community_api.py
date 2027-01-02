from __future__ import annotations

import asyncio

from stella.anarchy_api import AnarchyCommunityAPI


class FakeClient:
    def __init__(self, identity):
        self.identity = identity
        self.api_base = "https://api.anarchyapps.org/bot-api/v1"
        self.calls = []

    async def get_bot_identity(self):
        return self.identity

    async def request(self, method, path, *, json_body=None, idempotency_key=None):
        self.calls.append((method, path, json_body, idempotency_key))
        return {"ok": True, "status": 200, "data": {"media": {"url": "https://api.anarchyapps.org/media/fake.webp"}}}

    async def upload_bytes(self, path, content, content_type, *, method="PUT"):
        self.calls.append((method, path, content_type, len(content)))
        return {"ok": True, "status": 200, "data": {"media": {"url": "https://api.anarchyapps.org/media/fake.webp"}}}

    async def send_rich_message(self, thread_id, **kwargs):
        self.calls.append(("RICH", thread_id, kwargs))
        return True

    async def edit_message(self, thread_id, message_id, **kwargs):
        self.calls.append(("EDIT", thread_id, message_id, kwargs))
        return True

    async def delete_message(self, thread_id, message_id):
        self.calls.append(("DELETE", thread_id, message_id))
        return True


def test_wallet_is_blocked_for_developer_bots():
    async def scenario():
        client = FakeClient({"kind": "developer", "canUseWallet": True})
        result = await AnarchyCommunityAPI(client).wallet()
        assert result["error_code"] == "not_community_bot"
        assert client.calls == []
    asyncio.run(scenario())


def test_wallet_grant_requires_permission_and_request_id():
    async def scenario():
        client = FakeClient({"kind": "community", "canUseWallet": True})
        api = AnarchyCommunityAPI(client)
        invalid = await api.grant_coins("uid-1", 100, "Premio", "short")
        assert invalid["error_code"] == "invalid_wallet_grant"
        assert client.calls == []
        result = await api.grant_coins("uid-1", 100, "Premio", "event-2027-001")
        assert result["ok"] is True
        assert client.calls[0] == (
            "POST", "/community/wallet/grant",
            {"recipientUid": "uid-1", "amount": 100, "reason": "Premio", "requestId": "event-2027-001"},
            None,
        )
    asyncio.run(scenario())


def test_moderation_uses_official_api_authorization_and_valid_silence_duration():
    async def scenario():
        # Community bots do not expose a canModerate ACM toggle in GET /me.
        # The API endpoint itself decides whether the action is authorized.
        client = FakeClient({"kind": "community"})
        api = AnarchyCommunityAPI(client)
        invalid = await api.moderate("silence", "uid-1", reason="Spam", duration_seconds=30)
        assert invalid["error_code"] == "invalid_moderation_duration"
        assert client.calls == []
        result = await api.moderate("silence", "uid-1", reason="Spam", duration_seconds=3600)
        assert result["ok"] is True
        assert client.calls[0][1] == "/community/moderation/silence"
        assert client.calls[0][2]["durationSeconds"] == 3600
    asyncio.run(scenario())


def test_moderation_remains_community_bot_only():
    async def scenario():
        client = FakeClient({"kind": "developer"})
        result = await AnarchyCommunityAPI(client).moderate("warn", "uid-1", reason="Spam")
        assert result["error_code"] == "not_community_bot"
        assert client.calls == []
    asyncio.run(scenario())


def test_member_moderation_does_not_require_can_moderate_acm_field():
    async def scenario():
        client = FakeClient({"kind": "community"})
        result = await AnarchyCommunityAPI(client).member_moderation("uid-1")
        assert result["ok"] is True
        assert client.calls[0][1] == "/community/members/uid-1/moderation"
    asyncio.run(scenario())


def test_wall_comment_uses_official_route():
    async def scenario():
        client = FakeClient({"kind": "community"})
        api = AnarchyCommunityAPI(client)
        result = await api.comment_wall("uid-2", "Hola", reply_to="comment-3")
        assert result["ok"] is True
        assert client.calls == [(
            "POST", "/community/members/uid-2/wall",
            {"content": "Hola", "replyTo": "comment-3"}, None,
        )]
    asyncio.run(scenario())


def test_image_upload_and_send_only_uses_anarchy_hosted_media():
    async def scenario():
        client = FakeClient({"kind": "developer"})
        api = AnarchyCommunityAPI(client)
        result = await api.send_image("48213", b"fake-image", "image/png")
        assert result is True
        assert client.calls[0] == ("POST", "/media", "image/png", 10)
        assert client.calls[1][0:2] == ("RICH", "48213")
        assert client.calls[1][2]["image"].startswith("https://api.anarchyapps.org/media/")
    asyncio.run(scenario())


def test_embed_validates_fields_and_sends_buttons_with_rich_payload():
    async def scenario():
        client = FakeClient({"kind": "developer"})
        api = AnarchyCommunityAPI(client)
        invalid = await api.send_embed("48213", {"title": "x" * 257})
        assert invalid["error_code"] == "invalid_embed"
        assert client.calls == []
        result = await api.send_embed(
            "48213",
            {"title": "Resultado", "description": "Ganó Ana", "color": "#123456",
             "fields": [{"name": "Puntos", "value": "10", "inline": True}]},
            content="Torneo finalizado",
            buttons=[{"id": "otra", "label": "Otra partida"}],
        )
        assert result is True
        assert client.calls[0][0:2] == ("RICH", "48213")
        assert client.calls[0][2]["embed"]["title"] == "Resultado"
        assert client.calls[0][2]["buttons"] == [{"id": "otra", "label": "Otra partida"}]
    asyncio.run(scenario())


def test_profile_helpers_and_webhook_diagnostics_are_exposed():
    async def scenario():
        client = FakeClient({"kind": "developer"})
        api = AnarchyCommunityAPI(client)
        assert (await api.update_profile(name="Stella", accentColor="#112233"))["ok"]
        assert client.calls[-1][0:3] == ("PATCH", "/me", {"name": "Stella", "accentColor": "#112233"})
        assert (await api.set_icon(b"icon", "image/png"))["ok"]
        assert client.calls[-1][0:3] == ("PUT", "/me/icon", "image/png")
        assert (await api.webhook_failures(100))["ok"]
        assert client.calls[-1][1] == "/webhook/failures?limit=50"
        assert (await api.test_event_delivery())["ok"]
        assert client.calls[-1][1] == "/events/test"
    asyncio.run(scenario())


def test_live_room_routes_are_community_only():
    async def scenario():
        client = FakeClient({"kind": "developer"})
        api = AnarchyCommunityAPI(client)
        result = await api.live_rooms()
        assert result["error_code"] == "not_community_bot"
        assert client.calls == []
        client.identity["kind"] = "community"
        result = await api.join_live_room("48213")
        assert result["ok"]
        assert client.calls[-1][1] == "/live-rooms/48213/join"
    asyncio.run(scenario())


def test_community_delete_message_does_not_require_a_member_uid():
    async def scenario():
        client = FakeClient({"kind": "community", "canModerate": True})
        api = AnarchyCommunityAPI(client)
        result = await api.moderate(
            "delete_message", thread_id="48213", message_id="90210", reason="Spam"
        )
        assert result["ok"]
        assert client.calls[-1][1] == "/community/moderation/delete-message"
        assert client.calls[-1][2] == {
            "threadId": "48213", "messageId": "90210", "reason": "Spam"
        }
    asyncio.run(scenario())
