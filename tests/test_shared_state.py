from __future__ import annotations

import httpx
import pytest

from stella.shared_state import QdrantSharedState


def _qdrant_mock():
    collections: set[str] = set()
    points: dict[str, dict] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/collections/stella_global_state":
            if request.method == "GET":
                if "stella_global_state" not in collections:
                    return httpx.Response(404, request=request, json={"status": {"error": "not found"}})
                return httpx.Response(
                    200,
                    request=request,
                    json={"result": {"config": {"params": {"vectors": {"size": 1}}}}},
                )
            if request.method == "PUT":
                collections.add("stella_global_state")
                return httpx.Response(200, request=request, json={"result": True})

        if path.startswith("/collections/stella_global_state/points/") and request.method == "GET":
            point_id = path.rsplit("/", 1)[-1]
            point = points.get(point_id)
            return httpx.Response(200, request=request, json={"result": point})

        if path == "/collections/stella_global_state/points" and request.method == "PUT":
            payload = request.read()
            import json
            body = json.loads(payload)
            for point in body["points"]:
                points[point["id"]] = {"payload": point["payload"]}
            return httpx.Response(200, request=request, json={"result": {"status": "completed"}})

        return httpx.Response(404, request=request, json={"status": {"error": "not found"}})

    return httpx.MockTransport(handle)


@pytest.mark.asyncio
async def test_global_silence_setting_is_shared_between_instances():
    transport = _qdrant_mock()
    first_client = httpx.AsyncClient(transport=transport)
    second_client = httpx.AsyncClient(transport=transport)
    first = QdrantSharedState(
        url="https://qdrant.example",
        api_key="test-key",
        client=first_client,
    )
    second = QdrantSharedState(
        url="https://qdrant.example",
        api_key="test-key",
        client=second_client,
    )

    assert await second.get_setting("chat_silence") is None
    await first.set_setting("chat_silence", "1")
    assert await second.get_setting("chat_silence") == "1"
    await first.set_setting("chat_silence", "0")
    assert await second.get_setting("chat_silence") == "0"

    await first.close()
    await second.close()
    await first_client.aclose()
    await second_client.aclose()


@pytest.mark.asyncio
async def test_shared_state_fails_clearly_without_qdrant_credentials():
    state = QdrantSharedState(url="", api_key="")
    with pytest.raises(RuntimeError, match="Qdrant is not configured"):
        await state.get_setting("chat_silence")


def test_global_silence_commands_recognize_natural_activation_and_resume_phrases():
    from stella.bot import StellaBot

    activation_phrases = (
        "Stella, activa el silencio global.",
        "activa silencio global",
        "silencia todos los chats",
        "no hables en ningún chat",
        "no respondas en ningún chat",
    )
    resume_phrases = (
        "desactiva el silencio global",
        "desactiva silencio global",
        "reactiva el chat global",
        "vuelve a hablar en todos los chats",
        "ya puedes hablar en todos los chats",
    )

    assert all(StellaBot._is_silence_request(phrase) for phrase in activation_phrases)
    assert all(StellaBot._is_resume_request(phrase) for phrase in resume_phrases)


def test_room_silence_commands_recognize_natural_activation_and_resume_phrases():
    from stella.bot import StellaBot

    activation_phrases = (
        "Stella, ya no hables en este chat",
        "Stella, ya no hables en esta sala",
        "no hables en este chat",
        "no respondas en esta sala",
        "silencia esta sala",
    )
    resume_phrases = (
        "Stella, habla en esta sala",
        "Stella, habla en la sala",
        "habla en este chat",
        "vuelve a hablar en esta sala",
        "ya puedes hablar en este chat",
        "reactiva esta sala",
    )

    assert all(StellaBot._is_room_silence_request(phrase) for phrase in activation_phrases)
    assert all(StellaBot._is_room_resume_request(phrase) for phrase in resume_phrases)
    assert StellaBot._is_room_silence_request("Stella, ya no hables en este chat/sala")




@pytest.mark.asyncio
async def test_qdrant_transport_failure_uses_cached_setting_and_opens_circuit():
    calls = {"point_reads": 0, "fail": False}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/collections/stella_global_state":
            return httpx.Response(
                200,
                request=request,
                json={"result": {"config": {"params": {"vectors": {"size": 1}}}}},
            )
        if "/points/" in request.url.path and request.method == "GET":
            calls["point_reads"] += 1
            if calls["fail"]:
                raise httpx.ConnectError("simulated Qdrant outage", request=request)
            return httpx.Response(
                200,
                request=request,
                json={"result": {"payload": {"key": "mute", "value": "1"}}},
            )
        return httpx.Response(404, request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    state = QdrantSharedState(
        url="https://qdrant.example",
        api_key="test-key",
        client=client,
    )
    assert await state.get_setting("mute") == "1"
    calls["fail"] = True

    with pytest.raises(httpx.ConnectError):
        await state.get_setting("mute")
    reads_after_failure = calls["point_reads"]

    # A second access uses the last verified value and does not hit Qdrant again.
    assert await state.get_setting("mute") == "1"
    assert calls["point_reads"] == reads_after_failure

    await state.close()
    await client.aclose()
