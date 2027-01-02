### 📝 QuizForge（题炼）

- 🎯 个人自用的 Word 题库结构化处理与交互式刷题系统，形成「导入 → 刷题 → 订正」完整闭环。
- 📄 将教师下发的 `.docx` 题库抽取为结构化题库，支持作答判题、查看解析、标记异常与人工订正。
- 🛠️ 按生产级工程标准交付，以 `AGENTS.md` 与 `docs/00`–`11` 文档体系作为唯一事实源。

[![Version](https://img.shields.io/badge/Version-v0.3.0-1a7f37?style=flat-square)](./CHANGELOG.md)
[![GitHub](https://img.shields.io/badge/GitHub-kaveniq%2FQuizForge-24292f?style=flat-square&logo=github&logoColor=white)](https://github.com/kaveniq/QuizForge)
[![Docs](https://img.shields.io/badge/Docs-00--11_Specs-0969da?style=flat-square)](./docs/00-charter.md)
[![Changelog](https://img.shields.io/badge/Changelog-v0.2.0-0969da?style=flat-square)](./CHANGELOG.md)

---

### 🚀 核心功能与版本亮点

v0.3.0 增加填空、名词解释与简答。刷题页按题型筛选并显示数量。填空逐空判题，主观题支持 AI 判题及降级自评，新增题型可以改判和撤销。文档失败明细支持重新识别有原文的单条记录或整份文档。

| 模块 | 能力概述与当前状态 | 核心技术 |
| :--- | :--- | :--- |
| [**📚 题库与导入**](./docs/04-question-schema.md) | 按课程管理单层题库。上传 `.docx` 后分块抽取六种题型，使用文件哈希检查重复导入。 | `python-docx` `OpenAI SDK` |
| [**🧩 失败明细与补录 *(v0.2.0)***](./CHANGELOG.md) | 展开题库查看导入时间与计数；点击文档名对照原文与识别字段人工订正并单条补录，追加至文档刷题顺序末尾。 | `Alembic` `SQLite` |
| [**✍️ 交互刷题与订正**](./docs/05-api-contract.md) | 按原文档顺序出题并本地归一化判题，展示参考答案与解析；提供错题列表、异常标记清单与人工编辑订正。 | `FastAPI` `Vue 3` |

---

### ⚡ 技术栈

- **🤖 文档解析与 LLM** —
  ![python-docx](https://img.shields.io/badge/python--docx-1.1+-24292f?style=flat-square)
  ![OpenAI Compatible](https://img.shields.io/badge/OpenAI_Compatible-DeepSeek-24292f?style=flat-square)
  ![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?style=flat-square&logo=pydantic&logoColor=white)
- **⚙️ 后端与持久化** —
  ![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=flat-square&logo=python&logoColor=white)
  ![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi&logoColor=white)
  ![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-D71F00?style=flat-square&logo=sqlalchemy&logoColor=white)
  ![Alembic](https://img.shields.io/badge/Alembic-1.16+-24292f?style=flat-square)
  ![SQLite](https://img.shields.io/badge/SQLite-3.35+-003B57?style=flat-square&logo=sqlite&logoColor=white)
- **🌐 前端与工程化** —
  ![Vue.js](https://img.shields.io/badge/Vue.js-3.5+-4FC08D?style=flat-square&logo=vuedotjs&logoColor=white)
  ![Vite](https://img.shields.io/badge/Vite-6.0+-646CFF?style=flat-square&logo=vite&logoColor=white)
  ![pytest](https://img.shields.io/badge/pytest-8.3+-0A9EDC?style=flat-square&logo=pytest&logoColor=white)
  ![mypy](https://img.shields.io/badge/mypy-1.15+-2A6DB2?style=flat-square)

---

### 💻 本地运行

Windows 完成后端初始配置和显式建库后，双击仓库根目录的 `start.bat` 即可启动。脚本按需安装前端依赖并构建，健康检查通过后打开浏览器。首次可在 PowerShell 中按顺序执行：

```powershell
Set-Location backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.venv\Scripts\python.exe -m quizforge.init_db
Set-Location ..
.\start.bat
```

升级现有库前请先按下节备份。日常启动会检查库结构，旧库需要手动迁移。开发模式运行 `start.bat --dev` 或 `.\start.ps1 -Dev`。用 Ctrl+C 或关闭启动窗口结束服务。

在 `backend/.env` 中可设置 `SUBJECTIVE_JUDGE_MODE=ai` 或 `self_eval`。新增的启动配置包括 `FRONTEND_DIST_DIR`（默认 `frontend/dist`）、`APP_HOST`（默认 `127.0.0.1`）、`APP_PORT`（默认 `8000`）和 `STARTUP_TIMEOUT_SECONDS`（默认 30 秒）。

#### 1. 环境准备

- Python `3.11+`、Node.js `20 LTS+`、SQLite `3.35+`（随 Python 提供）
- DeepSeek 或任意 OpenAI 兼容协议的 `LLM_API_KEY`

#### 2. 初始化与启动后端

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env               # 在 .env 中填入 LLM_API_KEY
python -m quizforge.init_db        # 建表（或升级迁移）并校验外键约束
uvicorn quizforge.main:app --reload --port 8000
```

#### 3. 启动前端

```bash
cd frontend
npm install
npm run dev
```

启动后访问 `http://localhost:5173`，健康检查端点 `GET http://localhost:8000/health` 返回 `{"status":"ok"}`。更多配置与运维细节见 [09-operations.md](./docs/09-operations.md)。

---

### 🔄 版本升级

#### 升级到 v0.3.0

支持从标准 v0.1.0 或 v0.2.0 数据库原地升级。停止服务并备份数据库、上传文件及配置，确认数据库位置后在 `backend` 中用原虚拟环境执行 `python -m quizforge.init_db`。Alembic `003` 保留原题、作答和失败摘要。没有留存原文的旧失败明细可以手动订正。启动脚本不会自动迁移。

#### 从 v0.1.0 升级到 v0.2.0

v0.2.0 新增查看文档失败明细与单条订正补录：展开题库后点击文档名称，即可查看导入时间、计数及各条明细。升级旧库请按以下步骤操作：

1. 停止 QuizForge 后端。确认 `backend/.env` 中的 `DATA_DIR` 和 `DATABASE_URL` 指向旧数据，默认路径为 `backend/data/quizforge.db`。
2. 在升级前备份数据库、上传目录及本地配置。使用 Python 自带的 SQLite 备份功能（示例使用默认路径和尚未使用的备份文件名），并将 `data/uploads/` 与 `.env` 复制到安全位置；自定义路径时请替换命令中的源路径：

   ```sh
   cd backend
   python -c "import sqlite3; src = sqlite3.connect('file:data/quizforge.db?mode=ro', uri=True); dst = sqlite3.connect('quizforge-v010-before-upgrade.db'); src.backup(dst); dst.close(); src.close()"
   ```

3. 切换到 v0.2.0 后，在原后端虚拟环境中安装更新的依赖，并在 `backend` 目录执行初始化命令（使用 Alembic 升级现有库，或在空路径初始化新库）：

   ```sh
   python -m pip install -r requirements.txt
   python -m quizforge.init_db
   ```

4. 重启应用。展开题库，核对已有文档、题数及作答记录；旧失败摘要可在明细页查看并人工补录，未保存明细的历史失败保留原计数。

> **迁移与回滚说明**
> - 后端启动时仅检查数据库。若提示需要迁移，请停止服务，按本节步骤备份并在 `backend` 运行 `python -m quizforge.init_db`，然后重启。
> - 对尚未登记迁移版本的现有库，初始化只接受匹配 v0.1.0 基线且外键检查通过的结构；遇到非标准结构或外键错误时会中止，不写入迁移标记，请核对数据库配置与备份版本。
> - 回滚需要停服，在保留升级后数据副本的前提下切回 v0.1.0 并恢复升级前的数据库、上传目录及配置；备份恢复会丢弃升级后新增的补录与作答。

---

### 📚 文档索引与阅读顺序

| 文档 | 内容 |
| :--- | :--- |
| [AGENTS.md](./AGENTS.md) | 执行手册：必读顺序、任务流程、禁止事项、交付格式 |
| [docs/00-charter.md](./docs/00-charter.md) | 项目宪章：目标、成功标准、MVP 范围、非目标 |
| [docs/01-requirements.md](./docs/01-requirements.md) | 需求规格与验收标准（FR/NFR） |
| [docs/02-architecture.md](./docs/02-architecture.md) | 系统架构、依赖方向、扩展点、ADR |
| [docs/03-data-model.md](./docs/03-data-model.md) | 数据模型与字段字典、事务与迁移规则 |
| [docs/04-question-schema.md](./docs/04-question-schema.md) | 题库数据契约、校验规则、归一化与判题规则 |
| [docs/05-api-contract.md](./docs/05-api-contract.md) | 接口契约与错误码表 |
| [docs/06-coding-standards.md](./docs/06-coding-standards.md) | 编码与工程规范、依赖清单 |
| [docs/07-testing.md](./docs/07-testing.md) | 测试策略、必测用例清单 |
| [docs/08-git-workflow.md](./docs/08-git-workflow.md) | 分支、提交、版本、回滚规程 |
| [docs/09-operations.md](./docs/09-operations.md) | 配置变量、启动、日志、备份恢复 |
| [docs/10-roadmap.md](./docs/10-roadmap.md) | 版本路线与变更流程 |
| [docs/11-traceability.md](./docs/11-traceability.md) | 需求追踪矩阵与验收脚本 |

**实现者阅读顺序**：`AGENTS.md` → `docs/00-charter.md` → `docs/01-requirements.md` → 按任务选读 `02`–`05` → 实现前读 `06`、`07`；提交前读 `08`；运行部署读 `09`。

---

<sub>✨ QuizForge v0.3.0 · ⚡ 文档即契约，模板排版参考自 kaveniq/kaveniq</sub>
