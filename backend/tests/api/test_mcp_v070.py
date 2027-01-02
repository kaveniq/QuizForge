"""v0.7.0 independent QA: MCP Streamable HTTP / JSON-RPC 2.0 on /mcp."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from quizforge import __version__
from quizforge.api.mcp import MCP_SESSION_HEADER
from quizforge.config import Settings
from tests.conftest import create_test_app
from tests.tutor_v070_helpers import FakeTutorLLMClient, seed_computer_network_bank


@pytest.fixture
def seeded(db_session: Session) -> dict[str, object]:
    return seed_computer_network_bank(db_session)


@pytest.fixture
def mcp_client(
    test_settings: Settings, db_engine: Engine, fake_tutor_llm: FakeTutorLLMClient
) -> Iterator[TestClient]:
    settings = test_settings.model_copy(update={"mcp_enabled": True, "mcp_endpoint_path": "/mcp"})
    app = create_test_app(settings, db_engine)
    app.state.tutor_llm_client = fake_tutor_llm
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_mcp_get_and_delete_http_methods(mcp_client: TestClient) -> None:
    assert mcp_client.get("/mcp").status_code == 405
    assert "POST" in mcp_client.get("/mcp").headers.get("allow", "")
    assert mcp_client.delete("/mcp").status_code == 204


def test_mcp_initialize_ping_and_tools_list(mcp_client: TestClient) -> None:
    init = mcp_client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "qa"}},
        },
    )
    assert init.status_code == 200
    body = init.json()
    assert body["result"]["protocolVersion"] == "2025-03-26"
    assert body["result"]["serverInfo"]["version"] == __version__
    session_id = init.headers.get(MCP_SESSION_HEADER)
    assert session_id

    notified = mcp_client.post(
        "/mcp",
        headers={MCP_SESSION_HEADER: session_id},
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert notified.status_code == 202
    assert notified.content == b""

    ping = mcp_client.post(
        "/mcp",
        headers={MCP_SESSION_HEADER: session_id},
        json={"jsonrpc": "2.0", "id": 2, "method": "ping"},
    )
    assert ping.json()["result"] == {}

    listed = mcp_client.post(
        "/mcp",
        headers={MCP_SESSION_HEADER: session_id},
        json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
    )
    tools = listed.json()["result"]["tools"]
    names = {tool["name"] for tool in tools}
    assert names == {
        "get_wrong_question_stats",
        "search_questions",
        "generate_variant_questions",
        "grade_and_record_answer",
        "get_study_memory",
        "update_study_memory",
    }


def test_mcp_tools_call_success_and_unknown_tool(mcp_client: TestClient, seeded: dict[str, object]) -> None:
    bank = seeded["bank"]

    call_ok = mcp_client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "get_study_memory", "arguments": {"bank_id": bank.id}},
        },
    )
    result = call_ok.json()["result"]
    assert result["isError"] is False
    assert "items" in result["structuredContent"]

    call_bad = mcp_client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "missing_tool", "arguments": {}},
        },
    )
    assert call_bad.json()["error"]["code"] == -32602


def test_mcp_jsonrpc_parse_and_method_errors(mcp_client: TestClient) -> None:
    parse_err = mcp_client.post("/mcp", content=b"{not-json")
    assert parse_err.json()["error"]["code"] == -32700

    not_found = mcp_client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 5, "method": "nope/method"},
    )
    assert not_found.json()["error"]["code"] == -32601


def test_mcp_disabled_router_not_mounted(test_settings: Settings, db_engine: Engine) -> None:
    settings = test_settings.model_copy(update={"mcp_enabled": False})
    app = create_test_app(settings, db_engine)
    mcp_paths = {
        getattr(route, "path", None)
        for route in app.routes
        if getattr(route, "path", None) == settings.mcp_endpoint_path
    }
    assert mcp_paths == set()