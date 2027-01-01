"""Owner-governed recursive improvement for Stella.

The loop stores aggregate counters only, proposes guidance from a fixed allowlist,
and never edits source code, executes user-provided rules, or deploys itself.
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import hashlib
import json
import logging
import re
import time
from typing import Any

log = logging.getLogger("stella.recursive_improvement")

STATE_ROOM = "__stella_internal__"
STATE_KEY = "recursive_improvement:v1"
SCHEMA_VERSION = 1
MAX_PROPOSALS = 8
MAX_ACTIVE_RULES = 2
FEEDBACK_COOLDOWN_SECONDS = 90.0
MAX_FEEDBACK_ACTORS = 2048

FEEDBACK_TYPES = frozenset({
    "correcta", "incorrecta", "incompleta", "larga", "corta", "tono", "repetitiva",
})

# The model can only receive guidance shipped in code and approved by SINNER_UID.
# Proposal text or user feedback can never become a prompt instruction.
IMPROVEMENT_RULES: dict[str, dict[str, str]] = {
    "verify_accuracy": {
        "title": "Verificación de precisión",
        "guidance": (
            "Antes de responder, comprueba que los datos, las inferencias y la conclusión "
            "sean coherentes. Distingue hechos de estimaciones y reconoce lo que no puedas verificar."
        ),
        "reason": "Se acumularon varias valoraciones de respuestas incorrectas.",
    },
    "complete_answers": {
        "title": "Cobertura de la petición",
        "guidance": (
            "Antes de enviar, revisa que hayas atendido cada parte de la petición y sus "
            "condiciones. No sustituyas una parte solicitada por una respuesta genérica."
        ),
        "reason": "Se acumularon varias valoraciones de respuestas incompletas.",
    },
    "concise_answers": {
        "title": "Extensión más ajustada",
        "guidance": (
            "Prioriza la respuesta directa y elimina repeticiones. Amplía solo cuando el "
            "asunto, la precisión o las condiciones solicitadas lo requieran."
        ),
        "reason": "Se acumularon varias valoraciones de respuestas demasiado largas.",
    },
    "tone_alignment": {
        "title": "Ajuste de tono",
        "guidance": (
            "Adapta el tono a la intención y al contexto del mensaje actual. Evita sonar "
            "excesivamente formal, defensiva o entusiasta cuando la conversación no lo pide."
        ),
        "reason": "Se acumularon varias valoraciones de tono poco adecuado.",
    },
    "varied_wording": {
        "title": "Variedad de redacción",
        "guidance": (
            "Evita repetir aperturas, cierres y estructuras de respuestas recientes. "
            "Conserva claridad y naturalidad sin variar palabras solo por variar."
        ),
        "reason": "Se acumularon varias valoraciones de respuestas repetitivas.",
    },
}

_FEEDBACK_TO_RULE = {
    "incorrecta": "verify_accuracy",
    "incompleta": "complete_answers",
    "larga": "concise_answers",
    "corta": "complete_answers",
    "tono": "tone_alignment",
    "repetitiva": "varied_wording",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_count(value: Any) -> int:
    try:
        return max(0, min(1_000_000_000, int(value)))
    except (TypeError, ValueError, OverflowError):
        return 0


def _default_state() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "enabled": True,
        "metrics": {
            "turns": 0, "successes": 0, "provider_failures": 0,
            "empty_responses": 0, "fallback_responses": 0, "actions": 0,
            "latency_ms_total": 0,
        },
        "feedback_totals": {kind: 0 for kind in FEEDBACK_TYPES},
        "window": {
            "turns": 0,
            "feedback": {kind: 0 for kind in FEEDBACK_TYPES},
        },
        "proposals": [],
        "active_rule_ids": [],
        "next_sequence": 1,
        "updated_at": _utc_now(),
    }


class RecursiveImprovement:
    """Aggregate feedback, propose bounded improvements, and require owner approval."""

    def __init__(self, store: Any | None = None, *, restore: bool = True) -> None:
        self.store = store
        self._feedback_cooldowns: OrderedDict[str, float] = OrderedDict()
        self._last_persist = 0.0
        self.state = _default_state()
        if restore:
            self._restore()

    def restore(self) -> None:
        """Load durable state after the host has initialized the local store."""
        self.state = _default_state()
        self._restore()

    def _restore(self) -> None:
        getter = getattr(self.store, "get_setting", None)
        if not callable(getter):
            return
        try:
            raw = getter(STATE_ROOM, STATE_KEY, "")
            saved = json.loads(raw) if raw else None
            if not isinstance(saved, dict) or int(saved.get("schema_version", 0)) != SCHEMA_VERSION:
                return
            defaults = _default_state()
            self.state["enabled"] = saved.get("enabled") is not False
            saved_metrics = saved.get("metrics", {})
            for key in defaults["metrics"]:
                self.state["metrics"][key] = _safe_count(saved_metrics.get(key, 0))
            totals = saved.get("feedback_totals", {})
            window = saved.get("window", {})
            for kind in FEEDBACK_TYPES:
                self.state["feedback_totals"][kind] = _safe_count(totals.get(kind, 0))
                self.state["window"]["feedback"][kind] = _safe_count(
                    (window.get("feedback") or {}).get(kind, 0)
                )
            self.state["window"]["turns"] = _safe_count(window.get("turns", 0))
            requested_active_rules = [
                rule_id for rule_id in saved.get("active_rule_ids", [])
                if rule_id in IMPROVEMENT_RULES
            ][:MAX_ACTIVE_RULES]
            proposals = []
            seen_proposal_ids: set[str] = set()
            for item in saved.get("proposals", [])[-MAX_PROPOSALS:]:
                if not isinstance(item, dict):
                    continue
                rule_id = str(item.get("rule_id") or "")
                proposal_id = str(item.get("id") or "")
                status = str(item.get("status") or "")
                if (
                    rule_id not in IMPROVEMENT_RULES
                    or not re.fullmatch(r"RI-\d{4,9}", proposal_id)
                    or proposal_id in seen_proposal_ids
                    or status not in {"pending", "approved", "rejected", "reverted"}
                ):
                    continue
                seen_proposal_ids.add(proposal_id)
                safe_item = {
                    "id": proposal_id,
                    "rule_id": rule_id,
                    "title": IMPROVEMENT_RULES[rule_id]["title"],
                    "rationale": IMPROVEMENT_RULES[rule_id]["reason"],
                    "evidence": {
                        kind: _safe_count((item.get("evidence") or {}).get(kind, 0))
                        for kind in FEEDBACK_TYPES
                    },
                    "status": status,
                    "created_at": str(item.get("created_at") or "")[:40],
                }
                if item.get("approved_at"):
                    safe_item["approved_at"] = str(item.get("approved_at"))[:40]
                if item.get("resolved_at"):
                    safe_item["resolved_at"] = str(item.get("resolved_at"))[:40]
                proposals.append(safe_item)
            self.state["proposals"] = proposals
            approved_rules = {
                item["rule_id"] for item in proposals if item["status"] == "approved"
            }
            self.state["active_rule_ids"] = [
                rule_id for rule_id in requested_active_rules if rule_id in approved_rules
            ][:MAX_ACTIVE_RULES]
            largest_sequence = max(
                (int(item["id"].split("-", 1)[1]) for item in proposals),
                default=0,
            )
            self.state["next_sequence"] = max(
                1,
                _safe_count(saved.get("next_sequence", 1)),
                largest_sequence + 1,
            )
            self.state["updated_at"] = str(saved.get("updated_at") or _utc_now())[:40]
        except Exception as exc:
            log.warning("Recursive-improvement state restore failed (%s).", type(exc).__name__)

    def _persist(self, *, force: bool = False) -> bool:
        setter = getattr(self.store, "set_setting", None)
        if not callable(setter):
            return False
        now = time.monotonic()
        if not force and now - self._last_persist < 60.0:
            return True
        self.state["updated_at"] = _utc_now()
        try:
            payload = json.dumps(
                self.state, ensure_ascii=False, separators=(",", ":")
            )
            setter(STATE_ROOM, STATE_KEY, payload)
            self._last_persist = now
            return True
        except Exception as exc:
            log.warning("Recursive-improvement state persistence failed (%s).", type(exc).__name__)
            return False

    @property
    def enabled(self) -> bool:
        return bool(self.state.get("enabled", True))

    def record_turn(
        self,
        outcome: str,
        *,
        duration_ms: int | float = 0,
        mode: str = "conversation",
    ) -> None:
        """Record aggregate runtime outcomes without retaining text, room IDs or UIDs."""
        if not self.enabled:
            return
        outcome_key = str(outcome or "").casefold()
        allowed = {
            "success", "provider_unavailable", "empty_response",
            "fallback", "action", "silent",
        }
        if outcome_key not in allowed:
            outcome_key = "silent"
        metrics = self.state["metrics"]
        metrics["turns"] = min(1_000_000_000, metrics["turns"] + 1)
        self.state["window"]["turns"] = min(
            1_000_000_000, self.state["window"]["turns"] + 1
        )
        if outcome_key == "success":
            metrics["successes"] = min(1_000_000_000, metrics["successes"] + 1)
        elif outcome_key == "action":
            metrics["actions"] = min(1_000_000_000, metrics["actions"] + 1)
        elif outcome_key == "provider_unavailable":
            metrics["provider_failures"] = min(
                1_000_000_000, metrics["provider_failures"] + 1
            )
        elif outcome_key == "empty_response":
            metrics["empty_responses"] = min(
                1_000_000_000, metrics["empty_responses"] + 1
            )
        elif outcome_key == "fallback":
            metrics["fallback_responses"] = min(
                1_000_000_000, metrics["fallback_responses"] + 1
            )
        try:
            latency = max(0, min(120_000, int(float(duration_ms))))
        except (TypeError, ValueError, OverflowError):
            latency = 0
        metrics["latency_ms_total"] = min(
            9_000_000_000_000,
            metrics["latency_ms_total"] + latency,
        )
        self._persist()

    def submit_feedback(
        self,
        kind: str,
        actor_uid: str,
        *,
        now: float | None = None,
    ) -> str:
        """Accept one fixed-category rating per account per cooldown window."""
        if not self.enabled:
            return "paused"
        feedback_kind = str(kind or "").strip().casefold()
        uid = str(actor_uid or "").strip()
        if feedback_kind not in FEEDBACK_TYPES or not uid:
            return "invalid"
        stamp = time.monotonic() if now is None else float(now)
        digest = hashlib.sha256(uid.encode("utf-8", "replace")).hexdigest()[:20]
        previous = self._feedback_cooldowns.get(digest)
        if previous is not None and stamp - previous < FEEDBACK_COOLDOWN_SECONDS:
            return "cooldown"
        self._feedback_cooldowns[digest] = stamp
        self._feedback_cooldowns.move_to_end(digest)
        while len(self._feedback_cooldowns) > MAX_FEEDBACK_ACTORS:
            self._feedback_cooldowns.popitem(last=False)

        self.state["feedback_totals"][feedback_kind] = min(
            1_000_000_000,
            self.state["feedback_totals"][feedback_kind] + 1,
        )
        self.state["window"]["feedback"][feedback_kind] = min(
            1_000_000_000,
            self.state["window"]["feedback"][feedback_kind] + 1,
        )
        self._maybe_generate_proposal()
        self._persist(force=True)
        return "accepted"

    def _choose_rule(self) -> str | None:
        counts = self.state["window"]["feedback"]
        candidates = [
            (count, kind) for kind, count in counts.items()
            if kind != "correcta"
            and count >= 2
            and _FEEDBACK_TO_RULE.get(kind) not in self.state["active_rule_ids"]
        ]
        if not candidates:
            return None
        # Prefer a repeated and specific signal. Stable tie-breaking keeps the
        # analyzer deterministic and easy to test.
        candidates.sort(key=lambda item: (-item[0], item[1]))
        return _FEEDBACK_TO_RULE[candidates[0][1]]

    def _maybe_generate_proposal(self) -> dict[str, Any] | None:
        if not self.enabled or any(
            item.get("status") == "pending" for item in self.state["proposals"]
        ):
            return None
        rule_id = self._choose_rule()
        if not rule_id:
            return None
        rule = IMPROVEMENT_RULES[rule_id]
        sequence = max(1, _safe_count(self.state.get("next_sequence", 1)))
        self.state["next_sequence"] = sequence + 1
        proposal = {
            "id": f"RI-{sequence:04d}",
            "rule_id": rule_id,
            "title": rule["title"],
            "rationale": rule["reason"],
            "evidence": {
                kind: _safe_count(value)
                for kind, value in self.state["window"]["feedback"].items()
            },
            "status": "pending",
            "created_at": _utc_now(),
        }
        existing = self.state["proposals"]
        protected_ids = {
            item["id"] for item in existing
            if item["status"] == "pending"
            or (item["status"] == "approved" and item["rule_id"] in self.state["active_rule_ids"])
        }
        protected = [item for item in existing if item["id"] in protected_ids]
        history = [item for item in existing if item["id"] not in protected_ids]
        history_slots = max(0, MAX_PROPOSALS - len(protected) - 1)
        retained = history[-history_slots:] if history_slots else []
        self.state["proposals"] = sorted(
            retained + protected + [proposal],
            key=lambda item: int(item["id"].split("-", 1)[1]),
        )
        self.state["window"]["feedback"] = {kind: 0 for kind in FEEDBACK_TYPES}
        self.state["window"]["turns"] = 0
        log.info("Recursive-improvement proposal created: id=%s rule=%s", proposal["id"], rule_id)
        return dict(proposal)

    def analyze(self) -> dict[str, Any] | None:
        """Run the local deterministic analyzer; no provider call or user text is used."""
        existing = next(
            (item for item in reversed(self.state["proposals"]) if item.get("status") == "pending"),
            None,
        )
        if existing:
            return dict(existing)
        proposal = self._maybe_generate_proposal()
        if proposal is not None:
            self._persist(force=True)
        return proposal

    def approve(self, proposal_id: str) -> str:
        candidate = self._find_proposal(proposal_id)
        if candidate is None or candidate["status"] != "pending":
            return "not_found"
        rule_id = candidate["rule_id"]
        if rule_id not in self.state["active_rule_ids"]:
            if len(self.state["active_rule_ids"]) >= MAX_ACTIVE_RULES:
                return "limit"
            self.state["active_rule_ids"].append(rule_id)
        candidate["status"] = "approved"
        candidate["approved_at"] = _utc_now()
        self._persist(force=True)
        return "approved"

    def reject(self, proposal_id: str) -> str:
        candidate = self._find_proposal(proposal_id)
        if candidate is None or candidate["status"] != "pending":
            return "not_found"
        candidate["status"] = "rejected"
        candidate["resolved_at"] = _utc_now()
        self._persist(force=True)
        return "rejected"

    def rollback(self, proposal_id: str) -> str:
        candidate = self._find_proposal(proposal_id)
        if candidate is None or candidate["status"] != "approved":
            return "not_found"
        rule_id = candidate["rule_id"]
        still_approved = any(
            item.get("id") != candidate["id"]
            and item.get("rule_id") == rule_id
            and item.get("status") == "approved"
            for item in self.state["proposals"]
        )
        if not still_approved:
            self.state["active_rule_ids"] = [
                item for item in self.state["active_rule_ids"] if item != rule_id
            ]
        candidate["status"] = "reverted"
        candidate["resolved_at"] = _utc_now()
        self._persist(force=True)
        return "reverted"

    def _find_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        clean = str(proposal_id or "").strip().upper()
        if not re.fullmatch(r"RI-\d{4,9}", clean):
            return None
        return next(
            (item for item in self.state["proposals"] if item.get("id") == clean),
            None,
        )

    def pause(self) -> None:
        self.state["enabled"] = False
        self._persist(force=True)

    def resume(self) -> None:
        self.state["enabled"] = True
        self._persist(force=True)

    def guidance(self) -> str:
        """Return only code-defined, owner-approved rules; never arbitrary stored text."""
        if not self.enabled:
            return ""
        rules = [
            IMPROVEMENT_RULES[rule_id]["guidance"]
            for rule_id in self.state["active_rule_ids"]
            if rule_id in IMPROVEMENT_RULES
        ][:MAX_ACTIVE_RULES]
        if not rules:
            return ""
        return "\n".join(f"- {rule}" for rule in rules)[:900]

    def status(self) -> str:
        metrics = self.state["metrics"]
        proposals = self.state["proposals"]
        pending = next(
            (item for item in reversed(proposals) if item.get("status") == "pending"),
            None,
        )
        active_titles = [
            IMPROVEMENT_RULES[item]["title"]
            for item in self.state["active_rule_ids"]
            if item in IMPROVEMENT_RULES
        ]
        lines = [
            "✦ AUTO-MEJORA RECURSIVA",
            f"Estado: {'activa' if self.enabled else 'pausada'}",
            f"Turnos observados: {metrics['turns']} · respuestas enviadas: {metrics['successes']} · acciones solicitadas: {metrics['actions']}",
            f"Fallos de proveedor: {metrics['provider_failures']} · respuestas vacías: {metrics['empty_responses']} · contingencias: {metrics['fallback_responses']}",
            f"Feedback: " + ", ".join(
                f"{kind} {self.state['feedback_totals'][kind]}"
                for kind in sorted(FEEDBACK_TYPES)
            ),
            f"Mejoras activas: {', '.join(active_titles) if active_titles else 'ninguna'}",
        ]
        if pending:
            lines.append(
                f"Pendiente: {pending['id']} · {pending['title']} · "
                f"{pending['rationale']}"
            )
        else:
            lines.append("Pendiente: ninguna propuesta.")
        lines.append(
            "Límites: propuestas cerradas, pruebas y aprobación del propietario; "
            "sin reescritura de código ni despliegues autónomos."
        )
        return "\n".join(lines)

    def latest_proposals(self, limit: int = 5) -> list[dict[str, Any]]:
        bounded = max(1, min(8, int(limit)))
        return [
            dict(item) for item in self.state["proposals"][-bounded:]
        ]
