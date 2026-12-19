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

v0.1.0（MVP）：题库管理、docx 导入、LLM 抽题、刷题判题、人工订正、错题与异常标记。

## 阅读顺序（供实现者）

1. `AGENTS.md`
2. `docs/00-charter.md` → `docs/01-requirements.md`
3. 按任务选读 `02`–`05`
4. 实现前读 `06`、`07`；提交前读 `08`；运行部署读 `09`

## 状态

文档已定稿，代码待实现。需求进度见 `docs/11-traceability.md`。
