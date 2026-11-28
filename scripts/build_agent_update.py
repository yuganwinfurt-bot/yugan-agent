#!/usr/bin/env python3
"""Build a data-free Agent delta tar.gz against Git or a previous tar.gz release."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

from agent_archive import check_gzip, check_members, verify_checksum

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = [
    "src/yugan_agent/support_models.py",
    "src/yugan_agent/model_catalog.py",
    "src/yugan_agent/web/index.html",
    "src/yugan_agent/web/app.js",
    "src/yugan_agent/web/style.css",
    "src/yugan_agent/web/model-bridge.js",
    "src/yugan_agent/web/model-catalog.json",
    "src/yugan_agent/web/model-adapters.js",
    "src/yugan_agent/web/model-form.js",
    "src/yugan_agent/web/magnetic-strength.js",
]
API_PATHS = [
    "/api/auth/status",
    "/api/status",
    "/api/tools",
    "/api/tools/execute",
    "/api/support-model/active",
    "/api/support-model/status",
    "/api/models/server-ollama",
    "/api/settings/models/legacy-export",
    "/api/sessions/{session_id}/browser-turn",
]
NEWLINE_PREREQUISITES = {
    "src/yugan_agent/web/model-bridge.html",
    "src/yugan_agent/web/project-lab-theme.css",
}
PRESERVED_BACKUPS = [
    "src/yugan_agent/web/app.js.before-agent-prefix",
    "src/yugan_agent/web/index.html.before-agent-prefix",
    "src/yugan_agent/web/model-bridge.html.before-agent-prefix",
]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(*args):
    return subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-C", str(ROOT), *args],
        capture_output=True,
        check=False,
    )


def base_bytes(relative, ref):
    prefix = git("rev-parse", "--show-prefix").stdout.decode().strip()
    result = git("show", ref + ":" + prefix + relative)
    return result.stdout if not result.returncode else None


def require_no_secrets(data, name):
    text = data.decode("utf-8", "replace")
    if re.search(r"sk-(?:ant-)?[A-Za-z0-9_-]{20,}|-----BEGIN [^-]*PRIVATE KEY-----", text):
        raise ValueError("Potential embedded credential; excluded: " + name)


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in {"src", "href"} and value and value.startswith("static/"):
                self.paths.add("src/yugan_agent/web/" + value.split("?", 1)[0][7:])


def notes(release_id):
    return f"""# Agent 增量更新包：{release_id}

只更新 payload 中列明的运行文件。没有数据库迁移、删除旧文件、依赖安装或 Nginx 路由变更。
不含 .env、密钥、数据库、聊天、日志、虚拟环境、node_modules、测试或缓存。

## 上传与检查（不应用更新）

上传 tar.gz、同名 .tar.gz.sha256 和配套 preflight.sh 到 Ubuntu 的临时目录。
先核对外部 SHA-256，用 tar -tzf 查看列表，再由脚本校验路径并解压到全新临时目录：

```bash
sha256sum -c {release_id}.tar.gz.sha256
tar -tzf {release_id}.tar.gz
sudo bash preflight.sh --archive {release_id}.tar.gz
```

每一步成功后再执行下一步。不要直接使用 tar -xzf 向运行目录解压。
三个 shell 脚本均支持 --archive，并内置同一份归档检查器，无须额外安装解压程序。
解压前检查全部归档成员，拒绝绝对路径、../、反斜杠、重复路径、文件/目录冲突、
符号链接、硬链接、稀疏文件、设备文件、不安全权限和不在清单范围内的文件。
检查 gzip 完整性与解压大小限制后，才把普通文件写入全新临时目录，禁止覆盖已有文件。
运行驱动再核对包内 SHA256SUMS 和 manifest，检查结束后临时目录自动清理。
预检查通过实际 systemd 进程、解释器和监听端口寻找源码路径，检查 Nginx、健康、API 和文件哈希。
若无法识别服务，传 --service 实际服务名；--root 如填写，必须与运行模块的真实源码目录一致。
只支持已确认的源码/可编辑安装；其他部署形式会停止，不会猜测路径或重装依赖。
不输出进程环境、Key 或原始日志。未知线上差异、缺少前置文件、业务接口不匹配均停止。
已核对的桥接 HTML 和主题 CSS 允许 CRLF/LF 换行等价，归一化后的全文哈希必须相同。
其他内容差异继续拒绝，不会覆盖这两份前置文件。
仅保留 manifest 中列出的三份 .before-agent-prefix 普通未跟踪文件：
不覆盖、不移动、不删除；其他未知修改和符号链接仍会拦截。

## 审核后应用（必须先得到站点所有者确认）

确认预检查给出的实际路径、文件差异、备份位置和影响范围后，再执行：

```bash
sudo bash deploy.sh --archive {release_id}.tar.gz --confirm {release_id}
```

仅短暂停止/启动确认后的 Agent 服务，Nginx 和其他服务不重启。新文件先写，HTML 最后写。
备份位置为 /var/backups/yugan-agent-updates/{release_id}/时间-随机标识/。
备份只含此次覆盖文件、systemd/Nginx 配置及恢复记录，权限为仅管理员访问；不复制 .env 或用户数据。
配置文件仅留作参照，不被更新或自动覆盖。备份可能含原 unit 内的敏感变量，勿下载或公开。
源码逐文件原子替换，验证本机上游与本机 Nginx HTTPS（域名证书仍正常验证）提供的字节哈希和健康。
任何应用/启动/资源/健康验收失败会自动恢复此次文件，并恢复 Agent 运行状态。
重复应用同一版本会校验后跳过，不重复重启。

Agent 的客服选中模型仅驻留内存。重启后需要重新打开已登录的 Agent 控制台恢复同步；
浏览器原保存配置不会清空。不得为了测试而使用未授权生产 Key。
服务端检查不代替真实浏览器或真实模型验收。

## 手动回滚

```bash
sudo bash rollback.sh --archive {release_id}.tar.gz \\
  --backup /var/backups/yugan-agent-updates/{release_id}/实际备份目录
```

只恢复本次改过的文件；只删除本包新增且哈希仍相符的文件。若发布后又被人工修改，会停止并报告冲突。
备份损坏、外部改动冲突、机器断电/kill -9 等情况需要人工检查；不能声称一定自动恢复。
任何回滚都不清空用户数据库、聊天或密钥，不恢复未被本次改动的系统配置。

## 内容与完整性

manifest.json 逐项列出 add/replace、原哈希、新哈希、大小和前置依赖；delete 数组为空。
SHA256SUMS 覆盖所有包内文件（不包含自身），外部 .tar.gz.sha256 校验整个压缩包。
部署驱动在检查/应用前再核验包内容，并拒绝未列明文件、符号链接、路径逃逸和不支持的操作。
源码来自本地工作区，可能未提交；source_git_commit 不是“已部署的新提交”。
不会操作 Git 历史。

## 下次生成增量包

在同一项目运行 scripts/build_agent_update.py。可传 --baseline 上一次 tar.gz，
只收录此次变化，并把上一次包里的哈希作为服务器旧版本前提。
新增业务运行文件必须通过 --file 显式列入；不要把数据文件当成运行代码。
本包未执行线上应用；以服务器实际检查及部署报告为准。
"""


def build(output, release_id, ref="HEAD", baseline=None, extra_files=(), test_report=None):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{1,79}", release_id):
        raise ValueError("Invalid release ID")
    if not output.name.endswith(".tar.gz"):
        raise ValueError("Output must use the .tar.gz extension")
    resolved = git("rev-parse", "--verify", ref + "^{commit}")
    if resolved.returncode:
        raise ValueError("Git baseline commit cannot be verified")
    ref = resolved.stdout.decode().strip()
    old = {}
    if baseline:
        if baseline.resolve() == output.resolve():
            raise ValueError("Output must not overwrite its baseline package")
        verify_checksum(baseline)
        check_gzip(baseline)
        with tarfile.open(baseline, "r:gz") as archive:
            check_members(archive)
            prior = json.load(archive.extractfile("manifest.json"))
            if prior.get("archive_format") != "tar.gz":
                raise ValueError("Baseline archive format must be tar.gz")
            old = {
                item["path"]: item["sha256"] for item in prior["files"] + prior["required_files"]
            }
    selected = sorted(set(RUNTIME) | set(extra_files))
    payload, changes = {}, []
    for relative in selected:
        pure = Path(relative)
        if (
            not relative.startswith("src/yugan_agent/")
            or ".." in pure.parts
            or "\\" in relative
            or pure.suffix not in {".py", ".js", ".html", ".css", ".json", ".svg"}
            or any(part.startswith(".") for part in pure.parts)
        ):
            raise ValueError("Not a permitted runtime source: " + relative)
        path = ROOT / relative
        if path.is_symlink():
            raise ValueError("Source symlinks are not packaged")
        data = path.read_bytes()
        require_no_secrets(data, relative)
        original = base_bytes(relative, ref)
        before = old.get(relative, sha(original) if original is not None else None)
        if before == sha(data):
            continue
        payload["payload/" + relative] = data
        changes.append(
            {
                "path": relative,
                "operation": "replace" if before else "add",
                "before_sha256": before,
                "sha256": sha(data),
                "size": len(data),
                "mode": "0644",
            }
        )
    if not changes:
        raise ValueError("No runtime changes relative to the chosen baseline")
    assets = Assets()
    assets.feed((ROOT / "src/yugan_agent/web/index.html").read_text("utf-8"))
    prerequisites = (
        assets.paths
        | set(selected)
        | {
            "src/yugan_agent/__init__.py",
            "src/yugan_agent/api.py",
            "src/yugan_agent/config.py",
            "src/yugan_agent/web/model-bridge.html",
        }
    )
    changed = {item["path"] for item in changes}
    required = []
    for relative in sorted(prerequisites - changed):
        data = (ROOT / relative).read_bytes()
        item = {"path": relative, "sha256": sha(data)}
        if relative in NEWLINE_PREREQUISITES:
            item["sha256_lf"] = sha(data.replace(b"\r\n", b"\n"))
        required.append(item)
    commit = git("rev-parse", ref).stdout.decode().strip()
    manifest = {
        "schema": 1,
        "archive_format": "tar.gz",
        "archive_filename": output.name,
        "release_id": release_id,
        "built_at": datetime.now().astimezone().isoformat(),
        "source_git_commit": commit,
        "source_includes_uncommitted_changes": True,
        "public_base": "https://www.yuganwinfurt.top/agent/",
        "deployment": "verified systemd source install; static frontend needs no compilation",
        "files": changes,
        "required_files": required,
        "preserve_untracked": PRESERVED_BACKUPS,
        "required_api_paths": API_PATHS,
        "delete": [],
        "data_migration": False,
    }
    content = {
        **payload,
        "manifest.json": json.dumps(manifest, ensure_ascii=False, indent=2).encode(),
        "agent_update.py": (ROOT / "scripts/agent_update.py").read_bytes(),
        "UPDATE_NOTES.md": notes(release_id).encode(),
    }
    for name, action in [
        ("preflight.sh", "inspect"),
        ("deploy.sh", "apply"),
        ("rollback.sh", "rollback"),
    ]:
        content[name] = (
            "#!/usr/bin/env bash\nset -Eeuo pipefail\n"
            'SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"\n'
            'if [[ "${1:-}" == "--archive" ]]; then\n'
            '  [[ $# -ge 2 ]] || { echo "Missing archive.tar.gz" >&2; exit 2; }\n'
            '  ARCHIVE_PATH="$2"\n  shift 2\n'
            f'  exec python3 - "$ARCHIVE_PATH" {action} "$@" <<\'AGENT_ARCHIVE\'\n'
            + (ROOT / "scripts/agent_archive.py").read_text("utf-8").replace("\r\n", "\n")
            + "\nAGENT_ARCHIVE\nfi\n"
            f'exec python3 "$SCRIPT_DIR/agent_update.py" {action} "$@"\n'
        ).encode()
    if test_report:
        content["LOCAL_TEST_RESULTS.md"] = test_report.read_bytes()
    for name, data in content.items():
        require_no_secrets(data, name)
    content["SHA256SUMS"] = "".join(
        f"{sha(data)}  {name}\n" for name, data in sorted(content.items())
    ).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".pending")
    with tarfile.open(temporary, "w:gz", format=tarfile.PAX_FORMAT, compresslevel=9) as archive:
        directories = sorted(
            {
                str(parent)
                for name in content
                for parent in PurePosixPath(name).parents
                if str(parent) != "."
            },
            key=lambda name: (name.count("/"), name),
        )
        for name in directories:
            info = tarfile.TarInfo(name)
            info.type = tarfile.DIRTYPE
            info.mode = 0o755
            archive.addfile(info)
        for name, data in sorted(content.items()):
            info = tarfile.TarInfo(name)
            info.mode = 0o755 if name.endswith(".sh") else 0o644
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    temporary.replace(output)
    checksum = sha(output.read_bytes())
    output.with_name(output.name + ".sha256").write_bytes(f"{checksum}  {output.name}\n".encode())
    return {
        "tar_gz": str(output),
        "sha256": checksum,
        "bytes": output.stat().st_size,
        "files": changes,
        "required_files": len(required),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--release-id", default="yugan-agent-update-" + datetime.now().strftime("%Y%m%d")
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--base-ref", default="HEAD")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--file", action="append", default=[])
    parser.add_argument("--test-report", type=Path)
    args = parser.parse_args()
    output = args.output or ROOT / "dist/updates" / (args.release_id + ".tar.gz")
    result = build(
        output, args.release_id, args.base_ref, args.baseline, args.file, args.test_report
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, EOFError, tarfile.TarError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
