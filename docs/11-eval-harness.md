# 11 · 轻量测评中台雏形使用指南（Eval Harness）

> 本指南说明如何使用 QuizForge v0.6.1 内置的零业务耦合测评底座（`backend/eval_harness/`）与根目录一键启动器 `eval.bat`，对真实题库样本进行批量测评、回归对比与看板审阅，并展示如何在 20 行代码内接入第 2 个 Agent，将其平滑升格为通用测评中台。

---

## 1. 设计原则与架构边界

1. **核心底座 100% 零业务/零框架侵入**：`backend/eval_harness/` 仅使用 Python 标准库，严禁静态导入 `quizforge`、`fastapi`、`starlette` 或 `sqlalchemy`。未来可直接将 `eval_harness/` 整目录独立抽离为跨项目测评中台仓库。
2. **双模式适配器隔离**：业务接入完全收口在 `backend/quizforge/eval_adapter.py`：
   - `offline`（默认）：0 元、秒级、不调 LLM、不触碰数据库，直连 `DocxParser` / 纯文本读取 → `normalize` 清洗链 → `chunk` 零重叠切块 → `parse_rule` 规则预解析；
   - `e2e`：在 `tempfile.TemporaryDirectory` 中新建完全隔离的临时 SQLite 数据库并执行 Alembic 升级到 head，走完整导入与落库流程，结束后自动释放连接并清理临时目录，**绝对不触碰真实生产数据库**。
3. **内置 5 个 0 元确定性 Code Grader + 软打分占位**：
   - `ExecutionGrader`：校验执行状态为 `ok` 且无异常；
   - `QuestionCountGrader`：无预期时非空通过；有 `expected_question_count` / `min_questions` / `max_questions` / `expected_types` 时精确区间校验并计算得分；
   - `FailureRateGrader`：校验 `max_failures` 与 `max_failure_rate`；
   - `SpotCheckGrader`：按 `stem_contains`（忽略多余空白）抽查答案（规范化大小写/空白/标点与判断同义词）与可选题型；
   - `CanonicalQualityGrader`：校验 `canonical_text` 非空、无残留零宽/不可见字符、无空题干题目；
   - `BaseLLMJudgeGrader`：抽象基类占位（预留 `judge_prompt_template` 与 `evaluate_with_llm`），供后续零改造接入软打分。

---

## 2. 快速开始

### 2.1 准备真实测评集目录

在仓库根目录或任意本地位置组织样本（`.gitignore` 已忽略 `eval_dataset/`、`eval_reports/` 与 `*.eval-run.json`，防止隐私题库和报告误入 Git）：

```text
eval_dataset/
├── clean/
│   └── chapter1.docx
├── tables/
│   ├── midterm_table.docx
│   └── midterm_table.expected.json   # 可选：同名轻标注文件
└── detached_answers/
    └── final_exam.docx
```

无需任何配置即可直接跑目录（自动按子目录名提取 `tags` 并发现 `.docx` / `.txt` / `.md`）。如需双击直接回车开跑，可在 `backend/.env` 中固定 `EVAL_DEFAULT_DATASET_DIR=D:\你的测评集目录`。

### 方式一：双击或拖拽 `eval.bat`（最简单）

仓库根目录的 `eval.bat` 专为 Windows 零记忆操作设计，全面兼容中文路径与空格路径（UTF-8 无乱码），自动优先使用 `backend\.venv\Scripts\python.exe`（不存在时回退系统 `python`）：

1. **直接拖拽文件夹/文件到 `eval.bat` 图标**：自动以 0 元 `offline` 模式运行批量测评，生成 JSON + HTML 报告，并**自动用默认浏览器打开 HTML 看板**，结束后暂停方便查看终端汇总。
2. **直接双击 `eval.bat`（极简交互菜单）**：自动读取 `backend/.env` 的 `EVAL_DEFAULT_DATASET_DIR` 或检测根目录 `eval_dataset/`（未配置时直接把测评集文件夹拖入窗口后回车），回车默认执行 `[1]`：
   - `[1]` 极速 0 元离线测评（默认，自动打开 HTML 看板）
   - `[2]` 端到端全量测评（含 LLM，隔离临时库不碰真实库，自动打开 HTML 看板）
   - `[3]` 一键生成 `manifest.json` 轻标注模板
   - `[4]` 自动对比最近两次测评报告（打开回归 Diff HTML 看板）
3. **命令行快捷参数**：

```bat
REM 1. 0 元离线测评 + 自动打开 HTML 看板
eval.bat "D:\我的测评集"

REM 2. 隔离临时库 e2e 测评 + 自动打开 HTML 看板
eval.bat "D:\我的测评集" e2e

REM 3. 一键生成 manifest.json 轻标注模板
eval.bat "D:\我的测评集" init

REM 4. 自动对比输出目录中最近两份测评报告并打开 Diff HTML 看板
eval.bat "D:\我的测评集" compare
eval.bat compare
```

### 方式二：高级 CLI 命令（`init-manifest` / `run` / `compare`）

以下命令均在 `backend/` 目录下运行（如使用虚拟环境请替换为 `.venv\Scripts\python.exe`；若已执行可编辑安装也可直接使用 `quizforge-eval` 命令替代 `python -m eval_harness`）。

#### 生成标准 `manifest.json` 模板（`init-manifest`）

```bash
python -m eval_harness init-manifest --dataset ../eval_dataset
# 或指定输出路径
python -m eval_harness init-manifest --dataset ../eval_dataset --output ../eval_dataset/manifest.json
```

#### 执行批量测评（`run`）

```bash
# 1. 0 元秒级离线基线测评（默认生成 JSON + 自包含单文件 HTML 看板；加 --open 自动打开浏览器）
python -m eval_harness run --dataset ../eval_dataset --mode offline --open

# 2. 按标签子集筛选并开启并发
python -m eval_harness run --dataset ../eval_dataset --tags tables,detached_answers --concurrency 4

# 3. 改完清洗规则后与历史基线做回归对比（退化样本在终端与 HTML 中标红）
python -m eval_harness run --dataset ../eval_dataset --mode offline --compare eval_reports/run-20270101-120000-abcd1234.json --open

# 4. 完整隔离端到端测评（临时 SQLite + Alembic 升级，不碰生产库）
python -m eval_harness run --dataset ../eval_dataset --mode e2e --output-dir eval_reports --open
```

常用参数（默认值统一从 `backend/.env` 的 `EVAL_DEFAULT_*` 读取）：

| 参数 | 对应环境变量 | 默认值 | 说明 |
|---|---|---|---|
| `--dataset` | `EVAL_DEFAULT_DATASET_DIR` | 空（未配置时必填） | 测评集目录、`manifest.json` 或单个 `.docx`/`.txt`/`.md` 文件 |
| `--target` | `EVAL_DEFAULT_TARGET` | `quizforge-pipeline` | 已注册的被测 Target 名称 |
| `--target-module` | `EVAL_DEFAULT_TARGET_MODULE` | `quizforge.eval_adapter` | 动态导入并调用 `register_targets(registry)` 的模块路径 |
| `--mode` | `EVAL_DEFAULT_MODE` | `offline` | 运行模式：`offline` 或 `e2e` |
| `--output-dir` | `EVAL_DEFAULT_OUTPUT_DIR` | `eval_reports` | 不可变 JSON 与自包含 HTML 报告输出目录 |
| `--concurrency` | `EVAL_DEFAULT_CONCURRENCY` | `1` | 并发执行样本数（>= 1） |
| `--tags` | — | 空 | 逗号分隔标签过滤（命中任意标签即纳入） |
| `--compare` | — | 空 | 历史基线 `RunRecord` JSON 路径 |
| `--html` / `--no-html` | — | `--html` | 是否生成自包含单文件 HTML 报告 |
| `--open` | — | 关闭 | 生成 HTML 报告后自动使用默认浏览器打开 |

#### 离线对比历史报告（`compare`）

```bash
# 自动扫描输出目录最近两份测评报告 JSON，生成 Diff HTML 并自动打开
python -m eval_harness compare --latest --output-dir eval_reports --open

# 手动指定两份历史报告对比
python -m eval_harness compare \
  eval_reports/run-baseline.json \
  eval_reports/run-candidate.json \
  --output-html eval_reports/diff-report.html \
  --open
```

---

## 3. 编写轻标注 `manifest.json`

无需为整卷 100 道题全量写 Golden Data，只需补充「题数区间 + 失败率上限 + 3～5 个关键抽查点（`spot_checks`）」即可形成高性价比回归门禁：

```json
{
  "schema_version": "1.0",
  "dataset_root": ".",
  "cases": [
    {
      "id": "tables/midterm_table",
      "input_path": "tables/midterm_table.docx",
      "tags": ["tables", "single_choice"],
      "expected": {
        "expected_question_count": 25,
        "min_questions": 24,
        "max_questions": 26,
        "max_failures": 1,
        "max_failure_rate": 0.05,
        "expected_types": {
          "single": 20,
          "judge": 5
        },
        "spot_checks": [
          {
            "stem_contains": "TCP 协议位于 OSI 模型的哪一层",
            "expected_answer": "C",
            "expected_type": "single"
          },
          {
            "stem_contains": "HTTP 是无状态协议",
            "expected_answer": "正确",
            "expected_type": "judge"
          }
        ]
      },
      "metadata": {
        "source": "2026 秋季计网期中样卷"
      }
    }
  ]
}
```

> 提示：若环境中已安装 `PyYAML`，`eval_harness` 也兼容 `manifest.yaml`；未安装时使用 `manifest.json` 或无 manifest 自动发现模式 100% 纯标准库零依赖运行。

---

## 4. 20 行代码接入第 2 个 Agent（升格为统一测评中台）

由于 `eval_harness` 核心底座与具体业务完全解耦，为任何新 Agent（如 SQL 生成 Agent、RAG 问答 Agent、文档摘要 Agent）接入同一套批量执行、打分、Diff 与 HTML 看板，只需实现一个 `BaseEvalTarget` 子类并导出 `register_targets`：

```python
from eval_harness import BaseEvalTarget, EvalCase, TargetRegistry, TargetResult


class MySecondAgentTarget(BaseEvalTarget):
    name = "rag-qa-agent"

    def __init__(self, *, mode: str = "offline") -> None:
        self.mode = mode

    def get_config_snapshot(self) -> dict[str, object]:
        return {"target_name": self.name, "mode": self.mode, "app_version": "0.1.0"}

    def run(self, case: EvalCase) -> TargetResult:
        answer = my_agent_invoke(case.input_path or case.input_data)
        return TargetResult(
            case_id=case.id,
            status="ok",
            output={"canonical_text": answer, "questions": [], "failures": []},
            metrics={"question_count": 0, "failure_count": 0},
        )


def register_targets(registry: TargetRegistry) -> None:
    registry.register(MySecondAgentTarget.name, MySecondAgentTarget)
```

随后直接用同一条 CLI 运行，无需改动 `eval_harness/` 中的任何一行代码：

```bash
python -m eval_harness run \
  --target-module my_project.eval_adapter \
  --target rag-qa-agent \
  --dataset ./my_rag_dataset
```
