"""v0.4.0 independent QA: extraction model override and transient-error classification (offline mocks)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import httpx
import openai
import pytest
from pydantic import SecretStr

from quizforge.config import Settings
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.ingestion import llm_client as llm_module
from quizforge.ingestion.llm_client import OpenAICompatibleClient, RetryableLLMError
from quizforge.pipeline.contracts import TransientExtractionError

TOOL_ARGS = '{"questions": [], "skipped": []}'


def _settings(**overrides: Any) -> Settings:
    return Settings(_env_file=None, llm_api_key=SecretStr("sk-test-key"), **overrides)


def _response(name: str = "extract_questions", arguments: str = TOOL_ARGS) -> SimpleNamespace:
    function = SimpleNamespace(name=name, arguments=arguments)
    call = SimpleNamespace(type="function", function=function)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=[call]))],
        usage=SimpleNamespace(completion_tokens=3),
    )


@pytest.fixture
def sdk(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    mock_openai = MagicMock(name="OpenAI")
    mock_openai.return_value.chat.completions.create.return_value = _response()
    monkeypatch.setattr(llm_module.openai, "OpenAI", mock_openai)
    return mock_openai


def _create(sdk: MagicMock) -> MagicMock:
    create: MagicMock = sdk.return_value.chat.completions.create
    return create


def _request() -> httpx.Request:
    return httpx.Request("POST", "https://example.invalid/chat/completions")


def _status_error(code: int) -> openai.APIStatusError:
    return openai.APIStatusError(
        "x", response=httpx.Response(code, request=_request()), body=None,
    )


def test_extraction_model_overrides_llm_model_for_extraction_only(sdk: MagicMock) -> None:
    client = OpenAICompatibleClient(_settings(llm_model="general-model", extraction_model="extract-model"))

    client.extract("1. 题")

    assert _create(sdk).call_args.kwargs["model"] == "extract-model"


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_extraction_model_falls_back_to_llm_model(sdk: MagicMock, blank: str) -> None:
    OpenAICompatibleClient(_settings(llm_model="general-model", extraction_model=blank)).extract("1. 题")

    assert _create(sdk).call_args.kwargs["model"] == "general-model"


def test_extraction_model_does_not_leak_into_subjective_grading(sdk: MagicMock) -> None:
    _create(sdk).return_value = _response(
        "grade_subjective_answer", '{"verdict": "correct", "feedback": "好", "score": 1}',
    )
    client = OpenAICompatibleClient(_settings(llm_model="general-model", extraction_model="extract-model"))

    try:
        client.grade_subjective("题干", "参考", "作答", None)
    except Exception:  # noqa: BLE001 - verdict schema details are not under test here
        pass

    assert _create(sdk).call_args.kwargs["model"] == "general-model"


@pytest.mark.parametrize(
    "error",
    [
        openai.APITimeoutError(request=_request()),
        openai.APIConnectionError(request=_request()),
        _status_error(429),
        _status_error(500),
        _status_error(503),
        _status_error(408),
        ConnectionError("reset"),
    ],
)
def test_transient_upstream_errors_are_marked_retryable(sdk: MagicMock, error: Exception) -> None:
    _create(sdk).side_effect = error

    with pytest.raises(RetryableLLMError) as raised:
        OpenAICompatibleClient(_settings()).extract("1. 题")

    assert isinstance(raised.value, TransientExtractionError)
    assert isinstance(raised.value, QuizForgeError)  # API layer still maps it to 502/504
    assert raised.value.status_code in (502, 504)


@pytest.mark.parametrize("error", [_status_error(400), _status_error(401), _status_error(404)])
def test_permanent_client_errors_are_not_retryable(sdk: MagicMock, error: Exception) -> None:
    _create(sdk).side_effect = error

    with pytest.raises(QuizForgeError) as raised:
        OpenAICompatibleClient(_settings()).extract("1. 题")

    assert not isinstance(raised.value, TransientExtractionError)
    assert raised.value.code is ErrorCode.LLM_UPSTREAM_ERROR


def test_timeout_keeps_llm_timeout_code(sdk: MagicMock) -> None:
    _create(sdk).side_effect = openai.APITimeoutError(request=_request())

    with pytest.raises(QuizForgeError) as raised:
        OpenAICompatibleClient(_settings()).extract("1. 题")

    assert (raised.value.code, raised.value.status_code) == (ErrorCode.LLM_TIMEOUT, 504)


def test_retry_error_messages_never_contain_the_api_key(sdk: MagicMock) -> None:
    _create(sdk).side_effect = _status_error(429)

    with pytest.raises(RetryableLLMError) as raised:
        OpenAICompatibleClient(_settings()).extract("1. 题")

    assert "sk-test-key" not in raised.value.message
