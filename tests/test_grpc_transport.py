from __future__ import annotations

import asyncio
import socket

import stella.grpc_client as grpc_client
from stella.grpc_client import (
    GrpcAnarchyClient,
    _REFLECTION_REQUEST,
    _REFLECTION_RESPONSE,
)


def test_reflection_v1_messages_use_the_official_oneofs():
    request = _REFLECTION_REQUEST(
        host="grpc.anarchyapps.org:443",
        file_containing_symbol="anarchy.bot.v1.BotService",
    )
    assert request.WhichOneof("message_request") == "file_containing_symbol"

    response = _REFLECTION_RESPONSE()
    response.file_descriptor_response.file_descriptor_proto.append(b"descriptor")
    assert response.WhichOneof("message_response") == "file_descriptor_response"


def test_supported_message_and_identity_routes_map_to_grpc():
    client = GrpcAnarchyClient.__new__(GrpcAnarchyClient)

    assert client._rpc_for_request("GET", "/me", None, None) == ("GetMe", {})
    assert client._rpc_for_request("POST", "/threads/48213/messages", {
        "content": "Hola", "replyMessageId": "90210",
    }, "msg-20270102") == (
        "SendMessage",
        {
            "thread_id": 48213,
            "content": "Hola",
            "replyMessageId": "90210",
            "idempotency_key": "msg-20270102",
        },
    )
    assert client._rpc_for_request("DELETE", "/threads/48213/messages/90210", None, None) == (
        "DeleteMessage", {"thread_id": 48213, "message_id": 90210}
    )


def test_community_rpc_routes_keep_request_idempotency_fields():
    client = GrpcAnarchyClient.__new__(GrpcAnarchyClient)

    assert client._rpc_for_request(
        "POST", "/community/wallet/grant",
        {
            "recipientUid": "member-uid",
            "amount": 250,
            "reason": "Premio",
            "requestId": "event_2027_001",
        },
        None,
    ) == (
        "GrantCommunityCoins",
        {
            "recipientUid": "member-uid",
            "amount": 250,
            "reason": "Premio",
            "request_id": "event_2027_001",
        },
    )
    assert client._rpc_for_request(
        "GET", "/community/members/member-uid/moderation", None, None
    ) == ("GetMemberModeration", {"uid": "member-uid"})


def test_routes_without_anarchy_grpc_equivalents_stay_rest():
    client = GrpcAnarchyClient.__new__(GrpcAnarchyClient)

    assert client._rpc_for_request("POST", "/media", None, None) is None
    assert client._rpc_for_request("GET", "/community/wallet/log?limit=20", None, None) is None
    assert client._rpc_for_request("PATCH", "/me", {"name": "Stella"}, None) is None


def test_grpc_route_rejects_invalid_numeric_message_ids():
    client = GrpcAnarchyClient.__new__(GrpcAnarchyClient)

    try:
        client._rpc_for_request("POST", "/threads/not-a-number/messages", {"content": "x"}, None)
    except ValueError as exc:
        assert "numeric Anarchy ID" in str(exc)
    else:
        raise AssertionError("invalid thread ID should be rejected before an RPC")


def test_doh_resolver_uses_google_resolve_after_cloudflare_nxdomain(monkeypatch):
    requests = []

    class FakeResponse:
        def __init__(self, payload):
            self.status = 200
            self.payload = payload

        def read(self, limit):
            return self.payload

    class FakeConnection:
        def __init__(self, host, timeout, context):
            self.host = host
            self.timeout = timeout
            self.context = context

        def request(self, method, path, headers):
            assert method == "GET"
            assert headers["Accept"] == "application/dns-json"
            requests.append((self.host, path))

        def getresponse(self):
            host = requests[-1][0]
            if host == "cloudflare-dns.com":
                return FakeResponse(b'{"Status":3}')
            return FakeResponse(b'{"Status":0,"Answer":[{"type":1,"data":"203.0.113.9"}]}')

        def close(self):
            pass

    monkeypatch.setattr(grpc_client.http.client, "HTTPSConnection", FakeConnection)
    addresses, resolver = grpc_client._lookup_a_records_over_doh("grpc.anarchyapps.org")

    assert addresses == ["203.0.113.9"]
    assert resolver == "dns.google"
    assert requests[0][0] == "cloudflare-dns.com"
    assert requests[0][1].startswith("/dns-query?name=grpc.anarchyapps.org")
    assert requests[1][0] == "dns.google"
    assert requests[1][1].startswith("/resolve?name=grpc.anarchyapps.org")

def test_doh_fallback_keeps_original_tls_authority(monkeypatch):
    async def fail_system_dns(self, *args, **kwargs):
        raise socket.gaierror("temporary DNS failure")

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", fail_system_dns)
    monkeypatch.setattr(
        grpc_client,
        "_lookup_a_records_over_doh",
        lambda hostname: (["203.0.113.9"], "cloudflare-dns.com"),
    )

    target, options, source = asyncio.run(
        grpc_client._resolve_grpc_channel_target("grpc.anarchyapps.org:443")
    )

    assert target == "ipv4:203.0.113.9:443"
    assert ("grpc.ssl_target_name_override", "grpc.anarchyapps.org") in options
    assert ("grpc.default_authority", "grpc.anarchyapps.org") in options
    assert source == "doh:cloudflare-dns.com"
