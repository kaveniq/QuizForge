"""Dataset discovery, manifest loading, and manifest template generation."""

from __future__ import annotations

import importlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from eval_harness.schema import SCHEMA_VERSION, EvalCase, ExpectedSpec

SUPPORTED_EXTENSIONS: tuple[str, ...] = (".docx", ".txt", ".md")
_MANIFEST_NAMES: tuple[str, ...] = ("manifest.json", "manifest.yaml", "manifest.yml")


def _load_structured_file(path: Path) -> Any:
    suffix = path.suffix.casefold()
    raw = path.read_text(encoding="utf-8")
    if suffix == ".json":
        return json.loads(raw)
    if suffix in (".yaml", ".yml"):
        try:
            yaml_mod = importlib.import_module("yaml")
        except ImportError as exc:
            raise RuntimeError(
                "加载 YAML manifest 需要安装 PyYAML，或改用纯标准库支持的 manifest.json"
            ) from exc
        return yaml_mod.safe_load(raw)
    raise ValueError(f"不支持的 manifest 文件格式: {path.suffix}")


def _load_sidecar_expected(file_path: Path) -> ExpectedSpec | None:
    sidecar = file_path.with_name(f"{file_path.stem}.expected.json")
    if not sidecar.is_file():
        return None
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"期望标注文件必须是 JSON 对象: {sidecar}")
    return ExpectedSpec.from_dict(data)


def _is_hidden(rel_path: Path) -> bool:
    return any(part.startswith(".") or part.startswith("~$") for part in rel_path.parts)


def _scan_supported_files(root_dir: Path) -> list[tuple[Path, Path]]:
    found: list[tuple[Path, Path]] = []
    for path in root_dir.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(root_dir)
        if _is_hidden(rel):
            continue
        if path.name.casefold() in _MANIFEST_NAMES or path.name.casefold().endswith(".expected.json"):
            continue
        if path.suffix.casefold() not in SUPPORTED_EXTENSIONS:
            continue
        found.append((rel, path))
    found.sort(key=lambda item: item[0].as_posix())
    return found


def _build_stable_ids(items: Sequence[tuple[Path, Path]]) -> list[str]:
    stem_counts: dict[str, int] = {}
    for rel, _ in items:
        key = rel.with_suffix("").as_posix()
        stem_counts[key] = stem_counts.get(key, 0) + 1
    ids: list[str] = []
    for rel, _ in items:
        base = rel.with_suffix("").as_posix()
        if stem_counts[base] > 1:
            ids.append(rel.as_posix())
        else:
            ids.append(base)
    return ids


def _extract_dir_tags(rel_path: Path) -> list[str]:
    return [part for part in rel_path.parent.parts if part not in ("", ".")]


def _load_from_manifest(manifest_path: Path) -> list[EvalCase]:
    payload = _load_structured_file(manifest_path)
    base_dir = manifest_path.parent
    raw_cases: Any
    if isinstance(payload, dict):
        dataset_root = payload.get("dataset_root")
        if isinstance(dataset_root, str) and dataset_root.strip():
            candidate_root = Path(dataset_root)
            base_dir = candidate_root if candidate_root.is_absolute() else (base_dir / candidate_root)
        raw_cases = payload.get("cases", [])
    elif isinstance(payload, list):
        raw_cases = payload
    else:
        raise ValueError(f"manifest 结构无效，必须为对象或数组: {manifest_path}")

    if not isinstance(raw_cases, list):
        raise ValueError(f"manifest 中的 cases 必须为数组: {manifest_path}")

    cases: list[EvalCase] = []
    for index, raw in enumerate(raw_cases):
        if not isinstance(raw, dict):
            raise ValueError(f"manifest 第 {index} 条样本必须为对象")
        entry = dict(raw)
        if not entry.get("id"):
            if entry.get("input_path"):
                entry["id"] = Path(str(entry["input_path"])).with_suffix("").as_posix()
            else:
                entry["id"] = f"case-{index + 1}"
        raw_input = entry.get("input_path")
        resolved_path: Path | None = None
        if isinstance(raw_input, str) and raw_input.strip():
            input_p = Path(raw_input)
            resolved_path = input_p if input_p.is_absolute() else (base_dir / input_p).resolve()
            entry["input_path"] = str(resolved_path)
        case = EvalCase.from_dict(entry)
        if case.expected is None and resolved_path is not None:
            case.expected = _load_sidecar_expected(resolved_path)
        cases.append(case)
    return cases


def _load_from_directory(directory: Path) -> list[EvalCase]:
    for manifest_name in _MANIFEST_NAMES:
        manifest = directory / manifest_name
        if manifest.is_file():
            if manifest.suffix.casefold() in (".yaml", ".yml"):
                try:
                    importlib.import_module("yaml")
                except ImportError:
                    continue
            return _load_from_manifest(manifest)

    discovered = _scan_supported_files(directory)
    stable_ids = _build_stable_ids(discovered)
    cases: list[EvalCase] = []
    for case_id, (rel, abs_path) in zip(stable_ids, discovered, strict=True):
        cases.append(
            EvalCase(
                id=case_id,
                input_path=str(abs_path.resolve()),
                tags=_extract_dir_tags(rel),
                expected=_load_sidecar_expected(abs_path),
                metadata={"relative_path": rel.as_posix()},
            )
        )
    return cases


def _load_single_file(file_path: Path) -> list[EvalCase]:
    suffix = file_path.suffix.casefold()
    if suffix in (".json", ".yaml", ".yml"):
        return _load_from_manifest(file_path)
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"不支持的样本文件后缀 {file_path.suffix}，支持: {', '.join(SUPPORTED_EXTENSIONS)}"
        )
    resolved = file_path.resolve()
    return [
        EvalCase(
            id=file_path.stem,
            input_path=str(resolved),
            tags=[],
            expected=_load_sidecar_expected(resolved),
            metadata={"filename": file_path.name},
        )
    ]


def filter_cases_by_tags(cases: Sequence[EvalCase], tags: Sequence[str] | None) -> list[EvalCase]:
    if not tags:
        return list(cases)
    wanted = {tag.strip().casefold() for tag in tags if tag.strip()}
    if not wanted:
        return list(cases)
    return [
        case for case in cases if any(tag.casefold() in wanted for tag in case.tags)
    ]


def load_dataset(path: Path | str, tags: Sequence[str] | None = None) -> list[EvalCase]:
    """Load evaluation cases from a manifest file, directory, or single sample file."""
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"测评数据集路径不存在: {target}")
    if target.is_dir():
        cases = _load_from_directory(target)
    else:
        cases = _load_single_file(target)
    return filter_cases_by_tags(cases, tags)


def generate_manifest(dataset_dir: Path, output_path: Path | None = None) -> dict[str, Any]:
    """Scan a directory and generate a standardized manifest.json skeleton."""
    root = Path(dataset_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"测评集目录不存在: {root}")

    discovered = _scan_supported_files(root)
    stable_ids = _build_stable_ids(discovered)
    manifest_cases: list[dict[str, Any]] = []
    for case_id, (rel, abs_path) in zip(stable_ids, discovered, strict=True):
        sidecar = _load_sidecar_expected(abs_path)
        expected_dict: dict[str, Any] = (
            sidecar.to_dict()
            if sidecar is not None
            else {
                "expected_question_count": None,
                "min_questions": None,
                "max_questions": None,
                "max_failures": None,
                "max_failure_rate": None,
                "expected_types": None,
                "spot_checks": [],
            }
        )
        manifest_cases.append(
            {
                "id": case_id,
                "input_path": rel.as_posix(),
                "tags": _extract_dir_tags(rel),
                "expected": expected_dict,
                "metadata": {},
            }
        )

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset_root": ".",
        "cases": manifest_cases,
    }
    if output_path is not None:
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
