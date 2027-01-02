from __future__ import annotations

from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, Query, Request, Response, UploadFile, status

from quizforge.api.deps import DbDependency, SettingsDependency
from quizforge.domain.enums import CanonicalTextFormat, ExtractionFailureStatus
from quizforge.domain.schemas import (
    DocumentCanonicalTextResponse,
    DocumentDeleteResponse,
    ImportAccepted, ImportJobSummary,
    ExtractionFailurePage,
    ExtractionRetryResponse,
    QuestionRecoveryResponse,
    QuestionRecoverySubmission,
)
from quizforge.services.extraction_service import DocumentListResponse, ExtractionService

router = APIRouter(prefix="/api/v1", tags=["documents"])


def get_extraction_service(db: DbDependency, settings: SettingsDependency) -> ExtractionService:
    return ExtractionService(db, settings)


ExtractionServiceDependency = Annotated[ExtractionService, Depends(get_extraction_service)]


@router.post("/documents", status_code=status.HTTP_202_ACCEPTED, response_model=ImportAccepted)
async def import_document(
    request: Request, settings: SettingsDependency, service: ExtractionServiceDependency,
    bank_id: int = Form(...),
    file: UploadFile = File(...),
) -> ImportAccepted:
    content = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    return await service.enqueue(request.app.state.import_manager, bank_id, file.filename or "", content)


@router.get("/documents/{document_id}/import-status", response_model=ImportJobSummary)
def document_status(document_id: int, service: ExtractionServiceDependency) -> ImportJobSummary:
    return service.import_status(document_id=document_id)


@router.get("/import-jobs/{job_id}", response_model=ImportJobSummary)
def job_status(job_id: str, service: ExtractionServiceDependency) -> ImportJobSummary:
    return service.import_status(job_id=job_id)


@router.get("/documents/{document_id}/canonical-text", response_model=DocumentCanonicalTextResponse)
def get_canonical_text(
    document_id: int,
    service: ExtractionServiceDependency,
    download: bool = Query(False),
    format: CanonicalTextFormat = Query(CanonicalTextFormat.MD),
) -> Response | DocumentCanonicalTextResponse:
    result = service.get_canonical_text(document_id, require_available=download)
    if not download:
        return result
    stem = Path(result.filename).stem or f"document_{document_id}"
    download_name = f"{stem}.{format.value}"
    ascii_fallback = f"document_{document_id}.{format.value}"
    media_type = (
        "text/markdown; charset=utf-8"
        if format is CanonicalTextFormat.MD
        else "text/plain; charset=utf-8"
    )
    return Response(
        content=(result.canonical_text or "").encode("utf-8"),
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_fallback}"; '
                f"filename*=UTF-8''{quote(download_name)}"
            ),
        },
    )


@router.get("/banks/{bank_id}/documents", response_model=DocumentListResponse)
def list_documents(
    bank_id: int,
    service: ExtractionServiceDependency,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> DocumentListResponse:
    return service.list_documents(bank_id, skip=skip, limit=limit)


@router.get("/documents/{document_id}/extraction-failures", response_model=ExtractionFailurePage)
def list_extraction_failures(
    document_id: int,
    service: ExtractionServiceDependency,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    status: ExtractionFailureStatus | None = Query(None),
) -> ExtractionFailurePage:
    return service.list_extraction_failures(document_id, skip=skip, limit=limit, status=status)


@router.post(
    "/documents/{document_id}/extraction-failures/{failure_id}/recover",
    response_model=QuestionRecoveryResponse,
)
def recover_failure(
    document_id: int,
    failure_id: int,
    service: ExtractionServiceDependency,
    payload: Annotated[QuestionRecoverySubmission | None, Body()] = None,
) -> QuestionRecoveryResponse:
    return service.recover_failure(document_id, failure_id, payload)


@router.post("/documents/{document_id}/extraction-failures/retry")
def retry_document_failures(
    document_id: int, service: ExtractionServiceDependency,
) -> ExtractionRetryResponse:
    return service.retry_failures(document_id)


@router.post("/documents/{document_id}/extraction-failures/{failure_id}/retry")
def retry_failure(
    document_id: int, failure_id: int, service: ExtractionServiceDependency,
) -> ExtractionRetryResponse:
    return service.retry_failures(document_id, failure_id)


@router.delete("/documents/{document_id}", response_model=DocumentDeleteResponse)
def delete_document(document_id: int, service: ExtractionServiceDependency) -> DocumentDeleteResponse:
    return service.delete_document(document_id)
