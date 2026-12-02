from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from collections import OrderedDict
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from stella.bot import StellaBot
from stella.boot import IMPORT_STARTED_AT
from stella.config import Settings, get_gemini_api_key
from stella.platform import AnarchyClient
from stella.storage import Store
from stella.economy_memory import QdrantEconomyMemory
from stella.metrics import render_prometheus_metrics
from stella.storage_manager import verify_sqlite_database

class _LocalTimeFormatter(logging.Formatter):
    """Format Render log timestamps in the configured local timezone."""

    def __init__(self, fmt: str, timezone_name: str) -> None:
        super().__init__(fmt)
        try:
            self._timezone = ZoneInfo(timezone_name)
        except Exception:
            self._timezone = timezone.utc

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        timestamp = datetime.fromtimestamp(record.created, self._timezone)
        rendered = timestamp.strftime(datefmt or "%Y-%m-%d %H:%M:%S")
        return f"{rendered},{int(record.msecs):03d} {timestamp.strftime('%z')}"


_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format=_LOG_FORMAT,
)
_log_timezone = os.getenv(
    "STELLA_LOG_TIMEZONE",
    os.getenv("STELLA_AUDIT_TIMEZONE", "America/Santiago"),
).strip() or "UTC"
_log_formatter = _LocalTimeFormatter(_LOG_FORMAT, _log_timezone)
for _handler in logging.getLogger().handlers:
    _handler.setFormatter(_log_formatter)
for noisy_http_logger in ("httpx", "httpcore", "uvicorn.access"):
    logging.getLogger(noisy_http_logger).setLevel(logging.WARNING)

log = logging.getLogger("stella")

settings = Settings.from_env()
store = Store(settings.database_path)
platform = AnarchyClient(settings.api_base, settings.community_bot_token or settings.bot_token)
bot = StellaBot(settings, store, platform)

MAX_WEBHOOK_BODY_BYTES = 256 * 1024
SIGNATURE_TOLERANCE_SECONDS = 300
SEEN_EVENTS_LIMIT = 3000
seen_events: OrderedDict[str, float] = OrderedDict()
event_locks: dict[str, asyncio.Lock] = {}
PROCESS_STARTED_AT = IMPORT_STARTED_AT
METRICS: dict[str, float] = {
    "webhook_events": 0,
    "webhook_dispatch_completed": 0,
    "webhook_dispatch_failures": 0,
    "text_messages_received": 0,
    "commands_received": 0,
    "ai_requests": 0,
    "messages_sent": 0,
    "api_requests": 0,
}
bot.metrics = METRICS


def log_bot_identity(identity: dict[str, Any] | None) -> None:
    """Log only the authenticated bot's public identifiers, never its token."""
    if not identity:
        log.warning("Could not resolve Stella's Anarchy identity during startup.")
        return
    bot_id = str(identity.get("botId") or identity.get("bot_id") or "").strip()
    account_uid = str(identity.get("uid") or "").strip()
    bot_name = str(identity.get("name") or identity.get("nickname") or "Stella").strip()
    bot_kind = str(identity.get("kind") or "unknown").strip()
    read_all_messages = identity.get("readAllMessages")
    if not bot_id:
        log.warning("Anarchy authenticated the token but returned no botId.")
        return
    log.info(
        "Anarchy identity verified at startup: name=%s kind=%s readAllMessages=%s botId=%s uid=%s",
        bot_name[:80],
        bot_kind,
        read_all_messages if read_all_messages is not None else "unknown",
        bot_id,
        account_uid or "unavailable",
    )


async def _memory_maintenance_loop() -> None:
    """Run retention cleanup independently of incoming chat traffic."""
    interval = max(60, min(3600, int(os.getenv("MEMORY_MAINTENANCE_INTERVAL_SECONDS", "900"))))
    while True:
        try:
            await bot.cleanup_memory()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("Automatic memory maintenance failed (%s).", type(exc).__name__)
        await asyncio.sleep(interval)


async def _economy_restore_loop(economy_memory: QdrantEconomyMemory) -> None:
    """Retry the durable economy restore without taking the chat service offline."""
    while not economy_memory.ready:
        await asyncio.sleep(60)
        try:
            result = await asyncio.to_thread(economy_memory.restore_or_bootstrap, store)
            log.info("Permanent economy storage recovered: mode=%s", result.get("mode", "unknown"))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning(
                "Economy storage remains unavailable; chat service stays online (%s).",
                type(exc).__name__,
            )


@asynccontextmanager
async def lifespan(_: FastAPI):
    store.initialize()
    store.cleanup_expired()
    economy_memory = QdrantEconomyMemory()
    # Attach the store before connecting so economy writes fail closed while the
    # remote ledger is unavailable instead of silently committing unreplicated balances.
    store.economy_memory = economy_memory
    try:
        result = await asyncio.to_thread(economy_memory.restore_or_bootstrap, store)
        log.info(
            "Permanent economy storage ready: mode=%s status=%s",
            result.get("mode", "unknown"),
            economy_memory.status,
        )
    except Exception as exc:
        # Qdrant is not a prerequisite for receiving messages, commands or AI replies.
        # Economy mutations remain protected by Store._persist_economy until restore succeeds.
        log.error(
            "Economy storage unavailable at startup; Stella will continue in degraded mode (%s).",
            type(exc).__name__,
        )

    maintenance_task = asyncio.create_task(
        _memory_maintenance_loop(),
        name="stella-memory-maintenance",
    )
    economy_recovery_task = asyncio.create_task(
        _economy_restore_loop(economy_memory),
        name="stella-economy-recovery",
    )
    archive = getattr(bot, "room_archive", None)
    start_archive_worker = getattr(archive, "start_worker", None)
    if callable(start_archive_worker):
        start_archive_worker()
    try:
        # Resolve the bot ID before it joins any room; no chat command is required.
        identity = await platform.get_bot_identity()
        log_bot_identity(identity)
        yield
    finally:
        maintenance_task.cancel()
        economy_recovery_task.cancel()
        try:
            await asyncio.gather(
                maintenance_task,
                economy_recovery_task,
                return_exceptions=True,
            )
        finally:
            await bot.close()
            economy_memory.close()


docs_enabled = os.getenv("API_DOCS_ENABLED", "").strip().casefold() in {"1", "true", "yes", "on"}
app = FastAPI(
    title="Stella · Anarchy Community Bot",
    lifespan=lifespan,
    docs_url="/docs" if docs_enabled else None,
    redoc_url="/redoc" if docs_enabled else None,
    openapi_url="/openapi.json" if docs_enabled else None,
)


def verify_signature(raw: bytes, timestamp: str, signature: str, secret: str) -> bool:
    if not raw or not timestamp or not signature or not secret:
        return False
    try:
        stamp = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs(time.time() - stamp) > SIGNATURE_TOLERANCE_SECONDS:
        return False
    supplied = signature.strip()
    if supplied.startswith("v1="):
        supplied = supplied[3:]
    expected = hmac.new(
        secret.encode("utf-8"),
        timestamp.encode("ascii") + b"." + raw,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, supplied)


def _event_key(event: dict[str, Any], raw: bytes) -> str:
    value = event.get("eventId") or event.get("id")
    return str(value).strip() if value else hashlib.sha256(raw).hexdigest()


async def receive_webhook(request: Request) -> dict[str, bool]:
    if not settings.webhook_secret:
        raise HTTPException(status_code=503, detail="Webhook secret is not configured.")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_WEBHOOK_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Webhook payload too large.")
        chunks.append(chunk)
    raw = b"".join(chunks)
    timestamp = request.headers.get("X-Anarchy-Bot-Timestamp", "")
    signature = request.headers.get("X-Anarchy-Bot-Signature", "")
    if not verify_signature(raw, timestamp, signature, settings.webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")
    try:
        event = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")
    if not isinstance(event, dict):
        raise HTTPException(status_code=400, detail="Webhook payload must be an object.")

    now = time.monotonic()
    while seen_events and now - next(iter(seen_events.values())) > 900:
        expired_key, _ = seen_events.popitem(last=False)
        expired_lock = event_locks.get(expired_key)
        if expired_lock is not None and not expired_lock.locked():
            event_locks.pop(expired_key, None)
    # Failed deliveries are intentionally absent from seen_events; release their
    # idle locks on a later request so repeated transient failures cannot grow RAM.
    for old_key, old_lock in list(event_locks.items()):
        if old_key not in seen_events and not old_lock.locked():
            event_locks.pop(old_key, None)
    key = _event_key(event, raw)

    # Serialize deliveries of the same event. Do not mark it as seen until the
    # handler has completed: a transient failure must remain retryable by Anarchy.
    lock = event_locks.setdefault(key, asyncio.Lock())
    async with lock:
        now = time.monotonic()
        if key in seen_events:
            return {"ok": True, "duplicate": True}
        while seen_events and now - next(iter(seen_events.values())) > 900:
            expired_key, _ = seen_events.popitem(last=False)
            expired_lock = event_locks.get(expired_key)
            if expired_lock is not None and not expired_lock.locked():
                event_locks.pop(expired_key, None)

        METRICS["webhook_events"] += 1
        event_type = str(event.get("type") or "").casefold()
        message = event.get("message")
        message = message if isinstance(message, dict) else {}
        if event_type in {"message", "message.created", "message_create"}:
            METRICS["text_messages_received"] += 1
            content = str(message.get("content") or message.get("text") or "")
            command_prefixes = tuple(dict.fromkeys((settings.command_prefix, "!", "-", "/")))
            detected_prefix = next(
                (prefix for prefix in command_prefixes if prefix and content.startswith(prefix)),
                None,
            )
            if detected_prefix:
                METRICS["commands_received"] += 1
                command = content.split(maxsplit=1)[0].casefold()
                if command in {detected_prefix + "ia", detected_prefix + "asistente"}:
                    METRICS["ai_requests"] += 1
        try:
            await bot.handle_event(event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            METRICS["webhook_dispatch_failures"] += 1
            log.exception("Event processing failed; event id=%s", key[:80])
            raise HTTPException(
                status_code=503,
                detail="Event processing failed; the delivery may be retried.",
            ) from exc

        METRICS["webhook_dispatch_completed"] += 1
        seen_events[key] = time.monotonic()
        while len(seen_events) > SEEN_EVENTS_LIMIT:
            expired_key, _ = seen_events.popitem(last=False)
            expired_lock = event_locks.get(expired_key)
            if expired_lock is not None and not expired_lock.locked():
                event_locks.pop(expired_key, None)
        return {"ok": True}


@app.get("/")
async def root() -> dict[str, str]:
    return {"name": "Stella", "status": "online"}


@app.head("/")
async def root_head() -> Response:
    """Allow HTTP monitors configured to use HEAD instead of GET."""
    return Response(status_code=200)


@app.head("/health")
async def health_head() -> Response:
    """HEAD-compatible liveness endpoint for HTTP monitoring services."""
    response = await health()
    return Response(status_code=response.status_code)


@app.get("/health")
async def health() -> JSONResponse:
    """Liveness and privacy-safe component diagnostics for Render and operators."""
    database = verify_sqlite_database(settings.database_path)
    database_ok = bool(database.get("ok"))
    economy_memory = getattr(store, "economy_memory", None)
    economy_ok = bool(economy_memory is not None and getattr(economy_memory, "ready", False))
    # Liveness must reflect the chat process and local database, not optional Qdrant.
    # Qdrant degradation is reported separately and must not trigger Render restarts.
    service_ok = database_ok
    service_status = "healthy" if economy_ok else "degraded"
    vector_memory = getattr(bot, "vector_memory", None)
    vector_status = (
        str(getattr(vector_memory, "status", "no inicializada"))
        if vector_memory is not None else "no inicializada"
    )
    room_archive = getattr(bot, "room_archive", None)
    room_archive_status = (
        str(getattr(room_archive, "status", "no inicializado"))
        if room_archive is not None else "no inicializado"
    )
    vector_diagnostics = (
        getattr(vector_memory, "diagnostics", {})
        if vector_memory is not None else {}
    )
    voice = getattr(bot, "voice", None)
    voice_diagnostics: dict[str, Any] = {}
    try:
        value = getattr(voice, "diagnostics", {}) if voice is not None else {}
        voice_diagnostics = value if isinstance(value, dict) else {}
    except Exception as exc:
        log.warning("Voice diagnostics failed (%s).", type(exc).__name__)
        voice_diagnostics = {"status": "diagnostics_unavailable"}
    ai_configured = bool(
        (
            os.getenv("CLOUDFLARE_AI_GATEWAY_TOKEN", "").strip()
            and (
                os.getenv("CLOUDFLARE_AI_GATEWAY_URL")
                or "https://anarchy-worker.jeanblanco774.workers.dev/internal/infer"
            ).strip()
        )
        or get_gemini_api_key()
        or os.getenv("GROQ_API_KEY", "").strip()
        or os.getenv("ZAI_API_KEY", "").strip()
    )
    ai_core = getattr(bot, "ai_core", None)
    ai_diagnostics = {}
    diagnostics_func = getattr(ai_core, "provider_diagnostics", None)
    if callable(diagnostics_func):
        try:
            ai_diagnostics = diagnostics_func()
        except Exception as exc:
            log.warning("AI provider diagnostics failed (%s).", type(exc).__name__)
            ai_diagnostics = {"status": "diagnostics_unavailable"}
    payload = {
        "ok": service_ok,
        "status": service_status if service_ok else "unhealthy",
        "bot": "Stella",
        "version": settings.version,
        "uptime_seconds": max(0, int(time.monotonic() - PROCESS_STARTED_AT)),
        "checks": {
            "database": str(database.get("integrity", "unknown")),
            "anarchy_token_configured": bool(settings.bot_token),
            "webhook_secret_configured": bool(settings.webhook_secret),
            "ai_provider_configured": ai_configured,
            "ai_providers": ai_diagnostics,
            "vector_memory": vector_status,
            "vector_memory_diagnostics": vector_diagnostics,
            "economy_storage": getattr(economy_memory, "status", "not restored"),
            "economy_storage_ready": economy_ok,
            "economy_storage_diagnostics": getattr(economy_memory, "diagnostics", {}),
            "room_archive": room_archive_status,
            "room_archive_diagnostics": (
                getattr(room_archive, "diagnostics", {})
                if room_archive is not None else {}
            ),
            "voice": voice_diagnostics,
        },
    }
    # Render and other HTTP monitors must receive a failing status when the
    # database is unhealthy; a JSON field alone is not enough for health checks.
    return JSONResponse(status_code=200 if service_ok else 503, content=payload)


@app.get("/ready")
async def readiness():
    """Readiness check: required Anarchy credentials and SQLite must be available."""
    database = verify_sqlite_database(settings.database_path)
    missing: list[str] = []
    if not settings.bot_token:
        missing.append("ANARCHY_BOT_TOKEN")
    if not settings.webhook_secret:
        missing.append("ANARCHY_WEBHOOK_SECRET")
    if not database.get("ok"):
        missing.append("database")
    # Qdrant backs durable economy data but is not required for chat readiness.
    # Economy commands fail closed until its exact ledger has been restored.
    ready = not missing
    return JSONResponse(
        status_code=200 if ready else 503,
        content={"ready": ready, "missing": missing},
    )


@app.get("/metrics")
async def metrics_endpoint(request: Request):
    expected = os.getenv("PROMETHEUS_METRICS_TOKEN", "").strip()
    if expected:
        supplied = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if not hmac.compare_digest(expected, supplied):
            raise HTTPException(status_code=401, detail="Unauthorized")
    ai_core = getattr(bot, "ai_core", None)
    provider_usage = []
    metric_values = dict(METRICS)
    if ai_core is not None:
        core_metrics = getattr(ai_core, "metrics", {})
        if isinstance(core_metrics, dict):
            metric_values.update(core_metrics)
        try:
            provider_usage = ai_core.provider_usage_snapshot()
        except Exception as exc:
            log.warning("AI provider usage metrics failed (%s).", type(exc).__name__)
    body, content_type = render_prometheus_metrics(
        metric_values,
        uptime_seconds=time.monotonic() - PROCESS_STARTED_AT,
        provider_usage=provider_usage,
    )
    return Response(content=body, media_type=content_type)


@app.post("/webhook")
async def webhook(request: Request) -> dict[str, bool]:
    return await receive_webhook(request)


@app.post("/")
async def webhook_root(request: Request) -> dict[str, bool]:
    return await receive_webhook(request)
