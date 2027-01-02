"""v0.4.0 independent QA: cleaning pipeline behaviour (rule first, bounded LLM fallback, retries).

All tests are offline: a scripted in-process LLM and an in-memory AssetSink, no web, no DB.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from quizforge.domain.enums import QuestionType
from quizforge.pipeline.contracts import (
    ChunkResult,
    CleanedQuestion,
    FailedExtractionItem,
    PipelineOptions,
    TransientExtractionError,
)
from quizforge.pipeline.rules import parse_rule
from quizforge.pipeline.runner import CleaningPipeline
from quizforge.pipeline.text import chunk, normalize
from quizforge.pipeline.validate import content_hash

RULE_DOC = """一、单项选择题
1. 下列哪个是水果？
A. 苹果
B. 白菜
答案：A
解析：苹果是水果。
二、多选题
2. 下列哪些是水果？
A. 苹果
B. 香蕉
C. 白菜
答案：AB
三、判断题
3. 地球是圆的。
答案：正确
四、填空题
4. 中国的首都是____。
答案：北京
"""


class StaticParser:
    def __init__(self, text: str) -> None:
        self.text = text

    def parse(self, file_path: Path) -> str:
        return self.text


class MemorySink:
    def __init__(self, on_commit: Callable[[ChunkResult], None] | None = None) -> None:
        self.results: list[ChunkResult] = []
        self._lock = threading.Lock()
        self._on_commit = on_commit

    def commit_chunk(self, result: ChunkResult) -> None:
        with self._lock:
            self.results.append(result)
        if self._on_commit:
            self._on_commit(result)

    @property
    def questions(self) -> list[CleanedQuestion]:
        return [q for r in sorted(self.results, key=lambda r: r.index) for q in r.questions]

    @property
    def failures(self) -> list[FailedExtractionItem]:
        return [f for r in sorted(self.results, key=lambda r: r.index) for f in r.failures]


def judge_response(text: str) -> str:
    """Answer every numbered line in the prompt with a well-formed judge question."""
    questions = [
        {"question_no": m[1], "type": "judge", "stem": m[2], "options": [], "answer": "true", "analysis": ""}
        for m in re.finditer(r"^(\d+)\. (.+)$", text, re.M)
    ]
    return json.dumps({"questions": questions, "skipped": []}, ensure_ascii=False)


class ScriptedLLM:
    """Thread-safe fake that records calls and the peak number of simultaneous calls."""

    def __init__(
        self,
        responder: Callable[[str, str | None], str] | None = None,
        delay: float = 0.0,
    ) -> None:
        self.calls: list[tuple[str, str | None]] = []
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()
        self._responder = responder or (lambda text, error: judge_response(text))
        self._delay = delay

    def extract(self, text: str, validation_error: str | None = None) -> str:
        with self._lock:
            self.calls.append((text, validation_error))
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self._delay:
                time.sleep(self._delay)
            return self._responder(text, validation_error)
        finally:
            with self._lock:
                self.active -= 1


def run_pipeline(
    text: str,
    client: ScriptedLLM,
    *,
    rule_first: bool = True,
    workers: int = 2,
    semaphore_size: int | None = None,
    max_chars: int = 6000,
    overlap: int = 0,
    transport_retries: int = 2,
    validation_retries: int = 1,
    sink: MemorySink | None = None,
) -> tuple[MemorySink, list[tuple[str, int | None]]]:
    sink = sink or MemorySink()
    stages: list[tuple[str, int | None]] = []

    async def main() -> None:
        pipeline = CleaningPipeline(
            parser=StaticParser(text),
            client=client,
            options=PipelineOptions(
                max_chars=max_chars, overlap=overlap, concurrency=workers, rule_first=rule_first,
                transport_retries=transport_retries, validation_retries=validation_retries,
            ),
            sink=sink,
            progress=lambda stage, total_chunks=None: stages.append((stage, total_chunks)),
            semaphore=asyncio.Semaphore(semaphore_size or workers),
        )
        await pipeline.run(Path("memory.docx"))

    asyncio.run(main())
    return sink, stages


@pytest.fixture
def recorded_sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Make exponential backoff instant while recording the requested delays."""
    delays: list[float] = []
    real_sleep = asyncio.sleep

    async def fake_sleep(delay: float, result: object = None) -> object:
        delays.append(delay)
        return await real_sleep(0, result)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    return delays


# ---------------------------------------------------------------------------
# Rule-first path
# ---------------------------------------------------------------------------
def test_rule_path_produces_four_standard_types_without_any_llm_call() -> None:
    llm = ScriptedLLM(lambda *_: pytest.fail("rule-eligible text must not reach the LLM"))

    sink, stages = run_pipeline(RULE_DOC, llm)

    assert llm.calls == []
    assert [q.candidate.type for q in sink.questions] == [
        QuestionType.SINGLE, QuestionType.MULTIPLE, QuestionType.JUDGE, QuestionType.FILL_BLANK,
    ]
    assert {q.extraction_source for q in sink.questions} == {"rule"}
    assert all(re.fullmatch(r"[0-9a-f]{64}", q.content_hash) for q in sink.questions)
    answers = [q.candidate.answer for q in sink.questions]
    assert answers == ["A", "A,B", "true", [["北京"]]]
    assert sink.questions[0].candidate.analysis == "苹果是水果。"
    assert sink.failures == []
    # Five-stage order is observable through the progress callback.
    assert [name for name, _ in stages] == ["parse", "normalize", "chunk", "extract"]
    assert stages[-1][1] == len(sink.results) == 1


def test_messy_fragments_fall_back_to_llm_and_rule_fragments_are_not_sent() -> None:
    text = RULE_DOC + "5. 这道题没有答案标记\n6. 名词解释：什么是算法？\n答案：解决问题的步骤\n"
    llm = ScriptedLLM()

    sink, _ = run_pipeline(text, llm)

    assert len(llm.calls) == 1
    sent = llm.calls[0][0]
    assert "这道题没有答案标记" in sent and "什么是算法" in sent
    assert "苹果" not in sent and "北京" not in sent  # rule-parsed fragments stay local
    by_source = {s: [q for q in sink.questions if q.extraction_source == s] for s in ("rule", "llm")}
    assert len(by_source["rule"]) == 4
    assert len(by_source["llm"]) == 2
    # Every produced question keeps a non-empty original excerpt.
    assert all(q.source_excerpt.strip() for q in sink.questions)


def test_rule_first_disabled_sends_every_fragment_to_llm() -> None:
    llm = ScriptedLLM()

    sink, _ = run_pipeline(RULE_DOC, llm, rule_first=False)

    assert len(llm.calls) >= 1
    assert "苹果" in llm.calls[0][0]
    assert sink.questions and {q.extraction_source for q in sink.questions} == {"llm"}


@pytest.mark.parametrize(
    "fragment",
    [
        "1. 没有答案标记的题目\nA. 甲\nB. 乙",
        "1. 单个字母答案但无选项也不是判断\n答案：A",
        "1. 两个答案标记\nA. 甲\nB. 乙\n答案：A\n答案：B",
        "1. 名词解释：算法\n答案：解决问题的有限步骤",
        "1. 简答题：谈谈你的看法\n答案：略",
    ],
)
def test_rules_decline_ambiguous_or_unsupported_fragments(fragment: str) -> None:
    assert parse_rule(normalize(fragment)[0].text) is None


def test_rule_candidate_failing_domain_validation_falls_back_to_llm() -> None:
    # Rule parses "D" but the options only contain A/B, so validation rejects the rule result.
    text = "1. 答案不在选项内\nA. 甲\nB. 乙\n答案：D"
    llm = ScriptedLLM()

    sink, _ = run_pipeline(text, llm)

    assert len(llm.calls) == 1
    assert [q.extraction_source for q in sink.questions] == ["llm"]


def test_empty_document_yields_single_failure_item() -> None:
    llm = ScriptedLLM(lambda *_: pytest.fail("no text, no LLM"))

    sink, _ = run_pipeline("   \n\n", llm)

    assert sink.questions == []
    assert [f.reason for f in sink.failures] == ["文档没有可抽取文本"]


# ---------------------------------------------------------------------------
# Bounded concurrency, retries, model failures
# ---------------------------------------------------------------------------
MESSY = "\n".join(f"{i}. 乱序题目{i}" for i in range(1, 9))


@pytest.mark.parametrize(("workers", "semaphore_size", "limit"), [(3, 3, 3), (1, 1, 1), (4, 2, 2)])
def test_llm_concurrency_never_exceeds_the_configured_limit(
    workers: int, semaphore_size: int, limit: int,
) -> None:
    llm = ScriptedLLM(delay=0.05)

    sink, stages = run_pipeline(
        MESSY, llm, workers=workers, semaphore_size=semaphore_size, max_chars=12,
    )

    assert stages[-1] == ("extract", 8)  # one chunk per question
    assert len(llm.calls) == 8
    assert llm.max_active <= limit
    if limit > 1:
        assert llm.max_active >= 2, "chunks should really run in parallel"
    assert len(sink.questions) == 8
    assert {r.index for r in sink.results} == set(range(8))


def test_transient_errors_are_retried_with_exponential_backoff(recorded_sleeps: list[float]) -> None:
    attempts = iter([TransientExtractionError(), ConnectionError(), None])

    def responder(text: str, error: str | None) -> str:
        outcome = next(attempts)
        if outcome is not None:
            raise outcome
        return judge_response(text)

    llm = ScriptedLLM(responder)

    sink, _ = run_pipeline("1. 瞬时错误后成功", llm, transport_retries=2)

    assert len(llm.calls) == 3
    assert recorded_sleeps == [1, 2]
    assert [q.extraction_source for q in sink.questions] == ["llm"]
    assert sink.failures == []


def test_transient_errors_exhaust_retries_and_keep_source_excerpt(recorded_sleeps: list[float]) -> None:
    llm = ScriptedLLM(lambda *_: (_ for _ in ()).throw(TimeoutError()))

    sink, _ = run_pipeline("1. 一直超时的题目", llm, transport_retries=2)

    assert len(llm.calls) == 3  # first try + 2 retries
    assert recorded_sleeps == [1, 2]
    assert sink.questions == []
    assert len(sink.failures) == 1
    assert sink.failures[0].source_excerpt == "1. 一直超时的题目"
    assert sink.failures[0].reason


def test_non_transient_error_is_not_retried(recorded_sleeps: list[float]) -> None:
    llm = ScriptedLLM(lambda *_: (_ for _ in ()).throw(RuntimeError("permanent")))

    sink, _ = run_pipeline("1. 永久错误", llm, transport_retries=5)

    assert len(llm.calls) == 1
    assert recorded_sleeps == []
    assert len(sink.failures) == 1


def test_zero_transport_retries_means_single_attempt(recorded_sleeps: list[float]) -> None:
    llm = ScriptedLLM(lambda *_: (_ for _ in ()).throw(TransientExtractionError()))

    sink, _ = run_pipeline("1. 不重试", llm, transport_retries=0)

    assert len(llm.calls) == 1
    assert recorded_sleeps == []
    assert len(sink.failures) == 1


def test_invalid_json_triggers_validation_retry_with_reason() -> None:
    seen: list[str | None] = []

    def responder(text: str, error: str | None) -> str:
        seen.append(error)
        return "{" if error is None else judge_response(text)

    llm = ScriptedLLM(responder)

    sink, _ = run_pipeline("1. 先坏后好", llm, validation_retries=1)

    assert seen[0] is None and seen[1]
    assert [q.extraction_source for q in sink.questions] == ["llm"]


def test_invalid_llm_question_is_reported_with_original_excerpt_and_recognized_fields() -> None:
    bad = json.dumps(
        {
            "questions": [{
                "question_no": "1", "type": "single", "stem": "答案不在选项内",
                "options": [{"key": "A", "text": "甲"}, {"key": "B", "text": "乙"}],
                "answer": "Z", "analysis": "",
            }],
            "skipped": [],
        },
        ensure_ascii=False,
    )
    llm = ScriptedLLM(lambda *_: bad)

    sink, _ = run_pipeline("1. 答案不在选项内\nA. 甲\nB. 乙\n无标记", llm, validation_retries=0)

    assert sink.questions == []
    assert len(sink.failures) == 1
    failure = sink.failures[0]
    assert failure.source_excerpt.startswith("1. 答案不在选项内")
    assert failure.recognized is not None and failure.recognized.stem == "答案不在选项内"


def test_llm_skipped_items_become_failures_with_reason() -> None:
    skipped = json.dumps(
        {"questions": [], "skipped": [{"question_no": "1", "reason": "不支持的题型"}]}, ensure_ascii=False,
    )
    llm = ScriptedLLM(lambda *_: skipped)

    sink, _ = run_pipeline("1. 不支持的题型", llm)

    assert [f.reason for f in sink.failures] == ["不支持的题型"]


# ---------------------------------------------------------------------------
# Incremental commit
# ---------------------------------------------------------------------------
def test_each_chunk_is_committed_before_slower_chunks_finish() -> None:
    first_committed = threading.Event()
    saw_first_before_second = threading.Event()

    def on_commit(result: ChunkResult) -> None:
        if result.index == 0:
            first_committed.set()

    def responder(text: str, error: str | None) -> str:
        if "SECOND" in text and first_committed.wait(timeout=5):
            saw_first_before_second.set()
        return judge_response(text)

    llm = ScriptedLLM(responder)

    sink, _ = run_pipeline(
        "1. FIRST 题\n2. SECOND 题", llm, workers=2, max_chars=14, sink=MemorySink(on_commit),
    )

    assert len(sink.results) == 2
    assert saw_first_before_second.is_set(), "chunk 0 must be persisted while chunk 1 is still extracting"


def test_chunk_results_are_complete_for_every_index_even_when_empty() -> None:
    llm = ScriptedLLM(lambda *_: json.dumps({"questions": [], "skipped": []}))

    sink, stages = run_pipeline("1. 甲\n2. 乙\n3. 丙", llm, max_chars=6, workers=1)

    total = stages[-1][1]
    assert total is not None and total >= 2
    assert sorted(r.index for r in sink.results) == list(range(total))


# ---------------------------------------------------------------------------
# normalize / chunk / content_hash
# ---------------------------------------------------------------------------
def test_normalize_drops_headers_page_numbers_and_keeps_originals() -> None:
    fragments = normalize("某某题库\n一、单选题\n第 1 页\n1．全角题号\nＡ．选项\n- 2 -\n2. 第二题")

    assert len(fragments) == 2
    assert fragments[0].text.startswith("1. 全角题号")
    assert "A." in fragments[0].text and "Ａ" not in fragments[0].text
    assert "第 1 页" not in "".join(f.text for f in fragments)
    assert "- 2 -" not in "".join(f.text for f in fragments)
    assert fragments[0].original.startswith("1．全角题号")
    assert fragments[1].text.startswith("2. 第二题")


def test_chunk_packs_whole_questions_and_splits_oversized_ones_with_overlap() -> None:
    small = normalize("1. 甲乙丙\n2. 丁戊己\n3. 庚辛壬")
    packed = chunk(small, 30, 5)
    assert [[f.text for f in c] for c in packed] == [["1. 甲乙丙", "2. 丁戊己", "3. 庚辛壬"]]

    big = normalize("1. " + "长" * 50)
    windows = chunk(big, 20, 5)
    assert len(windows) >= 3
    assert all(len(w) == 1 and len(w[0].text) <= 20 for w in windows)
    with pytest.raises(ValueError):
        chunk(small, 5, 5)


def test_content_hash_is_stable_under_width_whitespace_and_alternative_order() -> None:
    base = content_hash(QuestionType.SINGLE, "题干 内容", "A")
    assert content_hash(QuestionType.SINGLE, "题干  内容 ", "A") == base
    assert content_hash(QuestionType.SINGLE, "题干 内容", "B") != base
    assert content_hash(QuestionType.JUDGE, "题干 内容", "A") != base
    assert content_hash(QuestionType.SINGLE, "ＡＢＣ", "A") == content_hash(QuestionType.SINGLE, "ABC", "A")
    blanks_a = content_hash(QuestionType.FILL_BLANK, "____", [["北京", "首都"]])
    blanks_b = content_hash(QuestionType.FILL_BLANK, "____", [["首都", "北京"]])
    assert blanks_a == blanks_b
    assert content_hash(QuestionType.FILL_BLANK, "____ ____", [["a"], ["b"]]) != content_hash(
        QuestionType.FILL_BLANK, "____ ____", [["b"], ["a"]],
    )
