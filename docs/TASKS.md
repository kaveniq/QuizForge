# QuizForge 原子任务看板（TASKS.md）

## v0.3.0 Maker

- 需求为 FR-04、FR-06、FR-07、FR-08、NFR-01、NFR-03、NFR-06、NFR-08。
- 可修改本轮对应 `docs/` 规格、`backend/quizforge/`（含 Alembic 迁移）、`frontend/`、`backend/.env.example`、`README.md`、`start.bat` 和 `start.ps1`。
- `tests/` 由独立验收方维护。Maker 运行既有 pytest、mypy、前端构建，并使用隔离临时 SQLite 验证迁移。
- 按文档先行实施，在工作分支本地提交。独立验收负责发布门禁。

> 本文件由「大脑（Architect）」维护，作为「工人（Worker）」在独立 `git worktree` 中的派单依据与「监管（Supervisor）」的验收清单。
> 每张任务单必须明确：**对应需求编号（FR/NFR）**、**前置依赖与并行性**、**必读契约**、**允许修改的文件白名单**、**禁止修改区**与**确定性验收标准**。
> 文档是唯一事实源：`docs/00`–`11` 在常规业务开发任务中严格只读，发现契约矛盾或连续返工 2 次须立即熔断升级大脑（见 `AGENTS.md` 第 9 节）。

---

## 任务单模板（新增任务时复制）

```markdown
## [T-XX] 任务标题
- **状态**: `TODO` | `IN_PROGRESS` | `READY_FOR_QA` | `DONE`
- **优先级 / 波次**: `P0` | `P1` | `P2` ｜ `Wave X`
- **对应需求**: `FR-xx` / `NFR-xx`（对照 `docs/01-requirements.md` 与 `docs/11-traceability.md`）
- **前置依赖**: `T-xx`（无则写 `无`）
- **独立 worktree 并行**: `是（可与 T-xx 并行）` | `否（串行阻塞点）`
- **必读契约**: `docs/02-architecture.md`, `docs/03-data-model.md`, ...
- **允许修改的文件（白名单）**:
  - `backend/...`
- **禁止修改**:
  - `docs/00`–`11`（契约文档只读）
  - 未列入白名单的任何文件
- **关键契约与防坑要点**:
  - ...
- **验收标准**:
  1. `pytest` 与 `mypy` 确定性命令全绿
  2. 严格遵守 `AGENTS.md` 第 5 节禁止事项（无 `print`、无路由层写业务逻辑、无未登记依赖、无敏感文件入库）
  3. 按 `docs/08-git-workflow.md` 生成规范 commit（引用需求编号）
- **监管返工记录**: （无）
```

---

## 全局波次拓扑与防坑总则（v0.1.0 MVP）

### 1. 波次与并行依赖总览

| 波次 | 任务 ID | 任务名称 | 优先级 | 对应需求 | 前置依赖 | 独立 worktree 并行 | 建议角色 / CLI |
|---|---|---|---|---|---|---|---|
| **Wave 1** | `T-01` | 后端骨架、配置、错误码、契约模型与持久层基座 | P0 | NFR-01~04, NFR-06 | 无 | 可与 `T-06` 并行 | 后端 Worker（`codex` / `claude`） |
| **Wave 1** | `T-06` | 前端 Vue 3 + Vite 骨架、API 客户端与题型核心组件 | P0 | FR-01~09 前端底座 | 无 | ✅ 全程独立于 `backend/` | 前端 Worker（`cursor`） |
| **Wave 2** | `T-02` | 领域纯函数：归一化判题（`judge.py`）与 V1–V8 校验（`validators.py`） | P0 | FR-04, FR-06, FR-07, NFR-07 | `T-01` | ✅ 与 `T-03`/`T-04`/`T-05`/`T-06` 并行 | 后端 Worker（`codex`） |
| **Wave 2** | `T-03` | 接入层：`DocxParser`、`chunker`、`llm_client` 与 3 个 `.docx` 测试样本 | P0 | FR-02, FR-04, NFR-01, NFR-06 | `T-01` | ✅ 与 `T-02`/`T-04`/`T-05`/`T-06` 并行 | 后端 Worker（`codex` / `claude`） |
| **Wave 2** | `T-04` | 题库管理全链路（`BankService` + `api/banks.py` + 测试） | P0 | FR-01 | `T-01` | ✅ 与 `T-02`/`T-03`/`T-05`/`T-06` 并行 | 后端 Worker（`cursor`） |
| **Wave 2** | `T-05` | 异常标记全链路（`IssueService` + `api/issues.py` + 测试） | P1 | FR-09 | `T-01` | ✅ 与 `T-02`/`T-03`/`T-04`/`T-06` 并行 | 后端 Worker（`cursor`） |
| **Wave 3** | `T-07` | 文档导入、哈希去重、分块抽取编排与自动备份（`ExtractionService` + `api/documents.py`） | P0 | FR-02~05, NFR-03, NFR-06 | `T-01`, `T-02`, `T-03` | ✅ 与 `T-08`/`T-09` 并行 | 后端 Worker（`codex` / `claude`） |
| **Wave 3** | `T-08` | 题目浏览与人工订正全链路（`QuestionService` + `api/questions.py`） | P1 | FR-05, FR-06 | `T-01`, `T-02` | ✅ 与 `T-07`/`T-09` 并行 | 后端 Worker（`codex` / `cursor`） |
| **Wave 3** | `T-09` | 刷题判题与错题记录全链路（`QuizService` + `RecordService` + `api/answers.py` + `api/records.py`） | P0/P2 | FR-07, FR-08 | `T-01`, `T-02` | ✅ 与 `T-07`/`T-08` 并行 | 后端 Worker（`codex` / `cursor`） |
| **Wave 4** | `T-10a` | 前端核心视图：题库/导入（`BankView`）与刷题/人工订正/溯源（`QuizView`） | P0/P1 | FR-01~07 前端 | `T-06`（联调需 Wave 3） | ✅ 与 `T-10b` 并行 | 前端 Worker（`cursor`） |
| **Wave 4** | `T-10b` | 前端辅助视图：异常清单（`IssueView`）与错题列表（`WrongView`） | P1/P2 | FR-08, FR-09 前端 | `T-06`（联调需 Wave 3） | ✅ 与 `T-10a` 并行 | 前端 Worker（`cursor`） |
| **Wave 5** | `T-11` | 后端路由总装配、全量测试/覆盖率/mypy 门禁、17 项端到端验收与 `v0.1.0` 发布收口 | P0 | NFR-01~08, 全部 FR | Wave 1~4 全完成 | 否（总验收汇总） | 监管 Supervisor（`antigravity` / `claude`） |

### 2. 全局必守契约与高频防坑清单（所有工人必读）

1. **原文溯源字段名**：严格使用 `source_excerpt`（依据 `docs/03-data-model.md` §4 与 `docs/05-api-contract.md` §4），**禁止**使用 `source_original_text` 或其他别名。
2. **目录与路由对齐**：严格对齐 `docs/06-coding-standards.md` §1 目录树——包含 `backend/quizforge/init_db.py`（依据 `docs/09-operations.md` §4.1）与 `backend/quizforge/api/records.py`（承载 `GET /api/v1/records/wrong`，同步对齐 `docs/11-traceability.md`）。`GET /health` 挂载在根路径，全部业务路由统一挂载在 `/api/v1/*`。
3. **SQLite 外键强制开启**：每个 SQLite 连接必须通过 SQLAlchemy `connect` 事件显式执行 `PRAGMA foreign_keys=ON`，确保 `ON DELETE CASCADE` 真正生效。
4. **文档导入双轨事务与错误处理**：
   - 抽取 0 条合法题目（全为不支持题型或解析/校验全失败）：属正常业务结果，**事务内提交** `status=failed`、`question_count=0`、`extraction_report`，接口返回 `422 EXTRACTION_FAILED`。
   - LLM 上游错误/超时（`502 LLM_UPSTREAM_ERROR` / `504 LLM_TIMEOUT`）或数据库/系统异常：**整事务回滚**，不保留 `failed` 文档记录（避免 `file_hash` 阻断重传），并删除本次已落盘的临时上传文件。
5. **自动在线备份**：每次文档导入成功后自动调用 SQLite 在线备份 API（`Connection.backup`），写入 `data/backups/quizforge-{YYYYMMDD-HHMMSS}.db`，仅保留最近 10 份（禁止直接文件拷贝正在写入的 `.db`）。
6. **上传落盘与级联删除顺序**：
   - 落盘相对 `DATA_DIR` 路径为 `uploads/{document_id}_{原文件名}`；必须先净化文件名（去除路径分隔符与 `..`）。
   - 删除题库/文档时，先在事务内统计各表将被删除的数量并记录对应 `file_path`，执行级联删除并提交事务；**事务提交成功后**再同步删除磁盘 `uploads/` 下对应文件（文件不存在时忽略）。
7. **空答案与核验状态约束**：`answer == ""` 允许入库但 `review_status` 必须保持 `unverified`；`PATCH /api/v1/questions/{id}` 通过 V1–V8 校验后，**仅当 `answer` 非空时**才置为 `corrected`，若 `answer` 仍为 `""` 则保持 `unverified`。
8. **启动自检与空密钥策略**：启动时检查 `data/` 可写、DB 连接正常且 `PRAGMA foreign_keys` 生效；`LLM_API_KEY` 为空时**不阻塞服务启动**，但调用导入接口时必须返回 `502 LLM_UPSTREAM_ERROR` 并提示“未配置模型密钥”。
9. **路由装配防冲突策略**：Wave 2/3 并行任务**不修改 `backend/quizforge/main.py`**；各 `api/*.py` 仅暴露 `router`，API 测试在 `TestClient` 中按需挂载对应 `router`（或通过 `conftest.py` 辅助函数注入测试 app），统一在合并阶段或 `T-11` 中于 `main.py` 完成全量路由挂载。

---

## 任务状态（v0.1.0 MVP）

T-01 至 T-10b 已合并至 `main`。T-11 路由和发布文档已装配在 `feature/v010-assembly`，待独立 Checker 执行全量门禁和人工验收，通过后合并并打 `v0.1.0` 标签。

### Wave 1：工程基座与共享契约

## [T-01] 后端工程骨架、配置、错误码、契约模型与持久层基座
- **状态**: `DONE`
- **优先级 / 波次**: `P0` ｜ `Wave 1`
- **对应需求**: `NFR-01`, `NFR-02`, `NFR-03`, `NFR-04`, `NFR-06`（全系统基础设施）
- **前置依赖**: 无（Wave 0 已合并至 `main`）
- **独立 worktree 并行**: `是（仅可与前端 T-06 并行；阻塞 Wave 2/3 所有后端任务）`
- **必读契约**: `docs/02-architecture.md`, `docs/03-data-model.md`, `docs/04-question-schema.md`, `docs/05-api-contract.md`, `docs/06-coding-standards.md`, `docs/07-testing.md`, `docs/09-operations.md`
- **允许修改的文件（白名单）**:
  - `backend/pyproject.toml`
  - `backend/requirements.txt`
  - `backend/.env.example`
  - `backend/quizforge/__init__.py`
  - `backend/quizforge/config.py`
  - `backend/quizforge/errors.py`
  - `backend/quizforge/init_db.py`
  - `backend/quizforge/main.py`
  - `backend/quizforge/domain/__init__.py`
  - `backend/quizforge/domain/enums.py`
  - `backend/quizforge/domain/schemas.py`
  - `backend/quizforge/persistence/__init__.py`
  - `backend/quizforge/persistence/database.py`
  - `backend/quizforge/persistence/models.py`
  - `backend/quizforge/persistence/repositories.py`
  - `backend/quizforge/api/__init__.py`
  - `backend/quizforge/api/deps.py`
  - `backend/tests/__init__.py`
  - `backend/tests/conftest.py`
  - `backend/tests/api/__init__.py`
  - `backend/tests/api/test_health_api.py`
- **禁止修改**:
  - `docs/00`–`11`、`AGENTS.md`、`frontend/` 及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - `requirements.txt` 严格限定于 `docs/06-coding-standards.md` §9 已批准依赖且固定次版本号（如 `fastapi==0.115.*`）；不引入 Alembic/LangChain 等未登记依赖。
  - `config.py` 与 `.env.example` 与 `docs/09-operations.md` §2 的 13 个环境变量一一对应，严禁硬编码模型名、路径或超时值。
  - `errors.py` 定义 `ErrorCode` 枚举（覆盖 `docs/05-api-contract.md` §1.2 全部 14 个错误码）与 `QuizForgeError(code, message, detail, status_code)`；`main.py` 注册全局异常处理器输出 `{"error": {"code", "message", "detail"}}`，绝不向前端暴露堆栈。
  - `database.py` 为 SQLite 引擎注册 `connect` 钩子执行 `PRAGMA foreign_keys=ON`；`init_db.py` 可通过 `python -m quizforge.init_db` 建表并验证外键开关生效。
  - `models.py` 严格按 `docs/03-data-model.md` 定义 `banks`、`documents`、`questions`（含 `source_excerpt`）、`answer_records`、`issue_flags` 全部字段、索引（含 `UNIQUE(name COLLATE NOCASE)`、`UNIQUE(file_hash)`、`UNIQUE(document_id, order_index)`）与 `ON DELETE CASCADE`。
  - `repositories.py` 集中实现 5 个表的 Repository CRUD、删除前级联计数与 `file_path` 查询、错题“每题最近一次作答”查询、以及 SQLite `Connection.backup` 在线备份辅助函数（保留最近 10 份于 `data/backups/quizforge-{YYYYMMDD-HHMMSS}.db`）。
  - `main.py` 配置根路径 `GET /health`、CORS、日志轮转（`data/logs/app.log`，5 MB × 5，脱敏不记录 API Key 与完整题干）、以及启动自检（`data/` 可写、DB 连通与 `PRAGMA foreign_keys` 生效；`LLM_API_KEY` 为空仅打警告不阻塞启动）。
  - `tests/conftest.py` 提供基于 `tmp_path` 的独立 SQLite Session、`create_test_app` / `TestClient`、`fake_llm_client`（支持默认返回 1 条正常题 + 1 条缺答案题 + 1 条简答题跳过、支持按调用次数返回不同结果模拟重试、支持模拟超时与上游错误）。
- **验收标准**:
  1. `cd backend && python -m quizforge.init_db` 执行成功且验证 `PRAGMA foreign_keys = 1`。
  2. `GET /health` 返回 200 及 `{"status": "ok", "version": "0.1.0", "db": "ok"}`。
  3. 级联删除与外键约束、全局错误码格式有自动化用例覆盖；`cd backend && pytest` 全绿。
  4. `cd backend && mypy quizforge/` 0 error；无 `print`，依赖方向符合 `docs/02-architecture.md` §2。
  5. 按 `docs/08-git-workflow.md` 在 `feature/backend-foundation` 分支提交，commit 注明 `Refs: NFR-01, NFR-02, NFR-03, NFR-04, NFR-06`。
- **监管返工记录**: （无）

---

## [T-06] 前端 Vue 3 + Vite 工程骨架、API 客户端与题型核心组件
- **状态**: `DONE`
- **优先级 / 波次**: `P0` ｜ `Wave 1`（可与 `T-01` 及 Wave 2 并行）
- **对应需求**: `FR-01`~`FR-09` 前端底座、`NFR-01`（题型组件可扩展）
- **前置依赖**: 无（依据已定稿的 `docs/04-question-schema.md` 与 `docs/05-api-contract.md`）
- **独立 worktree 并行**: `是（完全独立于 backend/，可与 T-01 及 Wave 2 全部后端任务并行）`
- **必读契约**: `docs/04-question-schema.md` §8, `docs/05-api-contract.md`, `docs/06-coding-standards.md` §1 & §8, `docs/09-operations.md` §4
- **允许修改的文件（白名单）**:
  - `frontend/package.json`
  - `frontend/package-lock.json`
  - `frontend/vite.config.js`
  - `frontend/index.html`
  - `frontend/src/main.js`
  - `frontend/src/App.vue`
  - `frontend/src/router/index.js`
  - `frontend/src/api/client.js`
  - `frontend/src/components/QuestionCard.vue`
  - `frontend/src/components/SingleChoice.vue`
  - `frontend/src/components/MultiChoice.vue`
  - `frontend/src/components/JudgeChoice.vue`
  - `frontend/src/views/BankView.vue`（占位路由壳，供 `T-10a` 实现）
  - `frontend/src/views/QuizView.vue`（占位路由壳，供 `T-10a` 实现）
  - `frontend/src/views/IssueView.vue`（占位路由壳，供 `T-10b` 实现）
  - `frontend/src/views/WrongView.vue`（占位路由壳，供 `T-10b` 实现）
- **禁止修改**:
  - `docs/00`–`11`、`AGENTS.md`、`backend/` 及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - 全部 HTTP 接口封装在 `frontend/src/api/client.js`，完整覆盖 `docs/05-api-contract.md` 的全部端点（`/health` 及 `/api/v1/banks`、`documents`、`questions`、`answers`、`records/wrong`、`issues`），统一解析 `error.code` / `error.message` / `error.detail`；组件内严禁散落 `fetch`。
  - `QuestionCard.vue` 按题型映射表注册并动态渲染 `SingleChoice.vue`（`key. text` 单选）、`MultiChoice.vue`（多选复选框）、`JudgeChoice.vue`（正确/错误两按钮），新增题型只需加组件并注册。
  - 严格实现 `docs/04-question-schema.md` §8 展示要求：题号优先 `question_no` 为空则回退 `order_index`；`review_status === 'unverified'` 显示“AI 提取，未核验”；`answer === ''` 显示“原文未提供答案”；答案解析默认折叠，提交后展开；预留展开 `source_excerpt` 原文片段的插槽/区域。
  - `vite.config.js` 默认监听 `5173` 并配置 `/api` 与 `/health` 代理至 `http://127.0.0.1:8000`（兼容 `CORS_ORIGINS=http://localhost:5173`）。
- **验收标准**:
  1. `cd frontend && npm install && npm run build` 0 错误通过。
  2. `src/api/client.js` 覆盖所有契约端点且统一处理加载/错误语义；`QuestionCard` 通过注册表分派三种题型。
  3. 按 `docs/08-git-workflow.md` 在 `feature/frontend-foundation` 分支提交，commit 注明 `Refs: FR-07, NFR-01`。
- **监管返工记录**: （无）

---

### Wave 2：核心纯逻辑与无依赖纵切模块（4 路独立 worktree 并行）

## [T-02] 领域纯函数：答案归一化判题与 V1–V8 强校验
- **状态**: `DONE`
- **优先级 / 波次**: `P0` ｜ `Wave 2`
- **对应需求**: `FR-04`, `FR-06`, `FR-07`, `NFR-01`, `NFR-07`
- **前置依赖**: `T-01`
- **独立 worktree 并行**: `是（可与 T-03、T-04、T-05、T-06 完全并行，零文件冲突）`
- **必读契约**: `docs/02-architecture.md` §2 & §4, `docs/04-question-schema.md` §1–§5, `docs/06-coding-standards.md` §2–§3, `docs/07-testing.md` §1 & §3.1–§3.2
- **允许修改的文件（白名单）**:
  - `backend/quizforge/domain/judge.py`
  - `backend/quizforge/domain/validators.py`
  - `backend/tests/unit/__init__.py`
  - `backend/tests/unit/test_judge.py`
  - `backend/tests/unit/test_validators.py`
- **禁止修改**:
  - `docs/00`–`11`、`backend/quizforge/main.py`、持久层/服务层/路由层及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - `domain/` 严禁 import `services`、`api`、`persistence`、`ingestion`，禁止任何 IO/DB 操作。
  - `judge.py` 必须严格按 `docs/04-question-schema.md` §4 的 **7 步固定顺序**实现归一化：去首尾空白 + 全角转半角 → 删所有空白（含 `\u3000`）→ 转大写 → 判断题分支直接映射并返回（`TRUE/T/对/正确/是/√` → `true`，`FALSE/F/错/错误/否/×` → `false`，其他保留第 3 步结果）→ 单选/多选分隔符统一（`;`、`、`、`/`、`|`、`,` → `,`）→ 连续逗号去重并去首尾逗号 → 切分/去重/升序排序/逗号拼接。
  - `judge.py` 使用题型判题分派表（预留 `NFR-01` 扩展点）；标准答案为 `""` 时恒返回 `is_correct=False, answer_missing=True`；空作答或含非法字符返回 `is_correct=False` 且不抛异常。
  - `validators.py` 逐条实现 V1–V8 校验并返回违规规则编号列表（如 `["V4"]`、`["V8"]`）：V7 允许 `answer == ""` 通过校验但明确要求 `review_status = unverified`；V8 拒绝 `stem` 以选项标识开头（如 `A.`、`B、` 等）。
- **验收标准**:
  1. `test_judge.py` 完整包含并标注 `T-J01`~`T-J14` 全部 14 条必测用例；`test_validators.py` 完整包含并标注 `T-V01`~`T-V09` 全部 9 条必测用例。
  2. `cd backend && pytest --cov=quizforge.domain --cov-branch --cov-report=term-missing tests/unit/test_judge.py tests/unit/test_validators.py` 全绿，且 **`domain/judge.py` 分支覆盖率 100%**，`domain/validators.py` 行覆盖率 ≥ 95%。
  3. `cd backend && mypy quizforge/domain/` 0 error；无 `print`。
  4. 按 `docs/08-git-workflow.md` 在 `feature/domain-judge-validators` 分支提交，commit 注明 `Refs: FR-04, FR-06, FR-07, NFR-07`。
- **监管返工记录**: （无）

---

## [T-03] 接入层：Docx 解析器、文本分块器、LLM 客户端与测试样本
- **状态**: `DONE`
- **优先级 / 波次**: `P0` ｜ `Wave 2`
- **对应需求**: `FR-02`, `FR-04`, `NFR-01`, `NFR-06`
- **前置依赖**: `T-01`
- **独立 worktree 并行**: `是（可与 T-02、T-04、T-05、T-06 完全并行，零文件冲突）`
- **必读契约**: `docs/02-architecture.md` §2, §4 & ADR-006/007, `docs/04-question-schema.md` §6–§7, `docs/06-coding-standards.md` §2–§5, `docs/07-testing.md` §3.3, §4–§5, `docs/09-operations.md` §2 & §5
- **允许修改的文件（白名单）**:
  - `backend/quizforge/ingestion/__init__.py`
  - `backend/quizforge/ingestion/base_parser.py`
  - `backend/quizforge/ingestion/docx_parser.py`
  - `backend/quizforge/ingestion/chunker.py`
  - `backend/quizforge/ingestion/llm_client.py`
  - `backend/tests/unit/test_chunker.py`
  - `backend/tests/unit/test_docx_parser.py`
  - `backend/tests/unit/test_llm_client.py`
  - `backend/tests/fixtures/simple_10_single.docx`
  - `backend/tests/fixtures/mixed_types.docx`
  - `backend/tests/fixtures/duplicate_questions.docx`
- **禁止修改**:
  - `docs/00`–`11`、`backend/quizforge/main.py`、`services/`、`api/`、`persistence/` 及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - `ingestion/` 严禁 import `services` 或 `api`。
  - `base_parser.py` 定义抽象基类 `BaseParser`（预留 `PdfParser`/`ImageParser` 扩展点）；`docx_parser.py` 使用 `python-docx` 按文档原生节点顺序提取段落与表格单元格并按 `\n` 拼接（不可先全段落再全表格导致乱序）。
  - `chunker.py` 为无副作用纯函数：上限 `EXTRACT_CHUNK_CHARS`（默认 6000）、优先按题号正则边界 `^\s*(第?\s*\d+\s*[题.、）)]|（\d+）)` 切分、找不到则按段落边界切、相邻块尾部重叠 `EXTRACT_CHUNK_OVERLAP`（默认 200）。
  - `llm_client.py` 定义 `OpenAICompatibleClient`，全部参数从 `Settings` 读取（含 `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_TIMEOUT_SECONDS`, `LLM_TEMPERATURE`）；当 `LLM_API_KEY` 为空时抛出映射 `502 LLM_UPSTREAM_ERROR`（提示“未配置模型密钥”）的 `QuizForgeError`；使用 Function Calling 约束输出 `{"questions":[...],"skipped":[...]}`，支持传入校验错误原文做重试调用；超时抛 `LLM_TIMEOUT`（504），上游异常抛 `LLM_UPSTREAM_ERROR`（502）；按 `06-coding-standards.md` §4 记录脱敏结构化日志（模型、输入字符数、输出 token、耗时、是否重试，严禁记录 API Key 与完整题干）。
  - 3 个合成 `.docx` 测试样本（各 ≤ 100 KB）使用合成教学示例构造，不含真实用户数据。
- **验收标准**:
  1. `test_chunker.py` 完整覆盖并标注 `T-C01`~`T-C04`；`test_docx_parser.py` 覆盖 3 个 `.docx` 样本（含段落+表格顺序）；`test_llm_client.py` 使用 mock/stub 验证正常解析、空 Key、超时、上游错误、非法 JSON 处理（零真实外网请求）。
  2. `cd backend && pytest tests/unit/test_chunker.py tests/unit/test_docx_parser.py tests/unit/test_llm_client.py` 全绿。
  3. `cd backend && mypy quizforge/ingestion/` 0 error；无 `print`。
  4. 按 `docs/08-git-workflow.md` 在 `feature/ingestion-layer` 分支提交，commit 注明 `Refs: FR-02, FR-04, NFR-01, NFR-06`。
- **监管返工记录**: （无）

---

## [T-04] 题库管理全链路（BankService + API + 测试）
- **状态**: `DONE`
- **优先级 / 波次**: `P0` ｜ `Wave 2`
- **对应需求**: `FR-01`, `NFR-02`, `NFR-03`
- **前置依赖**: `T-01`
- **独立 worktree 并行**: `是（可与 T-02、T-03、T-05、T-06 完全并行；不改 main.py）`
- **必读契约**: `docs/01-requirements.md` FR-01, `docs/03-data-model.md` §2 & §7, `docs/05-api-contract.md` §2, `docs/06-coding-standards.md`, `docs/07-testing.md` §3.4–§3.5
- **允许修改的文件（白名单）**:
  - `backend/quizforge/services/__init__.py`
  - `backend/quizforge/services/bank_service.py`
  - `backend/quizforge/api/banks.py`
  - `backend/tests/service/__init__.py`
  - `backend/tests/service/test_bank_service.py`
  - `backend/tests/api/test_banks_api.py`
- **禁止修改**:
  - `docs/00`–`11`、`backend/quizforge/main.py` 及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - 实现 `GET /api/v1/banks`（按 `created_at DESC` 分页，每项带 `document_count`、`question_count`）、`POST /api/v1/banks`（201）、`PATCH /api/v1/banks/{bank_id}`（200，重名校验排除自身，不改其下文档与题目）、`DELETE /api/v1/banks/{bank_id}`（200，返回 `deleted`、`deleted_documents`、`deleted_questions`、`deleted_records`、`deleted_issues`）。
  - 名称去首尾空格后长度 1–50，否则 `400 INVALID_INPUT`；大小写不敏感重名返回 `409 DUPLICATE_BANK_NAME`；不存在返回 `404 BANK_NOT_FOUND`。
  - 删除流程严格遵守 `docs/03-data-model.md` §7：事务内统计 4 项数量与收集待删 `file_path` → Repository 级联删除并提交事务 → 事务提交后再同步删除磁盘 `DATA_DIR/{file_path}`（文件不存在时忽略）。
  - 路由层仅做参数绑定与调用 `BankService`，禁止业务分支、禁止直接写 SQL、Service 禁止抛 `HTTPException`。
- **验收标准**:
  1. `test_bank_service.py` 完整覆盖并标注 `T-S01`（重名抛 `DUPLICATE_BANK_NAME`）与 `T-S02`（删除含文档/题目/记录/标记与上传文件的题库后全部级联清空且统计数准确）。
  2. `test_banks_api.py` 覆盖 4 个端点的正常路径及 `400`/`404`/`409` 错误分支。
  3. `cd backend && pytest --cov=quizforge.services.bank_service tests/service/test_bank_service.py tests/api/test_banks_api.py` 全绿且行覆盖率 ≥ 85%；`mypy quizforge/services/bank_service.py quizforge/api/banks.py` 0 error。
  4. 按 `docs/08-git-workflow.md` 在 `feature/bank-crud` 分支提交，commit 注明 `Refs: FR-01`。
- **监管返工记录**: （无）

---

## [T-05] 异常标记全链路（IssueService + API + 测试）
- **状态**: `DONE`
- **优先级 / 波次**: `P1` ｜ `Wave 2`
- **对应需求**: `FR-09`, `NFR-02`
- **前置依赖**: `T-01`
- **独立 worktree 并行**: `是（可与 T-02、T-03、T-04、T-06 完全并行；不改 main.py）`
- **必读契约**: `docs/01-requirements.md` FR-09, `docs/03-data-model.md` §6, `docs/05-api-contract.md` §6, `docs/06-coding-standards.md`, `docs/07-testing.md` §3.4–§3.5
- **允许修改的文件（白名单）**:
  - `backend/quizforge/services/issue_service.py`
  - `backend/quizforge/api/issues.py`
  - `backend/tests/service/test_issue_service.py`
  - `backend/tests/api/test_issues_api.py`
- **禁止修改**:
  - `docs/00`–`11`、`backend/quizforge/main.py` 及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - 实现 `POST /api/v1/issues`（201，题目不存在返 `404 QUESTION_NOT_FOUND`，`note` 可空且 ≤ 200 字符否则 `400 INVALID_INPUT`，同题允许多条）、`GET /api/v1/issues`（200，按 `created_at DESC` 分页，每条含 `id`、`question_id`、`note`、`created_at`、`bank_id`、`bank_name`、`stem_excerpt` 为题干前 60 字）、`DELETE /api/v1/issues/{issue_id}`（200 `{"deleted": true}`，不存在返 `404 ISSUE_NOT_FOUND`）。
  - 标记和取消标记均不得修改题目任何字段、不触发重新抽取、不删除原题。
- **验收标准**:
  1. `test_issue_service.py` 完整覆盖并标注 `T-S11`（同一题标记两次生成两条记录，删除后原题不变）。
  2. `test_issues_api.py` 完整覆盖并标注 `T-A07`（删除不存在标记返 `404 ISSUE_NOT_FOUND`）及分页/摘要/超长 note 校验用例。
  3. `cd backend && pytest --cov=quizforge.services.issue_service tests/service/test_issue_service.py tests/api/test_issues_api.py` 全绿且行覆盖率 ≥ 85%；`mypy quizforge/services/issue_service.py quizforge/api/issues.py` 0 error。
  4. 按 `docs/08-git-workflow.md` 在 `feature/issue-flags` 分支提交，commit 注明 `Refs: FR-09`。
- **监管返工记录**: （无）

---

### Wave 3：核心业务纵切（3 路独立 worktree 并行）

## [T-07] 文档导入、哈希去重、分块抽取编排与自动备份（ExtractionService + API + 测试）
- **状态**: `DONE`
- **优先级 / 波次**: `P0` ｜ `Wave 3`
- **对应需求**: `FR-02`, `FR-03`, `FR-04`, `FR-05`, `NFR-03`, `NFR-06`
- **前置依赖**: `T-01`, `T-02`（`validators`）, `T-03`（`ingestion/*`）
- **独立 worktree 并行**: `是（可与 T-08、T-09 完全并行；不改 main.py）`
- **必读契约**: `docs/01-requirements.md` FR-02~FR-05, `docs/03-data-model.md` §3, §4, §7 & §9, `docs/04-question-schema.md` §6–§7, `docs/05-api-contract.md` §3, `docs/06-coding-standards.md`, `docs/07-testing.md` §3.4–§4, `docs/09-operations.md` §4.3, §6.1 & §8
- **允许修改的文件（白名单）**:
  - `backend/quizforge/services/extraction_service.py`
  - `backend/quizforge/api/documents.py`
  - `backend/tests/service/test_extraction_service.py`
  - `backend/tests/api/test_documents_api.py`
- **禁止修改**:
  - `docs/00`–`11`、`backend/quizforge/main.py` 及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - 实现 `POST /api/v1/documents`（`multipart/form-data`：`bank_id`, `file`）、`GET /api/v1/banks/{bank_id}/documents`（按 `created_at DESC` 分页）、`DELETE /api/v1/documents/{document_id}`（返回 `{"deleted": true, "deleted_questions": N}`，提交后清理磁盘文件）。
  - 入口校验：题库不存在返 `404 BANK_NOT_FOUND`；仅允许 `.docx`（否则 `400 INVALID_FILE_TYPE`）；大小 ≤ `MAX_UPLOAD_MB`（默认 10 MB，否则 `400 FILE_TOO_LARGE`）；SHA-256 全局查重，重复返 `409 DUPLICATE_DOCUMENT` 且 `detail` 含 `bank_name`、`filename`、`imported_at`。
  - 文件名净化（去除路径分隔符与 `..`），落盘相对路径 `uploads/{document_id}_{原文件名}`；严禁写入半成品数据。
  - 抽取管线：`DocxParser` 解析 → `chunker` 分块 → 逐块调用 `LLMClient`（整批 JSON 非法或全部校验失败时将错误原文回传重试 `LLM_MAX_RETRIES=1` 次）→ 合并并按同文档 `stem` 归一化去重（重复计入 `skipped`）→ 逐题执行 V1–V8 校验（支持 `answer == ""` 入库且 `review_status=unverified`）→ 定位并截取 `source_excerpt`（不占 LLM 输出，定位失败截取分块首段/邻近片段）→ 按原文顺序生成 `order_index`（从 1 递增）并保留 `question_no`。
  - **双轨事务与错误处理**：
    - 合法题数 == 0：事务内提交 `status=failed`、`question_count=0`、`extraction_report`，接口返回 `422 EXTRACTION_FAILED`（`detail` 含 `document_id`, `status`, `report`）。
    - 合法题数 > 0 且失败题数 > 0：`status=partial`；失败题数 == 0：`status=success`；返回 201 含 `document`、`preview`（最多前 10 条）、`report`。
    - LLM 502（含空 `LLM_API_KEY`）/ 504 / DB 或系统异常：**整事务回滚**、不保留 `failed` 文档记录、同步删除本次已落盘临时文件。
  - **自动备份**：每次成功导入（`success` 或 `partial`）事务提交后调用 SQLite 在线备份（`data/backups/quizforge-{YYYYMMDD-HHMMSS}.db`，保留最近 10 份）。
  - 记录导入开始/结束结构化日志（文件名、哈希、题数、失败数、耗时），严禁输出 API Key 与完整题干。
- **验收标准**:
  1. `test_extraction_service.py` 完整覆盖并标注 `T-S03`（重复文件）、`T-S04`（全失败留 `failed` 记录返 `EXTRACTION_FAILED`）、`T-S05`（部分失败 `partial` + `report`）、`T-S06`（全成功 `order_index` 连续从 1 开始），并额外覆盖：重试成功、LLM 502/504 回滚且删临时文件、空答案 `unverified`、`source_excerpt` 填充、自动备份生成与 10 份保留策略。
  2. `test_documents_api.py` 完整覆盖并标注 `T-A01`（pdf → 400）、`T-A02`（超限 → 400）、`T-A03`（重复 → 409）、`T-A04`（题库不存在 → 404），以及列表与删除文档用例。
  3. 全部测试注入 `fake_llm_client`，零真实网络调用；`cd backend && pytest --cov=quizforge.services.extraction_service tests/service/test_extraction_service.py tests/api/test_documents_api.py` 全绿且行覆盖率 ≥ 85%；`mypy` 0 error。
  4. 按 `docs/08-git-workflow.md` 在 `feature/docx-import` 分支提交，commit 注明 `Refs: FR-02, FR-03, FR-04, FR-05`。
- **监管返工记录**: （无）

---

## [T-08] 题目浏览与人工订正全链路（QuestionService + API + 测试）
- **状态**: `DONE`
- **优先级 / 波次**: `P1` ｜ `Wave 3`
- **对应需求**: `FR-05`, `FR-06`, `NFR-03`
- **前置依赖**: `T-01`, `T-02`（`validators`）
- **独立 worktree 并行**: `是（可与 T-07、T-09 完全并行；不改 main.py）`
- **必读契约**: `docs/01-requirements.md` FR-05 & FR-06, `docs/03-data-model.md` §4 & §7, `docs/04-question-schema.md` §2–§3, `docs/05-api-contract.md` §4, `docs/06-coding-standards.md`, `docs/07-testing.md` §3.4–§3.5
- **允许修改的文件（白名单）**:
  - `backend/quizforge/services/question_service.py`
  - `backend/quizforge/api/questions.py`
  - `backend/tests/service/test_question_service.py`
  - `backend/tests/api/test_questions_api.py`
- **禁止修改**:
  - `docs/00`–`11`、`backend/quizforge/main.py` 及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - 实现 `GET /api/v1/questions`（支持可选 `bank_id`、`document_id`、`skip`、`limit`，严格按 `document_id ASC, order_index ASC` 排序，每条结构与详情一致）、`GET /api/v1/questions/{question_id}`（含 `bank_id`、`source_excerpt`、`source_filename`；不存在返 `404 QUESTION_NOT_FOUND`）、`PATCH /api/v1/questions/{question_id}`。
  - `PATCH` 仅允许修改 `type`、`stem`、`options`、`answer`、`analysis`（忽略 `order_index`、`question_no`、`document_id`、`source_excerpt`、`review_status` 等不可编辑字段）。
  - 更新后整体执行 V1–V8 校验，未通过则返 `422 QUESTION_VALIDATION_FAILED`（`detail` 含违规规则编号）且数据库不变；通过后刷新 `updated_at`，**若更新后 `answer` 非空则置 `review_status = corrected`，若 `answer == ""` 则保持 `review_status = unverified`**。
- **验收标准**:
  1. `test_question_service.py` 完整覆盖并标注 `T-S07`（合法编辑且非空答案 → `corrected` + `updated_at` 刷新）、`T-S08`（非法编辑如答案 `Z` → `QUESTION_VALIDATION_FAILED` 且数据不变），以及空答案编辑保持 `unverified`、忽略不可编辑字段用例。
  2. `test_questions_api.py` 完整覆盖并标注 `T-A06`（不存在题目 → `404 QUESTION_NOT_FOUND`）以及列表排序/筛选/详情 `source_excerpt` 返回用例。
  3. `cd backend && pytest --cov=quizforge.services.question_service tests/service/test_question_service.py tests/api/test_questions_api.py` 全绿且行覆盖率 ≥ 85%；`mypy` 0 error。
  4. 按 `docs/08-git-workflow.md` 在 `feature/question-edit` 分支提交，commit 注明 `Refs: FR-05, FR-06`。
- **监管返工记录**: （无）

---

## [T-09] 刷题判题与作答/错题记录全链路（QuizService + RecordService + API + 测试）
- **状态**: `DONE`
- **优先级 / 波次**: `P0` / `P2` ｜ `Wave 3`
- **对应需求**: `FR-07`, `FR-08`, `NFR-03`
- **前置依赖**: `T-01`, `T-02`（`judge`）
- **独立 worktree 并行**: `是（可与 T-07、T-08 完全并行；不改 main.py）`
- **必读契约**: `docs/01-requirements.md` FR-07 & FR-08, `docs/03-data-model.md` §5 & §7, `docs/04-question-schema.md` §4–§5, `docs/05-api-contract.md` §5, `docs/06-coding-standards.md` §1, `docs/07-testing.md` §3.4–§3.5, `docs/11-traceability.md`
- **允许修改的文件（白名单）**:
  - `backend/quizforge/services/quiz_service.py`
  - `backend/quizforge/services/record_service.py`
  - `backend/quizforge/api/answers.py`
  - `backend/quizforge/api/records.py`
  - `backend/tests/service/test_quiz_record_service.py`
  - `backend/tests/api/test_answers_api.py`
- **禁止修改**:
  - `docs/00`–`11`、`backend/quizforge/main.py` 及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - `api/answers.py` 承载 `POST /api/v1/answers`；`api/records.py` 承载 `GET /api/v1/records/wrong`（严格对齐 `docs/06-coding-standards.md` §1 与 `docs/11-traceability.md`）。
  - `POST /api/v1/answers`：`user_answer` 允许空字符串 `""`，不允许 `null`（`null` 返 `400 INVALID_INPUT`）；题目不存在返 `404 QUESTION_NOT_FOUND`；调用 `domain/judge.py` 判题并在同一事务内写入归一化后的 `user_answer` 到 `answer_records`，返回 `record_id`、`question_id`、`user_answer`、`correct_answer`、`is_correct`、`analysis`、`answer_missing`（标准答案为空时 `is_correct=False` 且 `answer_missing=True`）。
  - `GET /api/v1/records/wrong`：支持可选 `bank_id`、`skip`、`limit`；每道题仅取**最近一次**作答且过滤 `is_correct = false`，按 `answered_at DESC` 排序，同一题只出现 1 次；返回 `question_id`、`order_index`、`question_no`、`type`、`stem`、`user_answer`、`correct_answer`、`answered_at`。
- **验收标准**:
  1. `test_quiz_record_service.py` 完整覆盖并标注 `T-S09`（先错后对不再出现在错题列表）与 `T-S10`（连错两次只出现一次），并覆盖空答案、缺标准答案、按 `bank_id` 筛选用例。
  2. `test_answers_api.py` 完整覆盖并标注 `T-A05`（提交答案返回 200 含 `is_correct`/`analysis`）以及 `null` 答案 400、题目不存在 404、`GET /api/v1/records/wrong` 接口用例。
  3. `cd backend && pytest --cov=quizforge.services.quiz_service --cov=quizforge.services.record_service tests/service/test_quiz_record_service.py tests/api/test_answers_api.py` 全绿且行覆盖率 ≥ 85%；`mypy` 0 error。
  4. 按 `docs/08-git-workflow.md` 在 `feature/quiz-and-records` 分支提交，commit 注明 `Refs: FR-07, FR-08`。
- **监管返工记录**: （无）

---

### Wave 4：前端业务视图实现（2 路独立 worktree 并行）

## [T-10a] 前端核心视图：题库管理/导入（BankView）与刷题/人工订正（QuizView）
- **状态**: `DONE`
- **优先级 / 波次**: `P0` / `P1` ｜ `Wave 4`
- **对应需求**: `FR-01`, `FR-02`, `FR-03`, `FR-04`, `FR-05`, `FR-06`, `FR-07`, `FR-09`（单题标记入口）
- **前置依赖**: `T-06`（全链路联调依赖 `T-04`, `T-07`, `T-08`, `T-09`）
- **独立 worktree 并行**: `是（可与 T-10b 完全并行）`
- **必读契约**: `docs/01-requirements.md` FR-01~FR-07, `docs/04-question-schema.md` §8, `docs/05-api-contract.md`, `docs/06-coding-standards.md` §8
- **允许修改的文件（白名单）**:
  - `frontend/src/views/BankView.vue`
  - `frontend/src/views/QuizView.vue`
  - `frontend/src/components/QuestionEditModal.vue`（如需拆分编辑弹窗）
- **禁止修改**:
  - `docs/00`–`11`、`backend/`、`frontend/src/views/IssueView.vue`、`frontend/src/views/WrongView.vue` 及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - `BankView.vue`：题库列表（按时间倒序、展示文档数与题数）、新建/重命名、**删除二次确认（确认文案必须包含将删除的题目数量）**、文档上传（先选题库或新建再选 `.docx`，展示导入结果、预览与 `report` 失败明细，清晰提示 `409 DUPLICATE_DOCUMENT` 原题库/文件名/时间、`400`、`422`、`502`/`504`）、文档列表与删除失败文档功能。
  - `QuizView.vue`：严格按后端返回顺序（`order_index ASC`）出题，集成 `QuestionCard`、作答提交（支持空作答）、展示正误与参考答案/解析、`review_status=unverified` 显示“AI 提取，未核验”（`corrected` 不显示）、`answer=""` 显示“原文未提供答案”、详情展开 `source_excerpt` 原文片段与 `source_filename`、人工编辑订正（校验失败 422 提示违规规则且不丢失表单）、单题异常标记弹窗（备注 ≤ 200 字）。
  - 所有页面严格处理加载中、空数据、请求失败三态；所有请求仅通过 `src/api/client.js` 发起。
- **验收标准**:
  1. `cd frontend && npm run build` 0 错误通过。
  2. 人工检查满足 `docs/06-coding-standards.md` §8 全部 4 条前端规范与 `docs/04-question-schema.md` §8 渲染契约。
  3. 按 `docs/08-git-workflow.md` 在 `feature/web-bank-quiz` 分支提交，commit 注明 `Refs: FR-01, FR-02, FR-06, FR-07`。
- **监管返工记录**: （无）

---

## [T-10b] 前端辅助视图：异常清单（IssueView）与错题列表（WrongView）
- **状态**: `DONE`
- **优先级 / 波次**: `P1` / `P2` ｜ `Wave 4`
- **对应需求**: `FR-08`, `FR-09`
- **前置依赖**: `T-06`（全链路联调依赖 `T-05`, `T-09`）
- **独立 worktree 并行**: `是（可与 T-10a 完全并行）`
- **必读契约**: `docs/01-requirements.md` FR-08 & FR-09, `docs/05-api-contract.md` §5–§6, `docs/06-coding-standards.md` §8
- **允许修改的文件（白名单）**:
  - `frontend/src/views/IssueView.vue`
  - `frontend/src/views/WrongView.vue`
- **禁止修改**:
  - `docs/00`–`11`、`backend/`、`frontend/src/views/BankView.vue`、`frontend/src/views/QuizView.vue` 及未列入白名单的任何文件
- **关键契约与防坑要点**:
  - `IssueView.vue`：分页展示全部异常标记（含 `bank_name`、`stem_excerpt`、`note`、`created_at`），支持跳转定位该题查看/人工订正，支持取消标记（`DELETE /api/v1/issues/{id}`，仅删标记不动原题）。
  - `WrongView.vue`：按题库筛选并分页展示错题列表（展示题号、题型、题干、上次错误答案、正确答案、作答时间），支持跳转重做该题（答对后刷新列表该题消失）。
  - 严格处理加载中、空数据、请求失败三态；所有请求仅通过 `src/api/client.js` 发起。
- **验收标准**:
  1. `cd frontend && npm run build` 0 错误通过。
  2. 人工检查满足 `docs/06-coding-standards.md` §8 全部前端规范。
  3. 按 `docs/08-git-workflow.md` 在 `feature/web-issue-wrong` 分支提交，commit 注明 `Refs: FR-08, FR-09`。
- **监管返工记录**: （无）

---

### Wave 5：总装配、全量质量门禁与发布验收

## [T-11] 后端路由总装配、全量覆盖率/mypy 门禁、17 项验收与 v0.1.0 发布准备
- **状态**: `READY_FOR_QA`（装配完成，待独立验收和发布）
- **优先级 / 波次**: `P0` ｜ `Wave 5`
- **对应需求**: `FR-01`~`FR-09`, `NFR-01`~`NFR-08`
- **前置依赖**: `T-01`~`T-10b` 全部合并至 `main`
- **独立 worktree 并行**: `否（串行收口与监管总验收）`
- **必读契约**: `AGENTS.md`, `docs/00-charter.md` §3, `docs/07-testing.md`, `docs/08-git-workflow.md` §5–§9, `docs/09-operations.md`, `docs/11-traceability.md`
- **允许修改的文件（白名单）**:
  - `backend/quizforge/main.py`（统一挂载 `banks`, `documents`, `questions`, `answers`, `records`, `issues` 全部 `/api/v1` 路由）
  - `backend/tests/conftest.py`（如需对齐完整 app fixture）
  - `docs/11-traceability.md`（更新状态列为 `✅` 并补齐实际测试文件名与用例名）
  - `docs/TASKS.md`（更新任务状态为 `DONE`）
  - `CHANGELOG.md`（按 `docs/08-git-workflow.md` §9 更新 `[v0.1.0]` 条目）
- **禁止修改**:
  - `docs/00`–`10` 契约文档（不得在验收阶段静默修改规格）
- **验收标准**:
  1. **全量测试与覆盖率门禁**：
     ```bash
     cd backend
     pytest --cov=quizforge --cov-branch --cov-report=term-missing tests/
     mypy quizforge/
     ```
     - `pytest` 0 失败、0 错误，45 条必测用例（`T-J01~J14`, `T-V01~V09`, `T-C01~C04`, `T-S01~S11`, `T-A01~A07`）全部存在并通过。
     - `quizforge/domain/` 与 `quizforge/services/` 行覆盖率 **≥ 80%**，`quizforge/domain/judge.py` 分支覆盖率 **100%**。
     - `mypy quizforge/` **0 error**。
  2. **合规与安全核查**：核对 `AGENTS.md` §5 全部 10 条禁止事项（无 `print`、无路由层业务逻辑、无反向依赖、无未登记依赖、仓库无 `.env`/`*.db`/`data/`/密钥）。
  3. **前端与端到端走查**：`cd frontend && npm run build` 0 错误；按 `docs/09-operations.md` §4 从零启动前后端，逐条完成 `docs/11-traceability.md` §3 的 **17 项人工交付验收脚本**。
  4. **版本发布**：更新 `docs/11-traceability.md` 与 `CHANGELOG.md`，在 `main` 上核查 commit 历史均符合 Conventional Commits 后打 annotated tag `v0.1.0`。
- **监管返工记录**: （无）

## v0.4.0 后台导入（FR-02～FR-06、FR-08）

Maker 负责 004 迁移、独立 pipeline、异步任务与取数 API、前端进度和契约。独立 QA 负责编写验收用例、更新旧同步断言和盲审。交付前在隔离副本比对历史数据，并运行 pytest、mypy 与前端构建。
