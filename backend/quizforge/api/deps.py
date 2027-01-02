from collections.abc import Iterator
from typing import Annotated, cast

from fastapi import Depends, Request
from sqlalchemy.orm import Session, sessionmaker

from quizforge.config import Settings
from quizforge.ingestion.llm_client import ChatLLMClient, OpenAICompatibleClient


def get_db(request: Request) -> Iterator[Session]:
    factory = cast(sessionmaker[Session], request.app.state.session_factory)
    with factory() as session:
        yield session


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_session_factory(request: Request) -> sessionmaker[Session]:
    return cast(sessionmaker[Session], request.app.state.session_factory)


DbDependency = Annotated[Session, Depends(get_db)]
SettingsDependency = Annotated[Settings, Depends(get_settings)]
SessionFactoryDependency = Annotated[sessionmaker[Session], Depends(get_session_factory)]


def get_current_user_id(request: Request, settings: SettingsDependency) -> str:
    user_id = getattr(request.state, "user_id", None)
    if isinstance(user_id, str) and user_id.strip():
        return user_id.strip()
    return settings.default_user_id


def get_tutor_llm_client(request: Request, settings: SettingsDependency) -> ChatLLMClient:
    override = getattr(request.app.state, "tutor_llm_client", None)
    if override is not None:
        return cast(ChatLLMClient, override)
    return OpenAICompatibleClient(settings)


CurrentUserDependency = Annotated[str, Depends(get_current_user_id)]
TutorLLMClientDependency = Annotated[ChatLLMClient, Depends(get_tutor_llm_client)]
