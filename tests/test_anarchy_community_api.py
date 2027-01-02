import asyncio

from stella.anarchy_api import AnarchyCommunityAPI


class FakeClient:
    def __init__(self, identity):
        self.identity = identity
        self.calls = []

    async def get_bot_identity(self):
        return self.identity

    async def request(self, method, path, *, json_body=None):
        self.calls.append((method, path, json_body))
        return {"ok": True, "status": 200, "data": {}}


def test_wallet_is_blocked_for_developer_bots():
    async def scenario():
        client = FakeClient({"kind": "developer", "canUseWallet": True})
        result = await AnarchyCommunityAPI(client).wallet()
        assert result["error_code"] == "not_community_bot"
        assert client.calls == []
    asyncio.run(scenario())


def test_wallet_grant_requires_permission_and_idempotency_key():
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


def test_wall_comment_uses_official_community_route():
    async def scenario():
        client = FakeClient({"kind": "community"})
        api = AnarchyCommunityAPI(client)
        result = await api.comment_wall("uid-2", "Hola", reply_to="comment-3")
        assert result["ok"] is True
        assert client.calls == [(
            "POST", "/community/members/uid-2/wall",
            {"content": "Hola", "replyTo": "comment-3"},
        )]
    asyncio.run(scenario())
