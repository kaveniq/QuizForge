from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from starlette.concurrency import run_in_threadpool

from quizforge.api.deps import DbDependency, SettingsDependency
from quizforge.domain.schemas import DocumentDeleteResponse, DocumentImportResponse
from quizforge.services.extraction_service import DocumentListResponse, ExtractionService

router = APIRouter(prefix="/api/v1", tags=["documents"])


def get_extraction_service(db: DbDependency, settings: SettingsDependency) -> ExtractionService:
    return ExtractionService(db, settings)


ExtractionServiceDependency = Annotated[ExtractionService, Depends(get_extraction_service)]


@router.post("/documents", status_code=status.HTTP_201_CREATED, response_model=DocumentImportResponse)
async def import_document(
    service: ExtractionServiceDependency,
    bank_id: int = Form(...),
    file: UploadFile = File(...),
) -> DocumentImportResponse:
    content = await file.read()
    return await run_in_threadpool(service.import_document, bank_id, file.filename or "", content)


@router.get("/banks/{bank_id}/documents", response_model=DocumentListResponse)
def list_documents(
    bank_id: int,
    service: ExtractionServiceDependency,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> DocumentListResponse:
    return service.list_documents(bank_id, skip=skip, limit=limit)


@router.delete("/documents/{document_id}", response_model=DocumentDeleteResponse)
def delete_document(document_id: int, service: ExtractionServiceDependency) -> DocumentDeleteResponse:
    return service.delete_document(document_id)
