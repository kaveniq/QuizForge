# Changelog

本文件记录 QuizForge 的所有重要变更，格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/) 与语义化版本规范。

## [Unreleased]

## [v0.7.0]

### 新增

- **统一工具注册中心（`ToolRegistry`）与零依赖 MCP Streamable HTTP 端点（`/mcp`）**：
  - 新增 `backend/quizforge/services/tool_registry.py` 作为唯一工具定义源，统一注册 6 个备考工具：`get_wrong_question_stats`、`search_questions`、`generate_variant_questions`、`grade_and_record_answer`、`get_study_memory`、`update_study_memory`，同时导出 OpenAI Function Calling Schema 与 MCP Tool Descriptor；
  - 新增 `backend/quizforge/services/mcp_service.py` 与 `backend/quizforge/api/mcp.py`，零新增第三方依赖实现 MCP Streamable HTTP / JSON-RPC 2.0 端点（默认 `POST /mcp`，`GET` 返回 `405`，`DELETE` 返回 `204`，支持 `Mcp-Session-Id` 会话头；可通过 `MCP_ENABLED` / `MCP_ENDPOINT_PATH` 开关或调整路径）。
- **知识点粒度学习记忆（`study_memories`）与 Alembic `006` 无损迁移**：
  - 新增 `backend/quizforge/domain/mastery.py` 与 `backend/quizforge/services/study_memory_service.py`，按 `(user_id, bank_id, knowledge_point)` 唯一索引维护知识点掌握度与复习调度记忆，提供 EMA 掌握度更新、`weak` / `developing` / `proficient` / `mastered` 四档分级、薄弱点摘要与间隔复习时间计算；
  - 新增 Alembic `006`（`006_study_memories_and_tutor.py`），仅创建 `study_memories`、`tutor_sessions`、`tutor_messages` 三张新表及索引，不修改任何现有表结构与历史数据。
- **AI 备考助教 Agent 多步工具循环（`/api/v1/tutor/*`）**：
  - 新增 `backend/quizforge/services/tutor_agent_service.py`、`backend/quizforge/api/tutor.py` 与 `backend/quizforge/domain/tutor_schemas.py`，并在 `backend/quizforge/ingestion/llm_client.py` 扩展工具调用能力，实现可配置步数上限的多步工具调用循环与历史窗口裁剪，持久化对话、工具调用轨迹与生成变式题；
  - 新增接口：`POST /api/v1/tutor/chat`、`GET /api/v1/tutor/sessions`、`GET /api/v1/tutor/sessions/{session_id}`、`DELETE /api/v1/tutor/sessions/{session_id}`、`GET /api/v1/tutor/memories`。变式题生成强制复用结构校验并仅通过指定工具回传，禁止自动修改题干、选项与答案。
- **配置与版本同步**：在 `backend/quizforge/config.py` 与 `backend/.env.example` 新增 `DEFAULT_USER_ID`、`MEMORY_*`、`MCP_*` 与 `TUTOR_*` 系列配置项；前后端版本元数据（`backend/pyproject.toml`、`backend/quizforge/__init__.py`）升级至 `0.7.0`。
- **测试与验收**：后端全量 `pytest` 563 项通过，含 26 项 v0.7.0 新增验收测试（`test_mastery_v070.py`、`test_tutor_tools_v070.py`、`test_mcp_v070.py`、`test_tutor_agent_v070.py`、`test_migration_v070.py`）并完成既有版本与迁移基线断言对齐。

### 升级

- 支持从标准 v0.1.0–v0.6.1 数据库原地无损升级：停止服务并备份数据库、上传文件及配置后，在 `backend` 目录使用原虚拟环境执行 `python -m quizforge.init_db`。Alembic `006` 仅新增三张表与索引，不改动既有表结构与历史数据；启动脚本不会自动迁移。

## [v0.6.1]

### 新增

- 新增仓库根目录一键/拖拽式 Windows 测评启动器 `eval.bat`（UTF-8 无乱码，全面兼容中文与空格路径，自动定位 `backend\.venv\Scripts\python.exe` 并支持回退系统 `python`）：
  - 支持直接拖拽测评集文件夹或单个文件到 `eval.bat` 图标运行 0 元 `offline` 测评并自动打开 HTML 看板；
  - 支持快捷命令行参数：`eval.bat "<dataset_path>"`、`eval.bat "<dataset_path>" e2e`、`eval.bat "<dataset_path>" init`、`eval.bat "<dataset_path>" compare` 与 `eval.bat compare`；
  - 支持双击零参数进入交互式极简菜单（回车默认选 `[1]` 离线测评，自动读取 `.env` 中的 `EVAL_DEFAULT_DATASET_DIR` 或检测根目录 `eval_dataset/`，未配置时提示拖入文件夹并自动去除首尾引号）。
- `backend/eval_harness/cli.py` 增强（继续保持纯标准库、零业务/框架静态导入）：
  - `run` 与 `compare` 子命令新增可选 `--open` 参数，使用标准库 `webbrowser.open(html_path.resolve().as_uri())` 自动打开 HTML 看板；
  - `compare` 子命令新增 `--latest [--output-dir <dir>] [--open]`，自动扫描输出目录最近两份有效测评报告 JSON 生成回归 Diff 看板（不足两份时返回非零退出码并输出友好中文提示）。
- `backend/quizforge/config.py`、`backend/.env.example` 与 `docs/09-operations.md` 新增 `EVAL_DEFAULT_DATASET_DIR=`（默认空字符串），支持在 `.env` 中固定常用测评集路径。
- `backend/pyproject.toml` 新增 `[project]` 元数据与 `[project.scripts]` 入口 `quizforge-eval = "eval_harness.cli:main"`（保持 `python -m eval_harness` 完全兼容）。
- 同步更新 `README.md` 与 `docs/11-eval-harness.md`，将「方式一：双击或拖拽 `eval.bat`（最简单）」置为快速开始首选方式，保留高级 CLI 命令在后；前后端版本号统一升级为 `0.6.1`。

### 升级

- 本版本无数据库结构变更，已有 v0.5.0 / v0.6.0 数据库可直接启动使用。

## [v0.6.0]

### 新增

- 新增 100% 零业务/零框架侵入、纯标准库的通用测评底座 `backend/eval_harness/`：
  - `schema.py`：统一数据契约（`SpotCheck`、`ExpectedSpec`、`EvalCase`、`TargetResult`、`GradeResult`、`CaseRunRecord`、`TagSummary`、`RunRecord`、`CaseDiff`、`TagDiff`、`DiffReport`）与 JSON 序列化/持久化；
  - `dataset.py`：支持 `manifest.json`（已装 PyYAML 时可选支持 `.yaml`）、无 manifest 目录递归自动发现（按子目录提取 `tags` 并自动加载 `<stem>.expected.json`）与单文件输入，并提供 `generate_manifest` 模板生成；
  - `target.py`：抽象被测接口 `BaseEvalTarget` 与动态插件注册表 `TargetRegistry`；
  - `graders.py`：内置 5 个 0 元确定性 Code Grader（`ExecutionGrader`、`QuestionCountGrader`、`FailureRateGrader`、`SpotCheckGrader`、`CanonicalQualityGrader`）及零模型耦合的 `BaseLLMJudgeGrader` 抽象占位；
  - `runner.py`：支持可配置并发度与单条异常隔离的批量执行、聚合统计与不可变 `RunRecord` 落盘；
  - `reporter.py`：基线对比 `compare_runs`、终端摘要 `format_terminal_summary` 与零外部 CDN、全量 HTML 转义防 XSS 的自包含单文件 HTML 看板 `render_html_report`；
  - `cli.py` & `__main__.py`：提供 `python -m eval_harness`（`run` / `compare` / `init-manifest`），按 `--target-module` 动态加载适配器。
- 新增 QuizForge 双模式测评适配器 `backend/quizforge/eval_adapter.py`（注册名 `quizforge-pipeline`）：`offline` 模式 0 元直连清洗与规则预解析流水线；`e2e` 模式在隔离 `TemporaryDirectory` 中创建临时 SQLite 并执行 Alembic 升级到 head，运行完整异步导入流程后自动清理，不触碰真实数据库。
- 在 `Settings` 与 `backend/.env.example` 新增 `EVAL_DEFAULT_OUTPUT_DIR`、`EVAL_DEFAULT_CONCURRENCY`、`EVAL_DEFAULT_MODE`、`EVAL_DEFAULT_TARGET_MODULE`；在 `.gitignore` 中忽略 `eval_reports/`、`eval_dataset/` 与 `*.eval-run.json`；新增 [docs/11-eval-harness.md](./docs/11-eval-harness.md) 使用指南，并同步更新 `docs/02-architecture.md`（ADR-010）、`docs/09-operations.md`、`docs/10-roadmap.md` 与 `README.md`。

### 升级

- 本版本无数据库结构变更，已有 v0.5.0 数据库可直接启动使用。

## [v0.5.0]

### 新增

- 升级 `DocxParser` 按 `document.element.body` 真实阅读顺序遍历段落（`CT_P`）与表格（`CT_Tbl`），表格按行以 ` | ` 拼接并跳过水平/垂直合并续接单元格，避免合并单元格内容重复或错位。
- 在零侵入 `quizforge/pipeline/` 内构建可插拔脏数据清洗规则链（`cleaner.py`）：异常不可见字符与全角空白清理、高频重复页眉/页脚/水印及孤立页码剔除（保护合法短选项与题型/答案标题）、PDF 转 Word 断行与英文连字符智能缝合、题号/选项/带编号空位/答案解析标签规整，产出结构化 `NormalizeReport` 与标准干净文本 `canonical_text`。
- 升级 `chunk` 阶段：支持文末/章节末集中参考答案区自动识别与按题号回填对齐（并剥离已消费答案区），严格按完整题目原子块零重叠打包，超长无题号文本仅在换行/句末标点/词边界切分。
- 新增配置项 `PIPELINE_STRIP_HEADERS_FOOTERS`、`PIPELINE_STITCH_BROKEN_LINES`、`PIPELINE_MERGE_DETACHED_ANSWERS`、`PIPELINE_HEADER_FOOTER_MIN_REPEAT`（统一经 `Settings` 与 `.env.example` 注入）。
- 新增只读接口 `GET /api/v1/documents/{document_id}/canonical-text`（默认返回 JSON 清洗摘要与标准干净文本，支持 `?download=true&format=md|txt` 下载）；文档详情、文档列表摘要与导入任务进度接口同步返回 `skipped_duplicate_count` 与 `has_canonical_text`。
- `DocumentView.vue` 在顶部保留 v0.4.1 方案 A 筛选卡布局，支持展示轻量提示「去重跳过 N 条」以及在存在标准干净文本时提供「预览干净文本」弹窗（含清洗摘要与一键复制）和「导出文本」按钮。

### 变更

- 同步/异步导入过程中因 `content_hash` 去重跳过的题目仅累加 `skipped_duplicate_count` / `duplicate_skipped_count`，彻底与待处理失败明细（`extraction_failures`）和失败计数分家。

### 升级

- 停服并备份数据库、上传文件及配置后，在 `backend` 手动运行 `python -m quizforge.init_db` 无损升级至 Alembic `005`（新增 `documents.canonical_text`、`cleaned_at`、`cleaning_summary`、`duplicate_skipped_count` 与 `import_jobs.skipped_duplicate_count`）。参见 [v0.5.0 升级说明](./README.md#升级到-v050)。

## [v0.4.1]

### 修复

- 统一前后端填空题空位识别规则（后端收敛至 `quizforge.domain.answer_format`，前端收敛至 `questionTypes.js`），将 `___1___`、`____2____`、`___ 3 ___` 等带编号下划线与普通 `___`/`____` 均识别为单个空位，修复带编号空位被误拆为两空并触发 V9 校验失败的问题。

### 新增

- 人工订正编辑器（`QuestionEditor`）支持自由删除填空题任意空位（至少保留 1 空）与点击「+ 添加空位」新增空位，移除原生必填卡死限制，实时展示「题干空位数 vs 答案空位数」状态并提供按题干/按答案一键同步与占位符统一操作。
- 文档失败明细页（`DocumentView`）顶部统计卡支持交互筛选：点击「导入失败」查看全部失败明细，点击「待处理」仅筛选 `pending` 条目并支持后端 `GET /api/v1/documents/{document_id}/extraction-failures?status=pending` 分页筛选与空态提示；「导入成功」「已补录」「无明细」保持纯展示卡片。

### 升级

- 本版本无数据库结构变更，无需新增迁移脚本；已有 v0.4.0 数据库可直接启动使用。

## [v0.4.0]

### 新增

- 新增独立零侵入 `quizforge/pipeline/` 五段流水线（`parse` → `normalize` → `chunk` → `extract` → 校验与 `AssetSink` 按块入库），通过协议解耦解析、模型与存储端口。
- 文档上传接口 `POST /api/v1/documents` 改为返回 `202` 与 `job_id`，后台异步边洗边入库、切页不中断、首题入库即可刷题；新增进度查询接口 `GET /api/v1/documents/{document_id}/import-status` 与 `GET /api/v1/import-jobs/{job_id}`，前端文档展开区实时展示阶段、块进度及规则/AI 入库计数。
- 支持规则预解析优先与可控并发 LLM 回退抽取，新增 `EXTRACTION_MODEL`（抽取模型与 `LLM_MODEL` 解耦）、`EXTRACTION_MAX_CONCURRENCY`、`EXTRACTION_RULE_FIRST`、`EXTRACTION_LLM_MAX_RETRIES` 配置项，对限流与瞬时上游错误执行指数退避重试。
- 新增只读题目资产查询接口 `GET /api/v1/assets/questions`，支持按题库、文档、题型、提取来源、关键词、错题筛选及分页，返回 `extraction_source`、`content_hash` 与 `import_job_id`。

### 修复

- 文件型 SQLite 自动启用 WAL 模式与 `PRAGMA busy_timeout`，新增 `DB_BUSY_TIMEOUT_MS` 配置（默认 `15000`），并对短事务写锁冲突执行指数退避重试，避免并发导入写锁导致 500 错误。

### 升级

- 停服并备份数据库、上传文件及配置后，在 `backend` 手动运行 `python -m quizforge.init_db` 升级至 Alembic `004`，保留已有题目、作答与失败明细（旧题来源字段保持为空）。参见 [v0.4.0 升级说明](./README.md#升级到-v040)。

## [v0.3.0]

### 新增

- DOCX 导入、题目订正与失败项补录新增填空、名词解释、简答。刷题页支持按六种题型筛选并显示各题型数量。
- 填空按序匹配每空的同义答案并展示逐空结果。名词解释和简答支持 AI 语义判题与自评，AI 不可用时保留作答并转入待自评。三种新增题型的已判结果都可手动改判和撤销。
- 文档失败项支持单条或整份文档一键重新识别。仅使用已保存的原文，跳过无原文及已解决项，去重后追加合法题目。
- Windows 启动器支持单端口运行，也可用 `start.bat --dev` 或 `start.ps1 -Dev` 启动前后端联调。新增主观题判题模式、前端构建目录、后端监听地址与端口、启动超时配置。

### 升级

- 停服并校验备份后，手动运行 `python -m quizforge.init_db` 升级至 Alembic `003`，保留已有题目、作答、异常标记与失败明细。参见 [v0.3.0 升级说明](./README.md#升级到-v030)。

## [v0.2.0]

### 新增

- 展开题库即可查看文档名称、导入时间、初次导入成功和失败数、待处理数、已补录数及无明细数。
- 点击文档名查看失败明细。可对照保存的原文与识别字段，订正单选、多选或判断题后点「补录入库」。未通过校验时，表单保留输入供继续修改。
- 补录题追加到该文档的刷题顺序末尾。再次提交同一条明细会显示已有补录结果。

### 升级

- 升级保留原题库、文档、题目、作答记录和异常标记。旧文档已有的失败摘要及原因可以作为人工补录的起点，缺少明细的失败仍单独计数。
- 使用 [README 的备份和升级步骤](./README.md#从-v010-升级到-v020)升级旧数据库。本版本提供单条补录，旧文档重提取和批量补录未纳入本版本。

### 修复

- 同一份文档并发导入时，先入库的请求成功，重复请求会收到包含原文档位置的 409 提示。

## [v0.1.0] - 2026-12-31

### 新增

- S-01：按课程新建、重命名、删除和浏览单层题库（FR-01）。
- S-02：选择题库后上传 `.docx`，查看导入结果和失败明细（FR-02）。
- S-03：按文件内容在所有题库中拦截重复导入（FR-03）。
- S-04：分块抽取单选、多选和判断题，逐题校验后入库（FR-04）。
- S-05：保留原文题号，按题目在文档中的顺序生成系统顺序号（FR-05）。
- S-06：浏览题目、对照原文片段并人工订正（FR-06）。
- S-07：按原文顺序刷题，作答后显示判题结果、参考答案与解析（FR-07）。
- S-08：保存每次作答，按最近一次作答结果生成错题列表（FR-08）。
- S-09：标记题目异常、查看清单和取消标记（FR-09）。
- 初始化项目设计文档体系（`AGENTS.md`、`README.md`、`docs/00`–`11`）与仓库基线配置。

### 变更

- 装配六个 MVP 业务路由，并为本地单用户模式保留默认放行的鉴权中间件。

### 已知问题

- K-01：跨块题目可能切分错误，少量题目需人工订正（见 ADR-007）。
- K-02：原文缺少答案的题目只能显示提示，需人工补录答案后才能判题。
- K-03：简答等不支持的题型会跳过，不入库。
