# 03 · 数据模型与字段字典

数据库：SQLite，文件 `data/quizforge.db`。ORM：SQLAlchemy 2.x。
字段以下表为唯一依据，实现时不得增删改名。新增字段必须先修订本文档。

## 1. 实体关系

```text
banks 1 ──< documents 1 ──< questions 1 ──< answer_records
                                  └──────< issue_flags
```

- 删除 `banks` 级联删除其下 `documents`、`questions`、`answer_records`、`issue_flags`
- 删除 `documents` 级联删除其下 `questions` 及其记录/标记
- 删除 `questions` 级联删除其 `answer_records`、`issue_flags`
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
| question_count | INTEGER | NOT NULL, 默认 0 | 成功入库题数 |
| failed_count | INTEGER | NOT NULL, 默认 0 | 抽取失败题数 |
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
| type | VARCHAR(16) | NOT NULL | `single` / `multiple` / `judge` |
| stem | TEXT | NOT NULL | 题干，保留原始换行 |
| options | JSON | NOT NULL, 默认 `[]` | 选项数组，结构见 `04-question-schema.md` |
| answer | VARCHAR(64) | NOT NULL, 默认 `''` | 标准答案，格式见 `04-question-schema.md` |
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
| user_answer | VARCHAR(64) | NOT NULL, 默认 `''` | 已归一化后的用户答案 |
| is_correct | BOOLEAN | NOT NULL | |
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

## 7. 数据一致性与事务规则

1. **文档导入事务**：插入 document → 插入所有校验通过的题目 → 更新 document 统计与状态，写库操作在一个事务内完成。
   - 抽取结果为 0 条合法题目（如全为不支持题型、或解析/校验全失败）属于**正常业务结果**：在事务内提交 `status = failed`、`question_count = 0` 与 `extraction_report`，并由接口返回 `422 EXTRACTION_FAILED`。
   - 发生 LLM 上游错误/超时（`502`/`504`）或数据库/系统异常时：**整体回滚**，不留半份数据，也不保留 `failed` 文档记录（避免阻塞后续重传），同时清理本次已落盘的临时上传文件。
2. **人工编辑题目**：校验通过后单条更新，并刷新 `updated_at`；若更新后 `answer` 非空则置 `review_status = corrected`，若 `answer` 仍为空字符串则保持 `review_status = unverified`。
3. **提交作答**：插入记录与返回判题结果在同一事务内。
4. **删除题库/文档**：先在事务内统计将删除的文档数、题目数等（并记录对应 `file_path`），执行级联删除并提交事务；事务提交成功后，同步删除磁盘 `uploads/` 中对应的原始文件（文件不存在时忽略）。

## 8. 迁移规则

- MVP 采用 `Base.metadata.create_all` 初始化；不引入 Alembic。
- 一旦 v0.1.0 交付，**任何表结构变更必须引入 Alembic 迁移脚本**，禁止直接改模型后删库重建。
- 迁移脚本命名：`versions/{序号}_{动作}_{对象}.py`，并在 `09-operations.md` 记录升级步骤。

## 9. 备份要求

- 备份对象：`data/quizforge.db` + `data/uploads/`
- 方式：SQLite 在线备份（`sqlite3 .backup` 或 Python `Connection.backup`），不得直接复制正在写入的 db 文件
- 频率：每次成功导入后自动备份一次，保留最近 10 份，路径 `data/backups/`
