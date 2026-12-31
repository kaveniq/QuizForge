import json
from collections import deque
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from quizforge.config import Settings
from quizforge.domain.enums import QuestionType
from quizforge.init_db import create_data_directories
from quizforge.main import create_app
from quizforge.persistence.database import Base, create_database_engine, create_session_factory

DEFAULT_EXTRACTION = json.dumps(
    {
        "questions": [
            {
                "question_no": "1",
                "type": QuestionType.SINGLE,
                "stem": "2 + 2 等于多少？",
                "options": [{"key": "A", "text": "4"}, {"key": "B", "text": "5"}],
                "answer": "A",
                "analysis": "2 加 2 等于 4。",
            },
            {
                "question_no": "2",
                "type": QuestionType.JUDGE,
                "stem": "地球绕太阳运行。",
                "options": [],
                "answer": "",
                "analysis": "",
            },
        ],
        "skipped": [{"question_no": "3", "reason": "简答题，不支持"}],
    },
    ensure_ascii=False,
)


class FakeLLMClient:
    """Return raw tool arguments and optionally script successive calls."""

    def __init__(self) -> None:
        self.responses: deque[str | Exception] = deque()
        self.calls: list[tuple[str, str | None]] = []

    def extract(self, text: str, validation_error: str | None = None) -> str:
        self.calls.append((text, validation_error))
        response = self.responses.popleft() if self.responses else DEFAULT_EXTRACTION
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture
def fake_llm_client() -> FakeLLMClient:
    return FakeLLMClient()


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    settings = Settings(
        _env_file=None, data_dir=tmp_path, database_url=f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
        llm_api_key="", log_level="INFO", cors_origins="http://localhost:5173",
    )
    create_data_directories(settings)
    return settings


@pytest.fixture
def db_engine(test_settings: Settings) -> Iterator[Engine]:
    database_engine = create_database_engine(test_settings.database_url)
    try:
        Base.metadata.create_all(database_engine)
        yield database_engine
    finally:
        database_engine.dispose()


@pytest.fixture
def db_session(db_engine: Engine) -> Iterator[Session]:
    with create_session_factory(db_engine)() as session:
        yield session


def create_test_app(settings: Settings, database_engine: Engine, *routers: APIRouter) -> FastAPI:
    application = create_app(settings, database_engine)
    for router in routers:
        application.include_router(router)
    return application


@pytest.fixture
def test_app(test_settings: Settings, db_engine: Engine) -> FastAPI:
    return create_test_app(test_settings, db_engine)


@pytest.fixture
def client(test_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(test_app, raise_server_exceptions=False) as test_client:
        yield test_client
