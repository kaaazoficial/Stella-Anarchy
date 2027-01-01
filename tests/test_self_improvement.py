from __future__ import annotations

from stella.self_improvement import RecursiveImprovementMonitor


def test_monitor_detects_degraded_components_without_sensitive_data():
    monitor = RecursiveImprovementMonitor()
    findings = monitor.evaluate(
        metrics={"webhook_dispatch_failures": 2},
        components={
            "economy_storage_ready": False,
            "vector_memory_ready": False,
            "room_archive_ready": True,
        },
    )

    assert {item["key"] for item in findings} == {
        "economy_storage", "vector_memory", "webhook_dispatch"
    }
    assert all(item["state"] == "new" for item in findings)
    assert all("uid" not in item and "message" not in item for item in findings)


def test_monitor_recursively_tracks_persistence_and_recovery():
    monitor = RecursiveImprovementMonitor()
    first = monitor.evaluate(components={"economy_storage_ready": False})
    second = monitor.evaluate(components={"economy_storage_ready": False})
    third = monitor.evaluate(components={"economy_storage_ready": True})

    assert first[0]["state"] == "new"
    assert second[0]["state"] == "persistent"
    assert second[0]["consecutive_cycles"] == 2
    assert third[0]["state"] == "recovered"
    assert monitor.status()["active_findings"] == 0


def test_monitor_is_bounded_and_handles_malformed_counters():
    monitor = RecursiveImprovementMonitor(max_findings=1)
    findings = monitor.evaluate(
        metrics={"webhook_dispatch_failures": "not-a-number"},
        components={
            "economy_storage_ready": False,
            "vector_memory_ready": False,
            "room_archive_ready": False,
        },
    )

    assert len(findings) == 1
    assert findings[0]["key"] == "economy_storage"
    assert monitor.status()["active_findings"] == 1


def test_monitor_reports_recovery_only_once():
    monitor = RecursiveImprovementMonitor()
    monitor.evaluate(components={"vector_memory_ready": False})
    recovered = monitor.evaluate(components={"vector_memory_ready": True})
    stable = monitor.evaluate(components={"vector_memory_ready": True})

    assert recovered[0]["state"] == "recovered"
    assert stable == []
