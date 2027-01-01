"""Bounded, privacy-safe recursive improvement monitor.

This module observes aggregate health signals and evaluates whether earlier
issues persist or recover. It never reads chat content, calls an AI provider,
changes source code, or deploys anything.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Any


@dataclass(frozen=True)
class ImprovementFinding:
    key: str
    severity: str
    summary: str
    recommendation: str
    consecutive_cycles: int
    state: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "severity": self.severity,
            "summary": self.summary,
            "recommendation": self.recommendation,
            "consecutive_cycles": self.consecutive_cycles,
            "state": self.state,
        }


class RecursiveImprovementMonitor:
    """Turn aggregate runtime signals into bounded, repeatable improvement findings."""

    def __init__(self, *, max_findings: int = 20) -> None:
        self.max_findings = max(1, min(100, int(max_findings)))
        self._active: dict[str, int] = {}
        self._cycle = 0

    @property
    def cycle(self) -> int:
        return self._cycle

    def evaluate(
        self,
        metrics: Mapping[str, Any] | None = None,
        components: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Evaluate one cycle; inputs must be aggregate metrics and status flags only."""
        metrics = metrics or {}
        components = components or {}
        self._cycle += 1

        problems: dict[str, tuple[str, str, str]] = {}
        economy_ready = components.get("economy_storage_ready")
        if economy_ready is False:
            problems["economy_storage"] = (
                "critical",
                "El almacenamiento persistente de economía no está disponible.",
                "Restablecer la conexión con Qdrant y verificar la restauración antes de habilitar cambios de saldo.",
            )

        vector_ready = components.get("vector_memory_ready")
        if vector_ready is False:
            problems["vector_memory"] = (
                "warning",
                "La memoria vectorial no está disponible.",
                "Comprobar conectividad, credenciales y estado de la colección; mantener las respuestas sin afirmar que se guardó memoria.",
            )

        archive_ready = components.get("room_archive_ready")
        if archive_ready is False:
            problems["room_archive"] = (
                "warning",
                "El archivo de salas no está disponible.",
                "Revisar el worker de salida y el destino persistente antes de reiniciar o desplegar.",
            )

        try:
            dispatch_failures = max(0, int(metrics.get("webhook_dispatch_failures", 0) or 0))
        except (TypeError, ValueError, OverflowError):
            dispatch_failures = 0
        if dispatch_failures:
            problems["webhook_dispatch"] = (
                "warning",
                f"Se han registrado {dispatch_failures} fallos de procesamiento de eventos.",
                "Inspeccionar excepciones agregadas y reintentos; conservar el orden por sala y evitar reenvíos duplicados.",
            )

        try:
            archive_failures = max(0, int(components.get("room_archive_write_failures", 0) or 0))
        except (TypeError, ValueError, OverflowError):
            archive_failures = 0
        if archive_failures:
            problems["archive_writes"] = (
                "warning",
                f"El archivo acumula {archive_failures} fallos de escritura.",
                "Comprobar el outbox pendiente y recuperar el destino remoto antes de limpiar la cola.",
            )

        previous = self._active
        current: dict[str, int] = {}
        findings: list[dict[str, Any]] = []
        for key, (severity, summary, recommendation) in list(problems.items())[: self.max_findings]:
            count = previous.get(key, 0) + 1
            current[key] = count
            finding = ImprovementFinding(
                key=key,
                severity=severity,
                summary=summary,
                recommendation=recommendation,
                consecutive_cycles=count,
                state="new" if count == 1 else "persistent",
            )
            findings.append(finding.as_dict())

        for key, count in previous.items():
            if key not in current and len(findings) < self.max_findings:
                findings.append(ImprovementFinding(
                    key=key,
                    severity="info",
                    summary="La condición detectada anteriormente ya no aparece.",
                    recommendation="Mantener la comprobación en los siguientes ciclos para confirmar que la recuperación es estable.",
                    consecutive_cycles=count,
                    state="recovered",
                ).as_dict())

        self._active = current
        return findings

    def status(self) -> dict[str, Any]:
        """Return only monitor metadata; no user or message data is retained."""
        return {
            "cycle": self._cycle,
            "active_findings": len(self._active),
            "active_keys": sorted(self._active),
        }
