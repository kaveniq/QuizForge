"""Deterministic knowledge-point mastery scoring and review scheduling."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import PurePath

from quizforge.domain.enums import MasteryLevel

_CHAPTER_MARKER = re.compile(
    r"(?:第[一二三四五六七八九十百千0-9]+[章节讲篇单元]|Chapter\s*\d+|【[^】]{1,32}】)"
    r"(?:[：:\s\-_]*[^\n，。；！？、]{0,24})?",
    re.IGNORECASE,
)
_UPLOAD_PREFIX = re.compile(r"^\d+_+")
_DEFAULT_KNOWLEDGE_POINT = "综合知识点"
_MAX_STREAK_BONUS_STEPS = 3


@dataclass(frozen=True)
class MasteryConfig:
    initial_score: float
    correct_alpha: float
    wrong_alpha: float
    streak_bonus: float
    developing_threshold: float
    proficient_threshold: float
    mastered_threshold: float
    review_intervals_hours: tuple[int, int, int, int]


@dataclass(frozen=True)
class MasteryUpdateResult:
    mastery_score: float
    mastery_level: MasteryLevel
    attempt_count: int
    wrong_count: int
    consecutive_correct: int
    next_review_at: datetime
    last_practiced_at: datetime


def classify_mastery_level(score: float, config: MasteryConfig) -> MasteryLevel:
    """Map a normalized mastery score in [0, 1] to its configured mastery level."""
    if score >= config.mastered_threshold:
        return MasteryLevel.MASTERED
    if score >= config.proficient_threshold:
        return MasteryLevel.PROFICIENT
    if score >= config.developing_threshold:
        return MasteryLevel.DEVELOPING
    return MasteryLevel.WEAK


def compute_next_review_at(
    level: MasteryLevel, practiced_at: datetime, config: MasteryConfig
) -> datetime:
    """Compute the next review UTC timestamp from the level's configured interval."""
    intervals = {
        MasteryLevel.WEAK: config.review_intervals_hours[0],
        MasteryLevel.DEVELOPING: config.review_intervals_hours[1],
        MasteryLevel.PROFICIENT: config.review_intervals_hours[2],
        MasteryLevel.MASTERED: config.review_intervals_hours[3],
    }
    return practiced_at + timedelta(hours=intervals[level])


def update_mastery_state(
    *,
    current_score: float | None,
    attempt_count: int,
    wrong_count: int,
    consecutive_correct: int,
    is_correct: bool,
    practiced_at: datetime,
    config: MasteryConfig,
) -> MasteryUpdateResult:
    """Deterministically update mastery score, counters, level, and next review time."""
    base_score = config.initial_score if current_score is None else current_score
    next_attempts = attempt_count + 1
    if is_correct:
        next_wrong = wrong_count
        next_streak = consecutive_correct + 1
        streak_boost = min(next_streak - 1, _MAX_STREAK_BONUS_STEPS) * config.streak_bonus
        raw_score = base_score + config.correct_alpha * (1.0 - base_score) + streak_boost
    else:
        next_wrong = wrong_count + 1
        next_streak = 0
        raw_score = base_score * (1.0 - config.wrong_alpha)

    bounded_score = round(min(1.0, max(0.0, raw_score)), 4)
    level = classify_mastery_level(bounded_score, config)
    next_review = compute_next_review_at(level, practiced_at, config)
    return MasteryUpdateResult(
        mastery_score=bounded_score,
        mastery_level=level,
        attempt_count=next_attempts,
        wrong_count=next_wrong,
        consecutive_correct=next_streak,
        next_review_at=next_review,
        last_practiced_at=practiced_at,
    )


def normalize_knowledge_point(raw: str) -> str:
    """Normalize a knowledge point label to a clean non-empty identifier."""
    collapsed = " ".join(raw.strip().split())
    return collapsed[:120] if collapsed else _DEFAULT_KNOWLEDGE_POINT


def derive_knowledge_point(filename: str, source_excerpt: str = "") -> str:
    """Derive a stable chapter/knowledge-point label from question metadata."""
    if source_excerpt:
        first_line = source_excerpt.strip().splitlines()[0] if source_excerpt.strip() else ""
        match = _CHAPTER_MARKER.search(first_line)
        if match:
            candidate = match.group(0).strip("【】 ")
            if candidate:
                return normalize_knowledge_point(candidate)

    stem_name = PurePath(filename).stem if filename else ""
    cleaned = _UPLOAD_PREFIX.sub("", stem_name).strip(" _-")
    return normalize_knowledge_point(cleaned)
