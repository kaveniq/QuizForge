from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from quizforge.api.deps import DbDependency, SettingsDependency
from quizforge.domain.schemas import BankDeleteResponse, BankName, BankResponse, Page
from quizforge.services.bank_service import BankService

router = APIRouter(prefix="/api/v1/banks", tags=["banks"])


def get_bank_service(db: DbDependency, settings: SettingsDependency) -> BankService:
    return BankService(db, settings)


BankServiceDependency = Annotated[BankService, Depends(get_bank_service)]


@router.get("", response_model=Page[BankResponse])
def list_banks(
    service: BankServiceDependency,
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
) -> Page[BankResponse]:
    return service.list_banks(skip=skip, limit=limit)


@router.post("", status_code=status.HTTP_201_CREATED, response_model=BankResponse)
def create_bank(body: BankName, service: BankServiceDependency) -> BankResponse:
    return service.create_bank(body.name)


@router.patch("/{bank_id}", response_model=BankResponse)
def rename_bank(bank_id: int, body: BankName, service: BankServiceDependency) -> BankResponse:
    return service.rename_bank(bank_id, body.name)


@router.delete("/{bank_id}", response_model=BankDeleteResponse)
def delete_bank(bank_id: int, service: BankServiceDependency) -> BankDeleteResponse:
    return service.delete_bank(bank_id)