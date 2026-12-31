from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from quizforge.api.deps import DbDependency
from quizforge.domain.schemas import (
    IssueFlagDeleteResponse,
    IssueFlagListItem,
    IssueFlagRequest,
    IssueFlagResponse,
    Page,
)
from quizforge.services.issue_service import IssueService

router = APIRouter(prefix="/api/v1/issues", tags=["issues"])


def get_issue_service(db: DbDependency) -> IssueService:
    return IssueService(db)


IssueServiceDependency = Annotated[IssueService, Depends(get_issue_service)]


@router.post("", status_code=status.HTTP_201_CREATED, response_model=IssueFlagResponse)
def create_issue(
    body: IssueFlagRequest,
    service: IssueServiceDependency,
) -> IssueFlagResponse:
    return service.create_issue(body.question_id, body.note)


@router.get("", response_model=Page[IssueFlagListItem])
def list_issues(
    service: IssueServiceDependency,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> Page[IssueFlagListItem]:
    return service.list_issues(skip=skip, limit=limit)


@router.delete("/{issue_id}", response_model=IssueFlagDeleteResponse)
def delete_issue(issue_id: int, service: IssueServiceDependency) -> IssueFlagDeleteResponse:
    return service.delete_issue(issue_id)