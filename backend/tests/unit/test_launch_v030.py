"""Startup scripts and launch module must not auto-run Alembic on the real DB (NFR-06)."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


def test_start_scripts_delegate_to_launch_only():
    for name in ("start.bat", "start.ps1"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "alembic" not in text.lower()
        assert "upgrade" not in text.lower() or "init_db" in text.lower()


def test_launch_module_does_not_invoke_alembic():
    text = (ROOT / "backend" / "quizforge" / "launch.py").read_text(encoding="utf-8")
    assert "alembic" not in text.lower()