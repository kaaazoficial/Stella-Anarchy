"""Intentional failing test for Render PR preview verification.

DO NOT MERGE THIS PROBE.
This file exists only to verify that Render previews deploy independently
of GitHub Actions check results. Remove it after the preview test.
"""

def test_render_preview_probe_intentionally_fails():
    assert False, "INTENTIONAL PROBE: Render PR preview must still deploy when CI fails."
