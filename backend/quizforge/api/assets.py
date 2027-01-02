from fastapi import APIRouter, Query

from quizforge.api.questions import QuestionServiceDependency
from quizforge.domain.enums import QuestionType
from quizforge.domain.schemas import AssetPage, ExtractionSource

router = APIRouter(prefix="/api/v1/assets", tags=["assets"])


@router.get("/questions", response_model=AssetPage)
def list_assets(
    service: QuestionServiceDependency, bank_id: int | None = None, document_id: int | None = None,
    question_type: QuestionType | None = None, extraction_source: ExtractionSource | None = None,
    keyword: str | None = None, wrong_only: bool = False, limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> AssetPage:
    return service.list_assets(bank_id, document_id, question_type, extraction_source,
                               keyword, wrong_only, offset, limit)
