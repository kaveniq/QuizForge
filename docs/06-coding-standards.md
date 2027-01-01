# 06 · 编码与工程规范

## 1. 目录结构（强制）

```text
quizforge/
├── backend/
│   ├── quizforge/
│   │   ├── __init__.py
│   │   ├── main.py               # FastAPI 实例、中间件、异常处理、路由注册
│   │   ├── init_db.py            # 显式数据库初始化与 Alembic 升级入口
│   │   ├── config.py             # 配置读取（pydantic-settings）
│   │   ├── errors.py             # 错误码枚举、业务异常类
│   │   ├── domain/
│   │   │   ├── enums.py          # QuestionType, ReviewStatus, DocumentStatus
│   │   │   ├── schemas.py        # 请求/响应 Pydantic 模型
│   │   │   ├── judge.py          # 归一化 + 判题（纯函数）
│   │   │   └── validators.py     # V1–V8 校验（纯函数）
│   │   ├── ingestion/
│   │   │   ├── base_parser.py    # 抽象解析器
│   │   │   ├── docx_parser.py    # docx → 文本
│   │   │   ├── chunker.py        # 文本切块（纯函数）
│   │   │   └── llm_client.py     # OpenAI 兼容客户端 + 工具调用
│   │   ├── persistence/
│   │   │   ├── database.py       # engine / SessionLocal / Base
│   │   │   ├── models.py         # ORM 模型
│   │   │   ├── repositories.py   # 题库、文档、题目和抽取失败明细的数据访问
│   │   │   └── migrations/       # Alembic 环境与 versions/ 迁移脚本
│   │   ├── services/
│   │   │   ├── bank_service.py
│   │   │   ├── extraction_service.py
│   │   │   ├── question_service.py
│   │   │   ├── quiz_service.py
│   │   │   ├── issue_service.py
│   │   │   └── record_service.py
│   │   └── api/
│   │       ├── deps.py           # get_db、依赖注入
│   │       ├── banks.py
│   │       ├── documents.py
│   │       ├── questions.py
│   │       ├── answers.py
│   │       ├── records.py        # GET /api/v1/records/wrong
│   │       └── issues.py
│   ├── tests/
│   ├── data/                     # 运行期数据，不入版本库
│   ├── .env.example
│   ├── pyproject.toml
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/client.js
│   │   ├── views/                # BankView, DocumentView, QuizView, IssueView, WrongView
│   │   └── components/           # QuestionCard, QuestionEditor 和各题型组件
│   └── package.json
├── docs/
├── AGENTS.md
├── CHANGELOG.md
└── README.md
```

**命名约定**：模块 `snake_case`，类 `PascalCase`，函数与变量 `snake_case`，常量 `UPPER_SNAKE`，Vue 组件 `PascalCase.vue`，路由文件用复数名词。

## 2. 分层铁律

1. 路由层（`api/`）只做三件事：绑定参数、调用 service、返回模型。**禁止** if/else 业务分支、禁止 SQL、禁止调 LLM。
2. service 层负责编排与事务边界，方法名用动词短语（`create_bank`、`import_document`、`judge_answer`）。
3. 纯逻辑（归一化、判题、校验、切块）必须是**无副作用纯函数**，放在 `domain/` 或 `ingestion/chunker.py`，便于单测。
4. 数据访问只能通过 `repositories.py`；service 不得直接 `session.query(...)` 以外的散装 SQL。
5. 依赖方向见 `02-architecture.md` 第 2 节，违反即为缺陷。

## 3. 类型与校验

1. 所有公开函数必须带完整类型注解（参数 + 返回），`mypy` 在 `quizforge/` 目录下无 error（允许 `warn_return_any`）。
2. 所有跨层数据用 Pydantic 模型传递，禁止在层间传裸 dict。
3. 所有外部输入（HTTP 请求体、文件、模型输出）必须校验后才能进入业务逻辑。
4. 枚举一律用 `str, Enum` 定义在 `domain/enums.py`，禁止散落字符串字面量。

## 4. 错误与日志

1. 业务异常统一继承 `QuizForgeError(code, message, detail)`，由全局处理器转成 `05-api-contract.md` 的错误结构。
2. 禁止在 service 层抛 `HTTPException`；HTTP 语义只在 `api/` 层体现。
3. 日志统一 `logging.getLogger(__name__)`，禁止 `print`。
4. 必须记录的日志点：
   - 文档导入开始/结束（文件名、哈希、题数、失败数、耗时）
   - LLM 每次调用（模型、输入字符数、输出 token、耗时、是否重试）
   - 校验失败明细（题目序号、违规规则号）
   - 全局异常（错误码 + 堆栈，仅写日志不返前端）
5. 日志中不得出现 API Key、完整题干正文（只留前 50 字）。

## 5. 配置管理

1. 全部配置经 `config.py` 的 `Settings` 读取，禁止在代码中出现硬编码的路径、模型名、超时值。
2. 配置项必须与 `09-operations.md` 第 2 节的变量表一一对应；新增配置先改文档。
3. `.env` 不入版本库；`.env.example` 必须保持与变量表同步。

## 6. 依赖管理

1. 依赖版本在 `requirements.txt` 中**固定次版本号**（如 `fastapi==0.115.*`），禁止不写版本。
2. 新增依赖必须同时更新 `requirements.txt` 与本文档第 9 节清单，并在 commit message 中说明理由。
3. 禁止引入重量级框架（LangChain、LlamaIndex、Celery 等）——MVP 用标准库 + 已列依赖即可实现。

## 7. 数据库操作

1. 每个 service 方法是一个事务边界；异常必须 `rollback`。
2. 批量插入用 `add_all` + 单次 `commit`，禁止循环内逐条 commit。
3. 查询必须显式排序（`order_by`），禁止依赖数据库默认顺序。
4. 删除操作只允许出现在 Repository 层方法中。
5. SQLite 连接必须开启 `PRAGMA foreign_keys=ON`。

## 8. 前端规范

1. 所有接口调用集中在 `src/api/client.js`，组件内不写 `fetch` 细节。
2. 题型渲染必须组件化：新增题型只加组件 + 在 `QuestionCard` 中注册，不改宿主逻辑。
3. 必须处理三态：加载中、空数据、请求失败（有可读提示）。
4. 危险操作（删除题库）必须有二次确认，确认文案包含将删除的题目数量。

## 9. 已批准依赖清单

| 依赖 | 用途 | 说明 |
|---|---|---|
| fastapi / uvicorn | Web 框架与服务器 | |
| pydantic / pydantic-settings | 校验与配置 | v2 |
| sqlalchemy | ORM | 2.x |
| alembic | 数据库迁移 | v0.2.0 起使用，1.16.x |
| python-docx | docx 解析 | |
| openai | LLM 客户端（OpenAI 兼容） | 仅用于兼容协议 |
| python-multipart | 文件上传 | |
| pytest / pytest-cov / httpx | 测试 | 开发/测试依赖 |
| mypy | 静态类型检查 | 开发/测试依赖 |

## 10. 代码评审自查清单（提交前自检）

- [ ] 依赖方向没有反向引用
- [ ] 路由层无业务逻辑
- [ ] 新增/修改逻辑有对应测试且 `pytest` 全绿
- [ ] 无 `print`、无裸 `except`、无硬编码配置
- [ ] 无密钥、无本地绝对路径进入代码
- [ ] 公开函数有类型注解
- [ ] 新增字段/接口已同步文档
