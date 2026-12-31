from typing import Annotated

from fastapi import APIRouter, Depends, Query

from quizforge.api.deps import DbDependency
from quizforge.domain.schemas import Page, WrongRecord
from quizforge.services.record_service import RecordService

router = APIRouter(prefix="/api/v1/records", tags=["records"])


def get_record_service(db: DbDependency) -> RecordService:
    return RecordService(db)


RecordServiceDependency = Annotated[RecordService, Depends(get_record_service)]


@router.get("/wrong", response_model=Page[WrongRecord])
def list_wrong_records(
    service: RecordServiceDependency,
    bank_id: int | None = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> Page[WrongRecord]:
    return service.list_wrong_records(bank_id=bank_id, skip=skip, limit=limit)
