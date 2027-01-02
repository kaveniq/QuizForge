import re
from collections.abc import Mapping
from string import ascii_uppercase
from typing import Literal

from pydantic import BaseModel, ConfigDict

from quizforge.domain.answer_format import BLANK_PLACEHOLDER, QuestionAnswer, normalize_answer_shape
from quizforge.domain.enums import SUBJECTIVE_TYPES, QuestionType, ReviewStatus
from quizforge.domain.schemas import Option, QuestionCandidate, QuestionPatch, QuestionResponse
from quizforge.errors import ErrorCode, QuizForgeError

_OPTION_PREFIX = re.compile(r"[A-ZＡ-Ｚ][.、．)）]")
_QUESTION_TYPES = {kind.value: kind for kind in QuestionType}

_CompleteQuestion = Mapping[str, object] | QuestionCandidate | QuestionResponse
QuestionPayload = _CompleteQuestion | QuestionPatch
RuleCode = Literal["V1", "V2", "V3", "V4", "V5", "V6", "V7", "V8", "V9", "V10"]


class ValidationViolation(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: RuleCode
    message: str


def _question_fields(payload: QuestionPayload) -> Mapping[str, object]:
    if isinstance(payload, BaseModel):
        return payload.model_dump(exclude_unset=isinstance(payload, QuestionPatch))
    return payload


def _choice_options(options: object) -> tuple[set[str], bool]:
    if not isinstance(options, list):
        return set(), False

    keys: set[str] = set()
    valid = len(options) >= 2
    for option in options:
        key: object
        label: object
        if isinstance(option, Option):
            key, label = option.key, option.text
        elif isinstance(option, Mapping):
            key, label = option.get("key"), option.get("text")
        else:
            valid = False
            continue

        if (
            isinstance(key, str)
            and len(key) == 1
            and key in ascii_uppercase
            and key not in keys
        ):
            keys.add(key)
        else:
            valid = False
        if not isinstance(label, str) or not label.strip():
            valid = False
    return keys, valid


def _valid_multiple_answer(answer: object, option_keys: set[str]) -> bool:
    if not isinstance(answer, str):
        return False
    keys = answer.split(",")
    return len(keys) >= 2 and keys == sorted(set(keys)) and option_keys.issuperset(keys)


def _nonempty_strings(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


def _valid_fill_answer(answer: object, blank_count: int) -> bool:
    blanks = normalize_answer_shape(answer)
    return (
        isinstance(blanks, list) and len(blanks) == blank_count and blank_count > 0
        and all(alternatives and _nonempty_strings(alternatives) for alternatives in blanks)
    )


def validate_question(
    payload: QuestionPayload, *, base: _CompleteQuestion | None = None
) -> list[ValidationViolation]:
    """Validate a complete question or the result of applying a partial edit to its base."""
    fields = _question_fields(payload)
    if base is not None:
        fields = {**_question_fields(base), **fields}

    violations: list[ValidationViolation] = []
    raw_type = fields.get("type")
    question_type = _QUESTION_TYPES.get(raw_type) if isinstance(raw_type, str) else None
    if question_type is None:
        violations.append(ValidationViolation(code="V1", message="题型不在支持范围内"))

    raw_stem = fields.get("stem")
    stem = raw_stem.lstrip() if isinstance(raw_stem, str) else ""
    if not stem:
        violations.append(ValidationViolation(code="V2", message="题干必须为非空字符串"))

    options = fields.get("options", [])
    answer = fields.get("answer")
    if question_type in (QuestionType.SINGLE, QuestionType.MULTIPLE):
        option_keys, options_valid = _choice_options(options)
        if not options_valid:
            violations.append(
                ValidationViolation(
                    code="V3",
                    message="选择题至少需要两个选项，标识须为唯一的 A–Z 单个大写字母，选项文本不得为空",
                )
            )
        if answer != "":
            if question_type is QuestionType.SINGLE:
                if not isinstance(answer, str) or answer not in option_keys:
                    violations.append(
                        ValidationViolation(code="V4", message="单选题答案必须是一个有效选项标识")
                    )
            elif not _valid_multiple_answer(answer, option_keys):
                violations.append(
                    ValidationViolation(
                        code="V5",
                        message="多选题答案至少包含两个有效选项标识，须按升序以逗号分隔且无空格或重复项",
                    )
                )
    elif question_type is QuestionType.JUDGE and (
        options not in (None, []) or answer not in ("", "true", "false")
    ):
        violations.append(
            ValidationViolation(
                code="V6", message="判断题选项必须为空数组，非空答案只能是 true 或 false"
            )
        )

    if question_type is QuestionType.FILL_BLANK and (
        options not in (None, []) or not _valid_fill_answer(answer, stem.count(BLANK_PLACEHOLDER))
    ):
        violations.append(ValidationViolation(
            code="V9", message="填空题选项须为空，每个 ____ 空位至少需要一个非空参考答案",
        ))

    key_points = fields.get("key_points")
    if question_type in SUBJECTIVE_TYPES:
        if (
            options not in (None, []) or not isinstance(answer, str) or not answer.strip()
            or (key_points is not None and not _nonempty_strings(key_points))
        ):
            violations.append(ValidationViolation(
                code="V10", message="主观题选项须为空、参考答案须非空，采分点须为非空文本列表",
            ))
    elif key_points is not None:
        violations.append(ValidationViolation(code="V10", message="仅主观题支持采分点"))

    if _OPTION_PREFIX.match(stem):
        violations.append(ValidationViolation(code="V8", message="题干不得以选项标识开头"))
    return violations


def validate_question_or_raise(
    payload: QuestionPayload, *, base: _CompleteQuestion | None = None
) -> None:
    """Raise the standard question validation error with its violated rule codes."""
    violations = validate_question(payload, base=base)
    if violations:
        raise QuizForgeError(
            ErrorCode.QUESTION_VALIDATION_FAILED,
            "题目未通过校验：" + "；".join(violation.message for violation in violations),
            detail={"violations": [violation.code for violation in violations]},
        )


def resolve_review_status(answer: QuestionAnswer, edited: bool) -> ReviewStatus:
    """Apply V7 and set the status after a successful import or edit."""
    if answer and edited:
        return ReviewStatus.CORRECTED
    return ReviewStatus.UNVERIFIED
