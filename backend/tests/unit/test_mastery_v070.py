"""v0.7.0 independent QA: deterministic mastery scoring and knowledge-point helpers."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from quizforge.domain.enums import MasteryLevel
from quizforge.domain.mastery import (
    MasteryConfig,
    classify_mastery_level,
    compute_next_review_at,
    derive_knowledge_point,
    normalize_knowledge_point,
    update_mastery_state,
)

_BASE = MasteryConfig(
    initial_score=0.5,
    correct_alpha=0.25,
    wrong_alpha=0.35,
    streak_bonus=0.05,
    developing_threshold=0.4,
    proficient_threshold=0.7,
    mastered_threshold=0.85,
    review_intervals_hours=(4, 24, 72, 168),
)
_NOW = datetime(2026, 1, 2, 12, 0, 0)


def test_classify_mastery_level_boundaries() -> None:
    assert classify_mastery_level(0.39, _BASE) is MasteryLevel.WEAK
    assert classify_mastery_level(0.4, _BASE) is MasteryLevel.DEVELOPING
    assert classify_mastery_level(0.69, _BASE) is MasteryLevel.DEVELOPING
    assert classify_mastery_level(0.7, _BASE) is MasteryLevel.PROFICIENT
    assert classify_mastery_level(0.84, _BASE) is MasteryLevel.PROFICIENT
    assert classify_mastery_level(0.85, _BASE) is MasteryLevel.MASTERED


def test_update_mastery_state_correct_increases_score_and_streak() -> None:
    first = update_mastery_state(
        current_score=None,
        attempt_count=0,
        wrong_count=0,
        consecutive_correct=0,
        is_correct=True,
        practiced_at=_NOW,
        config=_BASE,
    )
    assert first.mastery_score == pytest.approx(0.625)
    assert first.consecutive_correct == 1
    assert first.attempt_count == 1
    assert first.wrong_count == 0

    second = update_mastery_state(
        current_score=first.mastery_score,
        attempt_count=first.attempt_count,
        wrong_count=first.wrong_count,
        consecutive_correct=first.consecutive_correct,
        is_correct=True,
        practiced_at=_NOW,
        config=_BASE,
    )
    assert second.mastery_score > first.mastery_score
    assert second.consecutive_correct == 2


def test_update_mastery_state_wrong_resets_streak_and_decays() -> None:
    result = update_mastery_state(
        current_score=0.8,
        attempt_count=5,
        wrong_count=1,
        consecutive_correct=3,
        is_correct=False,
        practiced_at=_NOW,
        config=_BASE,
    )
    assert result.consecutive_correct == 0
    assert result.wrong_count == 2
    assert result.mastery_score == pytest.approx(0.52)
    assert 0.0 <= result.mastery_score <= 1.0


def test_compute_next_review_at_follows_level_intervals() -> None:
    weak = compute_next_review_at(MasteryLevel.WEAK, _NOW, _BASE)
    mastered = compute_next_review_at(MasteryLevel.MASTERED, _NOW, _BASE)
    assert weak == _NOW + timedelta(hours=4)
    assert mastered == _NOW + timedelta(hours=168)


def test_normalize_and_derive_knowledge_point() -> None:
    assert normalize_knowledge_point("  ") == "综合知识点"
    assert normalize_knowledge_point("  传输层  ") == "传输层"
    kp = derive_knowledge_point("1_计算机网络_期末复习.docx", "")
    assert "计算机网络" in kp