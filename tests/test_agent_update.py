"""Exercise delta transactions in temporary directories, never a real service or user DB."""

import importlib.util
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest


def module(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    spec.loader.exec_module(result)
    return result


updater = module("agent_update")
archive_guard = module("agent_archive")
builder = module("build_agent_update")


class FakeSystem:
    def __init__(self, root, manifest):
        self.root = root
        self.manifest = manifest
        self.calls = []
        self.fail_start = False
        self.bad_asset = False
        self.dirty = []

    def discover(self, service=None, root=None):
        return {
            "root": str(self.root),
            "service": "verified-agent.service",
            "python": "/venv/python",
            "python_version": [3, 12, 0],
            "dependencies": {},
            "module_origin": "verified/source",
            "base_url": "http://127.0.0.1:18020",
            "properties": {
                "FragmentPath": str(self.root / "service.conf"),
                "DropInPaths": "",
            },
        }

    def nginx(self, base):
        return {"valid": True, "config_paths": [str(self.root / "nginx.conf")]}

    def git(self, root):
        return {"commit": "original-commit", "source_changes": self.dirty, "repository": True}

    def get(self, base, relative, public=False):
        if relative == "health":
            return b'{"status":"ok","name":"yugan-agent"}'
        if relative == "openapi.json":
            return json.dumps(
                {"paths": dict.fromkeys(self.manifest["required_api_paths"], {})}
            ).encode()
        path = (
            self.root / "src/yugan_agent/web/index.html"
            if not relative
            else self.root / "src/yugan_agent/web" / relative.removeprefix("static/")
        )
        if self.bad_asset and public and relative:
            return b"wrong served bytes"
        return path.read_bytes()

    def service(self, action, service):
        self.calls.append((action, service))
        if (
            self.fail_start
            and action == "start"
            and (self.root / "src/yugan_agent/model_catalog.py").exists()
        ):
            self.fail_start = False
            raise updater.UpdateError("simulated new startup failure")

    def logs(self, service, since):
        return {"agent_new_error_lines": 0, "nginx_agent_new_error_lines": 0}


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    root = tmp_path / "running-project"
    bundle = tmp_path / "unpacked-tar-gz"
    root.mkdir()
    bundle.mkdir()
    old = {
        "src/yugan_agent/web/index.html": b"old-page",
        "src/yugan_agent/web/app.js": b"old-app",
    }
    new = {
        "src/yugan_agent/web/index.html": (
            b"model-vendor view-model-advanced magnetic-strength-slider"
        ),
        "src/yugan_agent/web/app.js": b"new-app",
        "src/yugan_agent/model_catalog.py": b"UPDATED = True\n",
    }
    for relative, data in old.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    required = root / "src/yugan_agent/api.py"
    required.write_bytes(b"existing-api")
    (root / ".env").write_bytes(b"TEST_ONLY_SECRET=must-stay\n")
    (root / "memory.db").write_bytes(b"test-user-data-must-stay")
    (root / "service.conf").write_bytes(b"Environment=TEST_ONLY_SECRET=inline\n")
    (root / "nginx.conf").write_bytes(b"test-nginx-must-not-change")
    manifest = {
        "schema": 1,
        "archive_format": "tar.gz",
        "release_id": "test-agent-update",
        "files": [],
        "delete": [],
        "data_migration": False,
        "public_base": "https://site.test/agent/",
        "required_api_paths": ["/api/auth/status", "/api/support-model/active"],
        "required_files": [
            {"path": "src/yugan_agent/api.py", "sha256": updater.file_hash(required)}
        ],
    }
    for relative, data in new.items():
        path = bundle / "payload" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        manifest["files"].append(
            {
                "path": relative,
                "operation": "replace" if relative in old else "add",
                "before_sha256": updater.digest(old[relative]) if relative in old else None,
                "sha256": updater.digest(data),
                "size": len(data),
            }
        )
    (bundle / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    refresh_sums(bundle)
    system = FakeSystem(root, manifest)
    monkeypatch.setattr(updater.time, "sleep", lambda _: None)
    return root, bundle, manifest, system, old, tmp_path / "backups"


def refresh_sums(bundle):
    entries = [path for path in bundle.rglob("*") if path.is_file() and path.name != "SHA256SUMS"]
    (bundle / "SHA256SUMS").write_bytes(
        "".join(
            f"{updater.file_hash(path)}  {path.relative_to(bundle).as_posix()}\n"
            for path in sorted(entries)
        ).encode()
    )


def deploy(fixture):
    root, bundle, manifest, system, _, backups = fixture
    runtime, report = updater.preflight(system, bundle, manifest)
    return updater.apply_update(system, bundle, manifest, runtime, report, backups)


def assert_original(fixture):
    root, _, _, _, old, _ = fixture
    for relative, data in old.items():
        assert (root / relative).read_bytes() == data
    assert not (root / "src/yugan_agent/model_catalog.py").exists()
    assert (root / ".env").read_bytes() == b"TEST_ONLY_SECRET=must-stay\n"
    assert (root / "memory.db").read_bytes() == b"test-user-data-must-stay"


def test_inspect_is_read_only_and_package_checks_pass(fixture):
    root, bundle, manifest, system, _, backups = fixture
    assert updater.load_bundle(bundle) == manifest
    _, report = updater.preflight(system, bundle, manifest)
    assert report["ready"] is True
    assert system.calls == []
    assert not backups.exists()
    assert_original(fixture)


def test_apply_only_touches_manifest_and_repeat_is_noop(fixture):
    root, bundle, manifest, system, _, _ = fixture
    result = deploy(fixture)
    assert result["state"] == "applied"
    assert system.calls == [("stop", "verified-agent.service"), ("start", "verified-agent.service")]
    assert (root / ".env").read_bytes() == b"TEST_ONLY_SECRET=must-stay\n"
    assert (root / "memory.db").read_bytes() == b"test-user-data-must-stay"
    backup = Path(result["backup"])
    assert not list(backup.rglob(".env"))
    assert not list(backup.rglob("memory.db"))
    assert len(list((backup / "config").iterdir())) == 2
    for item in manifest["files"]:
        assert updater.file_hash(root / item["path"]) == item["sha256"]
    calls = list(system.calls)
    assert deploy(fixture)["state"] == "already_current"
    assert system.calls == calls
    assert updater.rollback_record(system, backup)["state"] == "rolled_back"
    assert_original(fixture)
    calls = list(system.calls)
    assert updater.rollback_record(system, backup)["state"] == "already_rolled_back"
    assert system.calls == calls


@pytest.mark.parametrize("kind", ["existing-source", "new-file-exists", "required", "other-dirty"])
def test_unknown_server_changes_stop_before_service_or_file_writes(fixture, kind):
    root, bundle, manifest, system, _, backups = fixture
    if kind == "other-dirty":
        system.dirty = [" M src/yugan_agent/other_business.py"]
    else:
        name = {
            "existing-source": "web/app.js",
            "new-file-exists": "model_catalog.py",
            "required": "api.py",
        }[kind]
        (root / "src/yugan_agent" / name).write_bytes(b"server-only-changes")
    runtime, report = updater.preflight(system, bundle, manifest)
    assert report["ready"] is False
    with pytest.raises(updater.UpdateError, match="Preflight conflicts"):
        updater.apply_update(system, bundle, manifest, runtime, report, backups)
    assert system.calls == []
    assert not backups.exists()


@pytest.mark.parametrize("kind", ["startup", "asset"])
def test_failure_automatically_rolls_back_exact_files_and_preserves_data(fixture, kind):
    _, _, _, system, _, backups = fixture
    system.fail_start = kind == "startup"
    system.bad_asset = kind == "asset"
    with pytest.raises(updater.UpdateError, match="was rolled back"):
        deploy(fixture)
    assert_original(fixture)
    records = list(backups.rglob("record.json"))
    assert len(records) == 1
    assert json.loads(records[0].read_text())["state"] == "rolled_back"
    assert all(service == "verified-agent.service" for _, service in system.calls)


def test_mid_copy_failure_recovers_even_the_attempted_unwritten_file(fixture, monkeypatch):
    root, _, _, _, _, _ = fixture
    original = updater.atomic_bytes
    raised = False

    def fail_once(path, *args, **kwargs):
        nonlocal raised
        if path == root / "src/yugan_agent/web/index.html" and not raised:
            raised = True
            raise OSError("simulated disk write failure")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(updater, "atomic_bytes", fail_once)
    with pytest.raises(updater.UpdateError, match="was rolled back"):
        deploy(fixture)
    assert_original(fixture)


def test_rollback_preserves_later_human_changes(fixture):
    root, _, _, system, _, _ = fixture
    result = deploy(fixture)
    target = root / "src/yugan_agent/web/app.js"
    target.write_bytes(b"human-edit-after-release")
    calls = list(system.calls)
    with pytest.raises(updater.UpdateError, match="Rollback conflict"):
        updater.rollback_record(system, Path(result["backup"]))
    assert target.read_bytes() == b"human-edit-after-release"
    assert system.calls == calls


@pytest.mark.parametrize(
    "relative",
    [
        "../.env",
        "/etc/passwd",
        "src/yugan_agent/../../.env",
        "src/yugan_agent/.env",
        "src/yugan_agent/memory.db",
    ],
)
def test_path_guard_rejects_private_files_and_escapes(tmp_path, relative):
    with pytest.raises(updater.UpdateError):
        updater.safe_target(tmp_path, relative)


def test_corrupt_package_or_unlisted_file_is_rejected(fixture):
    _, bundle, _, _, _, _ = fixture
    path = bundle / "payload/src/yugan_agent/web/app.js"
    path.write_bytes(b"tampered")
    with pytest.raises(updater.UpdateError, match="checksum"):
        updater.load_bundle(bundle)
    refresh_sums(bundle)
    with pytest.raises(updater.UpdateError, match="differs from manifest"):
        updater.load_bundle(bundle)


def test_unlisted_archive_content_and_data_migration_are_rejected(fixture):
    _, bundle, manifest, _, _, _ = fixture
    extra = bundle / "unlisted.txt"
    extra.write_text("unexpected")
    with pytest.raises(updater.UpdateError, match="Unlisted"):
        updater.load_bundle(bundle)
    extra.unlink()
    manifest["data_migration"] = True
    (bundle / "manifest.json").write_text(json.dumps(manifest))
    refresh_sums(bundle)
    with pytest.raises(updater.UpdateError, match="Data migrations"):
        updater.load_bundle(bundle)


def test_incomplete_transaction_is_not_treated_as_success(fixture):
    _, _, _, system, _, _ = fixture
    result = deploy(fixture)
    backup = Path(result["backup"])
    record_path = backup / "record.json"
    record = json.loads(record_path.read_text())
    record["state"] = "applying"
    updater.save_record(record_path, record)
    calls = list(system.calls)
    with pytest.raises(updater.UpdateError, match="Unfinished update"):
        deploy(fixture)
    assert system.calls == calls


@pytest.fixture
def build_project(tmp_path, monkeypatch):
    root = tmp_path / "source-project"
    files = {
        "scripts/agent_update.py": Path(updater.__file__).read_bytes(),
        "scripts/agent_archive.py": Path(archive_guard.__file__).read_bytes(),
        "src/yugan_agent/__init__.py": b"",
        "src/yugan_agent/api.py": b"existing-api",
        "src/yugan_agent/config.py": b"existing-config",
        "src/yugan_agent/web/index.html": b'<script src="static/app.js"></script>',
        "src/yugan_agent/web/app.js": b"new-app",
        "src/yugan_agent/web/model-bridge.html": b"existing-bridge",
        ".env": b"TEST_ONLY_SECRET=must-not-be-in-archive",
        "memory.db": b"private-data-must-not-be-in-archive",
    }
    for relative, data in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    monkeypatch.setattr(builder, "ROOT", root)
    monkeypatch.setattr(builder, "RUNTIME", ["src/yugan_agent/web/app.js"])
    monkeypatch.setattr(builder, "base_bytes", lambda *_: b"old-app")
    monkeypatch.setattr(
        builder,
        "git",
        lambda *args: subprocess.CompletedProcess(args, 0, stdout=b"a" * 40 + b"\n"),
    )
    return root, tmp_path / "update.tar.gz"


def test_builder_tar_gz_contains_only_allowlisted_payload_and_verified_scripts(build_project):
    _, output = build_project
    result = builder.build(output, "test-built-update")
    assert result["sha256"] == updater.file_hash(output)
    assert output.with_name(output.name + ".sha256").read_text().startswith(result["sha256"])
    assert archive_guard.verify_checksum(output) == result["sha256"]
    with tarfile.open(output, "r:gz") as archive:
        archive_guard.check_members(archive)
        names = archive.getnames()
        assert len(names) == len(set(names))
        assert "payload/src/yugan_agent/web/app.js" in names
        assert not any(".env" in name or "memory.db" in name for name in names)
        for script in ["preflight.sh", "deploy.sh", "rollback.sh"]:
            data = archive.extractfile(script).read()
            assert b"\r" not in data
            assert b"--archive" in data and b"tar.gz" in data
            assert archive.getmember(script).mode == 0o755
        target = output.parent / "unpacked"
    archive_guard.extract_checked(output, target)
    manifest = updater.load_bundle(target)
    assert manifest["delete"] == []
    assert manifest["data_migration"] is False
    assert len(manifest["files"]) == 1


def test_builder_next_delta_requires_changes_and_does_not_overwrite_baseline(build_project):
    _, output = build_project
    builder.build(output, "first-update")
    with pytest.raises(ValueError, match="No runtime changes"):
        builder.build(output.parent / "second.tar.gz", "second-update", baseline=output)
    with pytest.raises(ValueError, match="must not overwrite"):
        builder.build(output, "same-filename", baseline=output)


def test_builder_refuses_private_payload_and_embedded_credential(build_project):
    root, output = build_project
    with pytest.raises(ValueError, match="permitted runtime source"):
        builder.build(output, "private-file", extra_files=[".env"])
    (root / "src/yugan_agent/web/app.js").write_bytes(b"sk-" + b"Z" * 30)
    with pytest.raises(ValueError, match="Potential embedded credential"):
        builder.build(output, "private-key")


@pytest.mark.parametrize(
    "name,kind,mode",
    [
        ("/etc/unsafe", tarfile.REGTYPE, 0o644),
        ("../escaped.py", tarfile.REGTYPE, 0o644),
        ("payload/src/yugan_agent/../../escaped.py", tarfile.REGTYPE, 0o644),
        ("payload\\src\\unsafe.py", tarfile.REGTYPE, 0o644),
        ("C:/unsafe.py", tarfile.REGTYPE, 0o644),
        ("payload/src/yugan_agent/unsafe.py", tarfile.SYMTYPE, 0o644),
        ("payload/src/yugan_agent/unsafe.py", tarfile.LNKTYPE, 0o644),
        ("payload/src/yugan_agent/unsafe.py", tarfile.FIFOTYPE, 0o644),
        ("payload/src/yugan_agent/unsafe.py", tarfile.CHRTYPE, 0o644),
        ("payload/src/yugan_agent/unsafe.py", tarfile.REGTYPE, 0o4777),
        ("payload/src/yugan_agent/.env", tarfile.REGTYPE, 0o644),
        ("payload/src/yugan_agent/memory.db", tarfile.REGTYPE, 0o644),
    ],
)
def test_archive_rejects_unsafe_members_before_any_extraction(tmp_path, name, kind, mode):
    package = tmp_path / "unsafe.tar.gz"
    with tarfile.open(package, "w:gz") as archive:
        first = tarfile.TarInfo("manifest.json")
        first.mode = 0o644
        first.size = 2
        archive.addfile(first, io.BytesIO(b"{}"))
        unsafe = tarfile.TarInfo(name)
        unsafe.type, unsafe.mode = kind, mode
        if kind in {tarfile.SYMTYPE, tarfile.LNKTYPE}:
            unsafe.linkname = "../../outside"
        archive.addfile(unsafe, io.BytesIO())
    destination = tmp_path / "staging"
    with pytest.raises(ValueError):
        archive_guard.extract_checked(package, destination)
    assert not destination.exists()


def test_archive_rejects_duplicate_names_and_directory_collisions(tmp_path):
    for second_name in ["manifest.json", "manifest.json/child.py"]:
        package = tmp_path / "duplicate.tar.gz"
        with tarfile.open(package, "w:gz") as archive:
            for name in ["manifest.json", second_name]:
                item = tarfile.TarInfo(name)
                item.mode = 0o644
                archive.addfile(item, io.BytesIO())
        with pytest.raises(ValueError):
            archive_guard.extract_checked(package, tmp_path / "staging")
    assert not (tmp_path / "staging").exists()


def test_archive_refuses_overwrite_and_validates_compressed_integrity(build_project):
    _, package = build_project
    builder.build(package, "test-compression")
    stage = package.parent / "staging"
    stage.mkdir()
    sentinel = stage / "keep.txt"
    sentinel.write_bytes(b"preserve")
    with pytest.raises(ValueError, match="empty staging"):
        archive_guard.extract_checked(package, stage)
    assert sentinel.read_bytes() == b"preserve"
    package.write_bytes(package.read_bytes()[:-9])
    with pytest.raises((EOFError, OSError)):
        archive_guard.extract_checked(package, package.parent / "other")
    assert not (package.parent / "other").exists()
    with pytest.raises(ValueError, match="SHA-256"):
        archive_guard.verify_checksum(package)


def test_builder_rejects_non_tar_gz_output(build_project):
    _, output = build_project
    with pytest.raises(ValueError, match=".tar.gz extension"):
        builder.build(output.with_name("invalid.bin"), "invalid-extension")


@pytest.mark.parametrize("ending", ["lf", "crlf", "mixed"])
def test_reviewed_static_prerequisites_accept_only_newline_equivalence(fixture, ending):
    root, bundle, manifest, system, _, backups = fixture
    snapshots = {}
    for relative in sorted(updater.NEWLINE_PREREQUISITES):
        local = b"static-content\r\nunchanged-second-line\r\n\r\n"
        canonical = local.replace(b"\r\n", b"\n")
        actual = {
            "lf": canonical,
            "crlf": local,
            "mixed": canonical[:-1] + b"\r\n",
        }[ending]
        path = root / relative
        path.write_bytes(actual)
        snapshots[relative] = actual
        manifest["required_files"].append(
            {
                "path": relative,
                "sha256": updater.digest(local),
                "sha256_lf": updater.digest(canonical),
            }
        )
    runtime, report = updater.preflight(system, bundle, manifest)
    assert report["ready"]
    expected = "exact" if ending == "crlf" else "line_endings_equivalent"
    assert all(
        row["state"] == expected
        for row in report["prerequisite_checks"]
        if row["path"] in snapshots
    )
    result = updater.apply_update(system, bundle, manifest, runtime, report, backups)
    updater.rollback_record(system, Path(result["backup"]))
    assert all((root / name).read_bytes() == data for name, data in snapshots.items())


def test_static_content_changes_and_other_source_files_still_conflict(fixture):
    root, bundle, manifest, system, _, _ = fixture
    path = root / "src/yugan_agent/web/model-bridge.html"
    path.write_bytes(b"server-specific-content\n")
    manifest["required_files"].append(
        {
            "path": "src/yugan_agent/web/model-bridge.html",
            "sha256": updater.digest(b"local-content\r\n"),
            "sha256_lf": updater.digest(b"local-content\n"),
        }
    )
    api = manifest["required_files"][0]
    api["sha256"] = updater.digest(b"existing-api\r\n")
    api["sha256_lf"] = updater.digest(b"existing-api\n")
    (root / api["path"]).write_bytes(b"existing-api\n")
    (root / "src/yugan_agent/web/app.js").write_bytes(b"old-app\r\n")
    _, report = updater.preflight(system, bundle, manifest)
    assert not report["ready"]
    assert "prerequisite: src/yugan_agent/web/model-bridge.html" in report["conflicts"]
    assert "prerequisite: src/yugan_agent/api.py" in report["conflicts"]
    assert "src/yugan_agent/web/app.js" in report["conflicts"]
    assert not system.calls


def test_three_reviewed_untracked_files_are_preserved_through_apply_and_rollback(fixture):
    root, bundle, manifest, system, _, backups = fixture
    bridge = root / "src/yugan_agent/web/model-bridge.html"
    bridge.write_bytes(b"unchanged-bridge")
    manifest["required_files"].append(
        {"path": bridge.relative_to(root).as_posix(), "sha256": updater.file_hash(bridge)}
    )
    manifest["preserve_untracked"] = sorted(updater.PRESERVED_BACKUPS)
    snapshots = {}
    for relative in manifest["preserve_untracked"]:
        data = ("old-file-to-preserve:" + relative).encode()
        (root / relative).write_bytes(data)
        snapshots[relative] = data
    system.dirty = ["?? " + name for name in snapshots]
    runtime, report = updater.preflight(system, bundle, manifest)
    assert report["ready"] and len(report["preserved_untracked_files"]) == 3
    result = updater.apply_update(system, bundle, manifest, runtime, report, backups)
    assert all((root / name).read_bytes() == data for name, data in snapshots.items())
    updater.rollback_record(system, Path(result["backup"]))
    assert all((root / name).read_bytes() == data for name, data in snapshots.items())


@pytest.mark.parametrize("kind", ["tracked", "directory", "unknown-name"])
def test_preservation_does_not_hide_other_changes(fixture, kind):
    root, bundle, manifest, system, _, _ = fixture
    relative = "src/yugan_agent/web/app.js.before-agent-prefix"
    manifest["preserve_untracked"] = [relative]
    status = "?? "
    if kind == "tracked":
        status = " M "
        (root / relative).write_bytes(b"modified-tracked-file")
    elif kind == "directory":
        (root / relative).mkdir()
    else:
        relative = "src/yugan_agent/web/other.js.before-agent-prefix"
        (root / relative).write_bytes(b"unreviewed-file")
        manifest["preserve_untracked"].append(relative)
    system.dirty = [status + relative]
    _, report = updater.preflight(system, bundle, manifest)
    assert not report["ready"]
    assert not report["preserved_untracked_files"]
    assert not system.calls
