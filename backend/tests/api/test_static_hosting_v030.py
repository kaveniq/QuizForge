"""v0.3.0 single-port SPA static hosting must not swallow API routes (NFR-01)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from quizforge.config import Settings
from quizforge.main import create_app
from quizforge.persistence.database import create_database_engine
from quizforge.init_db import create_data_directories


def test_frontend_dist_serves_spa_and_preserves_api_and_health(
    tmp_path: Path, test_settings: Settings, db_engine,
) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><body>QuizForge</body></html>", encoding="utf-8")
    (dist / "app.js").write_text("console.log('ok')", encoding="utf-8")

    settings = test_settings.model_copy(update={"frontend_dist_dir": dist})
    create_data_directories(settings)
    app = create_app(settings, db_engine)

    with TestClient(app, raise_server_exceptions=False) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["version"] == "0.5.0"

        missing_api = client.get("/api/v1/banks")
        assert missing_api.status_code in (200, 404, 422)

        spa = client.get("/")
        assert spa.status_code == 200
        assert "QuizForge" in spa.text

        asset = client.get("/app.js")
        assert asset.status_code == 200

        fallback = client.get("/quiz/some-route")
        assert fallback.status_code == 200
        assert "QuizForge" in fallback.text

        swallowed = client.get("/api/should-not-fallback")
        assert swallowed.status_code in (400, 404)
        assert "QuizForge" not in swallowed.text
