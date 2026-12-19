# 07 · 测试策略与用例清单

## 1. 目标与门槛（硬性）

| 项 | 门槛 |
|---|---|
| 全量测试 | `pytest` 0 失败、0 错误，才允许合并 `main` |
| 覆盖率 | `quizforge/domain/` 与 `quizforge/services/` 行覆盖率 ≥ 80% |
| 判题模块 | `domain/judge.py` 分支覆盖率 100%（本文件第 3 节用例必须全部存在） |
| 每个 FR | 至少 1 条自动化用例，且在 `11-traceability.md` 中建立映射 |
| 网络隔离 | 测试中禁止真实调用 LLM，必须使用置换（stub/fake） |

## 2. 测试分层与目录

```text
backend/tests/
├── conftest.py            # 临时 SQLite、Session、TestClient、LLM stub
├── unit/
│   ├── test_judge.py      # 归一化 + 判题
│   ├── test_validators.py # V1–V8
│   └── test_chunker.py    # 切块与跨块重叠
├── service/
│   ├── test_bank_service.py
│   ├── test_extraction_service.py
│   ├── test_question_service.py
│   └── test_issue_service.py
└── api/
    ├── test_banks_api.py
    ├── test_documents_api.py
    ├── test_questions_api.py
    └── test_answers_api.py
```

- 单元测试：只测纯函数，不碰数据库。
- 服务测试：用临时 SQLite（`tmp_path` 下建库），每个测试独立建表、结束销毁。
- 接口测试：`TestClient` 覆盖正常分支 + 至少 1 条错误分支。

## 3. 必测用例清单（不可省略）

### 3.1 判题（`domain/judge.py`）

| 编号 | 用例 | 期望 |
|---|---|---|
| T-J01 | 单选正确答案 | correct |
| T-J02 | 单选错误答案 | wrong |
| T-J03 | 多选顺序不同（`A,C` vs `C,A`） | correct |
| T-J04 | 多选少选（`A,C` vs `A`） | wrong |
| T-J05 | 多选多选（`A,C` vs `A,C,D`） | wrong |
| T-J06 | 多选重复提交（`A,A,C`） | correct（去重后相等） |
| T-J07 | 多选分隔符混用（`A；C`、`A、C`、`A/C`） | 均 correct |
| T-J08 | 全角字母（`Ａ,Ｃ`） | correct |
| T-J09 | 判断题 `true` / `对` / `√` / `T` | 均 correct |
| T-J10 | 判断题 `false` / `错` / `×` / `F` | 均 correct |
| T-J11 | 空答案提交 | wrong，不抛异常 |
| T-J12 | 标准答案为空串 | wrong，`answer_missing=true` |
| T-J13 | 含非法字符（`??`） | wrong，不抛异常 |
| T-J14 | 前后空白与全角空格 | 归一化后 correct |

### 3.2 校验（`domain/validators.py`）

| 编号 | 用例 | 期望 |
|---|---|---|
| T-V01 | 合法单选题 | 通过 |
| T-V02 | 缺失 stem | 违规 V2 |
| T-V03 | 单选答案不在选项内 | 违规 V4 |
| T-V04 | 多选答案只有 1 个 key | 违规 V5 |
| T-V05 | 选项 key 重复 | 违规 V3 |
| T-V06 | 判断题带 options | 违规 V6 |
| T-V07 | 判断题答案 `"是"` | 违规 V6 |
| T-V08 | 题干以 `"A."` 开头 | 违规 V8 |
| T-V09 | 答案为空串 | 通过，但要求 `review_status=unverified` |

### 3.3 切块（`ingestion/chunker.py`）

| 编号 | 用例 | 期望 |
|---|---|---|
| T-C01 | 文本短于上限 | 单块返回 |
| T-C02 | 在题号边界切分 | 切点落在题号前 |
| T-C03 | 无题号边界 | 按段落边界切，不切破段落 |
| T-C04 | 相邻块重叠长度 | 等于配置的 overlap |

### 3.4 服务层

| 编号 | 用例 | 期望 |
|---|---|---|
| T-S01 | 新建重名题库 | 抛 `DUPLICATE_BANK_NAME` |
| T-S02 | 删除题库 | 级联删除文档/题目/记录/标记，统计数正确 |
| T-S03 | 重复文件导入 | 抛 `DUPLICATE_DOCUMENT`，题目数不变 |
| T-S04 | 抽取全失败 | 文档状态 `failed`，题目 0 条，记录保留 |
| T-S05 | 抽取部分失败 | 文档状态 `partial`，成功题入库，`report` 有明细 |
| T-S06 | 抽取成功 | 文档状态 `success`，`order_index` 连续从 1 开始 |
| T-S07 | 人工编辑合法 | 状态置 `corrected`（若 `answer` 非空），`updated_at` 变化 |
| T-S08 | 人工编辑非法 | 抛 `QUESTION_VALIDATION_FAILED`，数据不变 |
| T-S09 | 错题列表（先错后对） | 不出现该题 |
| T-S10 | 错题列表（连错两次） | 只出现一次 |
| T-S11 | 标记两次 | 生成两条记录 |

### 3.5 接口层

| 编号 | 用例 | 期望 |
|---|---|---|
| T-A01 | 上传 pdf | 400 `INVALID_FILE_TYPE` |
| T-A02 | 上传超限文件 | 400 `FILE_TOO_LARGE` |
| T-A03 | 上传重复文件 | 409 `DUPLICATE_DOCUMENT` |
| T-A04 | 上传不存在题库 | 404 `BANK_NOT_FOUND` |
| T-A05 | 提交答案 | 200，含 `is_correct`、`analysis` |
| T-A06 | 查询不存在题目 | 404 `QUESTION_NOT_FOUND` |
| T-A07 | 删除不存在标记 | 404 `ISSUE_NOT_FOUND` |

## 4. LLM 置换规范

1. `conftest.py` 提供 `fake_llm_client` fixture，返回**固定的抽取结果**（含 1 条正常题、1 条缺答案题、1 条简答题跳过）。
2. 测试中 `ExtractionService` 必须注入 fake 客户端，禁止真实网络调用。
3. 需要验证"重试逻辑"时，fake 支持按调用次数返回不同结果（第一次非法 JSON、第二次合法）。
4. 需要验证"超时/上游错误"时，fake 抛出对应异常，断言映射到 `LLM_TIMEOUT` / `LLM_UPSTREAM_ERROR`。

## 5. 测试数据规范

1. docx 测试样本放 `tests/fixtures/`，按用途命名：`simple_10_single.docx`、`mixed_types.docx`、`duplicate_questions.docx`。
2. 样本文件必须提交到仓库（体积小，≤ 100 KB），保证测试可复现。
3. 禁止在测试中使用真实用户题库文件。
4. 每个测试必须独立：不得依赖执行顺序，不得依赖上一次测试写入的数据。

## 6. 执行约定

```bash
cd backend
pytest                        # 全量
pytest --cov=quizforge --cov-report=term-missing tests/
pytest tests/unit/test_judge.py -q
```

- 新增业务逻辑 → 必须新增用例。
- 修改已有逻辑 → 必须更新受影响用例。
- 修复 bug → 必须新增一条能复现该 bug 的回归用例，且该用例在修复前应当失败（在 PR 描述中说明）。
- 提交前必须本地跑通全量测试；任何 skip / xfail 必须在 commit message 中说明原因并登记到 `10-roadmap.md`。
