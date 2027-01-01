# 11 · 需求追踪矩阵

用途：
1. 交付前核对——每条需求是否有实现、有接口、有测试。
2. 给执行 Agent 定位——接到需求编号后，直接查这里找到涉及模块与文件位置。

标记说明：`✅` 已完成实现或发布准备 ｜ `⬜` 未开始 ｜ `➖` 不适用

测试文件路径相对于 `backend/tests/`。发布验收由独立 Checker 按第 3 节执行，性能实测与回滚演练按第 2 节核对。

## 1. 功能需求追踪

| 需求 | 模块 | 接口 | 数据表 | 主要测试 | 状态 |
|---|---|---|---|---|---|
| FR-01 题库管理 | `services/bank_service.py`、`api/banks.py` | GET/POST `/banks`、PATCH/DELETE `/banks/{id}` | banks | `service/test_bank_service.py`（T-S01 `test_create_bank_duplicate_name_case_insensitive_and_trimmed`、T-S02 `test_delete_bank_cascades_all_children_and_cleans_upload_files`）；`api/test_banks_api.py`（`test_rename_bank_200`） | ✅ |
| FR-02 文档导入 | `services/extraction_service.py`、`api/documents.py`、`ingestion/*` | POST `/documents`、GET `/banks/{id}/documents`、DELETE `/documents/{id}` | documents、questions | `api/test_documents_api.py`（T-A01 `test_upload_pdf_returns_400_invalid_file_type_no_db_row`、T-A02 `test_upload_oversized_docx_returns_400_file_too_large`、T-A04 `test_upload_missing_bank_returns_404`、`test_upload_success_returns_201_preview_and_report`、`test_upload_extraction_failed_returns_422`、`test_list_and_delete_documents`） | ✅ |
| FR-03 重复导入拦截 | `services/extraction_service.py`、`persistence/repositories.py` | POST `/documents` → 409 | documents.file_hash | `service/test_extraction_service.py`（T-S03 `test_duplicate_file_hash_across_banks`）；`api/test_documents_api.py`（T-A03 `test_upload_duplicate_docx_returns_409`） | ✅ |
| FR-04 题目抽取 | `ingestion/llm_client.py`、`ingestion/chunker.py`、`domain/validators.py`、`services/extraction_service.py` | POST `/documents` | questions | `unit/test_validators.py`（T-V01～T-V09，见 `test_T_V01_valid_single_passes` 等）；`unit/test_chunker.py`（T-C01～T-C04，见 `test_t_c02_cut_before_question_number` 等）；`service/test_extraction_service.py`（T-S04 `test_zero_valid_questions_commits_failed_and_raises`、T-S05 `test_partial_extraction_stores_valid_only_and_reports_failures`、T-S06 `test_full_success_contiguous_order_and_metadata`、`test_llm_retry_invalid_json_then_valid`） | ✅ |
| FR-05 题号与顺序 | `services/extraction_service.py`、`api/questions.py` | GET `/questions`（排序） | questions.order_index / question_no | `service/test_extraction_service.py`（T-S06 `test_full_success_contiguous_order_and_metadata`、`test_simple_ten_fixture_success_order`）；`api/test_questions_api.py`（`test_list_questions_ordering_filters_pagination`） | ✅ |
| FR-06 题目浏览与订正 | `services/question_service.py`、`api/questions.py` | GET `/questions`、GET/PATCH `/questions/{id}` | questions | `service/test_question_service.py`（T-S07 `test_t_s07_valid_edit_updates_fields_and_marks_corrected`、T-S08 `test_t_s08_invalid_edit_rejected_and_row_unchanged`）；`api/test_questions_api.py`（T-A06 `test_t_a06_get_question_not_found_error_body`、`test_get_question_detail_contract`） | ✅ |
| FR-07 刷题与判题 | `domain/judge.py`、`services/quiz_service.py`、`api/answers.py` | POST `/answers` | answer_records | `unit/test_judge.py`（T-J01～T-J14，见 `test_T_J03_multiple_order_insensitive` 等）；`api/test_answers_api.py`（T-A05 `test_post_answer_single_returns_contract_fields`、`test_post_answer_empty_string_is_wrong_and_saved`） | ✅ |
| FR-08 作答记录与错题 | `services/record_service.py`、`api/records.py` | GET `/records/wrong` | answer_records | `service/test_quiz_record_service.py`（T-S09 `test_wrong_list_excludes_question_later_answered_correctly`、T-S10 `test_wrong_list_same_question_wrong_twice_appears_once_with_latest`）；`api/test_answers_api.py`（`test_wrong_records_pagination_and_bank_filter`） | ✅ |
| FR-09 异常标记 | `services/issue_service.py`、`api/issues.py` | POST/GET `/issues`、DELETE `/issues/{id}` | issue_flags | `service/test_issue_service.py`（T-S11 `test_flag_same_question_twice_creates_two_records_and_keeps_question_unchanged`、`test_delete_issue_removes_only_flag_and_keeps_question`）；`api/test_issues_api.py`（T-A07 `test_delete_issue_not_found_returns_404`、`test_list_issues_returns_paginated_desc_with_provenance`） | ✅ |

### v0.2.0 文档失败明细与订正补录

| 需求 | 接口或入口 | 回归验收 |
|---|---|---|
| FR-02、FR-04 | GET `/banks/{id}/documents`、GET `/documents/{id}/extraction-failures`、DELETE `/documents/{id}` | `api/test_document_recovery_v020.py` 中的计数、分页字段和级联删除用例 |
| FR-05、FR-06、NFR-03 | POST `/documents/{id}/extraction-failures/{failure_id}/recover` | `api/test_document_recovery_v020.py` 中的校验失败与重试用例。并发提交同一明细最多入库一题，由独立 QA 覆盖 |
| FR-03、NFR-03 | POST `/documents` | `api/test_documents_api.py::test_upload_duplicate_docx_returns_409`。另由独立 QA 覆盖相同文件并发导入，一次成功、一次返回 409，且仅落库一份 |
| FR-02、NFR-03、NFR-08 | `python -m quizforge.init_db`、GET `/health` | `api/test_document_recovery_v020.py::test_v020_legacy_migration_imports_report_rows_without_source_excerpt`，另在隔离库核对待迁移启动提示、非标准基线拒绝和健康检查版本 |

## 2. 非功能需求追踪

| 需求 | 落地方式 | 核对方式 | 状态 |
|---|---|---|---|
| NFR-01 可扩展 | 抽象点见 `02-architecture.md` 第 4 节 | `unit/test_docx_parser.py`（`test_registry_extension_via_subclass_parses_content`）；`unit/test_judge.py`（`test_register_judge_handler_extensibility_and_restore`）；`unit/test_llm_client.py`（`test_request_uses_function_calling_and_settings`） | ✅ |
| NFR-02 可维护 | 分层铁律见 `06-coding-standards.md` 第 2 节 | 代码评审清单与 `mypy quizforge/` | ✅ |
| NFR-03 可靠性 | 事务规则见 `03-data-model.md` 第 7 节 | `service/test_extraction_service.py`（T-S04 `test_zero_valid_questions_commits_failed_and_raises`、`test_llm_failure_rolls_back_document_and_upload_file`）；`service/test_question_service.py`（T-S08 `test_t_s08_invalid_edit_rejected_and_row_unchanged`）；`api/test_documents_api.py`（T-A03 `test_upload_duplicate_docx_returns_409`） | ✅ |
| NFR-04 数据安全 | `.env` + `.gitignore` + 本机监听 | 检查仓库无密钥、无 db 文件 | ✅ |
| NFR-05 性能 | 分块抽取、列表分页 | 实测 100 题、30 页以内的文档导入 ≤ 5 分钟，500 题以内的列表首屏响应 ≤ 1 秒 | ✅ |
| NFR-06 可观测 | 日志点清单 | `api/test_health_api.py`（`test_rotating_file_logger_config`）；`unit/test_llm_client.py`（`test_log_never_leaks_key_or_full_text`）；抽查 `data/logs/app.log` 的导入与 LLM 记录 | ✅ |
| NFR-07 交付质量 | `07-testing.md` 门槛 | `pytest --cov` 报告 | ✅ |
| NFR-08 可回滚 | tag + revert 规程 | 按 `08-git-workflow.md` 第 8 节演练一次 | ✅ |

## 3. 交付验收脚本（人工走查，逐条打勾）

```text
[ ] 1. 干净环境按 09-operations 启动成功，/health 返回 ok
[ ] 2. 新建题库"计算机网络"
[ ] 3. 新建同名题库 → 409
[ ] 4. 上传复习题.docx → 返回题数与失败数，列表可见题目
[ ] 5. 同一文件再次上传 → 409，题目数不变
[ ] 6. 上传 pdf → 400
[ ] 7. 刷题页按原文顺序出题，未核验题显示提示
[ ] 8. 多选题乱序作答 → 判为正确
[ ] 9. 空作答 → 判为错误，展示解析
[ ] 10. 编辑一道题答案 → 状态变 corrected，提示消失
[ ] 11. 把答案改成选项外字母 → 422，数据不变
[ ] 12. 标记一道题为异常 → 异常清单可见
[ ] 13. 取消标记 → 清单消失，题目仍在
[ ] 14. 错题列表：先错后对该题消失
[ ] 15. 删除题库 → 二次确认显示题数，删除后题目与记录均查不到
[ ] 16. pytest 全量通过，覆盖率达标
[ ] 17. git log 中每个提交符合规范且引用需求编号
```

## 4. 变更时的维护要求

1. 新增需求 → 先分配编号（FR-10…），加入 `01-requirements.md` 与本文档。
2. 需求实现完成 → 更新本文件状态列为 ✅，并在"主要测试"列补齐实际用例名。
3. 需求取消 → 保留行，状态改为 `➖`，在 `10-roadmap.md` 记录原因。
