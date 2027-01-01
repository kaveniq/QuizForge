# QuizForge（题炼）

个人自用的题库处理与刷题系统：把教师下发的 Word 题库文档转换成可交互的刷题页面，支持作答判题、查看解析、标记异常、人工订正。

按生产级工程标准交付，包含需求规格、架构设计、数据模型、接口契约、编码规范、测试规范与版本管理约定。

## 文档索引

| 文档 | 内容 |
|---|---|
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

## 当前版本

v0.2.0 支持查看文档失败明细和单条订正补录。展开题库后点击文档名称，即可查看导入时间、计数及各条明细。

## 从 v0.1.0 升级到 v0.2.0

1. 停止 QuizForge 后端。确认 `backend/.env` 中的 `DATA_DIR` 和 `DATABASE_URL` 指向旧数据，默认路径是在 `backend` 目录下的 `data/quizforge.db`。
2. 在升级前备份数据库、上传目录及本地配置。使用 Python 自带的 SQLite 备份功能（示例使用默认路径和一个尚未使用的备份文件名），并将 `data/uploads/` 与 `.env` 复制到安全位置。数据库使用自定义路径时替换命令中的源路径。

   ```sh
   cd backend
   python -c "import sqlite3; src = sqlite3.connect('file:data/quizforge.db?mode=ro', uri=True); dst = sqlite3.connect('quizforge-v010-before-upgrade.db'); src.backup(dst); dst.close(); src.close()"
   ```

3. 切换到 v0.2.0 后，在原后端虚拟环境中安装更新的依赖，从 `backend` 执行初始化命令。命令会用 Alembic 升级现有库，或在空路径初始化新库。

   ```sh
   python -m pip install -r requirements.txt
   python -m quizforge.init_db
   ```

4. 重启应用。展开题库，核对已有文档、题数及作答记录。旧失败摘要可在明细页查看并人工补录，未保存明细的历史失败保留原计数。

后端启动时仅检查数据库。若提示需要迁移，停止服务，按本节备份并在 `backend` 运行 `python -m quizforge.init_db`，然后重启。

对尚未登记迁移版本的现有库，初始化只接受匹配 v0.1.0 基线且外键检查通过的结构。遇到非标准结构或外键错误时会中止，不写入迁移标记。请核对数据库配置和备份版本。

回滚需要停服，在保留升级后数据副本的前提下，切回 v0.1.0 并恢复升级前的数据库、上传目录及配置。备份恢复会丢弃升级后新增的补录与作答。

## 阅读顺序（供实现者）

1. `AGENTS.md`
2. `docs/00-charter.md` → `docs/01-requirements.md`
3. 按任务选读 `02`–`05`
4. 实现前读 `06`、`07`；提交前读 `08`；运行部署读 `09`
