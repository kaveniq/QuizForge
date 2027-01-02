# 02 · 系统架构与 ADR

## 1. 总体结构

```text
┌──────────────────────────────┐
│  web/  Vue 3 前端             │  刷题、题库管理、异常清单
└───────────────┬──────────────┘
                │ HTTP / JSON
┌───────────────▼──────────────┐
│  api/  路由层                 │  只做参数校验、调用 service、组装响应
├──────────────────────────────┤
│  services/  业务层            │  抽取编排、判题、题库、异常、记录
├──────────────────────────────┤
│  domain/  领域模型            │  Pydantic 契约、枚举、判题规则、校验
├──────────────────────────────┤
│  ingestion/  接入适配         │  docx 解析、LLM 调用、输出解析
├──────────────────────────────┤
│  persistence/  持久层         │  SQLAlchemy 模型、Repository
└───────────────┬──────────────┘
        SQLite / 文件系统
```

## 2. 依赖方向（强制）

`api → services → domain/persistence`；`services → ingestion`。

禁止的反向依赖：

- `ingestion` 不得 import `services`、`api`
- `persistence` 不得 import `services`、`api`
- `domain` 不得 import 上层任何模块
- `api` 不得直接写 SQL、不得直接调用 LLM

违反依赖方向视为架构性缺陷，必须重构后再提交。

## 3. 模块职责

| 模块 | 只负责 | 不负责 |
|---|---|---|
| `api` | 路由、入参校验、HTTP 状态与错误码、调用 service | 业务判断、SQL、LLM 调用 |
| `services` | 业务编排、事务边界、跨模块组合 | 文档格式细节、SQL 语句细节 |
| `domain` | 题目/题库/记录的 Pydantic 契约、枚举、判题与归一化规则 | IO、数据库 |
| `ingestion` | docx → 文本；文本 → LLM → 结构化候选题目 | 入库、业务决策 |
| `persistence` | ORM 模型、Repository 的增删改查、级联规则 | 业务规则 |

## 4. 预留扩展点（MVP 只留接口，不实现）

| 扩展点 | 当前实现 | 后续演进方式 |
|---|---|---|
| 文档解析器 | `DocxParser` | 抽象 `BaseParser`，新增 `PdfParser`、`ImageParser`，调用方不改 |
| LLM 供应商 | `OpenAICompatibleClient` + `.env` 配置 | 同一接口换 base_url/model，或新增 Provider 类 |
| 题型 | `single`/`multiple`/`judge` + 判题函数分派表 | 新增题型：扩展枚举 + 注册判题函数，不改判题入口 |
| 删除策略 | 硬删除 | 所有删除经由 Repository 方法，未来加 `deleted_at` 只改一层 |
| 题库层级 | 单层 | 未来加 `parent_id` + 树形查询，端点不变 |
| 抽取执行方式 | 请求内同步 | 未来改为任务队列，只替换 `ExtractionService` 的执行部分 |

## 5. ADR（架构决策记录）

新增决策时追加，不得修改历史条目。

### ADR-001 数据库选 SQLite
- 决策：SQLite 单文件。
- 理由：单用户本地运行，零运维；SQLAlchemy 屏蔽差异，后续可切 PostgreSQL。
- 代价：并发写入弱；已接受，因使用场景为单用户。

### ADR-002 题库单层结构
- 决策：`banks` 无父子关系。
- 理由：一人多课程，一层足够；树形会带来递归查询与前端树组件的额外复杂度。
- 代价：课程多时列表变长；可接受。

### ADR-003 MVP 硬删除
- 决策：删除题库/文档/题目直接物理删除并级联。
- 理由：个人数据，误删可由重新导入恢复；软删除会让所有查询都要带过滤条件。
- 代价：无法撤销；通过二次确认 + 定期备份缓解。
- 约束：删除必须集中在 Repository 层，为将来切换软删除留口。

### ADR-004 抽取结果逐题入库
- 决策：校验通过的题目入库，失败题跳过并写入 `documents.extraction_report`；全失败才整体不入库。
- 理由：一份 100 题文档因 1 道题校验失败而整份丢弃，用户体验不可接受。
- 代价：库里可能出现"部分导入"，需用文档状态 `success/partial/failed` 明示。

### ADR-005 重复文件按内容哈希全局唯一
- 决策：`documents.file_hash` 全局唯一，重复即 409。
- 理由：同一份题不可能属于两个课程；按内容判定可防改名绕过。
- 代价：同一份题想给两个课程用会被拒；按需求接受。

### ADR-006 LLM 选型与调用方式
- 决策：默认 DeepSeek，走 OpenAI 兼容协议；调用方式用 Function Calling 定义输出结构，再叠加本地 Pydantic 强校验，失败带错误重试 1 次。
- 理由：
  - 兼容性最好：几乎全部厂商支持工具调用，换供应商不改代码。
  - 严格性由本地校验兜底，不依赖厂商是否支持 `json_schema` strict。
  - DeepSeek 国内直连稳定、中文题干表现好、支持长上下文、单价低。
- 代价：长输出可能触发 `max_tokens` 截断；对策见 ADR-007。
- 约束：厂商、模型、base_url、超时、并发全部走 `.env`；代码中不得硬编码模型名。

### ADR-007 长文档抽取采用分批 + 合并
- 决策：按字符预算切块（单块不超过配置上限），块内独立抽取，合并后统一编号。
- 理由：整卷一次输出易被截断，且截断后 JSON 不可解析，整批报废。
- 代价：跨块题目（题干在块末、选项在下一块）可能切错；通过"按题号边界切块 + 跨块尾部重叠 N 字符"缓解，仍允许少量失败题进入 `extraction_report`。

### ADR-008 订正只走人工编辑
- 决策：不引入 AI 自动改题，不引入 AI 初审。
- 理由：作者在导入阶段尚未掌握知识点，无法审核；AI 自动改题会造成"抽取错误 + 模型幻觉"双重污染。
- 代价：错误题在刷题时才会被发现；通过"未核验提示 + 异常标记 + 详情页展示原文片段"形成后置纠错路径。

### ADR-009 v0.5.0 工业级清洗流水线、零重叠切块与去重分流
- 决策：
  1. `DocxParser` 按 `document.element.body` 真实阅读顺序遍历 `CT_P` 与 `CT_Tbl`，表格按行以 ` | ` 拼接并跳过水平/垂直合并续接单元格。
  2. `quizforge/pipeline/` 内置可插拔清洗规则链（异常字符清理、页眉页脚/水印/页码剔除、断行智能缝合、标点与题型标记规整、题答分离自动对齐），产出结构化 `NormalizeReport` 与标准干净文本 `canonical_text`，并保持零 `fastapi`/`starlette`/`sqlalchemy` 侵入。
  3. 切块阶段严格按完整题目原子块打包且 chunk 之间保持 0 字符重叠；超长无题号文本仅在换行或句末标点/词边界切分，避免拦腰截断题目或英文单词。
  4. 同步/异步导入因 `content_hash` 命中的重复题仅累加去重跳过计数，不写入 `extraction_failures` 失败明细表，也不计入失败计数。
- 理由：解决真实教师题库常见的表格排版错位、PDF 转 Word 断行、页眉水印干扰、题答分离以及重复题污染待处理失败列表的问题。
- 约束：所有清洗开关与阈值统一经 `Settings` 与 `.env.example` 注入，禁止硬编码。

### ADR-010 v0.6.0 零业务耦合测评中台雏形（Eval Harness）
- 决策：
  1. 在 `backend/eval_harness/` 构建仅依赖 Python 标准库的通用测评底座（`schema`、`dataset`、`target`、`graders`、`runner`、`reporter`、`cli`），严禁静态导入 `quizforge`、`fastapi`、`starlette` 或 `sqlalchemy`。
  2. 通过 `TargetRegistry` 与 `importlib` 动态加载适配器模块，QuizForge 侧仅在 `backend/quizforge/eval_adapter.py` 实现 `QuizForgePipelineTarget`（支持 `offline` 0 元规则流水线与 `e2e` 隔离临时 SQLite + Alembic 升级全流程）。
  3. 内置 5 个 0 元确定性 Code Grader（`ExecutionGrader`、`QuestionCountGrader`、`FailureRateGrader`、`SpotCheckGrader`、`CanonicalQualityGrader`），并预留零模型耦合的 `BaseLLMJudgeGrader` 抽象基类。
  4. 测评报告输出不可变 JSON `RunRecord` 与完全自包含的单文件 HTML 看板，支持 `--compare` 基线回归对比。
- 理由：在零额外第三方强依赖前提下建立真实样本量化回归门禁，同时保持测评底座可随时整目录抽离复用于其他 Agent 项目。
- 约束：默认输出目录、并发度、模式与适配器模块均经 `Settings` / `.env.example` / CLI 参数注入；`eval_reports/` 与 `eval_dataset/` 加入 `.gitignore`。
