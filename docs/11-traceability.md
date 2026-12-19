# 11 · 需求追踪矩阵

用途：
1. 交付前核对——每条需求是否有实现、有接口、有测试。
2. 给执行 Agent 定位——接到需求编号后，直接查这里找到涉及模块与文件位置。

标记说明：`✅` 已完成 ｜ `⬜` 未开始 ｜ `➖` 不适用

## 1. 功能需求追踪

| 需求 | 模块 | 接口 | 数据表 | 主要测试 | 状态 |
|---|---|---|---|---|---|
| FR-01 题库管理 | `services/bank_service.py`、`api/banks.py` | GET/POST `/banks`、PATCH/DELETE `/banks/{id}` | banks | `service/test_bank_service.py`（T-S01、T-S02）、`api/test_banks_api.py` | ⬜ |
| FR-02 文档导入 | `services/extraction_service.py`、`api/documents.py`、`ingestion/*` | POST `/documents`、GET `/banks/{id}/documents`、DELETE `/documents/{id}` | documents、questions | `service/test_extraction_service.py`（T-S04~S06）、`api/test_documents_api.py`（T-A01、T-A02、T-A04） | ⬜ |
| FR-03 重复导入拦截 | `services/extraction_service.py`、`persistence/repositories.py` | POST `/documents` → 409 | documents.file_hash | T-S03、T-A03 | ⬜ |
| FR-04 题目抽取 | `ingestion/llm_client.py`、`ingestion/chunker.py`、`domain/validators.py`、`services/extraction_service.py` | POST `/documents` | questions | `unit/test_validators.py`（T-V01~V09）、`unit/test_chunker.py`（T-C01~C04）、T-S04~S06 | ⬜ |
| FR-05 题号与顺序 | `services/extraction_service.py`、`api/questions.py` | GET `/questions`（排序） | questions.order_index / question_no | T-S06 | ⬜ |
| FR-06 题目浏览与订正 | `services/question_service.py`、`api/questions.py` | GET `/questions`、GET/PATCH `/questions/{id}` | questions | T-S07、T-S08、T-A06 | ⬜ |
| FR-07 刷题与判题 | `domain/judge.py`、`services/quiz_service.py`、`api/answers.py` | POST `/answers` | answer_records | `unit/test_judge.py`（T-J01~J14）、T-A05 | ⬜ |
| FR-08 作答记录与错题 | `services/record_service.py`、`api/records.py` | GET `/records/wrong` | answer_records | T-S09、T-S10 | ⬜ |
| FR-09 异常标记 | `services/issue_service.py`、`api/issues.py` | POST/GET `/issues`、DELETE `/issues/{id}` | issue_flags | T-S11、T-A07 | ⬜ |

## 2. 非功能需求追踪

| 需求 | 落地方式 | 核对方式 | 状态 |
|---|---|---|---|
| NFR-01 可扩展 | 抽象点见 `02-architecture.md` 第 4 节 | 新增题型/AI 初审时是否改动调用方代码 | ⬜ |
| NFR-02 可维护 | 分层铁律见 `06-coding-standards.md` 第 2 节 | 代码评审清单 | ⬜ |
| NFR-03 可靠性 | 事务规则见 `03-data-model.md` 第 7 节 | T-S04、T-S08、T-A03 | ⬜ |
| NFR-04 数据安全 | `.env` + `.gitignore` + 本机监听 | 检查仓库无密钥、无 db 文件 | ⬜ |
| NFR-05 性能 | 分块抽取、列表分页 | 实测：100 题文档导入耗时、500 题列表响应 | ⬜ |
| NFR-06 可观测 | 日志点清单 | 抽查 `data/logs/app.log` 是否含导入与 LLM 记录 | ⬜ |
| NFR-07 交付质量 | `07-testing.md` 门槛 | `pytest --cov` 报告 | ⬜ |
| NFR-08 可回滚 | tag + revert 规程 | 按 `08-git-workflow.md` 第 8 节演练一次 | ⬜ |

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
