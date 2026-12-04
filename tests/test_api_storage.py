"""End-to-end artifact checks, independent of a model service."""
from fastapi.testclient import TestClient
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zipfile
import pytest

from plotproof.api import app
from plotproof.storage import (artifact_dir, create_suite, export_artifact, list_artifacts,
                               read_jsonl, reproduce_suite, verify_suite)


@pytest.fixture
def preview(tmp_path, monkeypatch):
    monkeypatch.setenv("PLOTPROOF_DATA_DIR", str(tmp_path))
    manifest = create_suite(8721, 1, "easy", "development")
    directory = tmp_path / "suites" / manifest["id"]
    return TestClient(app), manifest, directory


def test_api_serves_frozen_evidence_and_export(preview):
    client, manifest, directory = preview
    response = client.get(f"/api/suites/{manifest['id']}")
    assert response.status_code == 200
    tasks = response.json()["tasks"]
    assert len(tasks) == 3
    image = client.get(tasks[0]["image_url"])
    assert image.status_code == 200 and image.content.startswith(b"\x89PNG")
    export = client.get(f"/api/suites/{manifest['id']}/export")
    assert export.status_code == 200
    assert reproduce_suite(directory)["reproduced"] is True
    assert client.get("/api/suites/unknown").status_code == 404
    assert client.post("/api/suites", json={"groups": 19}).status_code == 422


@pytest.mark.parametrize("mutation", ["wrong_answer", "missing_label", "bar_geometry", "missing_legend", "clipped_label"])
def test_audit_mutations_rejected_without_altering_suite(preview, mutation):
    client, manifest, directory = preview
    tasks = read_jsonl(directory / "tasks.jsonl")
    original = (directory / "tasks.jsonl").read_bytes()
    result = client.post("/api/audit-demo", json={"suite_id": manifest["id"], "task_id": tasks[0]["id"], "mutation": mutation})
    assert result.status_code == 200, result.text
    audit = result.json()
    assert audit["validation"]["accepted"] is False
    assert any(not check["passed"] for check in audit["validation"]["checks"])
    assert (directory / "tasks.jsonl").read_bytes() == original
    assert verify_suite(directory)["accepted"] is True


def test_missing_image_is_reported_as_invalid_artifact(preview):
    _, _, directory = preview
    task = read_jsonl(directory / "tasks.jsonl")[0]
    (directory / task["image_path"]).unlink()
    result = verify_suite(directory)
    assert result["accepted"] is False
    assert any("missing or invalid artifact" in error for error in result["errors"])


def test_reusing_frozen_destination_checks_configuration_and_integrity(preview):
    _, manifest, directory = preview
    assert create_suite(8721, 1, "easy", "development", directory) == manifest
    with pytest.raises(ValueError, match="configuration"):
        create_suite(8722, 1, "easy", "development", directory)
    task = read_jsonl(directory / "tasks.jsonl")[0]
    (directory / task["image_path"]).write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="integrity"):
        create_suite(8721, 1, "easy", "development", directory)


def link_directory(link: Path, target: Path):
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as error:
        if os.name == "nt" and hasattr(link, "is_junction"):
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
            return
        pytest.skip(f"Directory symlinks unavailable: {error}")


def test_linked_artifact_directory_is_not_served_or_listed(preview, tmp_path):
    client, manifest, directory = preview
    link = directory.parent / "linked-suite"
    link_directory(link, directory)
    with pytest.raises(ValueError, match="Linked"):
        artifact_dir("suites", link.name)
    assert client.get(f"/api/suites/{link.name}").status_code == 422
    assert [row["id"] for row in list_artifacts("suites")] == [manifest["id"]]


def test_export_and_image_endpoint_reject_linked_ancestors(preview, tmp_path):
    client, manifest, directory = preview
    outside = tmp_path / "private"
    outside.mkdir()
    (outside / "secret.png").write_bytes(b"private-content")
    link_directory(directory / "images" / "linked", outside)
    exported = export_artifact("suites", manifest["id"])
    with zipfile.ZipFile(exported) as archive:
        assert not any("secret.png" in name for name in archive.namelist())
    tasks = read_jsonl(directory / "tasks.jsonl")
    tasks[0]["image_path"] = "images/linked/secret.png"
    (directory / "tasks.jsonl").write_text("".join(json.dumps(task) + "\n" for task in tasks), encoding="utf-8")
    assert client.get(f"/api/suites/{manifest['id']}/images/{tasks[0]['id']}.png").status_code == 422
    assert client.post("/api/audit-demo", json={"suite_id": manifest["id"], "task_id": tasks[0]["id"]}).status_code == 422


@pytest.mark.parametrize("contents", ["[]", "{}", "{broken"])
def test_corrupt_manifest_is_rejected_without_uncaught_errors(preview, contents):
    client, manifest, directory = preview
    (directory / "manifest.json").write_text(contents, encoding="utf-8")
    result = verify_suite(directory)
    assert result["accepted"] is False
    with pytest.raises(ValueError):
        create_suite(8721, 1, "easy", "development", directory)
    assert client.get(f"/api/suites/{manifest['id']}").status_code == 422


def test_non_object_task_record_is_rejected(preview):
    client, manifest, directory = preview
    (directory / "tasks.jsonl").write_text("null\n", encoding="utf-8")
    assert verify_suite(directory)["accepted"] is False
    assert client.get(f"/api/suites/{manifest['id']}").status_code == 422


def test_failed_export_preserves_last_complete_archive(preview, monkeypatch):
    _, manifest, directory = preview
    target = export_artifact("suites", manifest["id"])
    original = target.read_bytes()
    def failed_write(*args, **kwargs):
        raise OSError("Simulated interrupted archive write")
    monkeypatch.setattr(zipfile.ZipFile, "write", failed_write)
    with pytest.raises(OSError, match="interrupted"):
        export_artifact("suites", manifest["id"])
    assert target.read_bytes() == original
    assert not list(target.parent.glob("*.tmp-*"))


@pytest.mark.parametrize("filename,contents", [("run.json", "[]"), ("metrics.json", "[]"), ("responses.jsonl", "null\n")])
def test_non_object_run_records_are_rejected(preview, filename, contents):
    client, _, directory = preview
    run_directory = directory.parent.parent / "runs" / "damaged-run"
    run_directory.mkdir(parents=True)
    (run_directory / "run.json").write_text('{"id": "damaged-run"}', encoding="utf-8")
    (run_directory / filename).write_text(contents, encoding="utf-8")
    assert client.get("/api/runs/damaged-run").status_code == 422


def test_missing_required_task_file_returns_failed_verification_and_404(preview):
    client, manifest, directory = preview
    (directory / "tasks.jsonl").unlink()
    report = verify_suite(directory)
    assert report["accepted"] is False
    assert "Missing or invalid suite records" in report["errors"][0]
    assert client.get(f"/api/suites/{manifest['id']}").status_code == 404


@pytest.mark.parametrize("update_content_hash", [False, True])
def test_dashboard_rejects_changed_answers_even_if_content_hash_is_updated(preview, update_content_hash):
    client, manifest, directory = preview
    tasks = read_jsonl(directory / "tasks.jsonl")
    tasks[0]["answer"] += 1
    contents = "".join(json.dumps(task) + "\n" for task in tasks).encode("utf-8")
    (directory / "tasks.jsonl").write_bytes(contents)
    if update_content_hash:
        manifest["content_sha256"] = hashlib.sha256(contents).hexdigest()
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    response = client.get(f"/api/suites/{manifest['id']}")
    assert response.status_code == 422
    assert "hash mismatch" in response.json()["detail"]


@pytest.mark.parametrize("missing", [False, True])
def test_dashboard_checks_frozen_images_before_displaying_evidence(preview, missing):
    client, manifest, directory = preview
    task = read_jsonl(directory / "tasks.jsonl")[0]
    image = directory / task["image_path"]
    if missing:
        image.unlink()
    else:
        image.write_bytes(b"changed PNG evidence")
    expected = 404 if missing else 422
    assert client.get(f"/api/suites/{manifest['id']}").status_code == expected
    assert client.get(f"/api/suites/{manifest['id']}/images/{task['id']}.png").status_code == expected
    assert client.get(f"/api/suites/{manifest['id']}/tasks/{task['id']}").status_code == expected


def test_export_rejects_corrupted_frozen_evidence_and_preserves_previous_zip(preview):
    _, manifest, directory = preview
    target = export_artifact("suites", manifest["id"])
    original = target.read_bytes()
    task = read_jsonl(directory / "tasks.jsonl")[0]
    (directory / task["image_path"]).write_bytes(b"changed PNG evidence")
    with pytest.raises(ValueError, match="image hash mismatch"):
        export_artifact("suites", manifest["id"])
    assert target.read_bytes() == original


@pytest.mark.parametrize("status,contents,expected", [
    ("running", b'{"task_id":"complete"}\n{"raw_response":"\xe2\x82', 200),
    ("pending", b'{"task_id":"complete"}\n{"partial":', 200),
    ("running", b'{"task_id":"complete"}\n{bad}\n', 422),
    ("complete", b'{"task_id":"complete"}\n{"partial":', 422),
])
def test_live_polling_ignores_only_unterminated_tail_records(preview, status, contents, expected):
    client, _, directory = preview
    run_directory = directory.parent.parent / "runs" / "live-run"
    run_directory.mkdir(parents=True)
    (run_directory / "run.json").write_text(json.dumps({"id": "live-run", "status": status}), encoding="utf-8")
    (run_directory / "responses.jsonl").write_bytes(contents)
    response = client.get("/api/runs/live-run")
    assert response.status_code == expected
    if expected == 200:
        assert response.json()["responses"] == [{"task_id": "complete"}]


def test_diagnostic_rejects_non_png_even_when_imported_hashes_match(preview):
    from PIL import Image
    from plotproof.core import task_fingerprint

    client, manifest, directory = preview
    tasks = read_jsonl(directory / "tasks.jsonl")
    image = directory / tasks[0]["image_path"]
    Image.new("RGB", (1280, 800)).save(image, format="JPEG")
    tasks[0]["image_sha256"] = hashlib.sha256(image.read_bytes()).hexdigest()
    tasks[0]["task_sha256"] = task_fingerprint(tasks[0])
    content = "".join(json.dumps(task) + "\n" for task in tasks).encode("utf-8")
    (directory / "tasks.jsonl").write_bytes(content)
    manifest["content_sha256"] = hashlib.sha256(content).hexdigest()
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    response = client.post("/api/audit-demo", json={"suite_id": manifest["id"], "task_id": tasks[0]["id"]})
    assert response.status_code == 422
