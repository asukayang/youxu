"""Package the prepared frontend and backend upgrade, excluding all local data."""

import hashlib
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

root = Path(__file__).resolve().parents[1]
version = json.loads((root / "apps/client/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))["version"]
release = root / "desktop/release"
release.mkdir(parents=True, exist_ok=True)
target = release / f"Youxu_{version}_server-web-update.zip"
files = []
for folder in ["server/app", "server/migrations"]:
    files.extend(p for p in (root / folder).rglob("*.py") if "__pycache__" not in p.parts)
files.extend(p for p in (root / "apps/client/dist-stream-preview").rglob("*") if p.is_file())
for name in ["server/Dockerfile", "server/.dockerignore", "server/requirements.txt", "server/alembic.ini",
             "server/openapi.json", "server/README.md", "deploy/compose.yml", "deploy/nginx.conf",
             "deploy/apply-stream-fix.ps1", "deploy/README.md", "docs/10-stream-fix-and-logging-plan.md",
             "docs/11-logging-and-release.md"]:
    files.append(root / name)
readme = f"""# 有序 {version} 服务端／网页升级包

此包包含本轮流式聊天修复、已有任务改期、日志采集与查看，不包含密码、API Key、业务数据、日志或数据库备份。

先保留原项目的 deploy/.env.local。解压此包到一个新目录，在正常用户的本机 PowerShell 中先验证 docker version 同时显示 Client 和 Server，再运行：

```powershell
.\\deploy\\apply-stream-fix.ps1 -UsePreparedFrontend -EnvironmentFile '原项目的完整路径\\deploy\\.env.local'
```

如果在原项目中升级，EnvironmentFile 可以省略。不要为已有数据库重新生成密码或模型加密密钥。

脚本会备份数据库、应用 003 迁移、更新 API/Worker、检查就绪，再发布静态文件并更新 Web 容器。不会删除任务、消息或数据卷。此升级脚本针对已有本机部署，不是新数据库的首次安装脚本。

前端已经构建，无需安装 Node 依赖。后端镜像构建仍需要 Docker 能下载 Python 镜像和依赖。安装桌面端不会自动升级后台。

日志入口：设置 → 调试与日志。旧错误未保存的内容无法追溯；请在启用新版后台后复现并使用对应错误编号查询。

进一步说明见 docs/11-logging-and-release.md。manifest.json 列出包内文件摘要。
"""
manifest = {"version": version, "files": {}}
with ZipFile(target, "w", ZIP_DEFLATED, compresslevel=9) as archive:
    archive.writestr("README.md", readme)
    for path in sorted(set(files)):
        relative = path.relative_to(root).as_posix()
        if not path.is_file():
            raise RuntimeError("Missing build input: " + relative)
        if any(part in (".env.local", "logs", "__pycache__", "backups") for part in path.parts):
            raise RuntimeError("Disallowed package input: " + relative)
        data = path.read_bytes()
        manifest["files"][relative] = hashlib.sha256(data).hexdigest()
        archive.writestr(relative, data)
    archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
digest = hashlib.sha256(target.read_bytes()).hexdigest()
target.with_suffix(target.suffix + ".sha256").write_text(digest + "  " + target.name + "\n", encoding="ascii")
with ZipFile(target) as archive:
    for name in archive.namelist():
        if name in manifest["files"]:
            assert hashlib.sha256(archive.read(name)).hexdigest() == manifest["files"][name]
    assert archive.testzip() is None
print(json.dumps({"file":str(target), "bytes":target.stat().st_size, "entries":len(manifest["files"]), "sha256":digest}, ensure_ascii=False))
