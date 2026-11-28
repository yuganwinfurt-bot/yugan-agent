#!/usr/bin/env python3
"""Source-only Agent delta installer. Inspect is read-only; apply requires a release ID."""

from __future__ import annotations

import argparse
import ast
import contextlib
import hashlib
import http.client
import json
import os
import re
import socket
import ssl
import stat
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

PREFIX = "src/yugan_agent/"
BACKUPS = Path("/var/backups/yugan-agent-updates")
NEWLINE_PREREQUISITES = {
    "src/yugan_agent/web/model-bridge.html",
    "src/yugan_agent/web/project-lab-theme.css",
}
PRESERVED_BACKUPS = {
    "src/yugan_agent/web/app.js.before-agent-prefix",
    "src/yugan_agent/web/index.html.before-agent-prefix",
    "src/yugan_agent/web/model-bridge.html.before-agent-prefix",
}


class UpdateError(RuntimeError):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    return digest(path.read_bytes()) if path.is_file() else None


def safe_target(root, relative):
    name = PurePosixPath(relative)
    if (
        not relative.startswith(PREFIX)
        or name.is_absolute()
        or ".." in name.parts
        or "\\" in relative
        or any(p.startswith(".") for p in name.parts)
    ):
        raise UpdateError("Unsafe runtime path: " + relative)
    if name.suffix not in {".py", ".js", ".json", ".html", ".css", ".svg"}:
        raise UpdateError("Unsupported runtime file: " + relative)
    target = root.joinpath(*name.parts)
    if target.is_symlink() or not target.resolve().is_relative_to(root.resolve()):
        raise UpdateError("Symlink or path escape: " + relative)
    return target


def atomic_bytes(path, data, mode=0o644, uid=None, gid=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".agent-update-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        if uid is not None and hasattr(os, "chown"):
            os.chown(temporary, uid, gid)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_record(path, record):
    atomic_bytes(path, json.dumps(record, indent=2, ensure_ascii=False).encode(), 0o600)


def load_bundle(folder):
    """Validate every extracted file before using the manifest or payload."""
    folder = folder.resolve()
    sums = folder / "SHA256SUMS"
    entries = {}
    for line in sums.read_text("utf-8").splitlines():
        checksum, name = line.split("  ", 1)
        pure = PurePosixPath(name)
        if (
            not re.fullmatch(r"[0-9a-f]{64}", checksum)
            or pure.is_absolute()
            or ".." in pure.parts
            or "\\" in name
            or name in entries
        ):
            raise UpdateError("Invalid checksum list")
        target = folder.joinpath(*pure.parts)
        if target.is_symlink() or not target.resolve().is_relative_to(folder):
            raise UpdateError("Unsafe package path")
        if file_hash(target) != checksum:
            raise UpdateError("Package checksum mismatch: " + name)
        entries[name] = checksum
    actual = set()
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise UpdateError("Package contains a symlink")
        if path.is_file():
            actual.add(path.relative_to(folder).as_posix())
    if actual != set(entries) | {"SHA256SUMS"}:
        raise UpdateError("Unlisted or missing package files")
    manifest = json.loads((folder / "manifest.json").read_text("utf-8"))
    if manifest.get("archive_format") != "tar.gz":
        raise UpdateError("Only tar.gz deployment manifests are supported")
    if manifest.get("schema") != 1 or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9._-]{1,79}", manifest.get("release_id", "")
    ):
        raise UpdateError("Unsupported manifest")
    if manifest.get("delete"):
        raise UpdateError("This package does not authorize deleting existing runtime files")
    if manifest.get("data_migration") is not False:
        raise UpdateError("Data migrations require a separate reviewed deployment")
    seen = set()
    for item in manifest["files"]:
        relative = item["path"]
        safe_target(folder, relative)
        if relative in seen or item["operation"] not in {"add", "replace"}:
            raise UpdateError("Invalid or duplicate manifest operation")
        seen.add(relative)
        name = "payload/" + relative
        if entries.get(name) != item["sha256"]:
            raise UpdateError("Payload differs from manifest: " + relative)
        if (folder / name).stat().st_size != item["size"]:
            raise UpdateError("Payload size mismatch")
        if relative.endswith(".py"):
            ast.parse((folder / name).read_text("utf-8-sig"), filename=relative)
    payload_names = {name for name in entries if name.startswith("payload/")}
    if payload_names != {"payload/" + path for path in seen}:
        raise UpdateError("Unlisted payload")
    return manifest


def prerequisite_state(root, item):
    path = safe_target(root, item["path"])
    if file_hash(path) == item["sha256"]:
        return "exact"
    if (
        item["path"] in NEWLINE_PREREQUISITES
        and item.get("sha256_lf")
        and path.is_file()
        and digest(path.read_bytes().replace(b"\r\n", b"\n")) == item["sha256_lf"]
    ):
        return "line_endings_equivalent"
    return "conflict"


def file_plan(root, manifest):
    changes, conflicts = [], []
    for item in manifest["files"]:
        path = safe_target(root, item["path"])
        current = file_hash(path)
        if current == item["sha256"]:
            state = "already_current"
        elif current == item.get("before_sha256") and (
            current is not None or item["operation"] == "add"
        ):
            state = "pending"
        else:
            state = "conflict"
            conflicts.append(item["path"])
        changes.append({**item, "current_sha256": current, "state": state})
    for item in manifest["required_files"]:
        if prerequisite_state(root, item) == "conflict":
            conflicts.append("prerequisite: " + item["path"])
    return changes, conflicts


class LinuxSystem:
    def run(self, args, *, cwd=None, env=None, timeout=20):
        result = subprocess.run(
            args, cwd=cwd, env=env, text=True, capture_output=True, timeout=timeout, check=False
        )
        return result

    def properties(self, unit):
        if not re.fullmatch(r"[a-zA-Z0-9_.@-]+\.service", unit):
            raise UpdateError("Invalid service name")
        result = self.run(
            [
                "systemctl",
                "show",
                unit,
                "--no-pager",
                "--property="
                "LoadState,ActiveState,MainPID,WorkingDirectory,User,FragmentPath,"
                "DropInPaths,ControlGroup",
            ]
        )
        if result.returncode:
            raise UpdateError("Cannot inspect systemd service")
        return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)

    def discover(self, service=None, root=None):
        if not service:
            result = self.run(
                [
                    "systemctl",
                    "list-units",
                    "--type=service",
                    "--state=running",
                    "--no-legend",
                    "--plain",
                    "--no-pager",
                ]
            )
            choices = [
                line.split()[0]
                for line in result.stdout.splitlines()
                if "yugan" in line.lower() and "agent" in line.lower()
            ]
            if len(choices) != 1:
                raise UpdateError(
                    "Cannot uniquely detect Agent; pass --service actual-name.service"
                )
            service = choices[0]
        props = self.properties(service)
        if props.get("LoadState") != "loaded" or props.get("ActiveState") != "active":
            raise UpdateError("Agent must already be running before deployment")
        pids = [int(props.get("MainPID") or 0)]
        cgroup = props.get("ControlGroup", "")
        if cgroup.startswith("/") and ".." not in PurePosixPath(cgroup).parts:
            group_file = Path("/sys/fs/cgroup") / cgroup.lstrip("/") / "cgroup.procs"
            if group_file.is_file():
                pids += [int(pid) for pid in group_file.read_text().split()]
        listeners = self.run(["ss", "-H", "-ltnp"]).stdout
        matches = []
        for pid in dict.fromkeys(pids):
            proc = Path("/proc") / str(pid)
            try:
                argv = (proc / "cmdline").read_bytes().split(b"\0")
                executable = argv[0].decode()
                if "python" not in Path(executable).name.lower():
                    continue
                cwd = (proc / "cwd").resolve()
                if not Path(executable).is_absolute():
                    executable = str(cwd / executable)
                env = dict(
                    chunk.decode().split("=", 1)
                    for chunk in (proc / "environ").read_bytes().split(b"\0")
                    if b"=" in chunk
                )
                # Only non-secret module paths and installed dependency versions are printed.
                code = (
                    "import importlib.util,importlib.metadata,json,sys; "
                    "s=importlib.util.find_spec('yugan_agent'); "
                    "print(json.dumps({'origin':s.origin if s else None,"
                    "'python_version':list(sys.version_info[:3]),'dependencies':"
                    "{n:importlib.metadata.version(n) for n in ['fastapi','pydantic','httpx']}}))"
                )
                result = self.run([executable, "-B", "-c", code], cwd=cwd, env=env)
                if result.returncode:
                    continue
                data = json.loads(result.stdout)
                module = Path(data["origin"]).resolve().parent
                if (
                    module.parent.name != "src"
                    or not (module.parent.parent / "pyproject.toml").is_file()
                ):
                    continue
                detected_root = module.parent.parent
                if root and Path(root).resolve() != detected_root:
                    raise UpdateError("--root does not match the running Python package")
                ports = []
                for line in listeners.splitlines():
                    if re.search(r"pid=" + str(pid) + r"[,)]", line):
                        address = line.split()[3]
                        ports.append(int(address.rsplit(":", 1)[1]))
                if len(set(ports)) != 1:
                    continue
                if data["python_version"] < [3, 11, 0]:
                    raise UpdateError("Agent Python must be >= 3.11; nothing was installed")
                for name, minimum in {
                    "fastapi": (0, 115),
                    "pydantic": (2, 10),
                    "httpx": (0, 28),
                }.items():
                    version = tuple(
                        int(n) for n in re.findall(r"\d+", data["dependencies"][name])[:2]
                    )
                    if version < minimum:
                        raise UpdateError("Existing dependency too old: " + name)
                matches.append(
                    {
                        "service": service,
                        "root": str(detected_root),
                        "pid": pid,
                        "python": executable,
                        "cwd": str(cwd),
                        "env": env,
                        "base_url": "http://127.0.0.1:" + str(ports[0]),
                        "module_origin": str(module / "__init__.py"),
                        "python_version": data["python_version"],
                        "dependencies": data["dependencies"],
                        "properties": props,
                    }
                )
            except (FileNotFoundError, PermissionError, json.JSONDecodeError, TypeError):
                continue
        if len(matches) != 1:
            raise UpdateError(
                "Cannot verify one editable Agent source deployment; no files changed"
            )
        return matches[0]

    def get(self, base, relative, public=False):
        url = urlsplit(base)
        if (
            url.scheme not in {"http", "https"}
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise UpdateError("Invalid health-check address")
        if public:

            class LocalTLS(http.client.HTTPSConnection):
                def connect(inner):
                    connection = socket.create_connection(("127.0.0.1", inner.port), inner.timeout)
                    inner.sock = ssl.create_default_context().wrap_socket(
                        connection, server_hostname=inner.host
                    )

            cls = LocalTLS if url.scheme == "https" else http.client.HTTPConnection
            connection = cls(
                url.hostname if url.scheme == "https" else "127.0.0.1",
                url.port or (443 if url.scheme == "https" else 80),
                timeout=8,
            )
        else:
            if url.hostname != "127.0.0.1":
                raise UpdateError("Health checks must use the Agent loopback listener")
            connection = http.client.HTTPConnection(url.hostname, url.port, timeout=8)
        try:
            path = url.path.rstrip("/") + "/" + relative.lstrip("/")
            connection.request(
                "GET", path, headers={"Host": url.netloc, "Cache-Control": "no-cache"}
            )
            response = connection.getresponse()
            body = response.read(4 * 1024 * 1024)
            if response.status != 200:
                raise UpdateError("Health/asset HTTP " + str(response.status) + ": " + relative)
            return body
        finally:
            connection.close()

    def nginx(self, public_base):
        result = self.run(["nginx", "-T"])
        if result.returncode:
            raise UpdateError("nginx -T failed; configuration was not changed")
        host = urlsplit(public_base).hostname
        configs, upstreams, section, lines = [], [], "", []
        for line in result.stdout.splitlines() + ["# configuration file END:"]:
            if line.startswith("# configuration file "):
                if section and any(host in item for item in lines):
                    configs.append(section)
                    # Never expose arbitrary proxy URLs or inline credentials from the config.
                    for item in lines:
                        match = re.search(
                            r"proxy_pass\s+(http://(?:127\.0\.0\.1|localhost):\d+)", item
                        )
                        if match:
                            upstreams.append(match.group(1))
                section = line.removeprefix("# configuration file ").removesuffix(":")
                lines = []
            else:
                lines.append(line)
        if not configs:
            raise UpdateError("Cannot find the public hostname in active Nginx configuration")
        self.nginx_cursors = {}
        for name in set(re.findall(r"\berror_log\s+(/[^;\s]+)", result.stdout)):
            path = Path(name)
            if path.is_file():
                info = path.stat()
                self.nginx_cursors[name] = (info.st_ino, info.st_size)
        return {
            "valid": True,
            "config_paths": configs,
            "loopback_upstreams": sorted(set(upstreams)),
        }

    def git(self, root):
        env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
        command = ["git", "-c", "core.fsmonitor=false", "-C", str(root)]
        commit = self.run(command + ["rev-parse", "HEAD"], env=env)
        prefix = self.run(command + ["rev-parse", "--show-prefix"], env=env).stdout.strip()
        changes = self.run(
            command
            + ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--", "src/yugan_agent"],
            env=env,
        )
        rows = []
        for row in changes.stdout.split("\0"):
            if row:
                path = row[3:]
                rows.append(
                    row[:3] + (path[len(prefix) :] if prefix and path.startswith(prefix) else path)
                )
        return {
            "commit": commit.stdout.strip() if not commit.returncode else None,
            "source_changes": rows if not changes.returncode else [],
            "repository": not commit.returncode,
        }

    def service(self, action, name):
        if action not in {"start", "stop"}:
            raise UpdateError("Only the verified Agent service may be started or stopped")
        result = self.run(["systemctl", action, name], timeout=40)
        if result.returncode:
            raise UpdateError("systemctl " + action + " failed for " + name)

    def logs(self, service, since):
        result = self.run(
            [
                "journalctl",
                "-u",
                service,
                "--since",
                since,
                "--priority=err",
                "--no-pager",
                "--output=cat",
            ]
        )
        # Provider error bodies can echo credentials; report counts/categories, never raw lines.
        categories = [
            name
            for name in [
                "ModuleNotFoundError",
                "ImportError",
                "SyntaxError",
                "RuntimeError",
                "PermissionError",
                "TimeoutError",
                "Traceback",
            ]
            if name in result.stdout
        ]
        nginx_count = 0
        for name, (inode, offset) in getattr(self, "nginx_cursors", {}).items():
            path = Path(name)
            try:
                info = path.stat()
                start = offset if info.st_ino == inode and info.st_size >= offset else 0
                with path.open("rb") as stream:
                    stream.seek(max(start, info.st_size - 1024 * 1024))
                    lines = stream.read().decode("utf-8", "replace").splitlines()
                nginx_count += sum("/agent/" in line for line in lines)
            except OSError:
                pass
        return {
            "agent_new_error_lines": len(result.stdout.splitlines()),
            "categories": categories,
            "nginx_agent_new_error_lines": nginx_count,
            "raw_logs": "not printed because they may contain credentials",
        }


def preflight(system, folder, manifest, service=None, root=None, public_base=None):
    runtime = system.discover(service, root)
    root_path = Path(runtime["root"])
    changes, conflicts = file_plan(root_path, manifest)
    nginx = system.nginx(public_base or manifest["public_base"])
    git = system.git(root_path)
    payload_paths = {item["path"] for item in manifest["files"]}
    required_paths = {item["path"] for item in manifest["required_files"]}
    preserved, unrelated = [], []
    for row in git["source_changes"]:
        relative = row[3:]
        if relative in payload_paths:
            continue
        if (
            row.startswith("?? ")
            and relative in manifest.get("preserve_untracked", [])
            and relative in PRESERVED_BACKUPS
            and relative.removesuffix(".before-agent-prefix") in payload_paths | required_paths
        ):
            path = root_path / relative
            if (
                path.is_file()
                and not path.is_symlink()
                and path.resolve().is_relative_to(root_path.resolve())
            ):
                preserved.append({"path": relative, "sha256": file_hash(path)})
                continue
        unrelated.append(row)
    conflicts += ["other server source modification: " + row for row in unrelated]
    for base, public in [
        (runtime["base_url"], False),
        (public_base or manifest["public_base"], True),
    ]:
        health = json.loads(system.get(base, "health", public))
        if health.get("status") != "ok" or health.get("name") != "yugan-agent":
            raise UpdateError("Agent health identity mismatch")
        system.get(base, "", public)
    schema = json.loads(system.get(runtime["base_url"], "openapi.json"))
    missing = sorted(set(manifest["required_api_paths"]) - set(schema.get("paths", {})))
    conflicts += ["missing API: " + path for path in missing]
    report = {
        "release_id": manifest["release_id"],
        "ready": not conflicts,
        "hostname": socket.gethostname(),
        "os": sys.platform,
        "service": runtime["service"],
        "project_root": runtime["root"],
        "python": runtime["python"],
        "python_version": runtime["python_version"],
        "module_origin": runtime["module_origin"],
        "dependencies": runtime["dependencies"],
        "local_base": runtime["base_url"],
        "public_base": public_base or manifest["public_base"],
        "git": git,
        "preserved_untracked_files": preserved,
        "prerequisite_checks": [
            {"path": item["path"], "state": prerequisite_state(root_path, item)}
            for item in manifest["required_files"]
        ],
        "nginx": nginx,
        "changes": changes,
        "conflicts": conflicts,
        "backup_parent": str(BACKUPS / manifest["release_id"]),
        "data_migration": False,
        "only_restarted_service": runtime["service"],
        "health_before": "ok",
        "env_and_user_data": "not copied, printed or modified; process env used only in memory",
    }
    return runtime, report


def wait_health(system, base):
    last_error = None
    deadline = time.monotonic() + 20
    for _ in range(20):
        try:
            data = json.loads(system.get(base, "health"))
            if data.get("status") == "ok" and data.get("name") == "yugan-agent":
                return
        except Exception as error:
            last_error = error
        if time.monotonic() >= deadline:
            break
        time.sleep(0.5)
    raise UpdateError("Agent health did not recover") from last_error


def verify_running(system, runtime, folder, manifest, public_base):
    wait_health(system, runtime["base_url"])
    for base, public in [(runtime["base_url"], False), (public_base, True)]:
        for item in manifest["files"]:
            if "/web/" not in item["path"]:
                continue
            name = item["path"].split("/web/", 1)[1]
            route = "" if name == "index.html" else "static/" + name
            if digest(system.get(base, route, public)) != item["sha256"]:
                raise UpdateError("Served asset mismatch: " + name)
        health = json.loads(system.get(base, "health", public))
        if health.get("status") != "ok":
            raise UpdateError("Public/local health failed")
    html = system.get(public_base, "", True).decode("utf-8")
    for marker in ["model-vendor", "view-model-advanced", "magnetic-strength-slider"]:
        if marker not in html:
            raise UpdateError("Model settings feature missing: " + marker)
    schema = json.loads(system.get(runtime["base_url"], "openapi.json"))
    if not set(manifest["required_api_paths"]) <= set(schema.get("paths", {})):
        raise UpdateError("A required Agent API is missing after update")
    return {
        "health_after": "ok",
        "assets_match": True,
        "settings_markup": True,
        "paid_api_test": "not executed",
        "real_browser_test": "not executed on server",
    }


def rollback_record(system, backup):
    record_path = backup / "record.json"
    record = json.loads(record_path.read_text("utf-8"))
    root = Path(record["root"]).resolve()
    # Validate the entire recovery plan before stopping anything or restoring any file.
    restores = []
    for relative in record["attempted"]:
        item = record["files"][relative]
        target = safe_target(root, relative)
        current = file_hash(target)
        if current not in {item["before_sha256"], item["sha256"]}:
            raise UpdateError("Rollback conflict; manual review required: " + relative)
        original = backup / "files" / relative
        if item["before_sha256"] is not None and file_hash(original) != item["before_sha256"]:
            raise UpdateError("Rollback backup checksum mismatch: " + relative)
        restores.append((item, target, original))
    if record["state"] == "rolled_back":
        return {"state": "already_rolled_back", "backup": str(backup)}
    record["state"] = "rolling_back"
    save_record(record_path, record)
    if restores:
        system.service("stop", record["service"])
    for item, target, original in restores:
        if item["before_sha256"] is None:
            if target.exists():
                target.unlink()  # Only a package-added file with the exact deployed hash.
        else:
            atomic_bytes(target, original.read_bytes(), item["mode"], item["uid"], item["gid"])
    system.service("start", record["service"])
    wait_health(system, record["base_url"])
    record["state"] = "rolled_back"
    save_record(record_path, record)
    return {"state": "rolled_back", "backup": str(backup), "service": record["service"]}


def apply_update(system, folder, manifest, runtime, report, backups=BACKUPS):
    if not report["ready"]:
        raise UpdateError("Preflight conflicts; nothing was changed")
    parent = backups / manifest["release_id"]
    for old in parent.glob("*/record.json"):
        previous = json.loads(old.read_text("utf-8"))
        if previous["state"] in {"applying", "rolling_back", "rollback_failed"}:
            raise UpdateError("Unfinished update exists; review/rollback: " + str(old.parent))
    pending = [item for item in report["changes"] if item["state"] == "pending"]
    if not pending:
        return {
            "state": "already_current",
            **verify_running(system, runtime, folder, manifest, report["public_base"]),
        }
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup = Path(
        tempfile.mkdtemp(prefix=datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ-"), dir=parent)
    )
    os.chmod(backup, 0o700)
    root = Path(runtime["root"])
    record = {
        "release_id": manifest["release_id"],
        "root": str(root),
        "service": runtime["service"],
        "base_url": runtime["base_url"],
        "state": "preparing",
        "files": {},
        "attempted": [],
        "before_commit": report["git"]["commit"],
        "config_backups": [],
    }
    owner = (root / "src/yugan_agent").stat()
    for item in pending:
        target = safe_target(root, item["path"])
        if file_hash(target) != item["current_sha256"]:
            raise UpdateError("Source changed after preflight: " + item["path"])
        original = target.stat() if target.exists() else owner
        record["files"][item["path"]] = {
            **item,
            "before_sha256": item["current_sha256"],
            "mode": stat.S_IMODE(original.st_mode) if target.exists() else 0o644,
            "uid": original.st_uid,
            "gid": original.st_gid,
        }
        if target.exists():
            atomic_bytes(backup / "files" / item["path"], target.read_bytes(), 0o600)
    props = runtime["properties"]
    configs = [
        props.get("FragmentPath", ""),
        *props.get("DropInPaths", "").split(),
        *report["nginx"]["config_paths"],
    ]
    for name in dict.fromkeys(path for path in configs if path):
        path = Path(name)
        if path.is_absolute() and path.is_file():
            dest = backup / "config" / (digest(str(path).encode())[:12] + "-" + path.name)
            atomic_bytes(dest, path.read_bytes(), 0o600)
            record["config_backups"].append(str(path))
    save_record(backup / "preflight.json", report)
    save_record(backup / "record.json", record)
    since = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    try:
        record["state"] = "applying"
        save_record(backup / "record.json", record)
        system.service("stop", runtime["service"])
        # Dependencies first, HTML last; the single Agent is stopped to avoid mixed versions.
        pending.sort(key=lambda item: item["path"].endswith("web/index.html"))
        for item in pending:
            target = safe_target(root, item["path"])
            original = record["files"][item["path"]]
            if file_hash(target) != original["before_sha256"]:
                raise UpdateError("File changed during deployment: " + item["path"])
            record["attempted"].append(item["path"])
            save_record(backup / "record.json", record)
            atomic_bytes(
                target,
                (folder / "payload" / item["path"]).read_bytes(),
                original["mode"],
                original["uid"],
                original["gid"],
            )
        system.service("start", runtime["service"])
        verified = verify_running(system, runtime, folder, manifest, report["public_base"])
        record["state"] = "applied"
        record["verification"] = verified
        record["logs"] = system.logs(runtime["service"], since)
        save_record(backup / "record.json", record)
        return {
            "state": "applied",
            "release_id": manifest["release_id"],
            "backup": str(backup),
            "service": runtime["service"],
            **verified,
            "logs": record["logs"],
            "browser_model_resync": "reopen the Agent console",
        }
    except BaseException as error:
        try:
            rollback_record(system, backup)
        except BaseException as rollback_error:
            record["state"] = "rollback_failed"
            save_record(backup / "record.json", record)
            raise UpdateError(
                "Automatic rollback incomplete; backup: " + str(backup)
            ) from rollback_error
        raise UpdateError("Update failed and was rolled back; backup: " + str(backup)) from error


@contextlib.contextmanager
def deployment_lock():
    import fcntl

    with open("/run/lock/yugan-agent-update.lock", "a", encoding="utf-8") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise UpdateError("Another Agent update/rollback is running") from None
        yield


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inspect", "apply", "rollback"])
    parser.add_argument("--service")
    parser.add_argument("--root")
    parser.add_argument("--public-base")
    parser.add_argument("--confirm", help="Exact release ID; obtain user approval before apply")
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args(argv)
    if sys.platform != "linux" or os.geteuid() != 0:
        raise UpdateError(
            "Run this server script with sudo on Linux; local packaging needs no sudo"
        )
    system = LinuxSystem()
    folder = Path(__file__).resolve().parent
    manifest = load_bundle(folder)
    if args.action == "rollback":
        if not args.backup:
            parser.error("--backup is required")
        backup = args.backup.resolve()
        if not backup.is_relative_to(BACKUPS.resolve()) or not (backup / "record.json").is_file():
            raise UpdateError("Backup must be an existing Agent transaction under " + str(BACKUPS))
        with deployment_lock():
            result = rollback_record(system, backup)
    elif args.action == "inspect":
        _, result = preflight(system, folder, manifest, args.service, args.root, args.public_base)
    else:
        if args.confirm != manifest["release_id"]:
            raise UpdateError(
                "No update applied; inspect first and pass --confirm " + manifest["release_id"]
            )
        with deployment_lock():
            runtime, report = preflight(
                system, folder, manifest, args.service, args.root, args.public_base
            )
            result = apply_update(system, folder, manifest, runtime, report)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result.get("ready") is False else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (UpdateError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        # No environment, command stderr, provider response, or credential is included.
        print(json.dumps({"state": "stopped", "reason": str(error)}, ensure_ascii=False))
        raise SystemExit(1) from None
