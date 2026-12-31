from sqlalchemy.orm import Session

from quizforge.domain.schemas import Page, WrongRecord
from quizforge.persistence.repositories import AnswerRecordRepository


class RecordService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._records = AnswerRecordRepository(session)

    def list_wrong_records(
        self, bank_id: int | None = None, skip: int = 0, limit: int = 20
    ) -> Page[WrongRecord]:
        try:
            items, total = self._records.list_wrong(bank_id=bank_id, skip=skip, limit=limit)
            return Page[WrongRecord](items=items, total=total, skip=skip, limit=limit)
        except Exception:
            self._session.rollback()
            raise
