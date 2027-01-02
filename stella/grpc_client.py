"""Native gRPC transport for Anarchy bots, with REST for routes without RPCs.

The schema is loaded from the server's documented gRPC Reflection v1 endpoint.
REST remains available for media uploads and API routes that have no RPC equivalent.
"""
from __future__ import annotations

import asyncio
import http.client
import ipaddress
import json
import logging
import os
import re
import socket
import ssl
from typing import Any
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

# Render's resolver can leave c-ares AAAA lookups pending. Prefer the host
# resolver, which follows the platform's getaddrinfo configuration.
os.environ.setdefault("GRPC_DNS_RESOLVER", "native")

import grpc
from google.protobuf import descriptor_pb2, descriptor_pool, json_format, message_factory

from stella.platform import AnarchyClient

log = logging.getLogger("stella.grpc")


_SERVICE = "anarchy.bot.v1.BotService"
_REFLECTION_SERVICE = "grpc.reflection.v1.ServerReflection"
_DEFAULT_TARGET = "grpc.anarchyapps.org:443"
_KEEPALIVE_OPTIONS = (
    ("grpc.keepalive_time_ms", 30_000),
    ("grpc.keepalive_timeout_ms", 15_000),
    ("grpc.keepalive_permit_without_calls", 1),
    ("grpc.max_receive_message_length", 2 * 1024 * 1024),
    ("grpc.max_send_message_length", 2 * 1024 * 1024),
)

_HTTP_STATUS = {
    grpc.StatusCode.INVALID_ARGUMENT: 400,
    grpc.StatusCode.UNAUTHENTICATED: 401,
    grpc.StatusCode.PERMISSION_DENIED: 403,
    grpc.StatusCode.NOT_FOUND: 404,
    grpc.StatusCode.DEADLINE_EXCEEDED: 408,
    grpc.StatusCode.FAILED_PRECONDITION: 409,
    grpc.StatusCode.RESOURCE_EXHAUSTED: 429,
    grpc.StatusCode.UNAVAILABLE: 503,
    grpc.StatusCode.INTERNAL: 500,
    grpc.StatusCode.UNIMPLEMENTED: 501,
    grpc.StatusCode.CANCELLED: 499,
}


def _add_field(
    message: descriptor_pb2.DescriptorProto,
    name: str,
    number: int,
    field_type: int,
    *,
    label: int = descriptor_pb2.FieldDescriptorProto.LABEL_OPTIONAL,
    type_name: str = "",
    oneof_index: int | None = None,
) -> None:
    field = message.field.add()
    field.name = name
    field.number = number
    field.type = field_type
    field.label = label
    if type_name:
        field.type_name = type_name
    if oneof_index is not None:
        field.oneof_index = oneof_index


def _reflection_messages() -> tuple[type, type]:
    """Create the small standard Reflection v1 messages used for descriptor discovery.

    The official Reflection v1 schema is stable and these messages intentionally
    model only list/file lookup operations. The server method path remains v1.
    """
    file_proto = descriptor_pb2.FileDescriptorProto()
    file_proto.name = "stella/grpc_reflection_v1.proto"
    file_proto.package = "grpc.reflection.v1"
    file_proto.syntax = "proto3"

    ext = file_proto.message_type.add()
    ext.name = "ExtensionRequest"
    _add_field(ext, "containing_type", 1, descriptor_pb2.FieldDescriptorProto.TYPE_STRING)
    _add_field(ext, "extension_number", 2, descriptor_pb2.FieldDescriptorProto.TYPE_INT32)

    request = file_proto.message_type.add()
    request.name = "ServerReflectionRequest"
    request.oneof_decl.add().name = "message_request"
    _add_field(request, "host", 1, descriptor_pb2.FieldDescriptorProto.TYPE_STRING)
    _add_field(request, "file_by_filename", 3, descriptor_pb2.FieldDescriptorProto.TYPE_STRING, oneof_index=0)
    _add_field(request, "file_containing_symbol", 4, descriptor_pb2.FieldDescriptorProto.TYPE_STRING, oneof_index=0)
    _add_field(
        request, "file_containing_extension", 5,
        descriptor_pb2.FieldDescriptorProto.TYPE_MESSAGE,
        type_name=".grpc.reflection.v1.ExtensionRequest", oneof_index=0,
    )
    _add_field(request, "all_extension_numbers_of_type", 6, descriptor_pb2.FieldDescriptorProto.TYPE_STRING, oneof_index=0)
    _add_field(request, "list_services", 7, descriptor_pb2.FieldDescriptorProto.TYPE_STRING, oneof_index=0)

    fd_response = file_proto.message_type.add()
    fd_response.name = "FileDescriptorResponse"
    _add_field(
        fd_response, "file_descriptor_proto", 1,
        descriptor_pb2.FieldDescriptorProto.TYPE_BYTES,
        label=descriptor_pb2.FieldDescriptorProto.LABEL_REPEATED,
    )

    ext_response = file_proto.message_type.add()
    ext_response.name = "ExtensionNumberResponse"
    _add_field(ext_response, "base_type_name", 1, descriptor_pb2.FieldDescriptorProto.TYPE_STRING)
    _add_field(
        ext_response, "extension_number", 2,
        descriptor_pb2.FieldDescriptorProto.TYPE_INT32,
        label=descriptor_pb2.FieldDescriptorProto.LABEL_REPEATED,
    )

    service_item = file_proto.message_type.add()
    service_item.name = "ServiceResponse"
    _add_field(service_item, "name", 1, descriptor_pb2.FieldDescriptorProto.TYPE_STRING)

    list_response = file_proto.message_type.add()
    list_response.name = "ListServiceResponse"
    _add_field(
        list_response, "service", 1,
        descriptor_pb2.FieldDescriptorProto.TYPE_MESSAGE,
        label=descriptor_pb2.FieldDescriptorProto.LABEL_REPEATED,
        type_name=".grpc.reflection.v1.ServiceResponse",
    )

    error_response = file_proto.message_type.add()
    error_response.name = "ErrorResponse"
    _add_field(error_response, "error_code", 1, descriptor_pb2.FieldDescriptorProto.TYPE_INT32)
    _add_field(error_response, "error_message", 2, descriptor_pb2.FieldDescriptorProto.TYPE_STRING)

    response = file_proto.message_type.add()
    response.name = "ServerReflectionResponse"
    response.oneof_decl.add().name = "message_response"
    _add_field(response, "valid_host", 1, descriptor_pb2.FieldDescriptorProto.TYPE_STRING)
    _add_field(
        response, "original_request", 2,
        descriptor_pb2.FieldDescriptorProto.TYPE_MESSAGE,
        type_name=".grpc.reflection.v1.ServerReflectionRequest",
    )
    _add_field(
        response, "file_descriptor_response", 4,
        descriptor_pb2.FieldDescriptorProto.TYPE_MESSAGE,
        type_name=".grpc.reflection.v1.FileDescriptorResponse", oneof_index=0,
    )
    _add_field(
        response, "all_extension_numbers_response", 5,
        descriptor_pb2.FieldDescriptorProto.TYPE_MESSAGE,
        type_name=".grpc.reflection.v1.ExtensionNumberResponse", oneof_index=0,
    )
    _add_field(
        response, "list_services_response", 6,
        descriptor_pb2.FieldDescriptorProto.TYPE_MESSAGE,
        type_name=".grpc.reflection.v1.ListServiceResponse", oneof_index=0,
    )
    _add_field(
        response, "error_response", 7,
        descriptor_pb2.FieldDescriptorProto.TYPE_MESSAGE,
        type_name=".grpc.reflection.v1.ErrorResponse", oneof_index=0,
    )

    pool = descriptor_pool.DescriptorPool()
    pool.AddSerializedFile(file_proto.SerializeToString())
    return (
        message_factory.GetMessageClass(pool.FindMessageTypeByName("grpc.reflection.v1.ServerReflectionRequest")),
        message_factory.GetMessageClass(pool.FindMessageTypeByName("grpc.reflection.v1.ServerReflectionResponse")),
    )


_REFLECTION_REQUEST, _REFLECTION_RESPONSE = _reflection_messages()


def _snake(value: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", value).lower()


def _numeric_id(value: str, label: str) -> int:
    if not value.isascii() or not value.isdigit():
        raise ValueError(f"{label} must be a numeric Anarchy ID")
    number = int(value)
    if number < 0 or number > 2_147_483_647:
        raise ValueError(f"{label} is outside the supported int32 range")
    return number


def _lookup_a_records_over_doh(hostname: str) -> tuple[list[str], str]:
    """Resolve an A record over authenticated DNS-over-HTTPS when host DNS fails.

    The DNS resolver is reached by its documented anycast IP, so this path does
    not depend on the container's broken hostname resolver. TLS still verifies
    the resolver's hostname; the resulting gRPC connection separately verifies
    Anarchy's original hostname.
    """
    query = urlencode({"name": hostname, "type": "A"})
    resolvers = (
        ("1.1.1.1", "cloudflare-dns.com", "/dns-query"),
        ("8.8.8.8", "dns.google", "/resolve"),
    )
    failures: list[str] = []

    for resolver_ip, resolver_host, resolver_path in resolvers:
        class _PinnedHTTPSConnection(http.client.HTTPSConnection):
            def connect(self) -> None:
                raw_socket = socket.create_connection((resolver_ip, self.port), self.timeout)
                self.sock = self._context.wrap_socket(
                    raw_socket, server_hostname=resolver_host
                )

        connection = _PinnedHTTPSConnection(
            resolver_host, timeout=3.0, context=ssl.create_default_context()
        )
        try:
            connection.request(
                "GET",
                f"{resolver_path}?{query}",
                headers={"Accept": "application/dns-json"},
            )
            response = connection.getresponse()
            body = response.read(32 * 1024)
            if response.status != 200:
                raise RuntimeError(f"DoH HTTP {response.status}")
            payload = json.loads(body)
            status = payload.get("Status")
            if status != 0:
                failures.append(f"{resolver_host}: DNS status {status}")
                continue

            addresses: list[str] = []
            for answer in payload.get("Answer") or []:
                if answer.get("type") != 1:
                    continue
                try:
                    address = str(ipaddress.IPv4Address(str(answer.get("data", "")).strip()))
                except ipaddress.AddressValueError:
                    continue
                if address not in addresses:
                    addresses.append(address)
            if addresses:
                return addresses, resolver_host
            failures.append(f"{resolver_host}: no A records")
        except Exception as exc:
            failures.append(f"{resolver_host}: {type(exc).__name__}: {str(exc)[:120]}")
        finally:
            connection.close()

    raise RuntimeError(
        f"DNS-over-HTTPS could not resolve {hostname}: " + "; ".join(failures)
    )


async def _resolve_grpc_channel_target(
    target: str,
) -> tuple[str, tuple[tuple[str, Any], ...], str]:
    """Prefer system DNS; use verified DoH and TLS authority override as fallback."""
    hostname, separator, raw_port = target.rpartition(":")
    if not separator:
        hostname, raw_port = target, "443"
    port = int(raw_port)
    if not hostname or not 1 <= port <= 65535:
        raise ValueError("ANARCHY_GRPC_TARGET must be host:port")

    loop = asyncio.get_running_loop()
    try:
        infos = await asyncio.wait_for(
            loop.getaddrinfo(hostname, port, type=socket.SOCK_STREAM),
            timeout=3.0,
        )
        if infos:
            return target, _KEEPALIVE_OPTIONS, "system"
    except (OSError, TimeoutError) as exc:
        log.warning(
            "Anarchy gRPC system DNS failed for host=%s (%s); trying verified DNS-over-HTTPS.",
            hostname, type(exc).__name__,
        )

    addresses, resolver = await asyncio.wait_for(
        asyncio.to_thread(_lookup_a_records_over_doh, hostname),
        timeout=8.0,
    )
    address = addresses[0]
    channel_target = f"ipv4:{address}:{port}"
    tls_options = (
        ("grpc.ssl_target_name_override", hostname),
        ("grpc.default_authority", hostname),
    )
    log.warning(
        "Anarchy gRPC DNS fallback resolved host=%s via=%s address=%s; TLS authority remains %s.",
        hostname, resolver, address, hostname,
    )
    return channel_target, _KEEPALIVE_OPTIONS + tls_options, f"doh:{resolver}"


class GrpcAnarchyClient(AnarchyClient):
    """AnarchyClient using gRPC for documented RPCs and REST for the remaining API."""

    def __init__(
        self,
        api_base: str,
        token: str,
        send_message_path: str = "/threads/{thread_id}/messages",
        *,
        grpc_target: str | None = None,
    ) -> None:
        super().__init__(api_base, token, send_message_path)
        self.grpc_target = (grpc_target or os.getenv("ANARCHY_GRPC_TARGET") or _DEFAULT_TARGET).strip()
        if not self.grpc_target or "://" in self.grpc_target or "/" in self.grpc_target:
            raise ValueError("ANARCHY_GRPC_TARGET must be host:port")
        self._grpc_channel: grpc.aio.Channel | None = None
        self._grpc_pool: descriptor_pool.DescriptorPool | None = None
        self._grpc_service = None
        self._grpc_lock = asyncio.Lock()
        self._grpc_disabled = False
        self.grpc_status = "not_connected"
        self.events_mode = "unknown"
        self.webhook_configured: bool | None = None

    async def close(self) -> None:
        channel = self._grpc_channel
        self._grpc_channel = None
        if channel is not None:
            await channel.close(grace=1.0)
        await super().close()

    @property
    def grpc_ready(self) -> bool:
        return self._grpc_service is not None and not self._grpc_disabled

    async def _diagnose_grpc_target(self) -> None:
        """Log the DNS, TCP and TLS/ALPN stages without sending bot credentials."""
        hostname, separator, raw_port = self.grpc_target.rpartition(":")
        if not separator:
            hostname, raw_port = self.grpc_target, "443"
        try:
            port = int(raw_port)
            loop = asyncio.get_running_loop()
            infos = await asyncio.wait_for(
                loop.getaddrinfo(hostname, port, type=socket.SOCK_STREAM),
                timeout=3.0,
            )
            addresses = sorted({str(item[4][0]) for item in infos})
            log.warning(
                "Anarchy gRPC DNS probe: host=%s addresses=%s",
                hostname, ",".join(addresses[:6]) or "none",
            )
        except Exception as exc:
            log.error(
                "Anarchy gRPC DNS probe failed: host=%s error=%s detail=%s",
                hostname, type(exc).__name__, str(exc)[:180],
            )
            return

        writer = None
        try:
            context = ssl.create_default_context()
            context.set_alpn_protocols(["h2"])
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(
                    hostname, port, ssl=context, server_hostname=hostname,
                ),
                timeout=4.0,
            )
            ssl_object = writer.get_extra_info("ssl_object")
            negotiated = ssl_object.selected_alpn_protocol() if ssl_object else None
            log.warning(
                "Anarchy gRPC TCP/TLS probe: host=%s port=%s connected=true alpn=%s",
                hostname, port, negotiated or "none",
            )
        except Exception as exc:
            log.error(
                "Anarchy gRPC TCP/TLS probe failed: host=%s port=%s error=%s detail=%s",
                hostname, port, type(exc).__name__, str(exc)[:180],
            )
        finally:
            if writer is not None:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass

    async def _connect_grpc(self) -> None:
        if self.grpc_ready:
            return
        if self._grpc_disabled:
            raise RuntimeError("gRPC transport is disabled after initialization failure")

        async with self._grpc_lock:
            if self.grpc_ready:
                return
            if self._grpc_disabled:
                raise RuntimeError("gRPC transport is disabled after initialization failure")

            stage = "dns_resolution"
            try:
                channel_target, channel_options, dns_source = await _resolve_grpc_channel_target(
                    self.grpc_target
                )
                stage = "channel_create"
                channel = grpc.aio.secure_channel(
                    channel_target, grpc.ssl_channel_credentials(),
                    options=channel_options,
                )
                self._grpc_channel = channel
                log.info(
                    "Anarchy gRPC channel target prepared: endpoint=%s dns_source=%s",
                    self.grpc_target, dns_source,
                )
                stage = "channel_ready"
                await asyncio.wait_for(channel.channel_ready(), timeout=12.0)

                stage = "reflection"
                reflection_call = channel.stream_stream(
                    f"/{_REFLECTION_SERVICE}/ServerReflectionInfo",
                    request_serializer=lambda message: message.SerializeToString(),
                    response_deserializer=_REFLECTION_RESPONSE.FromString,
                )(metadata=(("x-bot-token", self.token),), timeout=12.0)
                request = _REFLECTION_REQUEST(
                    host=self.grpc_target,
                    file_containing_symbol=_SERVICE,
                )
                await reflection_call.write(request)
                await reflection_call.done_writing()

                file_protos: list[bytes] = []
                async for response in reflection_call:
                    kind = response.WhichOneof("message_response")
                    if kind == "error_response":
                        raise RuntimeError(
                            f"gRPC reflection failed: {response.error_response.error_message[:160]}"
                        )
                    if kind == "file_descriptor_response":
                        file_protos.extend(response.file_descriptor_response.file_descriptor_proto)

                if not file_protos:
                    raise RuntimeError("gRPC reflection returned no BotService descriptors")

                pool = descriptor_pool.DescriptorPool()
                pending = list(dict.fromkeys(file_protos))
                while pending:
                    remaining: list[bytes] = []
                    installed = False
                    for serialized in pending:
                        proto = descriptor_pb2.FileDescriptorProto.FromString(serialized)
                        try:
                            pool.AddSerializedFile(serialized)
                            installed = True
                        except Exception:
                            try:
                                pool.FindFileByName(proto.name)
                            except KeyError:
                                remaining.append(serialized)
                    if remaining and not installed:
                        names = []
                        for item in remaining[:5]:
                            names.append(descriptor_pb2.FileDescriptorProto.FromString(item).name)
                        raise RuntimeError("Could not load gRPC descriptors: " + ", ".join(names))
                    pending = remaining

                service = pool.FindServiceByName(_SERVICE)
                self._grpc_pool = pool
                self._grpc_service = service
                self.grpc_status = "ready"
                log.info(
                    "Anarchy gRPC ready: target=%s methods=%s",
                    self.grpc_target,
                    len(service.methods),
                )
            except asyncio.CancelledError:
                raise
            except grpc.aio.AioRpcError as exc:
                self.grpc_status = f"unavailable:{exc.code().name}"
                self._grpc_disabled = True
                channel, self._grpc_channel = self._grpc_channel, None
                if channel is not None:
                    await channel.close(grace=0.2)
                log.error(
                    "Anarchy gRPC initialization failed at stage=%s: code=%s details=%s; REST fallback enabled.",
                    stage, exc.code().name, (exc.details() or "")[:240],
                )
                raise
            except Exception as exc:
                self.grpc_status = f"unavailable:{type(exc).__name__}"
                self._grpc_disabled = True
                channel, self._grpc_channel = self._grpc_channel, None
                if channel is not None:
                    await channel.close(grace=0.2)
                log.error(
                    "Anarchy gRPC initialization failed at stage=%s: error=%s detail=%s; REST fallback enabled.",
                    stage, type(exc).__name__, str(exc)[:180],
                )
                if isinstance(exc, TimeoutError):
                    await self._diagnose_grpc_target()
                raise

    def _rpc_for_request(
        self, method: str, path: str, json_body: dict[str, Any] | None,
        idempotency_key: str | None,
    ) -> tuple[str, dict[str, Any]] | None:
        method = str(method or "").upper()
        parsed = urlsplit(path)
        route = parsed.path
        parts = [unquote(part) for part in route.strip("/").split("/") if part]
        body = dict(json_body or {})

        if method == "GET" and route == "/me":
            return "GetMe", {}
        if method == "GET" and len(parts) == 2 and parts[0] == "threads":
            return "GetThread", {"thread_id": _numeric_id(parts[1], "thread_id")}
        if len(parts) == 3 and parts[0] == "threads" and parts[2] == "messages":
            if method == "POST":
                payload = {"thread_id": _numeric_id(parts[1], "thread_id"), **body}
                if idempotency_key:
                    payload["idempotency_key"] = idempotency_key
                return "SendMessage", payload
        if len(parts) == 4 and parts[0] == "threads" and parts[2] == "messages":
            payload = {
                "thread_id": _numeric_id(parts[1], "thread_id"),
                "message_id": _numeric_id(parts[3], "message_id"),
            }
            if method == "GET":
                return "GetMessage", payload
            if method == "PATCH":
                payload.update(body)
                return "EditMessage", payload
            if method == "DELETE":
                return "DeleteMessage", payload
        if method == "GET" and route == "/live-rooms":
            return "ListLiveRooms", {}
        if method == "POST" and len(parts) == 3 and parts[0] == "live-rooms":
            room = _numeric_id(parts[1], "thread_id")
            if parts[2] == "join":
                return "JoinLiveRoom", {"thread_id": room}
            if parts[2] == "leave":
                return "LeaveLiveRoom", {"thread_id": room}
        if method == "POST" and route == "/events/test":
            return "SendTestEvent", {}
        if method == "GET" and route == "/webhook/failures":
            limit = int((parse_qs(parsed.query).get("limit") or ["20"])[0])
            return "ListWebhookFailures", {"limit": max(1, min(50, limit))}
        if method == "GET" and route == "/community/wallet":
            return "GetCommunityWallet", {}
        if method == "POST" and route == "/community/wallet/grant":
            payload = dict(body)
            payload["request_id"] = payload.pop("requestId", payload.get("request_id", ""))
            return "GrantCommunityCoins", payload
        if method == "GET" and len(parts) == 4 and parts[0:2] == ["community", "members"] and parts[3] == "moderation":
            return "GetMemberModeration", {"uid": parts[2]}
        if method == "POST" and len(parts) == 3 and parts[0:2] == ["community", "moderation"]:
            action = parts[2].replace("-", "_")
            payload = dict(body)
            payload["action"] = action
            aliases = {
                "uid": ("uid", "target_uid", "member_uid"),
                "thread_id": ("thread_id", "threadId"),
                "message_id": ("message_id", "messageId"),
                "comment_id": ("comment_id", "commentId"),
                "duration_seconds": ("duration_seconds", "durationSeconds"),
                "reason": ("reason",),
            }
            for target, candidates in aliases.items():
                for candidate in candidates:
                    if candidate in payload:
                        payload[target] = payload.pop(candidate)
                        break
            for old in ("threadId", "messageId", "commentId", "durationSeconds"):
                payload.pop(old, None)
            return "ModerateMember", payload
        if method == "GET" and len(parts) == 2 and parts[0] == "users":
            return "GetUserProfile", {"uid": parts[1]}
        if method == "POST" and len(parts) == 3 and parts[0] == "users" and parts[2] == "dm":
            return "StartDirectChat", {"uid": parts[1], **body}
        return None

    @staticmethod
    def _enum_value(field: Any, value: Any) -> int:
        wanted = re.sub(r"[^a-z0-9]", "", str(value or "").casefold())
        enum = field.enum_type
        candidates = list(enum.values)
        for candidate in candidates:
            normalized = re.sub(r"[^a-z0-9]", "", candidate.name.casefold())
            if normalized == wanted or normalized.endswith(wanted):
                return candidate.number
        raise ValueError(f"gRPC enum {enum.full_name} has no value for {value!r}")

    @classmethod
    def _parse_rpc_request(cls, descriptor: Any, payload: dict[str, Any]) -> Any:
        request_class = message_factory.GetMessageClass(descriptor.input_type)
        request = request_class()
        available = {field.name: field for field in descriptor.input_type.fields}
        aliases = {
            "uid": ("uid", "target_uid", "member_uid", "recipient_uid", "user_uid"),
            "action": ("action", "moderation_action"),
            "thread_id": ("thread_id", "room_id"),
            "message_id": ("message_id",),
            "comment_id": ("comment_id",),
            "reply_message_id": ("reply_message_id", "reply_to_message_id", "reply_id"),
            "request_id": ("request_id", "idempotency_key"),
        }
        normalized: dict[str, Any] = {}
        for key, value in payload.items():
            name = _snake(str(key))
            if name not in available:
                name = next(
                    (
                        alias for alias in aliases.get(name, ())
                        if alias in available
                    ),
                    name,
                )
            if name in available:
                field = available[name]
                if field.enum_type is not None and not isinstance(value, (int, float)):
                    normalized[field.name] = cls._enum_value(field, value)
                else:
                    normalized[field.name] = value
        # JSON conversion handles nested messages, repeated values and maps.
        json_format.ParseDict(normalized, request, ignore_unknown_fields=False)
        return request

    def _trailing_metadata(self, error: grpc.aio.AioRpcError) -> dict[str, str]:
        values: dict[str, str] = {}
        try:
            for item in error.trailing_metadata() or ():
                key, value = item
                if key and value is not None:
                    values[str(key).casefold()] = str(value)
        except Exception:
            pass
        return values

    async def _invoke_rpc(self, rpc_name: str, payload: dict[str, Any]) -> dict[str, Any]:
        await self._connect_grpc()
        assert self._grpc_channel is not None and self._grpc_service is not None
        method = self._grpc_service.FindMethodByName(rpc_name)
        request = self._parse_rpc_request(method, payload)
        response_class = message_factory.GetMessageClass(method.output_type)
        call = self._grpc_channel.unary_unary(
            f"/{_SERVICE}/{rpc_name}",
            request_serializer=lambda message: message.SerializeToString(),
            response_deserializer=response_class.FromString,
        )
        metadata = (("x-bot-token", self.token),) if rpc_name != "HealthCheck" else ()
        try:
            response = await call(request, metadata=metadata, timeout=15.0)
        except grpc.aio.AioRpcError as exc:
            trailers = self._trailing_metadata(exc)
            status = _HTTP_STATUS.get(exc.code(), 502)
            result: dict[str, Any] = {
                "ok": False,
                "status": status,
                "data": {},
                "error_code": trailers.get("x-anarchy-error") or exc.code().name.casefold(),
            }
            if trailers.get("x-anarchy-code", "").isdigit():
                result["anarchy_status_code"] = int(trailers["x-anarchy-code"])
            if trailers.get("x-anarchy-field"):
                result["error_fields"] = [trailers["x-anarchy-field"][:80]]
            if trailers.get("retry-after-ms", "").isdigit():
                result["retry_after"] = str(min(300.0, int(trailers["retry-after-ms"]) / 1000))
            if trailers.get("x-ratelimit-rule"):
                result["rate_limit_rule"] = trailers["x-ratelimit-rule"][:80]
            log.warning(
                "Anarchy gRPC %s failed: status=%s code=%s",
                rpc_name, status, result["error_code"],
            )
            return result
        data = json_format.MessageToDict(
            response, preserving_proto_field_name=False,
        )
        return {"ok": True, "status": 200, "data": data}

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Use documented gRPC methods when available; retain REST for other routes."""
        transport = os.getenv("ANARCHY_TRANSPORT", "rest").strip().casefold()
        if transport != "grpc":
            return await super().request(
                method, path, json_body=json_body, idempotency_key=idempotency_key
            )
        try:
            route = self._rpc_for_request(method, path, json_body, idempotency_key)
        except (TypeError, ValueError) as exc:
            return {"ok": False, "status": 400, "data": {}, "error_code": "invalid_request", "detail": str(exc)}
        if route is None or self._grpc_disabled:
            return await super().request(
                method, path, json_body=json_body, idempotency_key=idempotency_key
            )
        rpc_name, payload = route
        try:
            result = await self._invoke_rpc(rpc_name, payload)
            if not result.get("ok") and result.get("status") == 501:
                # UNIMPLEMENTED is an explicit server rejection, not an
                # ambiguous write. This RPC has no handler, so REST is safe.
                self._grpc_disabled = True
                self.grpc_status = "rest_fallback:unimplemented"
                log.warning("Anarchy does not implement gRPC %s; using REST from now on.", rpc_name)
                return await super().request(
                    method, path, json_body=json_body, idempotency_key=idempotency_key
                )
            if not result.get("ok") and result.get("status") == 503:
                # Do not replay this operation: UNAVAILABLE can be ambiguous.
                # Future operations use REST, so the bot recovers without duplicates.
                self._grpc_disabled = True
                self.grpc_status = "rest_fallback:rpc_unavailable"
            return result
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Initialization/reflection and local encoding failures are detected
            # before the RPC is sent, so REST fallback is safe here.
            if not self.grpc_ready:
                log.warning("Anarchy gRPC unavailable; falling back to REST for %s.", rpc_name)
                self._grpc_disabled = True
                self.grpc_status = f"rest_fallback:{type(exc).__name__}"
                return await super().request(
                    method, path, json_body=json_body, idempotency_key=idempotency_key
                )
            # Once a write may have reached Anarchy, never replay it automatically.
            self._grpc_disabled = True
            self.grpc_status = f"rest_fallback:rpc_error_{type(exc).__name__}"
            log.exception("Anarchy gRPC request failed; subsequent requests will use REST (%s).", rpc_name)
            return {"ok": False, "status": 503, "data": {}, "error_code": "grpc_transport_error"}

    async def get_bot_identity(self) -> dict[str, Any] | None:
        result = await self.request("GET", "/me")
        if not result.get("ok"):
            log.warning("Anarchy identity lookup failed with status %s", result.get("status"))
            return None
        data = result.get("data")
        if not isinstance(data, dict):
            return None
        identity = data.get("bot") or data.get("profile") or data
        if not isinstance(identity, dict):
            return None
        self.identity = dict(identity)
        mode = str(identity.get("eventsMode") or identity.get("events_mode") or "").casefold()
        webhook = data.get("webhook")
        webhook_url = identity.get("webhookUrl") or identity.get("webhook_url")
        self.webhook_configured = bool(webhook_url or webhook)
        self.events_mode = "webhook" if self.webhook_configured else (mode or "polling")
        return self.identity

    async def health_check(self) -> dict[str, Any]:
        return await self._invoke_rpc("HealthCheck", {})

    async def stream_events(self, after_cursor: str = "0"):
        """Yield (kind, data, cursor) frames from the official server stream."""
        await self._connect_grpc()
        assert self._grpc_channel is not None and self._grpc_service is not None
        method = self._grpc_service.FindMethodByName("StreamEvents")
        request = self._parse_rpc_request(
            method,
            {"after_cursor": str(after_cursor), "batch_size": 50, "heartbeat_interval_secs": 20},
        )
        response_class = message_factory.GetMessageClass(method.output_type)
        call = self._grpc_channel.unary_stream(
            f"/{_SERVICE}/StreamEvents",
            request_serializer=lambda message: message.SerializeToString(),
            response_deserializer=response_class.FromString,
        )
        stream = call(request, metadata=(("x-bot-token", self.token),), timeout=None)
        async for frame in stream:
            active = list(frame.ListFields())
            if not active:
                continue
            frame_field, frame_value = active[0]
            frame_data = json_format.MessageToDict(frame_value, preserving_proto_field_name=False)
            frame_kind = frame_field.name.casefold()
            if "event" in frame_kind:
                payload = frame_data.get("payloadJson") or frame_data.get("payload_json")
                if not isinstance(payload, str):
                    log.warning("Anarchy gRPC event frame has no JSON payload.")
                    continue
                try:
                    event = json.loads(payload)
                except json.JSONDecodeError:
                    log.warning("Anarchy gRPC returned an invalid event payload.")
                    continue
                if isinstance(event, dict):
                    yield ("event", event, str(frame_data.get("seq") or ""))
            elif "heartbeat" in frame_kind:
                yield ("heartbeat", frame_data, str(frame_data.get("cursor") or ""))
            elif "gap" in frame_kind:
                yield ("gap", frame_data, str(frame_data.get("cursor") or frame_data.get("newCursor") or ""))
            else:
                log.debug("Ignoring unknown Anarchy gRPC stream frame: %s", frame_field.name)
