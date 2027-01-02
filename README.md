### 📝 QuizForge（题炼）

- 🎯 个人自用的 Word 题库结构化处理与交互式刷题系统，形成「导入 → 刷题 → 订正」完整闭环。
- 📄 将教师下发的 `.docx` 题库抽取为结构化题库，支持作答判题、查看解析、标记异常与人工订正。
- 🛠️ 按生产级工程标准交付，以 `AGENTS.md` 与 `docs/00`–`11` 文档体系作为唯一事实源。

[![Version](https://img.shields.io/badge/Version-v0.7.0-1a7f37?style=flat-square)](./CHANGELOG.md)
[![GitHub](https://img.shields.io/badge/GitHub-kaveniq%2FQuizForge-24292f?style=flat-square&logo=github&logoColor=white)](https://github.com/kaveniq/QuizForge)
[![Docs](https://img.shields.io/badge/Docs-00--11_Specs-0969da?style=flat-square)](./docs/00-charter.md)
[![Changelog](https://img.shields.io/badge/Changelog-v0.6.1-0969da?style=flat-square)](./CHANGELOG.md#v061)

---

### 🚀 核心功能与版本亮点

| 模块 | 能力概述与当前状态 | 核心技术 |
| :--- | :--- | :--- |
| [**📚 题库与导入**](./docs/04-question-schema.md) | 按课程管理单层题库。上传 `.docx` 后分块抽取六种题型，使用文件哈希检查重复导入。 | `python-docx` `OpenAI SDK` |
| [**🧩 失败明细与补录**](./docs/05-api-contract.md) | 点击文档名查看失败原因，对照原文重新识别或人工补录。新增题目追加到文档末尾。 | `Alembic` `SQLite` |
| [**✍️ 交互刷题与订正**](./docs/05-api-contract.md) | 按原文顺序作答，查看判题结果、参考答案与解析。可回看错题、标记异常并手动订正题目。 | `FastAPI` `Vue 3` |
| [**📊 轻量测评中台雏形**](./docs/11-eval-harness.md) | 零业务侵入纯标准库测评底座，支持目录自动发现、5 类确定性打分器、基线 Diff 与自包含单文件 HTML 看板。 | `eval_harness` `Python Stdlib` |
| [**🤖 AI 备考助教与 MCP**](./docs/05-api-contract.md) | 统一注册 6 个备考工具并同时导出 OpenAI Function Calling 与零依赖 MCP Streamable HTTP `/mcp` 端点，支持知识点学习记忆与多步工具循环对话。 | `ToolRegistry` `MCP HTTP` `SQLite` |

#### v0.7.0 版本更新（Release Notes）

- **统一工具注册中心与零依赖 MCP Streamable HTTP 端点（`/mcp`）**。新增 `ToolRegistry`（`backend/quizforge/services/tool_registry.py`）作为唯一工具定义源，统一注册 6 个备考工具：`get_wrong_question_stats`、`search_questions`、`generate_variant_questions`、`grade_and_record_answer`、`get_study_memory`、`update_study_memory`，并同时导出 OpenAI Function Calling Schema 与 MCP Tool Descriptor。零新增第三方依赖实现 MCP Streamable HTTP / JSON-RPC 2.0 端点（默认 `POST /mcp`，`GET` 返回 `405`，`DELETE` 返回 `204`，支持 `Mcp-Session-Id` 会话头；可通过 `MCP_ENABLED` / `MCP_ENDPOINT_PATH` 开关或调整路径）。
- **知识点粒度学习记忆（`study_memories`）**。新增按 `(user_id, bank_id, knowledge_point)` 唯一索引的知识点掌握度与复习调度记忆表，提供 EMA 掌握度更新、`weak` / `developing` / `proficient` / `mastered` 四档分级、薄弱点摘要与间隔复习时间计算，以及只读查询接口 `GET /api/v1/tutor/memories`。
- **AI 备考助教 Agent 多步工具循环（`/api/v1/tutor/*`）**。新增 `tutor_sessions` 与 `tutor_messages` 表及 `TutorAgentService`，实现可配置步数上限的多步工具调用循环与历史窗口裁剪，持久化对话、工具调用轨迹与生成变式题；提供 `POST /api/v1/tutor/chat`、`GET /api/v1/tutor/sessions`、`GET /api/v1/tutor/sessions/{session_id}`、`DELETE /api/v1/tutor/sessions/{session_id}` 与 `GET /api/v1/tutor/memories` 接口。变式题生成强制复用结构校验并仅通过指定工具回传，禁止自动修改题干、选项与答案。
- **Alembic `006` 无损新增表与配置扩展**。新增 Alembic `006`（仅创建 `study_memories`、`tutor_sessions`、`tutor_messages` 三张新表，不改动任何既有表结构）；在 `Settings` 与 `backend/.env.example` 新增 `DEFAULT_USER_ID`、`MEMORY_*`、`MCP_*` 与 `TUTOR_*` 系列配置项（详见下方「本地运行」）。

#### v0.6.1 版本更新（Release Notes）

- **根目录一键/拖拽式 Windows 测评启动器（`eval.bat`）**。支持直接把测评集目录或文件拖到 `eval.bat` 图标上运行 0 元离线测评并自动弹出 HTML 看板；支持快捷参数（`eval.bat "<path>" [e2e|init|compare]` 与 `eval.bat compare`）；也支持直接双击打开零参数交互式极简菜单（回车默认执行离线测评，自动读取 `EVAL_DEFAULT_DATASET_DIR` 或根目录 `eval_dataset/`，兼容中文路径与空格路径，UTF-8 无乱码）。
- **CLI 与配置便捷增强**。`eval_harness.cli` 的 `run` 与 `compare` 子命令新增 `--open` 参数（纯标准库 `webbrowser.open` 自动打开生成的 HTML 看板），新增 `compare --latest [--output-dir <dir>] [--open]` 自动扫描最近两份测评报告 JSON 生成回归 Diff 看板；`Settings` 与 `backend/.env.example` 新增 `EVAL_DEFAULT_DATASET_DIR=`；`backend/pyproject.toml` 注册 `[project.scripts]` 入口 `quizforge-eval = "eval_harness.cli:main"`。本版本无数据库结构变更。

#### v0.6.0 版本更新（Release Notes）

- **零业务/零框架侵入的通用测评底座（`backend/eval_harness/`）**。纯 Python 标准库实现（零新增第三方强依赖，零静态导入 `quizforge`/`fastapi`/`starlette`/`sqlalchemy`），提供完整数据契约（`schema.py`）、数据集自动发现与 `manifest.json` 模板生成（`dataset.py`）、插件化 `BaseEvalTarget`/`TargetRegistry`（`target.py`）、5 个 0 元确定性 Code Grader 与 `BaseLLMJudgeGrader` 抽象占位（`graders.py`）、可配置并发度与单条异常隔离的批量执行引擎（`runner.py`）、终端摘要/基线 Diff/自包含单文件 HTML 看板（`reporter.py`）以及 `python -m eval_harness`（`run` / `compare` / `init-manifest`）CLI。
- **QuizForge 双模式测评适配器（`backend/quizforge/eval_adapter.py`）**。通过动态注册钩子 `register_targets` 注册 `quizforge-pipeline`：`offline` 模式 0 元秒级直连清洗与规则预解析流水线（不调 LLM、不碰数据库）；`e2e` 模式在 `TemporaryDirectory` 内创建全新隔离临时 SQLite 数据库并执行 Alembic 升级到 head，运行完整异步导入链路后自动清理，绝不触碰真实生产库。
- **配置与安全隔离**。在 `Settings` 与 `backend/.env.example` 新增 `EVAL_DEFAULT_OUTPUT_DIR`、`EVAL_DEFAULT_CONCURRENCY`、`EVAL_DEFAULT_MODE`、`EVAL_DEFAULT_TARGET_MODULE`；在 `.gitignore` 中忽略 `eval_reports/`、`eval_dataset/` 与 `*.eval-run.json`；新增 [docs/11-eval-harness.md](./docs/11-eval-harness.md) 使用指南。本版本无数据库结构变更。

#### v0.5.0 版本更新（Release Notes）

- **DOCX 段落与表格真实阅读顺序提取**。升级 `DocxParser` 遍历 `document.element.body` 子节点（`CT_P` 与 `CT_Tbl`），表格按行以 ` | ` 拼接并跳过水平/垂直合并续接单元格，确保表格排版题目、选项与答案不漏提、不重复、不错位。
- **可插拔工业级脏数据清洗规则链**。在零 Web/ORM 侵入的 `quizforge/pipeline/` 中构建可插拔清洗规则链，支持异常不可见字符与空白清理、高频重复页眉/页脚/水印与孤立页码剔除（保护合法短选项与常见题型/答案标题）、PDF 转 Word 断行与英文连字符智能缝合、标点/题号/选项/带编号空位/答案解析标签规整，并输出结构化 `NormalizeReport` 清洗摘要。
- **题答分离自动对齐与零重叠原子切块**。自动识别文档末尾或章节末尾的集中参考答案区（如 `1-5 ABCDA`、`1.A 2.B`、`1. A（解析：...）`）并按题号回填对齐正文题目，剥离已消费答案区；切块阶段严格按完整题目原子块打包，chunk 间保持 0 字符重叠，超长无题号文本仅在换行/句末标点/词边界切分。
- **标准干净文本中间资产与只读预览/导出 API**。Alembic `005` 无损新增 `canonical_text`、`cleaned_at`、`cleaning_summary` 与去重跳过计数列；新增只读接口 `GET /api/v1/documents/{document_id}/canonical-text`（支持 JSON 预览与 `?download=true&format=md|txt` 导出），文档详情页新增「预览干净文本」弹窗与「导出文本」按钮。
- **去重跳过与待处理失败彻底分家**。同步/异步导入因 `content_hash` 命中的重复题仅累加 `skipped_duplicate_count` / `duplicate_skipped_count`，不再写入待处理失败明细表，也不计入失败计数；文档详情页在有去重记录时展示轻量提示「去重跳过 N 条」。

#### v0.4.1 版本更新（Release Notes）

- **带编号填空下划线源头修复**。前后端统一收口填空空位解析规则，`___1___`、`____2____`、`___ 3 ___` 与普通 `___`/`____` 均识别为 1 个空位，消除规则提取、V9 校验、作答判题、刷题页与订正页的空位计数偏差。
- **人工订正填空自由编辑**。订正与补录填空题时可自由删除任意空位（至少保留 1 空）或点击「+ 添加空位」新增空位，实时展示题干空位数与答案空位数对齐状态，并提供一键同步，彻底避免多余空位必填死锁。
- **失败明细统计卡交互筛选**。文档失败明细页顶部「导入失败」和「待处理」卡片支持点击筛选与高亮选中态，支持按状态分页与实时计数刷新，其余三张统计卡保持纯展示。本版本无数据库结构变更。

#### v0.4.0 版本更新（Release Notes）

- **独立零侵入五段流水线（`quizforge/pipeline/`）**。通过协议解耦解析、抽取与入库端口，按 `parse` → `normalize` → `chunk` → `extract` → 校验与 `AssetSink` 按块提交执行，不直接依赖 FastAPI、SQLAlchemy 或 SQLite。
- **后台异步边洗边入库与切页不中断**。`POST /api/v1/documents` 改为返回 `202` 与 `job_id`，上传后即可切页；展开文档可查看导入阶段、总块数/已完成块数、规则与 AI 各自入库题数及失败数。首题入库即可开始刷题，进度可通过 `/api/v1/documents/{document_id}/import-status` 与 `/api/v1/import-jobs/{job_id}` 查询（见 [接口契约](./docs/05-api-contract.md)）。
- **规则预解析 + 可控并发 LLM + `EXTRACTION_MODEL` 解耦**。默认优先执行规则提取，剩余片段通过可控并发上限回退 LLM，支持限流及瞬时错误的指数退避重试，并可通过 `EXTRACTION_MODEL` 独立指定抽取模型（留空则沿用 `LLM_MODEL`）。
- **只读题目资产接口**。新增 `GET /api/v1/assets/questions`，支持按 `bank_id`、`document_id`、`question_type`、`extraction_source`（`rule` / `llm` / `manual`）、`keyword`、`wrong_only` 筛选及 `offset`/`limit` 分页，返回 `extraction_source`、`content_hash` 与 `import_job_id`。
- **SQLite WAL 与并发保护**。文件型 SQLite 自动启用 `PRAGMA journal_mode=WAL` 与 `PRAGMA busy_timeout`，并配合 `DB_BUSY_TIMEOUT_MS` 及短事务写锁冲突指数退避重试，降低并发导入与读取时的锁冲突风险。

#### v0.3.0 版本更新（Release Notes）

- **六种题型**。导入、编辑和补录支持单选、多选、判断、填空、名词解释与简答。刷题页显示各题型数量，可筛选某一题型继续练习。
- **填空判题**。按空位顺序匹配，忽略首尾空白及大小写并归一化全半角。每空命中任一已录入的同义答案即算该空正确，全部命中才算整题正确。提交后可查看逐空结果、手动改判整题或撤销改判。
- **主观题判题**。名词解释和简答默认由 AI 对照参考答案与采分点作语义判断，显示对错和评语。AI 不可用时转为待自评，可对照参考答案自行判定。待自评记录排除在错题与正确率统计之外，已判结果支持改判和撤销。
- **失败项重新识别**。在文档明细中可重试单条记录，也可一键处理整份文档的失败项。只对留有原文的待处理项调用模型，跳过已解决项和缺原文的历史项。新题经校验、去重后追加；缺原文但有明细的条目仍可人工补录。
- **Windows 启动与升级**。仓库根目录提供 `start.bat` 和 `start.ps1`，默认由后端在同一端口提供页面与 API，开发模式同时启动 Vite 和热重载后端。旧库备份后手动升级到 Alembic `003`。新增五项配置见下方「本地运行」。

#### v0.2.0 版本更新（Release Notes）

- **文档失败明细与计数展示**。展开题库即可查看文档名称、导入时间、初次导入成功/失败数以及待处理、已补录、无明细计数；点击文档名查看持久化的失败原文、失败原因与已识别字段。
- **单条人工订正与事务补录**。对照保存的原文与识别字段，订正单选、多选或判断题后点击「补录入库」；校验通过后在同一事务内追加到该文档题目末尾并更新明细状态，未通过时保留表单输入，重复提交同一明细幂等返回已有补录结果。
- **Alembic 基线迁移与启动校验**。引入 Alembic `001`–`002`（`extraction_failures` 表）校验并迁移 v0.1.0 基线库，保留原题库、文档、题目、作答记录、异常标记及历史失败摘要；应用启动时若检测到待迁移库会给出手动升级提示。
- **并发重复导入修复**。在抽取阶段释放 SQLite 读事务，基于文件哈希约束原子写入；同一份文档并发导入时仅首个请求成功，重复请求返回包含原文档位置的 `409` 提示。

#### v0.1.0（MVP）版本更新（Release Notes）

- **单层题库管理（FR-01）**。按课程新建、重命名、删除和浏览单层题库。
- **`.docx` 导入、去重与分块抽取（FR-02～FR-05）**。上传 `.docx` 文档并基于文件内容哈希全局拦截重复导入；按块调用 OpenAI 兼容协议模型抽取单选、多选与判断题，经 V1～V8 逐题校验后入库，保留原文题号并生成文档内系统顺序号，同时输出导入结果与失败明细。
- **题目浏览与人工订正（FR-06）**。支持浏览已入库题目、对照原文片段并人工编辑订正。
- **顺序刷题、判题与错题记录（FR-07～FR-08）**。按原文顺序作答，提交后展示判题结果、参考答案与解析；持久化每次作答记录，并按最近一次作答结果生成错题列表。
- **异常标记与清单（FR-09）**。支持标记题目异常、查看异常清单与取消标记。
- **工程基线与规格体系**。装配六个 MVP 业务路由与本地单用户鉴权占位中间件，交付 Vue 3 + Vite 前端与 FastAPI + SQLAlchemy + SQLite 后端，并建立 `AGENTS.md` 与 `docs/00`–`11` 唯一事实源文档体系。

---

### ⚡ 技术栈

- **🤖 文档解析与 LLM** —
  ![python-docx](https://img.shields.io/badge/python--docx-1.1+-24292f?style=flat-square)
  ![OpenAI Compatible](https://img.shields.io/badge/OpenAI_Compatible-DeepSeek-24292f?style=flat-square)
  ![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?style=flat-square&logo=pydantic&logoColor=white)
- **⚙️ 后端与持久化** —
  ![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)
  ![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi&logoColor=white)
  ![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-D71F00?style=flat-square&logo=sqlalchemy&logoColor=white)
  ![Alembic](https://img.shields.io/badge/Alembic-1.16+-24292f?style=flat-square)
  ![SQLite](https://img.shields.io/badge/SQLite-3.35+-003B57?style=flat-square&logo=sqlite&logoColor=white)
- **🌐 前端与工程化** —
  ![Vue.js](https://img.shields.io/badge/Vue.js-3.5+-4FC08D?style=flat-square&logo=vuedotjs&logoColor=white)
  ![Vite](https://img.shields.io/badge/Vite-6.0+-646CFF?style=flat-square&logo=vite&logoColor=white)
  ![pytest](https://img.shields.io/badge/pytest-8.3+-0A9EDC?style=flat-square&logo=pytest&logoColor=white)
  ![mypy](https://img.shields.io/badge/mypy-1.15+-2A6DB2?style=flat-square)

---

### 💻 本地运行

Windows 完成后端初始配置和显式建库后，双击仓库根目录的 `start.bat` 即可启动。脚本按需安装前端依赖并构建，健康检查通过后打开浏览器。首次可在 PowerShell 中按顺序执行：

```powershell
Set-Location backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
# 在 .env 中填写 LLM_API_KEY，供文档抽取和 AI 判题使用
.venv\Scripts\python.exe -m quizforge.init_db
Set-Location ..
.\start.bat
```

日常启动可双击 `start.bat` 或在 PowerShell 执行 `.\start.ps1`，浏览器默认打开 `http://127.0.0.1:8000`。更新源码后如已有旧构建，请先在 `frontend` 执行 `npm run build` 刷新页面。联调时执行 `.\start.bat --dev` 或 `.\start.ps1 -Dev`。用 Ctrl+C 或关闭启动窗口结束服务。旧库请先按「版本升级」备份并迁移。

在 `backend/.env` 中可调整提取、判题和启动配置。

| 配置项 | 默认值 | 用途 |
| :--- | :--- | :--- |
| `EXTRACTION_MODEL` | 空 | 提取专用模型，空值沿用 LLM_MODEL。 |
| `EXTRACTION_MAX_CONCURRENCY` | `4` | 后台提取的最大并发调用数。 |
| `EXTRACTION_RULE_FIRST` | `true` | 启用规则优先提取。 |
| `EXTRACTION_LLM_MAX_RETRIES` | `2` | 模型限流及瞬时错误的额外重试次数。 |
| `PIPELINE_STRIP_HEADERS_FOOTERS` | `true` | 是否剔除高频重复页眉/页脚/水印与孤立页码行。 |
| `PIPELINE_STITCH_BROKEN_LINES` | `true` | 是否智能缝合 PDF 转 Word 断行与选项/单词劈断。 |
| `PIPELINE_MERGE_DETACHED_ANSWERS` | `true` | 是否自动识别并对齐集中参考答案区。 |
| `PIPELINE_HEADER_FOOTER_MIN_REPEAT` | `3` | 判定页眉/页脚/水印的最少重复行次数（至少 2）。 |
| `DB_BUSY_TIMEOUT_MS` | `15000` | SQLite 锁等待超时毫秒数（文件型数据库同时启用 WAL 模式）。 |
| `SUBJECTIVE_JUDGE_MODE` | `ai` | 主观题使用 AI 判题，设为 `self_eval` 可直接自评。 |
| `FRONTEND_DIST_DIR` | `frontend/dist` | 后端托管的前端构建目录，相对路径从仓库根目录算起。 |
| `APP_HOST` | `127.0.0.1` | 一键启动时后端的监听地址。 |
| `APP_PORT` | `8000` | 一键启动时后端的监听端口。 |
| `STARTUP_TIMEOUT_SECONDS` | `30` | 启动器等待后端健康检查通过的最长秒数。 |
| `EVAL_DEFAULT_DATASET_DIR` | 空 | 测评启动器与 CLI 默认测评集路径（配置后双击 `eval.bat` 回车即可开跑）。 |
| `EVAL_DEFAULT_OUTPUT_DIR` | `eval_reports` | 测评中台默认 JSON/HTML 报告输出目录。 |
| `EVAL_DEFAULT_CONCURRENCY` | `1` | 测评中台默认样本并发度。 |
| `EVAL_DEFAULT_MODE` | `offline` | 测评中台默认运行模式（`offline` 或 `e2e`）。 |
| `EVAL_DEFAULT_TARGET_MODULE` | `quizforge.eval_adapter` | 测评中台 CLI 默认动态加载的目标适配器模块。 |
| `DEFAULT_USER_ID` | `default` | 单用户默认身份标识（用于学习记忆、助教会话与 MCP 请求隔离）。 |
| `MEMORY_INITIAL_MASTERY_SCORE` | `0.5` | 新知识点的初始掌握度分数（`0.0`–`1.0`）。 |
| `MEMORY_CORRECT_ALPHA` | `0.25` | 作答正确时的掌握度 EMA 更新系数。 |
| `MEMORY_WRONG_ALPHA` | `0.35` | 作答错误时的掌握度 EMA 更新系数。 |
| `MEMORY_STREAK_BONUS` | `0.05` | 连续答对时的掌握度额外加成。 |
| `MEMORY_LEVEL_DEVELOPING_THRESHOLD` | `0.4` | 掌握度分级阈值：`developing` 下限（严格递增）。 |
| `MEMORY_LEVEL_PROFICIENT_THRESHOLD` | `0.7` | 掌握度分级阈值：`proficient` 下限（严格递增）。 |
| `MEMORY_LEVEL_MASTERED_THRESHOLD` | `0.85` | 掌握度分级阈值：`mastered` 下限（严格递增）。 |
| `MEMORY_REVIEW_INTERVALS_HOURS` | `4,24,72,168` | 四档掌握度对应的间隔复习小时数（逗号分隔 4 个正整数）。 |
| `MCP_ENABLED` | `true` | 是否挂载 MCP Streamable HTTP 端点。 |
| `MCP_ENDPOINT_PATH` | `/mcp` | MCP 端点路径（必须以 `/` 开头）。 |
| `MCP_PROTOCOL_VERSION` | `2025-03-26` | MCP `initialize` 协商的协议版本号。 |
| `MCP_SERVER_NAME` | `quizforge-mcp` | MCP 服务标识名称。 |
| `TUTOR_MODEL` | 空 | AI 备考助教专用模型，空值沿用 `LLM_MODEL`。 |
| `TUTOR_TEMPERATURE` | `0.3` | AI 备考助教对话生成温度（`0.0`–`1.5`）。 |
| `TUTOR_MAX_STEPS` | `6` | 单轮助教对话允许的最大工具调用步数（`1`–`20`）。 |
| `TUTOR_TOOL_TIMEOUT_SECONDS` | `30` | 单个助教工具执行的超时秒数。 |
| `TUTOR_DEFAULT_VARIANT_COUNT` | `3` | 变式题工具默认生成题数。 |
| `TUTOR_MAX_VARIANT_COUNT` | `5` | 变式题工具单次最大生成题数（不小于默认值）。 |
| `TUTOR_VARIANT_MAX_RETRIES` | `1` | 变式题生成校验失败时的额外重试次数。 |
| `TUTOR_HISTORY_WINDOW` | `20` | 送入助教模型的最近对话历史条数窗口（`2`–`100`）。 |
| `TUTOR_SYSTEM_PROMPT` | 空 | 自定义助教系统提示词，空值使用内置默认提示词。 |

#### 1. 环境准备

- Python `3.11+`、Node.js `20 LTS+`、SQLite `3.35+`（随 Python 提供）
- DeepSeek 或任意 OpenAI 兼容协议的 `LLM_API_KEY`

#### 2. 初始化与启动后端

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env               # 在 .env 中填入 LLM_API_KEY
python -m quizforge.init_db        # 建表（或升级迁移）并校验外键约束
uvicorn quizforge.main:app --reload --port 8000
```

#### 3. 启动前端

```bash
cd frontend
npm install
npm run dev
```

手动联调时访问 `http://localhost:5173`。默认后端的 `GET http://localhost:8000/health` 返回 `{"status":"ok","version":"0.7.0","db":"ok"}`。更多配置与运维细节见 [09-operations.md](./docs/09-operations.md)。

#### 4. 快速运行测评中台

**方式一：双击或拖拽 `eval.bat`（最简单）**

- **拖拽运行**：直接将本地测评集文件夹或单个 `.docx`/`.txt`/`.md` 文件拖到根目录 `eval.bat` 图标上，自动执行 0 元 `offline` 测评并弹出 HTML 看板。
- **双击菜单**：直接双击 `eval.bat`（可在 `backend/.env` 配置 `EVAL_DEFAULT_DATASET_DIR` 实现回车直接开跑），按需选择 `[1]` 0 元离线测评、`[2]` 隔离临时库 `e2e` 测评、`[3]` 生成 `manifest.json` 模板或 `[4]` 自动对比最近两次报告。
- **命令行快捷参数**：

```bat
eval.bat "D:\我的测评集"            # 0 元 offline 测评 + 自动打开 HTML 看板
eval.bat "D:\我的测评集" e2e        # 隔离临时库 e2e 测评 + 自动打开 HTML 看板
eval.bat "D:\我的测评集" init       # 一键生成 manifest.json 模板
eval.bat compare                    # 自动对比最近两次测评报告并打开 Diff HTML 看板
```

**方式二：高级 CLI 命令**

```bash
cd backend
python -m eval_harness run --dataset ../eval_dataset --mode offline --open
python -m eval_harness compare --latest --output-dir eval_reports --open
```

完整说明、轻标注 `manifest.json` 示例与多 Agent 扩展方式见 [11-eval-harness.md](./docs/11-eval-harness.md)。

---

### 🔄 版本升级

#### 升级到 v0.7.0

支持从标准 v0.1.0–v0.6.1 数据库原地无损升级。停止服务并备份数据库、上传文件及配置，确认数据库位置后在 `backend` 中用原虚拟环境执行 `python -m quizforge.init_db`。Alembic `006` 仅新增 `study_memories`、`tutor_sessions`、`tutor_messages` 三张新表及索引，不修改任何现有表结构与历史数据。启动脚本不会自动迁移。

#### 升级到 v0.5.0

支持从标准 v0.1.0–v0.4.1 数据库原地无损升级。停止服务并备份数据库、上传文件及配置，确认数据库位置后在 `backend` 中用原虚拟环境执行 `python -m quizforge.init_db`。Alembic `005` 在 `documents` 与 `import_jobs` 上仅新增可空或带默认值的列（`canonical_text`、`cleaned_at`、`cleaning_summary`、`duplicate_skipped_count`、`skipped_duplicate_count`），完整保留历史题目、作答、失败明细与任务记录。启动脚本不会自动迁移。

#### 升级到 v0.4.0

支持从标准 v0.1.0、v0.2.0 或 v0.3.0 数据库原地升级。停止服务并备份数据库、上传文件及配置，确认数据库位置后在 `backend` 中用原虚拟环境执行 `python -m quizforge.init_db`。Alembic `004` 新增导入任务表与题目来源追踪字段，保留原题、作答和失败摘要（旧题提取来源保持为空）。没有留存原文的旧失败明细可以手动订正。启动脚本不会自动迁移。

#### 从 v0.1.0 升级到 v0.2.0

v0.2.0 新增查看文档失败明细与单条订正补录：展开题库后点击文档名称，即可查看导入时间、计数及各条明细。升级旧库请按以下步骤操作：

1. 停止 QuizForge 后端。确认 `backend/.env` 中的 `DATA_DIR` 和 `DATABASE_URL` 指向旧数据，默认路径为 `backend/data/quizforge.db`。
2. 在升级前备份数据库、上传目录及本地配置。使用 Python 自带的 SQLite 备份功能（示例使用默认路径和尚未使用的备份文件名），并将 `data/uploads/` 与 `.env` 复制到安全位置；自定义路径时请替换命令中的源路径：

   ```sh
   cd backend
   python -c "import sqlite3; src = sqlite3.connect('file:data/quizforge.db?mode=ro', uri=True); dst = sqlite3.connect('quizforge-v010-before-upgrade.db'); src.backup(dst); dst.close(); src.close()"
   ```

3. 切换到 v0.2.0 后，在原后端虚拟环境中安装更新的依赖，并在 `backend` 目录执行初始化命令（使用 Alembic 升级现有库，或在空路径初始化新库）：

   ```sh
   python -m pip install -r requirements.txt
   python -m quizforge.init_db
   ```

4. 重启应用。展开题库，核对已有文档、题数及作答记录；旧失败摘要可在明细页查看并人工补录，未保存明细的历史失败保留原计数。

> **迁移与回滚说明**
> - 后端启动时仅检查数据库。若提示需要迁移，请停止服务，按本节步骤备份并在 `backend` 运行 `python -m quizforge.init_db`，然后重启。
> - 对尚未登记迁移版本的现有库，初始化只接受匹配 v0.1.0 基线且外键检查通过的结构；遇到非标准结构或外键错误时会中止，不写入迁移标记，请核对数据库配置与备份版本。
> - 回滚需要停服，在保留升级后数据副本的前提下切回 v0.1.0 并恢复升级前的数据库、上传目录及配置；备份恢复会丢弃升级后新增的补录与作答。

---

### 📚 文档索引与阅读顺序

| 文档 | 内容 |
| :--- | :--- |
| [AGENTS.md](./AGENTS.md) | 执行手册：必读顺序、任务流程、禁止事项、交付格式 |
| [docs/00-charter.md](./docs/00-charter.md) | 项目宪章：目标、成功标准、MVP 范围、非目标 |
| [docs/01-requirements.md](./docs/01-requirements.md) | 需求规格与验收标准（FR/NFR） |
| [docs/02-architecture.md](./docs/02-architecture.md) | 系统架构、依赖方向、扩展点、ADR |
| [docs/03-data-model.md](./docs/03-data-model.md) | 数据模型与字段字典、事务与迁移规则 |
| [docs/04-question-schema.md](./docs/04-question-schema.md) | 题库数据契约、校验规则、归一化与判题规则 |
| [docs/05-api-contract.md](./docs/05-api-contract.md) | 接口契约与错误码表 |
| [docs/06-coding-standards.md](./docs/06-coding-standards.md) | 编码与工程规范、依赖清单 |
| [docs/07-testing.md](./docs/07-testing.md) | 测试策略、必测用例清单 |
| [docs/08-git-workflow.md](./docs/08-git-workflow.md) | 分支、提交、版本、回滚规程 |
| [docs/09-operations.md](./docs/09-operations.md) | 配置变量、启动、日志、备份恢复 |
| [docs/10-roadmap.md](./docs/10-roadmap.md) | 版本路线与变更流程 |
| [docs/11-eval-harness.md](./docs/11-eval-harness.md) | 轻量测评中台雏形使用指南（CLI、轻标注与多 Agent 扩展） |
| [docs/11-traceability.md](./docs/11-traceability.md) | 需求追踪矩阵与验收脚本 |

**实现者阅读顺序**：`AGENTS.md` → `docs/00-charter.md` → `docs/01-requirements.md` → 按任务选读 `02`–`05` → 实现前读 `06`、`07`；提交前读 `08`；运行部署读 `09`。

---

<sub>✨ QuizForge v0.7.0 · ⚡ 文档即契约，模板排版参考自 kaveniq/kaveniq</sub>
