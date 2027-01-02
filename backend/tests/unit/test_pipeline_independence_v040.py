"""v0.4.0 independent QA: quizforge/pipeline must stay detachable from Web and ORM layers."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import textwrap
from pathlib import Path

import quizforge.pipeline as pipeline_package

PIPELINE_DIR = Path(pipeline_package.__file__).parent
BACKEND_DIR = PIPELINE_DIR.parents[1]
FORBIDDEN_ROOTS = {"fastapi", "starlette", "sqlalchemy"}
# pipeline may only depend downward on domain; never upward on api/services/persistence/main.
FORBIDDEN_INTERNAL = {"api", "services", "persistence", "main", "ingestion"}


def _imports(path: Path) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:  # relative import inside the package
                module = "quizforge.pipeline" + ("." + module if module else "")
            found.append((node.lineno, module))
    return found


def test_pipeline_modules_exist() -> None:
    names = {p.stem for p in PIPELINE_DIR.glob("*.py")}
    assert {"contracts", "rules", "runner", "text", "validate"} <= names


def test_no_web_or_orm_imports_anywhere_in_pipeline_ast() -> None:
    violations = [
        f"{path.name}:{line} imports {module}"
        for path in sorted(PIPELINE_DIR.glob("*.py"))
        for line, module in _imports(path)
        if module.split(".")[0] in FORBIDDEN_ROOTS
    ]
    assert violations == []


def test_pipeline_does_not_depend_upward_on_app_layers() -> None:
    violations = []
    for path in sorted(PIPELINE_DIR.glob("*.py")):
        for line, module in _imports(path):
            parts = module.split(".")
            if parts[0] == "quizforge" and len(parts) > 1 and parts[1] in FORBIDDEN_INTERNAL:
                violations.append(f"{path.name}:{line} imports {module}")
    assert violations == []


def _run_python(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=BACKEND_DIR, capture_output=True, text=True, timeout=60, check=False,
    )


def test_importing_pipeline_does_not_load_web_or_orm_modules() -> None:
    result = _run_python(
        """
        import importlib, json, pkgutil, sys
        import quizforge.pipeline as pkg
        for info in pkgutil.walk_packages(pkg.__path__, "quizforge.pipeline."):
            importlib.import_module(info.name)
        print(json.dumps([m for m in ("fastapi", "starlette", "sqlalchemy") if m in sys.modules]))
        """
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout.strip().splitlines()[-1]) == []


def test_five_stage_pipeline_runs_end_to_end_with_web_and_orm_imports_blocked() -> None:
    """Hard-block fastapi/starlette/sqlalchemy, then run parse->normalize->chunk->extract->validate."""
    result = _run_python(
        '''
        import asyncio, json, sys
        from pathlib import Path

        class Blocker:
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in {"fastapi", "starlette", "sqlalchemy"}:
                    raise ImportError("blocked: " + name)
                return None

        sys.meta_path.insert(0, Blocker())

        from quizforge.pipeline.contracts import PipelineOptions
        from quizforge.pipeline.runner import CleaningPipeline

        TEXT = "1. 规则题\\nA. 甲\\nB. 乙\\n答案：A\\n2. 需要模型的题目"

        class Parser:
            def parse(self, path):
                return TEXT

        class Client:
            calls = 0
            def extract(self, text, validation_error=None):
                Client.calls += 1
                return json.dumps({"questions": [{"question_no": "2", "type": "judge",
                    "stem": "需要模型的题目", "options": [], "answer": "true", "analysis": ""}],
                    "skipped": []}, ensure_ascii=False)

        class Sink:
            results = []
            def commit_chunk(self, result):
                Sink.results.append(result)

        stages = []

        async def main():
            await CleaningPipeline(
                parser=Parser(), client=Client(), sink=Sink(),
                options=PipelineOptions(6000, 0, 2, True, 0, 0),
                progress=lambda stage, total_chunks=None: stages.append(stage),
                semaphore=asyncio.Semaphore(2),
            ).run(Path("x.docx"))

        asyncio.run(main())
        sources = [q.extraction_source for r in Sink.results for q in r.questions]
        print(json.dumps({"stages": stages, "sources": sources, "llm_calls": Client.calls}))
        '''
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["stages"] == ["parse", "normalize", "chunk", "extract"]
    assert payload["sources"] == ["rule", "llm"]
    assert payload["llm_calls"] == 1
