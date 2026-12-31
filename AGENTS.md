# AGENTS.md — QuizForge 执行手册

> 本文件是**所有执行 Agent 的入口**。开始任何编码任务前，必须先读完本文件，再按顺序读取 `docs/` 下指定文档。
> 文档是唯一事实源。文档与代码冲突时，以文档为准；若认为文档有错，停止编码并提交文档修订建议，禁止直接改代码绕过。

## 1. 项目定位

QuizForge 是**个人自用的题库处理与刷题系统**，按生产级标准交付，不是演示 Demo。

- 使用者：作者本人
- 输入：教师下发的 Word 题库文档
- 输出：可交互刷题页面（作答、判题、看解析、标记异常）
- 目标：把非结构化文档变成结构化题库，形成"导入 → 刷题 → 订正"闭环

## 2. 必读文档与顺序

| 顺序 | 文档 | 什么时候必须读 |
|---|---|---|
| 1 | `docs/00-charter.md` | 任何任务开始前 |
| 2 | `docs/01-requirements.md` | 任何任务开始前 |
| 3 | `docs/02-architecture.md` | 涉及新增模块、改分层、改依赖时 |
| 4 | `docs/03-data-model.md` | 涉及数据库、模型、字段时 |
| 5 | `docs/04-question-schema.md` | 涉及题目结构、题型、判题、抽取输出时 |
| 6 | `docs/05-api-contract.md` | 涉及接口时 |
| 7 | `docs/06-coding-standards.md` | 任何任务开始前 |
| 8 | `docs/07-testing.md` | 任何任务开始前 |
| 9 | `docs/08-git-workflow.md` | 提交代码前 |
| 10 | `docs/09-operations.md` | 涉及配置、启动、部署、日志时 |
| 11 | `docs/10-roadmap.md` | 判断某功能是否属于当前版本时 |
| 12 | `docs/11-traceability.md` | 交付验收前 |

## 3. 任务执行流程（强制顺序）

1. **对齐需求**：从 `01-requirements.md` 找到对应需求编号（FR/NFR），确认该需求在当前版本范围内（对照 `10-roadmap.md`）。
2. **确认契约**：读对应的数据模型、题目契约、接口契约。契约里没有的字段和接口，不许自行新增。
3. **先改文档再改代码**：需要新增字段、接口、状态、依赖时，先提文档修订，得到确认后再实现。
4. **实现**：遵循 `06-coding-standards.md` 的分层与依赖方向。
5. **测试**：按 `07-testing.md` 补齐或更新测试，`pytest` 全量必须通过。
6. **提交**：按 `08-git-workflow.md` 的格式写 commit，一个独立改动一个 commit。
7. **交付说明**：输出改动文件清单、测试执行结果、commit message、对应需求编号。

## 4. 交付格式（每次任务结束必须给出）

```text
需求：FR-xx
改动文件：
  - path/to/file（新增/修改/删除）
测试：pytest 结果（通过数/失败数），新增用例文件与用例名
提交：<commit message>
未完成/风险：<无则写"无">
```

## 5. 禁止事项（违反即视为交付不合格）

1. 禁止擅自扩大范围：`10-roadmap.md` 中标记为 V2 或更远期的能力，MVP 一律不实现。
2. 禁止擅自新增数据库字段、状态枚举、接口路径。契约变更必须先改文档。
3. 禁止跳过测试直接提交；禁止提交测试失败的代码到 `main`。
4. 禁止自行升级或新增第三方依赖（除文档明确列出）。
5. 禁止把密钥、API Key、`.env`、数据库文件、上传文件提交到版本库。
6. 禁止在抽取失败、校验失败时写入半成品数据（详见 `04-question-schema.md` 的入库规则）。
7. 禁止让模型自动修改题干、选项、答案；订正只能由人工编辑完成。
8. 禁止使用 `print` 作为日志手段（统一用 `logging`，见 `06-coding-standards.md`）。
9. 禁止把业务逻辑写进路由函数（必须落在 service 层）。
10. 禁止使用模糊措辞"优化""完善""若干"来定义任务完成；完成判定必须对应 `01-requirements.md` 的验收标准。

## 6. 技术栈基线（不得更换）

| 层 | 选型 |
|---|---|
| 后端 | Python 3.11+ / FastAPI / Pydantic v2 |
| ORM | SQLAlchemy 2.x |
| 数据库 | SQLite（文件 `data/quizforge.db`） |
| 文档解析 | python-docx |
| LLM 接入 | OpenAI 兼容协议（默认 DeepSeek） |
| 前端 | Vue 3 + Vite |
| 测试 | pytest + httpx（TestClient） |
| 版本控制 | Git（Conventional Commits） |

## 7. 当前版本

**v0.1.0（MVP）**。范围见 `docs/00-charter.md` 第 4 节，需求见 `docs/01-requirements.md`。

## 8. 注意事项

1. 每次改动或完成后，必须创建一个对应的 Git commit，以便后续追踪或回滚。
2. 每次改动完成后，都必须编写或更新相关测试，并在交付给用户前，确保所有测试和验证全部通过。

## 9. 多 Agent 角色分工与熔断机制

本项目采用 **大脑（Architect）- 监管（Supervisor）- 工人（Worker）** 三角色协同，严格按以下边界执行：

| 角色 | 推荐模型 / 工具 | 权限边界 |
|---|---|---|
| **大脑（Architect）** | Antigravity（Gemini Carbon / Claude Opus 5.5） | 负责修订 `docs/00`–`11` 规格文档、拆解并维护 `docs/TASKS.md`；**不直接编写常规业务代码**。 |
| **工人（Worker）** | Vibe Kanban → `Cursor Agent`（`Worker` 配置 / `grok`） | 在独立 `git worktree` 分支内，严格按 `docs/TASKS.md` 指定的文件白名单实现代码与 `pytest` 用例；**严禁擅自修改 `docs/00`–`11`、数据模型/Schema 或白名单外文件**。 |
| **监管（Supervisor）** | Antigravity（Gemini Neon，配合 `qa-review` 技能） | 审查 `git diff`、运行 `pytest` 全量测试、核对第 5 节禁止事项与验收标准；**不直接替工人重写大段业务代码**，不通过时输出精确返工清单。 |

**熔断升级规则**：同一任务单连续返工 **2 次** 仍未通过验收，或工人发现 `docs/00`–`11` 契约存在矛盾/缺失时，立即停止编码并升级交由「大脑」修订文档或调整拆解，禁止工人魔改架构或删改测试绕过报错。
