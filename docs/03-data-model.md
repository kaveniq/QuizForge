# 03 · 数据模型与字段字典

数据库：SQLite，文件 `data/quizforge.db`。ORM：SQLAlchemy 2.x。
字段以下表为唯一依据，实现时不得增删改名。新增字段必须先修订本文档。

## 1. 实体关系

```text
banks 1 ──< documents 1 ──< questions 1 ──< answer_records
                │                 └──────< issue_flags
                └──────────< extraction_failures >── 0..1 questions
```

- 删除 `banks` 级联删除其下 `documents`、`questions`、`answer_records`、`issue_flags`
- 删除 `documents` 级联删除其下 `questions` 及其记录/标记
- 删除 `questions` 级联删除其 `answer_records`、`issue_flags`
- 删除文档也级联删除失败记录；删除补录题同时删除对应已补录明细
- 所有外键开启 `ON DELETE CASCADE`，SQLite 必须显式执行 `PRAGMA foreign_keys=ON`

## 2. banks（题库）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK, 自增 | |
| name | VARCHAR(50) | NOT NULL, UNIQUE(大小写不敏感) | 课程名称，去首尾空格 |
| created_at | DATETIME | NOT NULL, 默认当前 UTC | |
| updated_at | DATETIME | NOT NULL, 更新时刷新 | 重命名时更新 |

索引：`UNIQUE(name COLLATE NOCASE)`

## 3. documents（导入的原始文档）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK, 自增 | |
| bank_id | INTEGER | NOT NULL, FK→banks.id, CASCADE | 所属题库 |
| filename | VARCHAR(255) | NOT NULL | 上传时的原始文件名 |
| file_hash | CHAR(64) | NOT NULL, **UNIQUE（全局）** | 文件内容 SHA-256 |
| file_path | VARCHAR(512) | NOT NULL | 落盘路径，相对 `DATA_DIR`（如 `uploads/{document_id}_{原文件名}`） |
| status | VARCHAR(16) | NOT NULL, 默认 `pending` | `pending` / `success` / `partial` / `failed` |
| question_count | INTEGER | NOT NULL, 默认 0 | 初次导入成功入库题数 |
| failed_count | INTEGER | NOT NULL, 默认 0 | 初次导入失败条数 |
| extraction_report | JSON | 可空 | 失败明细：`[{"reason":"...","excerpt":"题干前50字"}]` |
| error_message | TEXT | 可空 | 整体失败原因 |
| created_at | DATETIME | NOT NULL | |

索引：`UNIQUE(file_hash)`、`INDEX(bank_id, created_at)`

状态流转（只允许以下路径）：
```text
pending → success
pending → partial
pending → failed
```
已落定状态不再变更；重新导入会生成新的 document 记录（MVP 不提供"重试同一文档"，需重新上传，若文件相同会被 FR-03 拦截，故已落库的失败文档需删除后重传）。

## 4. questions（题目）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK, 自增 | |
| document_id | INTEGER | NOT NULL, FK→documents.id, CASCADE | |
| order_index | INTEGER | NOT NULL | 文档内顺序，从 1 递增 |
| question_no | VARCHAR(32) | NOT NULL, 默认 `''` | 原文题号，未识别为空串 |
| type | VARCHAR(16) | NOT NULL | 六种题型，见 `04-question-schema.md` |
| stem | TEXT | NOT NULL | 题干，保留原始换行 |
| options | JSON | NOT NULL, 默认 `[]` | 选项数组，结构见 `04-question-schema.md` |
| answer | VARCHAR(64) | NOT NULL, 默认 `''` | SQLite 字符串列。填空存嵌套 JSON 数组字符串，主观题存参考答案全文 |
| key_points | JSON | 可空 | 主观题可选采分点数组，历史题目为 NULL |
| analysis | TEXT | NOT NULL, 默认 `''` | 解析，缺失为空串 |
| review_status | VARCHAR(16) | NOT NULL, 默认 `unverified` | `unverified` / `corrected` |
| source_excerpt | TEXT | NOT NULL, 默认 `''` | 该题在原文中的片段（用于详情页对照） |
| created_at | DATETIME | NOT NULL | |
| updated_at | DATETIME | NOT NULL | 人工编辑时刷新 |

索引：`UNIQUE(document_id, order_index)`、`INDEX(type)`

约束：
- `answer` 为空字符串时只允许 `review_status = unverified`（表示原文缺答案），前端必须提示"原文未提供答案"。
- `order_index` 在同一 `document_id` 内唯一。

## 5. answer_records（作答记录）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK, 自增 | |
| question_id | INTEGER | NOT NULL, FK→questions.id, CASCADE | |
| user_answer | VARCHAR(64) | NOT NULL, 默认 `''` | 客观题规范化作答，填空存 JSON 字符串数组，主观题存作答文本 |
| is_correct | BOOLEAN | 可空 | 仅待自评时为 NULL |
| judge_mode | VARCHAR(16) | 可空 | `rule` / `ai` / `self_eval` / `manual_override`，历史 NULL 视为 `rule` |
| judge_status | VARCHAR(17) | 可空 | `graded` / `pending_self_eval`，历史 NULL 视为 `graded` |
| judge_feedback | TEXT | 可空 | AI 评语 |
| judge_detail_json | JSON | 可空 | 逐空结果、命中采分点、改判前的结果和模式 |
| answered_at | DATETIME | NOT NULL | |

索引：`INDEX(question_id, answered_at)`（错题查询按题取最近一条）

## 6. issue_flags（异常标记）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK, 自增 | |
| question_id | INTEGER | NOT NULL, FK→questions.id, CASCADE | |
| note | VARCHAR(200) | NOT NULL, 默认 `''` | 备注 |
| created_at | DATETIME | NOT NULL | |

索引：`INDEX(question_id)`、`INDEX(created_at)`

### 6.1 extraction_failures（v0.2.0 文档失败明细）

| 字段 | 类型 | 约束 | 说明 |
|---|---|---|---|
| id | INTEGER | PK, 自增 | 失败明细稳定标识 |
| document_id | INTEGER | NOT NULL, FK→documents.id, CASCADE | 来源文档 |
| reason | TEXT | NOT NULL | 失败原因 |
| excerpt | TEXT | NOT NULL | 原导入报告使用的短摘要 |
| source_excerpt | TEXT | 可空 | 可定位的原文；批次错误可保留分块，历史未知为 NULL |
| recognized | JSON | 可空 | 可用的 `question_no`、`type`、`stem`、`options`、`answer`、`analysis` |
| recovered_question_id | INTEGER | 可空, UNIQUE, FK→questions.id, CASCADE | 空为待处理，补录后指向入库题 |

索引：`INDEX(document_id, id)`。

旧报告中有可用 `reason` 和 `excerpt` 的明细按文档及报告顺序迁移。摘要保留，原文及识别字段未知则留空。无明细条数为初次失败数减去可用明细数，最小为零。补录不改变文档首次导入状态与计数。

## 7. 数据一致性与事务规则

v0.3.0 通过 Alembic `003` 添加可空字段、扩展题型约束并放宽 `is_correct` 的非空限制。保持历史题目、作答与失败项原值。失败项重识别成功保留首题外键及 `retry_question_ids`（可空 JSON 数组，记录本次补录的所有题目 ID）。未完成自评的记录不参与统计及每题最近一次已判作答的错题筛选。

1. **v0.4.0 后台导入**。原文件、Document 和 queued 任务一起受理。每个块单独提交合法题目、失败原文、任务和文档计数。其他会话可立即读取。处理异常保留已提交的块并记录终态。成功或部分成功后执行备份。
2. **人工编辑题目**：校验通过后单条更新，并刷新 `updated_at`；若更新后 `answer` 非空则置 `review_status = corrected`，若 `answer` 仍为空字符串则保持 `review_status = unverified`。
3. **提交作答**：插入记录与返回判题结果在同一事务内。
4. **删除题库/文档**：先在事务内统计将删除的文档数、题目数等（并记录对应 `file_path`），执行级联删除并提交事务；事务提交成功后，同步删除磁盘 `uploads/` 中对应的原始文件（文件不存在时忽略）。

5. **单条补录**：同一写事务中读取失败明细，按现有题型规则校验，按文档已有最大 `order_index` 加一写题目，再关联其失败明细。重试返回已关联题目。先取得 SQLite 写锁以串行化同文档顺序分配及同一失败的补录。

## 8. 迁移规则

- MVP 采用 `Base.metadata.create_all` 初始化；不引入 Alembic。
- 一旦 v0.1.0 交付，**任何表结构变更必须引入 Alembic 迁移脚本**，禁止直接改模型后删库重建。
- 迁移脚本命名：`versions/{序号}_{动作}_{对象}.py`。v0.2.0 使用已批准的 Alembic 1.16.x，从 `quizforge.init_db` 执行。旧库须匹配 v0.1.0 基线，升级与回滚步骤见 README。

## 9. 备份要求

- 备份对象：`data/quizforge.db` + `data/uploads/`
- 方式：SQLite 在线备份（`sqlite3 .backup` 或 Python `Connection.backup`），不得直接复制正在写入的 db 文件
- 频率：每次成功导入后自动备份一次，保留最近 10 份，路径 `data/backups/`

## 10. Alembic 004 后台任务与题目来源

`import_jobs` 以 `job_id`（UUID 字符串）为主键，`document_id` 外键随文档级联删除。记录创建时间、状态、阶段、错误消息及接口契约中的六个块/产出计数。文档的 pending 状态覆盖排队及运行期。
`questions` 增加可空的 `extraction_source`（rule、llm、manual）、`content_hash`（64 位十六进制）和 `import_job_id`。同文档非空哈希唯一。历史行三个字段均为 NULL，既有作答与缺原文失败项保留。哈希标识导入时的内容；后续人工编辑保留其导入来源。

## 11. Alembic 005 标准干净文本与去重跳过计数

v0.5.0 通过 Alembic `005`（`down_revision = "004"`）执行无损增量列扩展，不重建表、不改动历史行：

- `documents` 新增：
  - `canonical_text`：`TEXT`，可空，存储清洗流水线产出的标准干净 Markdown/纯文本
  - `cleaned_at`：`DATETIME`，可空，记录最近一次完成文本清洗的 UTC 时间
  - `cleaning_summary`：`JSON`，可空，存储 `NormalizeReport` 统计摘要（`removed_control_chars`、`stripped_header_footer_lines`、`stripped_page_number_lines`、`stitched_lines`、`detached_answers_merged`、`detached_answers_unmatched`）
  - `duplicate_skipped_count`：`INTEGER`，`NOT NULL`，`server_default="0"`，记录导入时因 `content_hash` 去重跳过的题数
- `import_jobs` 新增：
  - `skipped_duplicate_count`：`INTEGER`，`NOT NULL`，`server_default="0"`，记录该任务导入过程中去重跳过的题数

同步/异步导入因 `content_hash` 命中的重复题仅累加上述去重计数，**严禁**写入 `extraction_failures` 表，也不计入 `failed_count` / `failed_items_count`。
