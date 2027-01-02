"""FastAPI router exposing the MCP Streamable HTTP / JSON-RPC 2.0 endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse

from quizforge.api.deps import (
    CurrentUserDependency,
    DbDependency,
    SessionFactoryDependency,
    SettingsDependency,
    TutorLLMClientDependency,
)
from quizforge.services.mcp_service import MCPService

MCP_SESSION_HEADER = "Mcp-Session-Id"


def get_mcp_service(
    db: DbDependency,
    settings: SettingsDependency,
    session_factory: SessionFactoryDependency,
    llm_client: TutorLLMClientDependency,
) -> MCPService:
    return MCPService(
        db,
        settings,
        llm_client=llm_client,
        session_factory=session_factory,
    )


MCPServiceDependency = Annotated[MCPService, Depends(get_mcp_service)]


def create_mcp_router(endpoint_path: str) -> APIRouter:
    router = APIRouter(tags=["mcp"])

    @router.post(endpoint_path)
    async def mcp_post(
        request: Request,
        user_id: CurrentUserDependency,
        service: MCPServiceDependency,
    ) -> Response:
        raw_body = await request.body()
        incoming_session_id = request.headers.get(MCP_SESSION_HEADER)
        outcome = service.handle_raw_post(
            raw_body,
            user_id=user_id,
            incoming_session_id=incoming_session_id,
        )
        headers: dict[str, str] = {}
        if outcome.session_id:
            headers[MCP_SESSION_HEADER] = outcome.session_id
        if outcome.body is None:
            return Response(status_code=outcome.status_code, headers=headers)
        return JSONResponse(
            status_code=outcome.status_code,
            content=outcome.body,
            headers=headers,
        )

    @router.get(endpoint_path)
    def mcp_get() -> Response:
        return Response(
            status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            headers={"Allow": "POST, DELETE"},
        )

    @router.delete(endpoint_path)
    def mcp_delete() -> Response:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
