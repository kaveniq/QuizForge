"""MCP Streamable HTTP / JSON-RPC 2.0 protocol service backed by the unified ToolRegistry."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import cast
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from quizforge import __version__
from quizforge.config import Settings, load_settings
from quizforge.domain.tutor_schemas import (
    JSONRPCErrorObject,
    JSONRPCResponse,
    MCPTextContent,
    MCPToolCallResult,
)
from quizforge.ingestion.llm_client import ChatLLMClient
from quizforge.services.tool_registry import ToolContext, ToolRegistry, build_tutor_tool_registry

logger = logging.getLogger(__name__)

JSONRPC_PARSE_ERROR = -32700
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_INVALID_PARAMS = -32602
JSONRPC_INTERNAL_ERROR = -32603

_SUPPORTED_PROTOCOL_VERSIONS = frozenset({"2024-11-05", "2025-03-26", "2025-06-18"})


@dataclass(frozen=True)
class MCPHttpResult:
    status_code: int
    body: dict[str, object] | list[dict[str, object]] | None
    session_id: str | None = None


class MCPService:
    def __init__(
        self,
        session: Session,
        settings: Settings | None = None,
        *,
        llm_client: ChatLLMClient | None = None,
        session_factory: sessionmaker[Session] | None = None,
        registry: ToolRegistry | None = None,
    ) -> None:
        self._session = session
        self._settings = load_settings() if settings is None else settings
        self._llm_client = llm_client
        self._session_factory = session_factory
        self._registry = build_tutor_tool_registry() if registry is None else registry

    def handle_raw_post(
        self,
        raw_body: bytes,
        *,
        user_id: str,
        incoming_session_id: str | None = None,
    ) -> MCPHttpResult:
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return MCPHttpResult(
                status_code=200,
                body=self._error_response(None, JSONRPC_PARSE_ERROR, "Parse error").to_wire_dict(),
                session_id=incoming_session_id,
            )

        if isinstance(payload, list):
            if not payload:
                return MCPHttpResult(
                    status_code=200,
                    body=self._error_response(None, JSONRPC_INVALID_REQUEST, "Invalid Request").to_wire_dict(),
                    session_id=incoming_session_id,
                )
            responses: list[dict[str, object]] = []
            active_session_id = incoming_session_id
            for item in payload:
                response, active_session_id = self._dispatch_message(
                    item, user_id=user_id, session_id=active_session_id
                )
                if response is not None:
                    responses.append(response.to_wire_dict())
            if not responses:
                return MCPHttpResult(status_code=202, body=None, session_id=active_session_id)
            return MCPHttpResult(status_code=200, body=responses, session_id=active_session_id)

        response, active_session_id = self._dispatch_message(
            payload, user_id=user_id, session_id=incoming_session_id
        )
        if response is None:
            return MCPHttpResult(status_code=202, body=None, session_id=active_session_id)
        return MCPHttpResult(
            status_code=200,
            body=response.to_wire_dict(),
            session_id=active_session_id,
        )

    def _dispatch_message(
        self,
        message: object,
        *,
        user_id: str,
        session_id: str | None,
    ) -> tuple[JSONRPCResponse | None, str | None]:
        if not isinstance(message, dict):
            return self._error_response(None, JSONRPC_INVALID_REQUEST, "Invalid Request"), session_id

        has_id = "id" in message
        raw_id = message.get("id")
        if has_id and raw_id is not None and not isinstance(raw_id, (str, int)):
            return self._error_response(None, JSONRPC_INVALID_REQUEST, "Invalid Request"), session_id
        request_id = cast(str | int | None, raw_id) if has_id else None

        if message.get("jsonrpc") != "2.0":
            return (
                self._error_response(request_id, JSONRPC_INVALID_REQUEST, "Invalid Request: jsonrpc must be 2.0"),
                session_id,
            )

        method = message.get("method")
        if not isinstance(method, str) or not method.strip():
            return (
                self._error_response(request_id, JSONRPC_INVALID_REQUEST, "Invalid Request: method required"),
                session_id,
            )

        params = message.get("params")
        if params is not None and not isinstance(params, dict):
            if not has_id:
                return None, session_id
            return (
                self._error_response(request_id, JSONRPC_INVALID_PARAMS, "Invalid params: object expected"),
                session_id,
            )
        params_dict: dict[str, object] = params if isinstance(params, dict) else {}

        # Notifications have no id and receive 202 Accepted with no JSON-RPC body.
        if not has_id:
            if method == "notifications/initialized":
                logger.info("MCP 客户端完成初始化握手", extra={"fields": {"user_id": user_id}})
            return None, session_id

        try:
            if method == "initialize":
                result, new_session_id = self._handle_initialize(params_dict, session_id)
                return JSONRPCResponse(id=request_id, result=result), new_session_id
            if method == "ping":
                return JSONRPCResponse(id=request_id, result={}), session_id
            if method == "tools/list":
                tools_payload: list[object] = [
                    tool.model_dump(mode="json") for tool in self._registry.to_mcp_tools()
                ]
                return JSONRPCResponse(id=request_id, result={"tools": tools_payload}), session_id
            if method == "tools/call":
                return self._handle_tools_call(request_id, params_dict, user_id=user_id), session_id
            return (
                self._error_response(request_id, JSONRPC_METHOD_NOT_FOUND, f"Method not found: {method}"),
                session_id,
            )
        except Exception as error:
            logger.error(
                "MCP JSON-RPC 处理失败",
                extra={"fields": {"method": method, "exception": type(error).__name__}},
            )
            return self._error_response(request_id, JSONRPC_INTERNAL_ERROR, "Internal error"), session_id

    def _handle_initialize(
        self, params: dict[str, object], incoming_session_id: str | None
    ) -> tuple[dict[str, object], str]:
        requested_version = params.get("protocolVersion")
        if isinstance(requested_version, str) and requested_version in _SUPPORTED_PROTOCOL_VERSIONS:
            negotiated_version = requested_version
        else:
            negotiated_version = self._settings.mcp_protocol_version
        session_id = incoming_session_id or uuid4().hex
        result: dict[str, object] = {
            "protocolVersion": negotiated_version,
            "capabilities": {
                "tools": {"listChanged": False},
            },
            "serverInfo": {
                "name": self._settings.mcp_server_name,
                "version": __version__,
            },
        }
        return result, session_id

    def _handle_tools_call(
        self,
        request_id: str | int | None,
        params: dict[str, object],
        *,
        user_id: str,
    ) -> JSONRPCResponse:
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or not tool_name.strip():
            return self._error_response(
                request_id, JSONRPC_INVALID_PARAMS, "Invalid params: tool name is required"
            )
        tool_name = tool_name.strip()
        if not self._registry.has_tool(tool_name):
            return self._error_response(
                request_id, JSONRPC_INVALID_PARAMS, f"Unknown tool: {tool_name}"
            )

        raw_arguments = params.get("arguments")
        if raw_arguments is not None and not isinstance(raw_arguments, dict):
            return self._error_response(
                request_id, JSONRPC_INVALID_PARAMS, "Invalid params: arguments must be an object"
            )

        context = ToolContext(
            session=self._session,
            settings=self._settings,
            user_id=user_id,
            llm_client=self._llm_client,
            session_factory=self._session_factory,
        )
        execution = self._registry.execute(tool_name, raw_arguments, context)
        if execution.ok:
            data = execution.data if execution.data is not None else {}
            call_result = MCPToolCallResult(
                content=[MCPTextContent(text=json.dumps(data, ensure_ascii=False))],
                structuredContent=data,
                isError=False,
            )
        else:
            error_payload: dict[str, object] = {
                "error_code": execution.error_code or "TOOL_ERROR",
                "message": execution.error_message or "工具执行失败",
            }
            call_result = MCPToolCallResult(
                content=[MCPTextContent(text=json.dumps(error_payload, ensure_ascii=False))],
                structuredContent=error_payload,
                isError=True,
            )
        return JSONRPCResponse(id=request_id, result=call_result.model_dump(mode="json"))

    @staticmethod
    def _error_response(
        request_id: str | int | None, code: int, message: str
    ) -> JSONRPCResponse:
        return JSONRPCResponse(
            id=request_id,
            error=JSONRPCErrorObject(code=code, message=message),
        )
