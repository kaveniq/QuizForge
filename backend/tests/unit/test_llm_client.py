"""T-03 独立 QA：OpenAI 兼容 LLM 客户端单元测试（100% 离线，全部使用 mock）。"""

import logging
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
from quizforge.ingestion.llm_client import OpenAICompatibleClient

API_KEY = "sk-secret-key-1234567890abcdef"
TOOL_ARGS = '{"questions": [], "skipped": []}'


def _settings(api_key: str = API_KEY, **overrides: Any) -> Settings:
    return Settings(_env_file=None, llm_api_key=SecretStr(api_key), **overrides)


def _response(
    arguments: str | None = TOOL_ARGS,
    name: str = "extract_questions",
    completion_tokens: int | None = 12,
    tool_calls: list[Any] | None = None,
) -> SimpleNamespace:
    if tool_calls is None:
        function = SimpleNamespace(name=name, arguments=arguments)
        tool_calls = [SimpleNamespace(type="function", function=function)]
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=tool_calls))],
        usage=SimpleNamespace(completion_tokens=completion_tokens),
    )


@pytest.fixture
def sdk(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """替换 openai.OpenAI，保证没有任何真实网络请求。"""
    mock_openai = MagicMock(name="OpenAI")
    mock_openai.return_value.chat.completions.create.return_value = _response()
    monkeypatch.setattr(llm_module.openai, "OpenAI", mock_openai)
    return mock_openai


def _create(sdk: MagicMock) -> MagicMock:
    create: MagicMock = sdk.return_value.chat.completions.create
    return create


def _request() -> httpx.Request:
    return httpx.Request("POST", "https://example.invalid/chat/completions")


@pytest.mark.parametrize("key", ["", "   "])
def test_empty_api_key_raises_502_without_calling_sdk(sdk: MagicMock, key: str) -> None:
    with pytest.raises(QuizForgeError) as exc_info:
        OpenAICompatibleClient(_settings(key)).extract("text")
    assert exc_info.value.code is ErrorCode.LLM_UPSTREAM_ERROR
    assert exc_info.value.status_code == 502
    assert "未配置模型密钥" in exc_info.value.message
    sdk.assert_not_called()


def test_valid_tool_call_returns_raw_argument_string(sdk: MagicMock) -> None:
    result = OpenAICompatibleClient(_settings()).extract("1. 题干")
    assert result == TOOL_ARGS
    assert isinstance(result, str)


def test_request_uses_function_calling_and_settings(sdk: MagicMock) -> None:
    settings = _settings(
        llm_base_url="https://llm.example.test/v1",
        llm_model="test-model",
        llm_timeout_seconds=7,
        llm_temperature=0.2,
    )
    OpenAICompatibleClient(settings).extract("原文内容")

    init_kwargs = sdk.call_args.kwargs
    assert init_kwargs["base_url"] == "https://llm.example.test/v1"
    assert init_kwargs["api_key"] == API_KEY
    assert init_kwargs["timeout"] == 7
    assert init_kwargs["max_retries"] == 0

    kwargs = _create(sdk).call_args.kwargs
    assert kwargs["model"] == "test-model"
    assert kwargs["temperature"] == 0.2
    assert kwargs["tool_choice"] == {"type": "function", "function": {"name": "extract_questions"}}
    assert [tool["function"]["name"] for tool in kwargs["tools"]] == ["extract_questions"]
    assert kwargs["messages"][0]["role"] == "system"
    assert kwargs["messages"][-1] == {"role": "user", "content": "原文内容"}
    assert len(kwargs["messages"]) == 2


def test_validation_error_appends_retry_prompt(sdk: MagicMock) -> None:
    OpenAICompatibleClient(_settings()).extract("原文内容", validation_error="第2题缺少选项")
    messages = _create(sdk).call_args.kwargs["messages"]
    assert len(messages) == 3
    assert messages[1] == {"role": "user", "content": "原文内容"}
    assert messages[2]["role"] == "user"
    assert "第2题缺少选项" in messages[2]["content"]
    assert "重试" in messages[2]["content"]


def test_client_is_lazily_created_once(sdk: MagicMock) -> None:
    client = OpenAICompatibleClient(_settings())
    sdk.assert_not_called()
    client.extract("a")
    client.extract("b")
    assert sdk.call_count == 1
    assert _create(sdk).call_count == 2


@pytest.mark.parametrize(
    "error",
    [
        openai.APITimeoutError(request=_request()),
        httpx.ReadTimeout("slow"),
        TimeoutError("slow"),
    ],
)
def test_timeout_maps_to_504(sdk: MagicMock, error: Exception) -> None:
    _create(sdk).side_effect = error
    with pytest.raises(QuizForgeError) as exc_info:
        OpenAICompatibleClient(_settings()).extract("text")
    assert exc_info.value.code is ErrorCode.LLM_TIMEOUT
    assert exc_info.value.status_code == 504


@pytest.mark.parametrize(
    "error",
    [
        openai.APIConnectionError(request=_request()),
        openai.APIStatusError(
            "boom", response=httpx.Response(500, request=_request()), body=None
        ),
        openai.AuthenticationError(
            "bad key", response=httpx.Response(401, request=_request()), body=None
        ),
        openai.RateLimitError(
            "slow down", response=httpx.Response(429, request=_request()), body=None
        ),
        httpx.ConnectError("refused"),
        ConnectionError("reset"),
    ],
)
def test_upstream_errors_map_to_502(sdk: MagicMock, error: Exception) -> None:
    _create(sdk).side_effect = error
    with pytest.raises(QuizForgeError) as exc_info:
        OpenAICompatibleClient(_settings()).extract("text")
    assert exc_info.value.code is ErrorCode.LLM_UPSTREAM_ERROR
    assert exc_info.value.status_code == 502


def test_upstream_error_message_does_not_leak_key(sdk: MagicMock) -> None:
    _create(sdk).side_effect = openai.APIConnectionError(message=f"failed key={API_KEY}", request=_request())
    with pytest.raises(QuizForgeError) as exc_info:
        OpenAICompatibleClient(_settings()).extract("text")
    assert API_KEY not in exc_info.value.message
    assert API_KEY not in str(exc_info.value.detail)
    assert exc_info.value.__cause__ is None


@pytest.mark.parametrize(
    "response",
    [
        _response(tool_calls=[]),
        _response(tool_calls=None, arguments=None),
        _response(arguments="   "),
        _response(name="other_function"),
        SimpleNamespace(choices=[], usage=None),
        SimpleNamespace(choices=None, usage=None),
        SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(tool_calls=None))], usage=None),
        _response(tool_calls=[SimpleNamespace(type="function", function=SimpleNamespace(
            name="extract_questions", arguments=TOOL_ARGS)), SimpleNamespace(
            type="function", function=SimpleNamespace(name="extract_questions", arguments=TOOL_ARGS))]),
    ],
)
def test_missing_or_invalid_tool_call_maps_to_502(sdk: MagicMock, response: Any) -> None:
    _create(sdk).return_value = response
    with pytest.raises(QuizForgeError) as exc_info:
        OpenAICompatibleClient(_settings()).extract("text")
    assert exc_info.value.code is ErrorCode.LLM_UPSTREAM_ERROR
    assert exc_info.value.status_code == 502


def test_non_function_tool_type_maps_to_502(sdk: MagicMock) -> None:
    function = SimpleNamespace(name="extract_questions", arguments=TOOL_ARGS)
    _create(sdk).return_value = _response(tool_calls=[SimpleNamespace(type="custom", function=function)])
    with pytest.raises(QuizForgeError) as exc_info:
        OpenAICompatibleClient(_settings()).extract("text")
    assert exc_info.value.code is ErrorCode.LLM_UPSTREAM_ERROR


def test_missing_usage_is_tolerated(sdk: MagicMock) -> None:
    response = _response()
    response.usage = None
    _create(sdk).return_value = response
    assert OpenAICompatibleClient(_settings()).extract("text") == TOOL_ARGS


def test_extra_content_is_never_used_as_fallback(sdk: MagicMock) -> None:
    response = _response(tool_calls=[])
    response.choices[0].message.content = TOOL_ARGS
    _create(sdk).return_value = response
    with pytest.raises(QuizForgeError):
        OpenAICompatibleClient(_settings()).extract("text")


def test_log_never_leaks_key_or_full_text(sdk: MagicMock, caplog: pytest.LogCaptureFixture) -> None:
    long_text = "敏感原文" * 40  # 160 字符 > 50
    settings = _settings(llm_model=f"model-{API_KEY}")
    with caplog.at_level(logging.DEBUG, logger="quizforge.ingestion.llm_client"):
        OpenAICompatibleClient(settings).extract(long_text, validation_error=f"错误 {long_text}")

    records = [r for r in caplog.records if r.name == "quizforge.ingestion.llm_client"]
    assert len(records) == 1
    rendered = caplog.text + repr(records[0].__dict__)
    assert API_KEY not in rendered
    assert long_text not in rendered
    assert long_text[:50] not in rendered
    fields = records[0].fields  # type: ignore[attr-defined]
    assert fields["input_chars"] == len(long_text)
    assert fields["output_tokens"] == 12
    assert fields["is_retry"] is True
    assert fields["duration_ms"] >= 0
    assert "***" in fields["model"]


def test_failure_is_logged_without_key_or_text(sdk: MagicMock, caplog: pytest.LogCaptureFixture) -> None:
    _create(sdk).side_effect = httpx.ReadTimeout(f"timeout {API_KEY}")
    long_text = "秘密内容" * 30
    with caplog.at_level(logging.DEBUG, logger="quizforge.ingestion.llm_client"):
        with pytest.raises(QuizForgeError):
            OpenAICompatibleClient(_settings()).extract(long_text)
    assert API_KEY not in caplog.text
    assert long_text not in caplog.text
    record = next(r for r in caplog.records if r.name == "quizforge.ingestion.llm_client")
    assert record.fields["output_tokens"] is None  # type: ignore[attr-defined]
    assert record.fields["is_retry"] is False  # type: ignore[attr-defined]


def test_missing_key_is_still_logged_safely(sdk: MagicMock, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="quizforge.ingestion.llm_client"):
        with pytest.raises(QuizForgeError):
            OpenAICompatibleClient(_settings("")).extract("短文本")
    assert any(r.name == "quizforge.ingestion.llm_client" for r in caplog.records)


def test_sdk_debug_logger_is_raised_to_warning(sdk: MagicMock) -> None:
    sdk_logger = logging.getLogger("openai._base_client")
    sdk_logger.setLevel(logging.DEBUG)
    OpenAICompatibleClient(_settings()).extract("text")
    assert sdk_logger.level == logging.WARNING


def test_client_matches_fake_llm_client_signature() -> None:
    import inspect

    from tests.conftest import FakeLLMClient

    real = inspect.signature(OpenAICompatibleClient.extract)
    fake = inspect.signature(FakeLLMClient.extract)
    assert list(real.parameters) == list(fake.parameters)
    assert real.parameters["validation_error"].default is None
    assert real.return_annotation is str
