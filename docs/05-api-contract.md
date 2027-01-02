# 05 · 接口契约

## 1. 通用约定

| 项 | 约定 |
|---|---|
| 基础路径 | `/api/v1` |
| 数据格式 | 请求与响应均为 `application/json`，文件上传除外 |
| 时间格式 | ISO 8601 UTC，如 `2026-12-16T10:30:00Z` |
| 字段命名 | 全小写下划线，与数据库字段同名 |
| 分页 | 请求参数 `skip`（默认 0）、`limit`（默认 20，最大 100）；响应含 `items`、`total`、`skip`、`limit` |
| 鉴权 | 无（单用户本地）。预留中间件占位，默认放行 |
| 幂等 | 除文件导入外，重复请求不产生重复副作用 |

### 1.1 错误响应统一结构

```json
{
  "error": {
    "code": "DUPLICATE_DOCUMENT",
    "message": "该文件已导入过",
    "detail": { "bank_name": "计算机网络", "filename": "复习题.docx", "imported_at": "2026-12-10T08:00:00Z" }
  }
}
```

### 1.2 错误码总表

| HTTP | code | 触发条件 |
|---|---|---|
| 400 | `INVALID_FILE_TYPE` | 非 `.docx` |
| 400 | `FILE_TOO_LARGE` | 超过 10 MB |
| 400 | `INVALID_INPUT` | 参数缺失、格式错误、长度越界 |
| 404 | `BANK_NOT_FOUND` | 题库不存在 |
| 404 | `DOCUMENT_NOT_FOUND` | 文档不存在 |
| 404 | `IMPORT_JOB_NOT_FOUND` | 导入任务不存在或历史文档无导入任务 |
| 404 | `QUESTION_NOT_FOUND` | 题目不存在 |
| 404 | `ISSUE_NOT_FOUND` | 标记不存在 |
| 409 | `DUPLICATE_BANK_NAME` | 题库名称重复 |
| 409 | `DUPLICATE_DOCUMENT` | 文件哈希已存在 |
| 422 | `QUESTION_VALIDATION_FAILED` | 人工编辑后未通过 V1–V8 校验，`detail` 返回违规规则编号 |
| 422 | `EXTRACTION_FAILED` | 抽取整体失败（文档状态 failed） |
| 502 | `LLM_UPSTREAM_ERROR` | 模型服务返回错误 |
| 504 | `LLM_TIMEOUT` | 模型调用超时 |
| 500 | `INTERNAL_ERROR` | 未预期异常，不得返回堆栈 |

## 2. 题库

### GET `/api/v1/banks`

响应 `200`：
```json
{ "items": [ { "id": 1, "name": "计算机网络", "document_count": 2, "question_count": 86, "created_at": "...", "updated_at": "..." } ], "total": 1, "skip": 0, "limit": 20 }
```
排序：`created_at DESC`。

### POST `/api/v1/banks`

请求：`{ "name": "计算机网络" }`
- 名称去首尾空格后长度 1–50，否则 400 `INVALID_INPUT`
- 同名（不区分大小写）→ 409 `DUPLICATE_BANK_NAME`

响应 `201`：题库对象。

### PATCH `/api/v1/banks/{bank_id}`

请求：`{ "name": "计算机网络（第3版）" }`，规则同上（重名判定排除自身）。
响应 `200`：题库对象。题库不存在 → 404。

### DELETE `/api/v1/banks/{bank_id}`

响应 `200`：
```json
{ "deleted": true, "deleted_documents": 2, "deleted_questions": 86, "deleted_records": 140, "deleted_issues": 3 }
```
行为：硬删除并级联（见 `03-data-model.md` 第 1 节与第 7 节），事务提交后同步清理磁盘上传文件。

## 3. 文档导入

### POST `/api/v1/documents`

请求：`multipart/form-data`
| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| bank_id | integer | 是 | 目标题库，不存在 → 404 `BANK_NOT_FOUND` |
| file | file | 是 | `.docx`，≤ 10 MB |

校验文件扩展名、大小、题库与全局文件哈希后持久化上传及任务，返回 `202`。相同文件（包括导入中）仍返回 `409 DUPLICATE_DOCUMENT`。解析和模型错误通过进度与失败明细查询。

```json
{"document_id":12,"job_id":"b4a9da7d-4781-4e3d-8842-68c460614a12","status":"queued"}
```

### GET `/api/v1/documents/{document_id}/import-status` 与 GET `/api/v1/import-jobs/{job_id}`

返回同一任务摘要。字段为 `document_id`、`job_id`、`status`、`stage`、`total_chunks`、`completed_chunks`、`rule_extracted_count`、`llm_extracted_count`、`created_questions_count`、`failed_items_count`、`skipped_duplicate_count`、`has_canonical_text`、`error_message`。状态为 queued、running、success、partial 或 failed。阶段为 queued、parse、normalize、chunk、extract、validate、finished。计数从零开始，规则与模型计数为各自实际入库题数，`skipped_duplicate_count` 仅统计 `content_hash` 去重跳过条数（不写入失败明细）。未知任务或历史文档没有任务时返回 404 IMPORT_JOB_NOT_FOUND。文档列表及失败页文档摘要增加 `latest_import_job`（历史文档为 null）、`skipped_duplicate_count` 与 `has_canonical_text`（bool）。

### GET `/api/v1/documents/{document_id}/canonical-text`

查询参数：`download`（bool，默认 `false`）、`format`（`md` 或 `txt`，默认 `md`）。
- 文档不存在返回 `404 DOCUMENT_NOT_FOUND`。
- `download=false`（默认）：返回 `200` JSON，包含 `document_id`、`filename`、`has_canonical_text`、`canonical_text`、`cleaned_at`、`cleaning_summary`。历史未清洗文档返回 `has_canonical_text: false` 且 `canonical_text: null`。
- `download=true`：若文档存在标准干净文本，返回文件下载响应（`Content-Disposition: attachment; filename="..."; filename*=UTF-8''...`，`format=md` 为 `text/markdown; charset=utf-8`，`format=txt` 为 `text/plain; charset=utf-8`）；若无干净文本返回 `404 DOCUMENT_NOT_FOUND`。

### GET `/api/v1/assets/questions`

可组合筛选 `bank_id`、`document_id`、`question_type`、`extraction_source`、`keyword`（题干字面子串）、`wrong_only`（最近一次已判作答错误）。分页用 `limit`（默认 20，上限 100）及 `offset`（默认 0）。响应含 items、total、limit、offset，每项为完整题目详情加 extraction_source、content_hash、import_job_id。顺序同题目列表。

### GET `/api/v1/banks/{bank_id}/documents`

响应 `200`：`{ "items": [ { "id", "filename", "status", "question_count", "failed_count", "created_at" } ], "total", "skip", "limit" }`，按 `created_at DESC`。

v0.2.0 列表每项另含 `bank_id`、`pending_count`（有明细且尚未补录）、`recovered_count`（已补录）、`unavailable_count`（历史计数中缺少明细的条数）。`question_count` 和 `failed_count` 仍表示初次导入结果。

### GET `/api/v1/documents/{document_id}/extraction-failures`

查询参数：`skip`、`limit`，以及可选 `status`（`pending` 或 `recovered`，缺省返回全部明细）。响应 `200` 为 `{ "document", "items", "total", "skip", "limit" }`。`document` 始终含完整文档级计数；`items` 与 `total` 按筛选条件与失败 ID 升序分页，每项含 `id`、`reason`、`excerpt`、`source_excerpt`、`recognized`、`status`、`recovered_question_id`。`recognized` 含 `question_no`、`type`、`stem`、`options`、`answer`、`analysis`，不可用字段为 `null`。`source_excerpt` 与已补录题 ID 缺失时为 `null`。`status` 为 `pending` 或 `recovered`。文档不存在返回 `404 DOCUMENT_NOT_FOUND`。

### POST `/api/v1/documents/{document_id}/extraction-failures/{failure_id}/recover`

请求为订正后的 `type`、`stem`、`options`、`answer`、`analysis`。题号与原文由失败记录提供。响应 `200` 为 `{ "failure", "question" }`，返回已补录的明细与题目详情。已补录条目重试返回同一题，修改题目使用现有 PATCH。文档不存在、失败 ID 不存在或归属不符返回 `404 DOCUMENT_NOT_FOUND`。题型规则不满足时返回 `422 QUESTION_VALIDATION_FAILED`，不写入数据。

v0.3.0 的失败明细文档摘要增加 `retryable_count`，为当前存在非空原文的未解决条目数。`recognized` 和人工订正请求增加可空 `key_points`，六种题型共享题目校验规则。

### POST `/api/v1/documents/{document_id}/extraction-failures/retry`

按 ID 顺序处理文档失败项。单条入口为 `POST /api/v1/documents/{document_id}/extraction-failures/{failure_id}/retry`。两个入口均无请求体，响应均为 `{total, processed, succeeded, created_questions, failed, skipped_no_excerpt, skipped_resolved, items}`。每项含 `failure_id`、`status`、`question_ids`、`reason`，状态取 `succeeded`、`failed`、`skipped_no_excerpt` 或 `skipped_resolved`。`processed = succeeded + failed`，`created_questions` 为本次新建题数。找不到文档或指定失败项返回 404。

已解决和缺原文条目跳过模型调用。合法候选按文档内题型及归一化题干去重，按原顺序追加。至少新增一题即把失败项标为已解决。未生成可新增题目则保留待处理状态并更新原因。并发时写入前复查状态与去重键。模型服务错误计入单项失败并保留原文，批量继续处理后续条目。

### DELETE `/api/v1/documents/{document_id}`

用途：删除失败或错误导入的文档（重传前清理），事务提交后同步清理磁盘上传文件。
响应 `200`：`{ "deleted": true, "deleted_questions": 30 }`。

## 4. 题目

### GET `/api/v1/questions`

查询参数：`bank_id`（可选）、`document_id`（可选）、`skip`、`limit`（默认 20，最大 100）。
排序：`document_id ASC, order_index ASC`（单文档内即原文档顺序）。
响应 `200`：`items` 为题目对象数组（同 `GET /api/v1/questions/{question_id}` 响应结构），含 `total`、`skip`、`limit`。

### GET `/api/v1/questions/{question_id}`

响应 `200`：
```json
{
  "id": 101,
  "document_id": 12,
  "bank_id": 1,
  "order_index": 1,
  "question_no": "1",
  "type": "single",
  "stem": "...",
  "options": [ { "key": "A", "text": "..." } ],
  "answer": "A",
  "analysis": "...",
  "review_status": "unverified",
  "source_excerpt": "1. 下列关于...（原文片段）",
  "source_filename": "复习题.docx",
  "created_at": "...",
  "updated_at": "..."
}
```

### PATCH `/api/v1/questions/{question_id}`

请求（字段均可选，只更新传入项）：`type`、`stem`、`options`、`answer`、`analysis`。
- 更新后必须通过 V1–V8 校验，否则 422 `QUESTION_VALIDATION_FAILED`，`detail` 含违规规则编号，数据不变。
- 校验通过后刷新 `updated_at`；若更新后 `answer` 非空则 `review_status` 置为 `corrected`，若 `answer` 仍为空字符串则保持 `unverified`（见 `03-data-model.md` 第 4 节约束）。
- 不允许修改 `order_index`、`question_no`、`document_id`、`source_excerpt`，传入则忽略。

响应 `200`：更新后的题目对象。

## 5. 作答

### POST `/api/v1/answers`

v0.3.0 扩展：填空的 `user_answer` 为有序字符串数组，数量须等于空位数。题目详情及作答响应统一以嵌套数组返回填空参考答案，错题响应也返回结构化填空答案。题目更新可提交 `key_points`。新增题型的作答响应附 `judge_mode`、`judge_status`、`judge_feedback`、`blank_results`、`key_points`、`matched_key_points` 和 `original_is_correct`。主观题进入待自评时 `is_correct` 为 null，提交自评后为布尔值。原三种题型仍接受字符串作答并返回二值结果。

请求：`{ "question_id": 101, "user_answer": "A,C" }`
- `user_answer` 允许空串，不允许 null。

响应 `200`：
```json
{
  "record_id": 9001,
  "question_id": 101,
  "user_answer": "A,C",
  "correct_answer": "A,C",
  "is_correct": true,
  "analysis": "...",
  "answer_missing": false
}
```
- 标准答案为空（原文缺答案）时：`is_correct` 恒为 `false`，`answer_missing` 为 `true`。
- 判题规则见 `04-question-schema.md` 第 5 节。

### PATCH `/api/v1/answers/{record_id}/self-eval`

请求 `{"is_correct": true}` 或 `{"is_correct": false}`。待自评记录更新为 `graded`，已完成的自评重复提交同值返回相同结果。响应同作答端点。

### PATCH `/api/v1/answers/{record_id}/override`

请求 `{"is_correct": true}`、`{"is_correct": false}` 或 `{"revert": true}`。支持填空与两种主观题的已判记录，更新或还原当前结果与判题模式，首次改判前的结果持续保留至撤销。响应同作答端点。两种 PATCH 均以 `404 INVALID_INPUT` 表示记录不存在，非法操作为 `400 INVALID_INPUT`。

### GET `/api/v1/records/wrong`

查询参数：`bank_id`（可选）、`skip`、`limit`。
语义：每道题目取**最近一次已判**作答，筛选 `is_correct = false`，按最近作答时间倒序，同题只出现一次。待自评记录不计入，历史记录的空判题状态视为已判。
响应 `200`：`{ "items": [ { "question_id", "order_index", "question_no", "type", "stem", "user_answer", "correct_answer", "answered_at" } ], "total", "skip", "limit" }`。

## 6. 异常标记

### POST `/api/v1/issues`

请求：`{ "question_id": 101, "note": "选项疑似截断" }`
- `note` ≤ 200 字符，可空。
- 同一题允许多条。

响应 `201`：`{ "id": 5, "question_id": 101, "note": "...", "created_at": "..." }`

### GET `/api/v1/issues`

查询参数：`skip`（默认 0）、`limit`（默认 20，最大 100）。
响应 `200`：`{ "items": [...], "total": 1, "skip": 0, "limit": 20 }`，`items` 按 `created_at DESC`，每条含 `id`、`question_id`、`note`、`created_at`、`bank_id`、`bank_name`、`stem_excerpt`（题干前 60 字）。

### DELETE `/api/v1/issues/{issue_id}`

响应 `200`：`{ "deleted": true }`。只删标记，不动题目。

## 7. 健康检查

### GET `/health`

响应 `200`：`{ "status": "ok", "version": "0.5.0", "db": "ok" }`

## 8. 实现约束

1. 所有响应必须走统一的响应模型（Pydantic `response_model`），不得直接返回 ORM 对象。
2. 所有异常必须被全局异常处理器捕获并转成上表错误码；不得把 Python 堆栈返回给前端。
3. 路由函数不得包含业务分支判断，只做参数绑定与 service 调用。
4. 接口路径、字段名、错误码不得改动；新增接口必须先修订本文档。
