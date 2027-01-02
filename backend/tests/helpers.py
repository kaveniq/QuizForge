"""Shared helpers for v0.4.0 asynchronous import tests (offline, no real LLM)."""

from __future__ import annotations

import time
from io import BytesIO
from typing import Any

from docx import Document as WordDocument
from fastapi.testclient import TestClient

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TERMINAL_STATUSES = {"success", "partial", "failed"}


def make_docx(paragraphs: list[str]) -> bytes:
    """Build a tiny in-memory DOCX so tests control exactly what the pipeline sees."""
    document = WordDocument()
    for text in paragraphs:
        document.add_paragraph(text)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def upload(client: TestClient, bank_id: int, filename: str, content: bytes) -> Any:
    return client.post(
        "/api/v1/documents",
        data={"bank_id": bank_id},
        files={"file": (filename, content, DOCX_MIME)},
    )


def wait_job(client: TestClient, job_id: str, timeout: float = 20.0) -> dict[str, Any]:
    """Poll the public progress endpoint until the job reaches a terminal state."""
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/import-jobs/{job_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in TERMINAL_STATUSES and last["stage"] == "finished":
            return last
        time.sleep(0.02)
    raise AssertionError(f"import job {job_id} did not finish in {timeout}s: {last}")


def upload_and_wait(
    client: TestClient, bank_id: int, filename: str, content: bytes,
) -> tuple[dict[str, Any], dict[str, Any]]:
    response = upload(client, bank_id, filename, content)
    assert response.status_code == 202, response.text
    accepted = response.json()
    return accepted, wait_job(client, accepted["job_id"])
