# 09 · 运行、配置与运维

## 1. 环境要求

| 组件 | 版本 | 用途 |
|---|---|---|
| Python | 3.11+ | 后端 |
| Node.js | 20 LTS+ | 前端构建 |
| SQLite | 3.35+（随 Python 提供） | 存储 |
| LLM API Key | DeepSeek（或任意 OpenAI 兼容服务） | 题目抽取 |

## 2. 配置变量表（`.env`）

变量与 `config.py` 字段一一对应，新增变量必须先改本文档。

| 变量 | 必填 | 默认值 | 说明 |
|---|---|---|---|
| `LLM_BASE_URL` | 是 | `https://api.deepseek.com` | OpenAI 兼容端点 |
| `LLM_API_KEY` | 是 | 无 | 密钥，禁止写入代码与仓库 |
| `LLM_MODEL` | 是 | `deepseek-chat` | 模型名 |
| `LLM_TIMEOUT_SECONDS` | 否 | `120` | 单次调用超时 |
| `LLM_MAX_RETRIES` | 否 | `1` | 结构校验失败后的重试次数 |
| `LLM_TEMPERATURE` | 否 | `0.1` | 抽取温度，不得高于 0.3 |
| `EXTRACT_CHUNK_CHARS` | 否 | `6000` | 单块字符上限 |
| `EXTRACT_CHUNK_OVERLAP` | 否 | `200` | 相邻块重叠字符数（兼容保留；流水线按题原子切块零重叠） |
| `PIPELINE_STRIP_HEADERS_FOOTERS` | 否 | `true` | 是否剔除高频重复页眉/页脚/水印与孤立页码行 |
| `PIPELINE_STITCH_BROKEN_LINES` | 否 | `true` | 是否智能缝合 PDF 转 Word 断行与选项/单词劈断 |
| `PIPELINE_MERGE_DETACHED_ANSWERS` | 否 | `true` | 是否自动识别并对齐文末/章节末集中参考答案区 |
| `PIPELINE_HEADER_FOOTER_MIN_REPEAT` | 否 | `3` | 判定页眉/页脚/水印的最少重复行次数（至少 2） |
| `EXTRACTION_MODEL` | 否 | 空 | 提取专用模型，空值沿用 LLM_MODEL |
| `EXTRACTION_MAX_CONCURRENCY` | 否 | 4 | 本实例同时进行的模型提取调用上限，至少 1 |
| `EXTRACTION_RULE_FIRST` | 否 | true | 优先规则提取 |
| `EXTRACTION_LLM_MAX_RETRIES` | 否 | 2 | 429、超时、瞬时上游错误的额外退避重试次数，至少 0 |
| `DATABASE_URL` | 否 | `sqlite:///./data/quizforge.db` | 数据库连接 |
| `DB_BUSY_TIMEOUT_MS` | 否 | `15000` | SQLite 锁等待超时毫秒数（文件型数据库同时启用 WAL 模式） |
| `DATA_DIR` | 否 | `./data` | 数据根目录（含 uploads、backups、logs） |
| `MAX_UPLOAD_MB` | 否 | `10` | 上传大小上限 |
| `LOG_LEVEL` | 否 | `INFO` | 日志级别 |
| `CORS_ORIGINS` | 否 | `http://localhost:5173` | 前端来源白名单 |
| `SUBJECTIVE_JUDGE_MODE` | 否 | `ai` | 主观题判题模式 `ai` 或 `self_eval` |
| `FRONTEND_DIST_DIR` | 否 | `frontend/dist` | 前端构建目录，相对路径以仓库根目录为基准 |
| `APP_HOST` | 否 | `127.0.0.1` | 后端监听地址 |
| `APP_PORT` | 否 | `8000` | 后端监听端口 |
| `STARTUP_TIMEOUT_SECONDS` | 否 | `30` | Windows 启动器等待健康检查就绪的时间 |
| `EVAL_DEFAULT_DATASET_DIR` | 否 | 空 | 测评启动器与 CLI 默认测评集路径（配置后双击 `eval.bat` 回车即跑） |
| `EVAL_DEFAULT_OUTPUT_DIR` | 否 | `eval_reports` | 测评中台默认 JSON/HTML 报告输出目录 |
| `EVAL_DEFAULT_CONCURRENCY` | 否 | `1` | 测评中台默认样本并发度（至少 1） |
| `EVAL_DEFAULT_MODE` | 否 | `offline` | 测评中台默认运行模式（`offline` 或 `e2e`） |
| `EVAL_DEFAULT_TARGET_MODULE` | 否 | `quizforge.eval_adapter` | 测评中台 CLI 默认动态加载的目标适配器模块 |

`.env.example` 必须与上表完全一致（值用占位符，不含真实密钥）。

## 3. 数据目录结构

```text
data/
├── quizforge.db          # 主数据库
├── uploads/              # 原始 docx，命名 {document_id}_{原文件名}
├── backups/              # 自动备份，保留最近 10 份
└── logs/
    └── app.log           # 按 5 MB 轮转，保留 5 份
```

`data/` 整体不入版本库；迁移机器时整目录拷贝即可。

## 4. 启动流程

### 4.1 首次初始化

```bash
# 后端
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # 填入 LLM_API_KEY
python -m quizforge.init_db        # 建表 + 开启外键约束校验

# 前端
cd ../frontend
npm install
```

### 4.2 日常启动

Windows 可双击 `start.bat` 或运行 `start.ps1`。脚本从 `backend/.env` 读取设置并检查 `backend/.venv`。默认模式按需构建前端，启动后端并等待 `/health`，随后打开浏览器。`start.bat --dev` 或 `start.ps1 -Dev` 启动后端热重载与 Vite。退出时清理子进程。旧库启动时提示备份并手动运行 `python -m quizforge.init_db`。启动脚本始终只检查数据库，迁移须手动执行。

```bash
# 终端 1
cd backend && source .venv/bin/activate
uvicorn quizforge.main:app --reload --port 8000

# 终端 2
cd frontend && npm run dev
```

访问 `http://localhost:5173`。健康检查：`GET http://localhost:8000/health` 返回 `{"status":"ok"}`。

### 4.3 启动自检（每次启动必须通过）

1. `data/` 目录存在且可写。
2. 数据库连接成功，`PRAGMA foreign_keys` 生效。
3. `LLM_API_KEY` 非空；为空时启动**不阻塞**，规则仍可导入，需模型的片段进入失败明细。

## 5. 日志

| 项 | 约定 |
|---|---|
| 位置 | `data/logs/app.log` |
| 格式 | `时间 | 级别 | 模块 | 消息 | 关键字段 JSON` |
| 轮转 | 单文件 5 MB，保留 5 份 |
| 禁止记录 | API Key、完整题干正文（只留前 50 字）、用户目录绝对路径 |

必须记录的字段见 `06-coding-standards.md` 第 4 节。

## 6. 备份与恢复

### 6.1 自动备份
- 触发：每次文档导入成功后
- 方式：SQLite 在线备份 API（`Connection.backup`），不直接复制正在写入的文件
- 位置：`data/backups/quizforge-{YYYYMMDD-HHMMSS}.db`
- 保留：最近 10 份，超出按时间删除最旧

### 6.2 手动备份
```bash
sqlite3 data/quizforge.db ".backup data/backups/manual-$(date +%Y%m%d).db"
```

### 6.3 恢复
1. 停止服务
2. 备份当前库（改名保留）
3. 用目标备份文件覆盖 `data/quizforge.db`
4. 启动服务，访问 `/health` 确认
5. 抽查一个题库的题目数量与预期一致

注意：`uploads/` 中的原始文件与数据库记录需要保持对应；若只恢复数据库而 uploads 被清理，详情页的原文片段仍可用（`source_excerpt` 已入库），但无法重新解析该文档。

## 7. 常见故障处理

| 现象 | 排查顺序 |
|---|---|
| 导入返回 502 | 检查 `.env` 的 Key 与 base_url；查看日志 `LLM` 相关行；用 curl 直接测端点 |
| 导入返回 504 | 调大 `LLM_TIMEOUT_SECONDS`；调小 `EXTRACT_CHUNK_CHARS` 减少单次输出量 |
| 题目数量明显少于原文 | 查看文档失败明细、去重跳过数（`skipped_duplicate_count`）与 `GET /api/v1/documents/{document_id}/canonical-text` 清洗摘要；检查 `.env` 中 `PIPELINE_*` 清洗开关并在失败明细页重新识别或人工补录（v0.5.0 起采用零重叠按题原子切块，不再依赖调大 overlap） |
| 重复导入被误拒 | 确认是否真的同一文件（`file_hash`）；确属误判则删除原文档后重传 |
| 删除题库后仍能查到题目 | 检查 `PRAGMA foreign_keys` 是否开启；检查删除是否走了 Repository 方法 |
| 数据库锁 | 确认没有第二个进程占用 db；SQLite 单写，避免同时开多个实例 |

## 8. 安全约束

1. 服务默认仅监听本机（`127.0.0.1`），不得默认 `0.0.0.0`。
2. 无鉴权，禁止直接暴露到公网；如需远程访问，走 SSH 隧道。
3. `.env` 权限设为仅本人可读（`chmod 600`）。
4. 上传文件只落盘不执行，文件名做净化（去除路径分隔符与 `..`）。

后台任务在单进程 lifespan 管理，正常关闭等待正在运行的导入完成。异常退出后，重新启动会调度已受理的 queued 任务；已中断的 running 任务保留已提交内容并显示中断原因。需要重导时先处理已有文档。升级到 004 / 005 前通过 SQLite 在线备份及 uploads 备份保留回退点，再显式运行初始化命令。
