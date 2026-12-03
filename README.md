# 有序 · Youxu

> 面向个人的工作安排助手——通过自然对话记录任务、协商排程与反馈进展，让日程成为可靠的参考，而不是制造焦虑的考勤表。

![Vue 3](https://img.shields.io/badge/Vue-3.5-4FC08D?logo=vuedotjs&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-5.9-3178C6?logo=typescript&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16+-4169E1?logo=postgresql&logoColor=white)
![Tauri 2](https://img.shields.io/badge/Tauri-2-FFC131?logo=tauri&logoColor=black)

**有序（Youxu）** 专注于解决个人工作中的“记事、排期、取舍与跟进”问题。你可以像交代助理一样随口说明任务与限制，AI 会结合已有安排提出取舍建议，在你明确决定后直接落实后续日程；如果不配置 AI 模型，也可以作为纯粹的本地任务与日程工具手动使用。

项目包含 **Vue 网页端**、**FastAPI 后端** 与 **Windows 桌面端（Tauri 2）**。网页与桌面端共用同一后端服务，PostgreSQL 负责持久化业务数据，独立 Worker 进程负责到期提醒扫描。

---

## 核心特性

- **对话驱动的工作安排**：支持流式对话自然录入任务、临时插单协商与进度反馈；明确调整意图后直接更新日程，未配置模型时仍可完整手动操作。
- **多视图共用工作区**：提供**工作台**（对话 + 今日安排）、**任务列表**、**FullCalendar 日/周日程视图**以及**偏好与模型设置**四个核心视图。
- **尊重现实的排程原则**：只管“何时做、占多久、怎么调”，不管任务具体做法；日期级截止保留为全天节点而不强造时点，固定约定不可擅改，基于用户真实反馈的净投入积累历史参考。
- **到期提醒与桌面托盘**：独立 Worker 定时扫描到期提醒并写入站内收件箱；Windows 桌面端支持系统托盘常驻与原生通知。
- **本地优先与凭据加密**：模型凭据在应用设置中单独配置（当前限定 DeepSeek 官方 HTTPS 端点），服务端使用 AES-GCM 加密存储且不回显；桌面端登录令牌存入 Windows 凭据管理器。

---

## 技术栈

| 模块 | 主要技术 |
| --- | --- |
| **前端工作区** | Vue 3、TypeScript、Vite 7、Nuxt UI 4、Tailwind CSS 4、Pinia、FullCalendar 6 |
| **Windows 桌面端** | Tauri 2、Rust、WebView2、Windows 原生凭据管理器（keyring）与系统通知 |
| **后端与任务调度** | Python 3.11–3.14、FastAPI、SQLAlchemy 2、Alembic、Uvicorn、独立 Worker |
| **存储与部署** | PostgreSQL 16+（Compose 默认 17.5）、Nginx、Docker Compose |

---

## 目录结构

| 路径 | 说明 |
| --- | --- |
| [`apps/client/`](apps/client/) | Vue 3 / TypeScript / Vite 前端、前端测试及 Tauri 2 桌面端源码 |
| [`server/`](server/) | FastAPI API、提醒 Worker、PostgreSQL 数据库迁移、测试与 OpenAPI 契约 |
| [`deploy/`](deploy/) | 本机 Docker Compose 编排、Nginx 反向代理、初始化与备份恢复演练脚本 |
| [`desktop/`](desktop/) | Windows 桌面端构建与打包脚本（不含预编译安装包） |

---

## 快速开始（本机部署）

### 环境要求

- **Docker Desktop**（Linux 容器模式）
- **Node.js** 22.12+（或 24）与 **pnpm 11**
- *(可选，仅后端脱离容器开发时需要)* Python 3.11–3.14、`uv` 及独立 PostgreSQL 16+

以下命令默认在 **Windows PowerShell** 中、于**仓库根目录**执行。

### 1. 克隆仓库并构建前端

```powershell
git clone https://github.com/asukayang/youxu.git
cd youxu

Push-Location apps/client
pnpm install --frozen-lockfile
pnpm build
Pop-Location
```

### 2. 初始化本机配置

```powershell
.\deploy\init-local.ps1
```

该脚本仅在配置文件不存在时创建 `deploy/.env.local`，不会覆盖已有凭据。也可以参考 [`deploy/.env.example`](deploy/.env.example) 手动准备配置（示例中的值均为空占位，不能直接启动）。

> [!IMPORTANT]
> - **首次启动前，请务必将 `deploy/.env.local` 中的 `ADMIN_PASSWORD` 修改为强密码**。脚本生成的初始值仅供本机试用，不适合共享或公网环境，且切勿在聊天、截图或提交中暴露任何配置值。
> - `MODEL_ENCRYPTION_KEY` 须为 32 个随机字节的 URL-safe Base64 编码（初始化脚本会自动生成）。**已有数据库必须继续使用原密码和加密密钥，切勿为更新代码而重新生成。**

### 3. 启动本机服务

```powershell
$c = @('compose', '--env-file', 'deploy/.env.local', '-f', 'deploy/compose.yml')
docker @c up -d --wait db
docker @c build migrate
docker @c up -d
```

服务启动后，在浏览器访问 <http://127.0.0.1:18765>，使用账号 `admin` 及 `deploy/.env.local` 中设置的密码登录。

> [!WARNING]
> - 初始密码仅在**首次创建 `admin` 账号**时读取，后续修改环境变量不会更改既有账号密码。
> - 本机部署仅绑定回环地址（`127.0.0.1`），**不是公网部署方案**。
> - 日常停服请使用 `docker @c stop`，恢复使用 `docker @c up -d`；**切勿执行 `down -v`**，该命令会删除 PostgreSQL 数据卷。
> - 如需备份演练，可在迁移完成后运行 `.\deploy\verify-backup.ps1` 验证本地库备份与恢复。

---

## 开发与测试

### 前端开发（`apps/client/`）

```powershell
pnpm install --frozen-lockfile
pnpm dev        # 默认监听 127.0.0.1:5173，将 /api 代理至 127.0.0.1:8000
pnpm test       # 运行前端测试
pnpm build      # 类型检查并构建生产产物
pnpm api:types  # 根据 server/openapi.json 重新生成接口类型
```

### 后端开发（`server/`）

1. 运行 `uv sync --frozen` 安装依赖（或使用虚拟环境执行 `pip install -r requirements.txt`）。
2. 通过受控环境变量注入 `DATABASE_URL`、`ADMIN_PASSWORD` 与 `MODEL_ENCRYPTION_KEY`。
3. 在目标独立库执行迁移后，分别启动 API 与 Worker：

```powershell
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
python -m app.worker
```

- **数据库集成测试**：设置 `TEST_DATABASE_URL` 指向回环地址（`localhost`/`127.0.0.1`）上的专用 `*_test` 数据库后运行 `python -m pytest -q`。测试仅在该库的随机 schema 中执行迁移并在结束后清理；未配置测试库而跳过的测试不算通过，**严禁使用业务库代替测试库**。

### Windows 桌面端打包（`desktop/`）

需要 Windows x64、PowerShell 7、Rust stable（`x86_64-pc-windows-msvc`）、Visual Studio C++ 桌面工具链、Windows SDK 与 WebView2。桌面安装包仅内嵌已编译前端与桌面外壳，不包含后端服务，使用前需先在本机启动 `http://127.0.0.1:18765`。

先构建前端确保 `apps/client/dist/index.html` 为最新版本，然后在仓库根目录执行：

```powershell
pwsh -File desktop/build.ps1
```

---

## 仓库与隐私边界

本仓库仅保存源代码、依赖锁文件、数据库结构迁移、虚构测试样例及本 README。**请勿向仓库提交**真实环境配置、AI API 密钥、密码、私钥、数据库内容或备份、真实业务聊天记录、登录会话、运行日志、浏览器资料、截图、安装包或构建缓存。

- 模型凭据在应用设置页录入并由后端加密保存；加密后的密文同样属于敏感数据，严禁随数据库备份进入仓库。
- 新增脚本与测试用例不得硬编码本机密钥或复制真实业务资料。
- 提交代码前请仔细检查暂存区内容，不要只依赖 `.gitignore` 规则。
