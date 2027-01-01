from __future__ import annotations

from datetime import datetime, timezone

from scripts.pip_audit_guard import (
    EXCEPTION_EXPIRES_AT,
    PILLOW_ADVISORY_ID,
    is_temporary_pillow_exception_allowed,
)


def _report(*findings):
    dependencies = []
    for package, version, advisory, fixes in findings:
        dependencies.append({
            "name": package,
            "version": version,
            "vulns": [{
                "id": advisory,
                "fix_versions": list(fixes),
            }],
        })
    return {"dependencies": dependencies}


def _before_expiry():
    return datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)


def test_only_exact_pillow_advisory_is_temporarily_allowed():
    report = _report(("Pillow", "13.0.0", PILLOW_ADVISORY_ID, []))

    assert is_temporary_pillow_exception_allowed(
        report, event_name="pull_request", now=_before_expiry()
    )
    assert is_temporary_pillow_exception_allowed(
        report, event_name="push", now=_before_expiry()
    )


def test_local_and_scheduled_audits_remain_strict():
    report = _report(("Pillow", "13.0.0", PILLOW_ADVISORY_ID, []))

    for event in ("", "schedule", "workflow_dispatch", "release"):
        assert not is_temporary_pillow_exception_allowed(
            report, event_name=event, now=_before_expiry()
        )


def test_exception_expires_at_the_exact_utc_deadline():
    report = _report(("Pillow", "13.0.0", PILLOW_ADVISORY_ID, []))

    assert EXCEPTION_EXPIRES_AT == datetime(2027, 1, 4, tzinfo=timezone.utc)
    assert not is_temporary_pillow_exception_allowed(
        report, event_name="push", now=EXCEPTION_EXPIRES_AT
    )


def test_any_additional_or_different_vulnerability_still_fails():
    pillow = ("Pillow", "13.0.0", PILLOW_ADVISORY_ID, [])
    other = ("httpx", "0.29.0", "CVE-2099-0001", [])
    assert not is_temporary_pillow_exception_allowed(
        _report(pillow, other), event_name="push", now=_before_expiry()
    )
    assert not is_temporary_pillow_exception_allowed(
        _report(("Pillow", "13.0.0", "CVE-2099-0001", [])),
        event_name="push",
        now=_before_expiry(),
    )


def test_updated_pillow_or_available_fix_is_never_ignored():
    assert not is_temporary_pillow_exception_allowed(
        _report(("Pillow", "13.1.0", PILLOW_ADVISORY_ID, [])),
        event_name="push",
        now=_before_expiry(),
    )
    assert not is_temporary_pillow_exception_allowed(
        _report(("Pillow", "13.0.0", PILLOW_ADVISORY_ID, ["13.1.0"])),
        event_name="push",
        now=_before_expiry(),
    )


def test_malformed_audit_report_fails_closed():
    assert not is_temporary_pillow_exception_allowed(
        {"dependencies": "invalid"},
        event_name="push",
        now=_before_expiry(),
    )
    assert not is_temporary_pillow_exception_allowed(
        {"unexpected": []},
        event_name="push",
        now=_before_expiry(),
    )
