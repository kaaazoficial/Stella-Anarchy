"""Fail-closed pip-audit wrapper for one short-lived upstream Pillow advisory.

The exception is limited to the exact Pillow 13.0.0 finding, GitHub push/PR
runs, and a hard UTC expiry. Local and scheduled audits remain fully strict.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import subprocess
import sys
from typing import Any, Sequence

# Pillow's upstream fix is scheduled for the 13.1.0 point release. This
# temporary CI exception expires before the next scheduled weekly audit.
PILLOW_ADVISORY_ID = "CVE-2026-137940"
PILLOW_ADVISORY_VERSION = "13.0.0"
PILLOW_ADVISORY_PACKAGE = "pillow"
EXCEPTION_EXPIRES_AT = datetime(2027, 1, 4, tzinfo=timezone.utc)
ALLOWED_GITHUB_EVENTS = frozenset({"push", "pull_request"})


def _normalize_package_name(value: Any) -> str:
    return str(value or "").strip().lower().replace("_", "-").replace(".", "-")


def _vulnerability_findings(report: dict[str, Any]) -> list[tuple[str, str, str, bool]]:
    """Flatten pip-audit JSON into package/version/advisory/fix-available tuples."""
    dependencies = report.get("dependencies")
    if not isinstance(dependencies, list):
        raise ValueError("pip-audit JSON does not contain a dependencies list")

    findings: list[tuple[str, str, str, bool]] = []
    for dependency in dependencies:
        if not isinstance(dependency, dict):
            raise ValueError("pip-audit JSON contains an invalid dependency record")
        vulnerabilities = dependency.get("vulns", [])
        if not isinstance(vulnerabilities, list):
            raise ValueError("pip-audit JSON contains an invalid vulnerability list")
        for vulnerability in vulnerabilities:
            if not isinstance(vulnerability, dict):
                raise ValueError("pip-audit JSON contains an invalid vulnerability record")
            fixes = vulnerability.get("fix_versions", [])
            if not isinstance(fixes, list):
                raise ValueError("pip-audit JSON contains an invalid fix_versions list")
            findings.append(
                (
                    _normalize_package_name(dependency.get("name")),
                    str(dependency.get("version") or ""),
                    str(vulnerability.get("id") or ""),
                    bool(fixes),
                )
            )
    return findings


def is_temporary_pillow_exception_allowed(
    report: dict[str, Any],
    *,
    event_name: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Allow only one exact, unfixed advisory in eligible CI before hard expiry."""
    event = (event_name if event_name is not None else os.getenv("GITHUB_EVENT_NAME", "")).strip()
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    current_time = current_time.astimezone(timezone.utc)

    if event not in ALLOWED_GITHUB_EVENTS or current_time >= EXCEPTION_EXPIRES_AT:
        return False

    try:
        findings = _vulnerability_findings(report)
    except (TypeError, ValueError):
        return False

    return findings == [
        (
            PILLOW_ADVISORY_PACKAGE,
            PILLOW_ADVISORY_VERSION,
            PILLOW_ADVISORY_ID,
            False,
        )
    ]


def run_audit(args: Sequence[str] | None = None) -> int:
    """Run pip-audit as JSON and preserve strict failure for every other finding."""
    command = [
        sys.executable,
        "-m",
        "pip_audit",
        *(list(args) if args is not None else []),
        "--format=json",
    ]
    completed = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
    )

    if completed.stderr:
        sys.stderr.write(completed.stderr)
    if completed.returncode == 0:
        if completed.stdout:
            sys.stdout.write(completed.stdout)
        return 0

    if completed.returncode != 1:
        if completed.stdout:
            sys.stdout.write(completed.stdout)
        return completed.returncode

    try:
        report = json.loads(completed.stdout)
    except (TypeError, json.JSONDecodeError):
        if completed.stdout:
            sys.stdout.write(completed.stdout)
        sys.stderr.write("pip-audit returned a non-JSON failure; failing closed.\n")
        return completed.returncode

    if is_temporary_pillow_exception_allowed(report):
        sys.stderr.write(
            "WARNING: temporarily allowing only Pillow 13.0.0 / "
            f"{PILLOW_ADVISORY_ID} for GitHub push/PR CI. "
            f"This exception expires at {EXCEPTION_EXPIRES_AT.isoformat()}; "
            "local and scheduled audits remain strict.\n"
        )
        return 0

    sys.stdout.write(completed.stdout)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(run_audit(sys.argv[1:]))
