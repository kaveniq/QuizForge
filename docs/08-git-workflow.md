# 08 · Git 工作流与版本管理

## 1. 仓库与初始约定

- 仓库名：`quizforge`
- 主分支：`main`（唯一长期分支）
- 初始提交后打 tag `v0.1.0-alpha`，MVP 交付时打 `v0.1.0`
- `.gitignore` 必须包含：`.env`、`data/`、`__pycache__/`、`.venv/`、`node_modules/`、`dist/`、`*.db`、`*.log`、`.pytest_cache/`

## 2. 分支策略

| 分支 | 用途 | 生命周期 |
|---|---|---|
| `main` | 可交付状态，始终满足：可启动 + 测试全绿 | 长期 |
| `feature/<简述>` | 新功能，例 `feature/bank-crud`、`feature/docx-import` | 合并后删除 |
| `fix/<简述>` | 缺陷修复，例 `fix/multi-choice-judge` | 合并后删除 |
| `docs/<简述>` | 纯文档修订 | 合并后删除 |

规则：
1. `main` 不允许直接提交，所有改动经分支合并。
2. 分支命名小写 + 连字符，不含中文与空格。
3. 一个分支只做一件事；跨需求请拆分支。

## 3. 提交信息规范（Conventional Commits）

格式：

```text
<type>(<scope>): <subject>

[body：为什么改，而非改了什么]
[footer：引用需求编号，如 Refs: FR-04]
```

`type` 取值（仅这 7 种）：`feat`、`fix`、`docs`、`refactor`、`test`、`chore`、`perf`

`scope` 取值（与模块对应）：`bank`、`document`、`extraction`、`question`、`quiz`、`issue`、`record`、`api`、`web`、`infra`、`docs`

`subject` 要求：
- 中文，动词开头，不超过 50 字，结尾不加句号
- 说明"做了什么"，不写"修改了一下""优化代码"

正例：

```text
feat(extraction): 实现docx分块抽取与逐题校验入库
fix(quiz): 修正多选题答案顺序敏感导致误判
test(quiz): 补充多选题分隔符混用用例
docs(api): 补充重复导入错误码与响应示例
refactor(bank): 将删除逻辑收敛到Repository层
chore(infra): 固定依赖版本并补充env模板
```

反例（禁止）：`update`、`fix bug`、`修改`、`提交`、一次提交包含 3 个不相关改动。

## 4. 提交粒度

1. **一个提交只做一件事**：能独立回滚，且回滚后系统仍可运行。
2. 必须拆分的场景：同时改了实现与文档；同时修了 2 个不同 bug；同时加功能与改依赖。
3. 允许合并的场景：功能 + 其对应测试 + 其文档更新（属于同一变更的最小闭环）。

## 5. 每次提交前检查清单

- [ ] `pytest` 全量通过
- [ ] 新增/修改逻辑有对应测试
- [ ] 无 `.env`、无数据库文件、无上传文件、无密钥
- [ ] 无调试残留（`print`、注释掉的代码、`TODO` 需在正文说明）
- [ ] commit message 符合规范且引用了需求编号
- [ ] 涉及契约变更时，文档已在同一提交或前置提交中更新

## 6. 合并流程

1. 从 `main` 切出分支。
2. 分多次语义化提交。
3. 自检清单全过。
4. 合并到 `main`（个人项目允许 `--no-ff` 保留分支痕迹）。
5. 合并后删除分支。
6. 若合并后发现问题：优先 `git revert <commit>`（保留历史），禁止对已推送提交做 `reset --hard`。

## 7. 版本号与发布

采用语义化版本 `MAJOR.MINOR.PATCH`：

| 变更性质 | 版本动作 | 示例 |
|---|---|---|
| 不兼容的接口/数据模型变更 | MAJOR | `v1.0.0` |
| 新增功能，向后兼容 | MINOR | `v0.2.0` |
| 缺陷修复 | PATCH | `v0.1.1` |

发布流程：
1. 更新 `CHANGELOG.md`（新增/变更/修复/已知问题）
2. `main` 上打 tag：`git tag -a v0.1.0 -m "MVP: 题库管理 + docx导入 + 刷题判题"`
3. 推送 tag
4. 检查项：从干净环境按 `09-operations.md` 走一遍启动与验收流程

## 8. 回滚规程

| 场景 | 做法 |
|---|---|
| 单个提交引入问题 | `git revert <sha>`，生成反向提交 |
| 整个版本回退 | 切回上一个 tag：`git checkout v0.1.0`，按运维文档重建环境 |
| 数据库结构变更后回退 | 必须先恢复 `data/backups/` 中的库备份，再切 tag；禁止只切代码不恢复数据 |

## 9. 变更记录要求

`CHANGELOG.md` 结构：

```markdown
## [v0.1.0] - 2026-12-XX
### 新增
- 题库单层管理（FR-01）
### 变更
### 修复
### 已知问题
- 跨块题目可能切分错误，少量题目需人工订正（见 ADR-007）
```
