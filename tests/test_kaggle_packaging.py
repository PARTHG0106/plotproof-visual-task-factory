import base64
import importlib.util
import io
import json
from pathlib import Path
import zipfile

import pytest

spec = importlib.util.spec_from_file_location("build_kaggle", Path(__file__).parents[1] / "scripts" / "build_kaggle.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def fake_source(tmp_path):
    root = tmp_path / "source"
    for relative in builder.SOURCE_ALLOWLIST + ("notebooks/templates/runtime.py",):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# allowlisted fixture\n", encoding="utf-8")
    (root / "kaggle-nilesh.json").write_text('{"key":"SENTINEL_CREDENTIAL_NEVER_UPLOAD"}')
    (root / ".env").write_text("SECRET=SENTINEL_ENV_NEVER_UPLOAD")
    (root / "unrelated.py").write_text("SENTINEL_UNRELATED_NEVER_UPLOAD")
    return root


def test_bundle_contains_only_allowlisted_files_not_credentials(tmp_path):
    root = fake_source(tmp_path)
    payload, manifest = builder.build_payload(root)
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = set(archive.namelist())
        assert "kaggle-nilesh.json" not in names and ".env" not in names and "unrelated.py" not in names
        assert names == set(builder.SOURCE_ALLOWLIST) | {"kaggle_runtime.py", "requirements-cpu.txt", "bundle-manifest.json"}
        content = b"".join(archive.read(name) for name in names)
        assert b"SENTINEL" not in content
    assert manifest["archive_bytes"] == len(payload)


def test_bundle_reproducible_and_manifest_hashes_change_with_source(tmp_path):
    root = fake_source(tmp_path)
    one, first = builder.build_payload(root)
    two, second = builder.build_payload(root)
    assert one == two and first == second
    (root / "plotproof/core.py").write_text("# changed\n")
    assert builder.build_payload(root)[1]["archive_sha256"] != first["archive_sha256"]


def test_private_cpu_notebook_has_no_gpu_or_credentials(tmp_path):
    root = fake_source(tmp_path)
    output = tmp_path / "notebook"
    launch = builder.build_notebook(output, account="example", slug="plotproof-private-cpu", mode="generate", root=root)
    metadata = json.loads((output / "kernel-metadata.json").read_text())
    notebook = json.loads((output / "plotproof.ipynb").read_text())
    assert metadata["is_private"] is True and metadata["enable_gpu"] is False and metadata["enable_tpu"] is False
    assert launch["status"] == "built_not_launched"
    assert "--accelerator" not in launch["push_arguments"]
    assert "SENTINEL" not in json.dumps(notebook)
    for cell in notebook["cells"]:
        if cell["cell_type"] == "code":
            compile(cell["source"], "generated-notebook", "exec")


def test_existing_nonempty_notebook_directory_is_not_overwritten(tmp_path):
    root = fake_source(tmp_path)
    output = tmp_path / "existing"; output.mkdir()
    (output / "important.txt").write_text("keep")
    with pytest.raises(ValueError, match="new or empty"):
        builder.build_notebook(output, account="example", slug="private-cpu", mode="generate", root=root)
    assert (output / "important.txt").read_text() == "keep"


def test_gpu_notebook_requires_suite_and_exact_accelerator(tmp_path, monkeypatch):
    root = fake_source(tmp_path)
    monkeypatch.setattr(builder, "discover_t4_identifier", lambda: {"identifier": "NvidiaTeslaT4", "source": "documented-test-fixture"})
    with pytest.raises(ValueError, match="immutable suite"):
        builder.build_notebook(tmp_path / "bad", account="example", slug="private-gpu", mode="evaluate", root=root)
    launch = builder.build_notebook(tmp_path / "gpu", account="example", slug="private-gpu", mode="evaluate",
                                    input_kernel="example/private-cpu", root=root)
    assert launch["push_arguments"][-2:] == ["--accelerator", "NvidiaTeslaT4"]
    metadata = json.loads((tmp_path / "gpu" / "kernel-metadata.json").read_text())
    assert metadata["machine_shape"] == "NvidiaTeslaT4" and metadata["is_private"] is True
    assert metadata["kernel_sources"] == ["example/private-cpu"]


def test_frozen_suite_audit_uses_cpu_and_fresh_interpreter(tmp_path):
    root = fake_source(tmp_path)
    output = tmp_path / "audit"
    launch = builder.build_notebook(output, account="example", slug="private-audit", mode="audit",
                                    input_kernel="example/private-cpu", root=root)
    metadata = json.loads((output / "kernel-metadata.json").read_text())
    notebook = json.loads((output / "plotproof.ipynb").read_text())
    assert metadata["enable_gpu"] is False and metadata["is_private"] is True
    assert launch["job"]["requested_accelerator"] == "CPU"
    assert "subprocess.run" in notebook["cells"][-1]["source"]
    compile(notebook["cells"][-1]["source"], "audit-notebook", "exec")


def test_kernel_import_finds_nested_notebook_mounts_and_rejects_escape(tmp_path, monkeypatch):
    runtime_spec = importlib.util.spec_from_file_location("kaggle_runtime", Path(__file__).parents[1] / "notebooks/templates/runtime.py")
    runtime = importlib.util.module_from_spec(runtime_spec)
    runtime_spec.loader.exec_module(runtime)
    source = tmp_path / "input" / "notebooks" / "owner" / "source"
    source.mkdir(parents=True)
    bundle = source / "plotproof-artifacts.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("data/suites/suite-test/manifest.json", '{"id":"suite-test"}')
    monkeypatch.setattr(runtime, "Path", lambda value: tmp_path / "input" if str(value) == "/kaggle/input" else Path(value))
    destination = tmp_path / "work"
    runtime._import_kernel_suite(destination, None)
    assert (destination / "data/suites/suite-test/manifest.json").exists()
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("data/suites/../../../escaped.json", '{}')
    with pytest.raises(ValueError, match="Unsafe path"):
        runtime._import_kernel_suite(destination, None)


@pytest.fixture
def mounted_runtime(tmp_path, monkeypatch):
    runtime_spec = importlib.util.spec_from_file_location("kaggle_runtime_audit", Path(__file__).parents[1] / "notebooks/templates/runtime.py")
    runtime = importlib.util.module_from_spec(runtime_spec)
    runtime_spec.loader.exec_module(runtime)
    source = tmp_path / "input" / "notebooks" / "owner" / "source"
    source.mkdir(parents=True)
    monkeypatch.setattr(runtime, "Path", lambda value: tmp_path / "input" if str(value) == "/kaggle/input" else Path(value))
    return runtime, source / "plotproof-artifacts.zip", tmp_path / "work"


@pytest.mark.parametrize("unsafe", [
    "data/suites/../manifest.json",
    "data/suites/suite-test/../../manifest.json",
    "data/suites/suite-test/images\\escaped.png",
])
def test_kernel_import_rejects_unsafe_paths_before_writing_any_members(mounted_runtime, unsafe):
    runtime, bundle, destination = mounted_runtime
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("data/suites/suite-test/manifest.json", '{"id":"suite-test"}')
        # ZipInfo normally normalizes backslashes on Windows; retain hostile bytes.
        member = zipfile.ZipInfo("placeholder")
        member.filename = unsafe
        archive.writestr(member, '{}')
    with pytest.raises(ValueError, match="Unsafe path"):
        runtime._import_kernel_suite(destination, None)
    assert not destination.exists()


def test_kernel_import_rejects_duplicate_members_without_overwriting(mounted_runtime):
    runtime, bundle, destination = mounted_runtime
    name = "data/suites/suite-test/manifest.json"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr(name, '{"id":"suite-test"}')
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr(name, '{"id":"different"}')
    with pytest.raises(ValueError, match="Duplicate"):
        runtime._import_kernel_suite(destination, None)
    assert not destination.exists()


def test_kernel_import_preserves_existing_frozen_suite(mounted_runtime):
    runtime, bundle, destination = mounted_runtime
    existing = destination / "data/suites/suite-test/manifest.json"
    existing.parent.mkdir(parents=True)
    existing.write_text("keep")
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("data/suites/suite-test/manifest.json", '{"id":"suite-test"}')
    with pytest.raises(ValueError, match="existing"):
        runtime._import_kernel_suite(destination, None)
    assert existing.read_text() == "keep"


@pytest.mark.parametrize("quota", ["members", "member_bytes", "total_bytes"])
def test_kernel_import_preflights_quotas_before_creating_frozen_paths(mounted_runtime, monkeypatch, quota):
    runtime, bundle, destination = mounted_runtime
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data/suites/suite-test/manifest.json", "123456")
        archive.writestr("data/suites/suite-test/tasks.jsonl", "123456")
    if quota == "members":
        monkeypatch.setattr(runtime, "MAX_IMPORT_MEMBERS", 1)
        message = "member count"
    elif quota == "member_bytes":
        monkeypatch.setattr(runtime, "MAX_IMPORT_MEMBER_BYTES", 5)
        message = "individual uncompressed"
    else:
        monkeypatch.setattr(runtime, "MAX_IMPORT_TOTAL_BYTES", 10)
        message = "total uncompressed"
    with pytest.raises(ValueError, match=message):
        runtime._import_kernel_suite(destination, None)
    assert not destination.exists()
    assert not list(destination.parent.glob(".plotproof-import-*"))


def test_kernel_import_streams_a_supported_400_group_file_layout(mounted_runtime, monkeypatch):
    runtime, bundle, destination = mounted_runtime
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data/suites/suite-test/manifest.json", '{"id":"suite-test","group_count":400}')
        archive.writestr("data/suites/suite-test/tasks.jsonl", "{}\n" * 1200)
        for index in range(1200):
            archive.writestr(f"data/suites/suite-test/images/task-{index}.png", b"image-fixture")
            archive.writestr(f"data/suites/suite-test/render/task-{index}.json", "{}")

    def forbidden_whole_member_read(*args, **kwargs):
        raise AssertionError("Archive import must stream members, not retain complete archive contents")

    monkeypatch.setattr(zipfile.ZipFile, "read", forbidden_whole_member_read)
    runtime._import_kernel_suite(destination, "suite-test")
    suite = destination / "data/suites/suite-test"
    assert len(list((suite / "images").glob("*.png"))) == 1200
    assert len(list((suite / "render").glob("*.json"))) == 1200
    assert (suite / "images/task-1199.png").read_bytes() == b"image-fixture"
    assert not list(destination.parent.glob(".plotproof-import-*"))


@pytest.mark.parametrize("failure", ["crc", "read"])
def test_kernel_import_read_failures_clean_staging_and_preserve_frozen_suites(mounted_runtime, monkeypatch, failure):
    runtime, bundle, destination = mounted_runtime
    existing = destination / "data/suites/keep-suite/manifest.json"
    existing.parent.mkdir(parents=True)
    existing.write_text("keep")
    marker = b"unique-image-fixture-for-crc-check"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("data/suites/suite-test/manifest.json", '{"id":"suite-test"}')
        archive.writestr("data/suites/suite-test/images/task.png", marker)
    if failure == "crc":
        contents = bytearray(bundle.read_bytes())
        offset = contents.index(marker)
        contents[offset] ^= 1
        bundle.write_bytes(contents)
        expected = zipfile.BadZipFile
    else:
        original_open = zipfile.ZipFile.open

        def interrupted_open(archive, member, *args, **kwargs):
            if getattr(member, "filename", str(member)).endswith("task.png"):
                raise OSError("Simulated archive read failure")
            return original_open(archive, member, *args, **kwargs)

        monkeypatch.setattr(zipfile.ZipFile, "open", interrupted_open)
        expected = OSError
    with pytest.raises(expected):
        runtime._import_kernel_suite(destination, None)
    assert existing.read_text() == "keep"
    assert not (destination / "data/suites/suite-test").exists()
    assert not list(destination.parent.glob(".plotproof-import-*"))


def test_kernel_import_checks_actual_stream_size_and_bounds_each_read(mounted_runtime, monkeypatch):
    runtime, bundle, destination = mounted_runtime
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("data/suites/suite-test/manifest.json", "{}")
    read_sizes = []

    class DishonestStream(io.BytesIO):
        def read(self, size=-1):
            read_sizes.append(size)
            return super().read(size)

    monkeypatch.setattr(zipfile.ZipFile, "open", lambda *args, **kwargs: DishonestStream(b"12345"))
    with pytest.raises(ValueError, match="size differs"):
        runtime._import_kernel_suite(destination, None)
    assert read_sizes and all(0 < size <= runtime.IMPORT_CHUNK_BYTES for size in read_sizes)
    assert not destination.exists()
    assert not list(destination.parent.glob(".plotproof-import-*"))


@pytest.mark.parametrize("bound", ["MAX_IMPORT_MEMBER_BYTES", "MAX_IMPORT_TOTAL_BYTES"])
def test_kernel_import_enforces_quotas_on_actual_bytes_not_just_headers(mounted_runtime, monkeypatch, bound):
    runtime, bundle, destination = mounted_runtime
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("data/suites/suite-test/manifest.json", "{}")
    monkeypatch.setattr(runtime, bound, 2)
    monkeypatch.setattr(zipfile.ZipFile, "open", lambda *args, **kwargs: io.BytesIO(b"12345"))
    with pytest.raises(ValueError, match="actual uncompressed size"):
        runtime._import_kernel_suite(destination, None)
    assert not destination.exists()
    assert not list(destination.parent.glob(".plotproof-import-*"))


def test_kernel_import_rejects_adding_new_files_to_an_existing_suite(mounted_runtime):
    runtime, bundle, destination = mounted_runtime
    existing = destination / "data/suites/suite-test/manifest.json"
    existing.parent.mkdir(parents=True)
    existing.write_text("keep")
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("data/suites/suite-test/images/new.png", b"new-content")
    with pytest.raises(ValueError, match="already exists"):
        runtime._import_kernel_suite(destination, None)
    assert existing.read_text() == "keep"
    assert not (existing.parent / "images").exists()


def test_kernel_import_rejects_archive_symlinks_before_staging(mounted_runtime):
    runtime, bundle, destination = mounted_runtime
    link = zipfile.ZipInfo("data/suites/suite-test/images/linked.png")
    link.external_attr = 0o120777 << 16
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr(link, "outside-file")
    with pytest.raises(ValueError, match="Unsafe path"):
        runtime._import_kernel_suite(destination, None)
    assert not destination.exists()


def test_kernel_import_rolls_back_if_publishing_another_suite_fails(mounted_runtime, monkeypatch):
    runtime, bundle, destination = mounted_runtime
    with zipfile.ZipFile(bundle, "w") as archive:
        for name in ("suite-first", "suite-second"):
            archive.writestr(f"data/suites/{name}/manifest.json", json.dumps({"id": name}))
    original_rename = runtime.os.rename
    attempts = []

    def interrupted_rename(source, target):
        attempts.append((source, target))
        if len(attempts) == 2:
            raise OSError("Simulated publish failure")
        return original_rename(source, target)

    monkeypatch.setattr(runtime.os, "rename", interrupted_rename)
    with pytest.raises(OSError, match="publish failure"):
        runtime._import_kernel_suite(destination, None)
    assert not (destination / "data/suites/suite-first").exists()
    assert not (destination / "data/suites/suite-second").exists()
    assert not list(destination.parent.glob(".plotproof-import-*"))
