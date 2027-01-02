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

        # Anarchy's requestId accepts only A-Z, a-z, digits, underscore and hyphen.
        for invalid_id in ("event:2027-001", "event.2027-001", "event 2027"):
            invalid_result = await api.grant_coins("uid-1", 100, "Premio", invalid_id)
            assert invalid_result["error_code"] == "invalid_wallet_grant"
        assert await api.grant_coins("uid-1", 100, "Premio", "event_2027_001")
        assert client.calls[0] == (
            "POST", "/community/wallet/grant",
            {"recipientUid": "uid-1", "amount": 100, "reason": "Premio", "requestId": "event-2027-001"},
            None,
        )
    asyncio.run(scenario())


def test_moderation_requires_permission_and_valid_silence_duration():
    async def scenario():
        client = FakeClient({"kind": "community", "canModerate": False})
        api = AnarchyCommunityAPI(client)
        denied = await api.moderate("warn", "uid-1", reason="Spam")
        assert denied["error_code"] == "moderation_not_allowed"
        assert client.calls == []
        client.identity["canModerate"] = True
        invalid = await api.moderate("silence", "uid-1", reason="Spam", duration_seconds=30)
        assert invalid["error_code"] == "invalid_moderation_duration"
        assert client.calls == []
        result = await api.moderate("silence", "uid-1", reason="Spam", duration_seconds=3600)
        assert result["ok"] is True
        assert client.calls[0][1] == "/community/moderation/silence"
        assert client.calls[0][2]["durationSeconds"] == 3600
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


def test_image_upload_and_send_accepts_anarchy_media_cdn_and_posts_native_image():
    async def scenario():
        client = FakeClient({"kind": "developer"})
        # Anarchy's media.url is hosted on its own domain, which may be a CDN
        # subdomain rather than the API hostname.
        client.upload_bytes = async_upload_with_url(
            client, "https://cdn.anarchyapps.org/media/fake.webp"
        )
        api = AnarchyCommunityAPI(client)
        result = await api.send_image("48213", b"fake-image", "image/png")
        assert result is True
        assert client.calls[0] == ("POST", "/media", "image/png", 10)
        assert client.calls[1][0:2] == ("RICH", "48213")
        assert client.calls[1][2] == {
            "image": "https://cdn.anarchyapps.org/media/fake.webp",
            "reply_id": None,
            "idempotency_key": client.calls[1][2]["idempotency_key"],
        }
    asyncio.run(scenario())


def async_upload_with_url(client, url):
    async def upload(path, content, content_type, *, method="PUT"):
        client.calls.append((method, path, content_type, len(content)))
        return {"ok": True, "status": 200, "data": {"media": {"url": url}}}
    return upload


def test_image_host_validation_rejects_external_and_lookalike_hosts():
    client = FakeClient({"kind": "developer"})
    for url in (
        "https://images.example.com/media/photo.webp",
        "https://api.anarchyapps.org.evil.com/media/photo.webp",
        "http://api.anarchyapps.org/media/photo.webp",
        "https://api.anarchyapps.org/not-media/photo.webp",
        "https://user@api.anarchyapps.org/media/photo.webp",
        "https://cdn.anarchyapps.org/media/photo.webp?redirect=https://evil.com",
    ):
        assert not AnarchyCommunityAPI._image_hosted_by_anarchy(client, url)
    assert AnarchyCommunityAPI._image_hosted_by_anarchy(
        client, "https://cdn.anarchyapps.org/media/photo.webp"
    )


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


def test_live_room_routes_follow_current_api_for_both_bot_kinds():
    async def scenario():
        client = FakeClient({"kind": "developer"})
        api = AnarchyCommunityAPI(client)
        result = await api.live_rooms()
        assert result["ok"]
        assert client.calls[-1][0:2] == ("GET", "/live-rooms")
        result = await api.join_live_room("48213")
        assert result["ok"]
        assert client.calls[-1][0:2] == ("POST", "/live-rooms/48213/join")
        result = await api.leave_live_room("48213")
        assert result["ok"]
        assert client.calls[-1][0:2] == ("POST", "/live-rooms/48213/leave")

        client.identity["kind"] = "community"
        result = await api.live_rooms()
        assert result["ok"]
        assert client.calls[-1][0:2] == ("GET", "/live-rooms")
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



def test_profile_updates_validate_prefix_cover_and_gallery_contract():
    async def scenario():
        client = FakeClient({"kind": "community"})
        api = AnarchyCommunityAPI(client)
        assert (await api.update_profile(commandPrefix="$")).get("ok")
        assert client.calls[-1][2] == {"commandPrefix": "$"}

        invalid_prefix = await api.update_profile(commandPrefix="?")
        assert invalid_prefix["error_code"] == "invalid_prefix"
        invalid_cover = await api.update_profile(cover="https://example.com/cover.png")
        assert invalid_cover["error_code"] == "cover_must_be_uploaded_as_bytes"
        invalid_gallery = await api.update_profile(gallery=[{"refId": "bad ref"}])
        assert invalid_gallery["error_code"] == "invalid_gallery"

        gallery = [{"refId": "g7k2p9", "caption": "Logo"}, {"refId": "h1x0c3"}]
        updated = await api.update_profile(gallery=gallery, cover=None)
        assert updated["ok"]
        assert client.calls[-1][2] == {"gallery": gallery, "cover": None}

        settings = await api.get_profile_settings()
        assert settings["ok"]
        assert client.calls[-1][0:3] == ("PATCH", "/me", {})

    asyncio.run(scenario())


def test_public_profile_and_community_dm_routes():
    async def scenario():
        client = FakeClient({"kind": "community"})
        api = AnarchyCommunityAPI(client)

        profile = await api.user_profile("uid-1")
        assert profile["ok"] is True
        assert client.calls[-1] == ("GET", "/users/uid-1", None, None)

        dm = await api.start_direct_chat("uid-1", content="Hola")
        assert dm["ok"] is True
        assert client.calls[-1] == (
            "POST", "/users/uid-1/dm", {"content": "Hola"}, None,
        )

        empty = await api.start_direct_chat("uid-1")
        assert empty["error_code"] == "empty_dm"

        developer = FakeClient({"kind": "developer"})
        denied = await AnarchyCommunityAPI(developer).start_direct_chat(
            "uid-1", content="Hola"
        )
        assert denied["error_code"] == "not_community_bot"
        assert developer.calls == []

    asyncio.run(scenario())


def test_thumbnail_alone_does_not_satisfy_anarchy_embed_requirements():
    async def scenario():
        client = FakeClient({"kind": "developer"})
        api = AnarchyCommunityAPI(client)
        result = await api.send_embed(
            "48213", {"thumbnailUrl": "https://example.com/thumbnail.webp"}
        )
        assert result["error_code"] == "invalid_embed"
        assert client.calls == []

    asyncio.run(scenario())


def test_current_embed_fields_and_styled_buttons_are_preserved():
    async def scenario():
        client = FakeClient({"kind": "developer"})
        api = AnarchyCommunityAPI(client)
        embed = {
            "title": "Tarjeta",
            "description": "Descripción",
            "url": "anarchyapp://community/12",
            "style": "gradient",
            "color": "#112233",
            "color2": "#445566",
            "imageUrl": "https://nekos.best/api/v2/hug/example.gif",
            "thumbnailUrl": "https://example.com/thumb.webp",
            "timestamp": "2027-01-02T12:00:00Z",
            "author": {"name": "Stella", "iconUrl": "https://example.com/icon.webp"},
            "footer": {"text": "Fuente", "iconUrl": "https://example.com/footer.webp"},
        }
        buttons = [
            {"id": f"b{i}", "label": f"Acción {i}", "color": "#123456", "emoji": "✨"}
            for i in range(10)
        ]
        result = await api.send_embed(
            "48213", embed, content="Elige una opción", buttons=buttons
        )
        assert result is True
        sent = client.calls[-1][2]
        assert sent["embed"] == embed
        assert sent["buttons"] == buttons

        invalid = await api.send_embed(
            "48213", {"title": "Demasiados botones"},
            buttons=buttons + [{"id": "b10", "label": "11"}],
        )
        assert invalid["error_code"] == "invalid_buttons"
        assert len(client.calls) == 1

    asyncio.run(scenario())
