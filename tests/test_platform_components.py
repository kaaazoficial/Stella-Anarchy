from __future__ import annotations

import asyncio

from stella.platform import AnarchyClient


class FakeResponse:
    def __init__(self, ok=True, data=None, status_code=200):
        self.is_success = ok
        self.status_code = status_code
        self.headers = {}
        self._data = data or {}

    def json(self):
        return self._data


class FakeHttp:
    def __init__(self):
        self.calls = []

    async def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return FakeResponse(data={"message": {"id": "msg-123"}})

    async def aclose(self):
        return None


def test_send_message_uses_documented_components_and_reply_to_fields():
    async def scenario():
        client = AnarchyClient("https://bots.duckapps.com.br/bot/v1", "token")
        client._client = FakeHttp()
        client._message_min_interval = 0
        result = await client.send_message(
            "room-1",
            "Consentimiento",
            reply_id="source-1",
            components=[
                {"type": "button", "id": "social_accept", "label": "ACEPTAR", "style": "primary"},
                {"type": "button", "id": "social_reject", "label": "RECHAZAR", "style": "danger"},
            ],
            return_message_id=True,
        )
        method, url, kwargs = client._client.calls[0]
        body = kwargs["json_body"]
        assert result == "msg-123"
        assert method == "POST"
        assert url.endswith("/threads/room-1/messages")
        assert body["reply_to"] == "source-1"
        assert body["components"][0]["id"] == "social_accept"
        assert body["components"][1]["style"] == "danger"
        assert "buttons" not in body
        await client.close()

    asyncio.run(scenario())


def test_edit_message_clears_components_with_documented_route():
    async def scenario():
        client = AnarchyClient("https://bots.duckapps.com.br/bot/v1", "token")
        client._client = FakeHttp()
        result = await client.edit_message("room-1", "msg-123")
        method, url, kwargs = client._client.calls[0]
        assert result is True
        assert method == "PATCH"
        assert url.endswith("/messages/msg-123")
        assert kwargs["json_body"] == {"components": []}
        await client.close()

    asyncio.run(scenario())
