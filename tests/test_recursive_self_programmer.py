from __future__ import annotations

from scripts import recursive_self_programmer as agent


def test_validate_accepts_runtime_python_patch() -> None:
    patch = """diff --git a/stella/example.py b/stella/example.py
index 1111111..2222222 100644
--- a/stella/example.py
+++ b/stella/example.py
@@ -1 +1 @@
-value = 1
+value = 2
"""
    agent.validate(patch)


def test_validate_rejects_files_outside_runtime_allowlist() -> None:
    patch = """diff --git a/.env b/.env
index 1111111..2222222 100644
--- a/.env
+++ b/.env
@@ -1 +1 @@
-SECRET=old
+SECRET=new
"""
    try:
        agent.validate(patch)
    except RuntimeError as exc:
        assert "Ruta no permitida" in str(exc)
    else:
        raise AssertionError("The agent accepted a patch outside its allowlist.")


def test_validate_rejects_dynamic_process_execution() -> None:
    patch = """diff --git a/stella/example.py b/stella/example.py
index 1111111..2222222 100644
--- a/stella/example.py
+++ b/stella/example.py
@@ -1 +1 @@
-value = 1
+subprocess.run(["rm", "-rf", "/"])
"""
    try:
        agent.validate(patch)
    except RuntimeError as exc:
        assert "ejecución" in str(exc)
    else:
        raise AssertionError("The agent accepted a dynamic process execution.")


def test_output_writes_github_step_outputs(tmp_path, monkeypatch) -> None:
    target = tmp_path / "outputs.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(target))
    agent.output(True, "A title", "A summary")
    value = target.read_text(encoding="utf-8")
    assert "changed=true" in value
    assert "title=A title" in value
    assert "summary=A summary" in value
