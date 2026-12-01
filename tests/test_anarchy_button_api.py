from __future__ import annotations

import asyncio

from stella.platform import AnarchyClient


class FakeResponse:
    def __init__(self, data=None, status_code: int = 200):
        self.is_success = 200 <= status_code < 300
        self.status_code = status_code
        self.headers = {}
        self._data = data or {}

    def json(self):
        return self._data


class FakeHttpClient:
    def __init__(self):
        self.calls = []

    async def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        if method == "POST":
            return FakeResponse({"message": {"messageId": "90211", "threadId": "48213"}})
        return FakeResponse({"message": {"messageId": "90211", "extensions": {"bot": {"buttons": []}}}})

    async def aclose(self):
        return None


def test_send_message_uses_anarchy_native_buttons_and_reply_message_id():
    async def scenario():
        client = AnarchyClient("https://api.anarchyapps.org/bot-api/v1", "test-token")
        fake = FakeHttpClient()
        client._client = fake
        client._message_min_interval = 0

        message_id = await client.send_message(
            "48213",
            "¿Aceptas?",
            reply_id="90210",
            buttons=[
                {"id": "social_accept", "label": "ACEPTAR"},
                {"id": "social_reject", "label": "RECHAZAR"},
            ],
            return_message_id=True,
        )

        method, url, kwargs = fake.calls[0]
        assert message_id == "90211"
        assert method == "POST"
        assert url == "https://api.anarchyapps.org/bot-api/v1/threads/48213/messages"
        assert kwargs["json"] == {
            "content": "¿Aceptas?",
            "replyMessageId": "90210",
            "buttons": [
                {"id": "social_accept", "label": "ACEPTAR"},
                {"id": "social_reject", "label": "RECHAZAR"},
            ],
        }
        await client.close()

    asyncio.run(scenario())


def test_remove_buttons_uses_documented_anarchy_patch_route_and_body():
    async def scenario():
        client = AnarchyClient("https://api.anarchyapps.org/bot-api/v1", "test-token")
        fake = FakeHttpClient()
        client._client = fake

        ok = await client.edit_message("48213", "90211", remove_buttons=True)

        method, url, kwargs = fake.calls[0]
        assert ok is True
        assert method == "PATCH"
        assert url == "https://api.anarchyapps.org/bot-api/v1/threads/48213/messages/90211"
        assert kwargs["json"] == {"removeButtons": True}
        await client.close()

    asyncio.run(scenario())
