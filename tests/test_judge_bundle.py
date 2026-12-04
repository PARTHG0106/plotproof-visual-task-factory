"""Portable evidence integrity tests; all responses here are isolated fixtures."""
from __future__ import annotations

import base64
import importlib.util
import io
import json
from pathlib import Path
import zipfile

import pytest

from plotproof import evaluation
from plotproof.metrics import compute_metrics
from plotproof.storage import create_suite, read_jsonl

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("test_judge_builder", ROOT / "scripts/build_judge_bundle.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
verifier = builder.verifier


@pytest.fixture
def evidence(tmp_path, monkeypatch):
    root = tmp_path / "project"
    monkeypatch.setenv("PLOTPROOF_DATA_DIR", str(root / "data"))
    suite = create_suite(60202, 1, "easy", "test")
    suite_dir = root / "data/suites" / suite["id"]
    _, tasks, suite_hash = evaluation.inspect_suite(suite_dir)
    config = evaluation._configuration({})
    for number in (1, 2):
        run_id = f"test-fixture-model-{number}"
        model = f"test-only-{number}"
        directory = root / "data/runs" / run_id
        directory.mkdir(parents=True)
        rows = []
        for task in tasks:
            raw = json.dumps({"answer": task["answer"]})
            rows.append({**{key: task[key] for key in ("group_id", "variant", "family", "operation", "difficulty")},
                         "task_id": task["id"], "expected_answer": task["answer"], "provider": "transformers", "model": model,
                         "raw_response": raw, **evaluation.score_response(raw, task["answer"], task["answer_type"])})
        task_ids = [t["id"] for t in tasks]
        run = {"id": run_id, "suite_id": suite["id"], "suite_fingerprint": suite_hash,
               "provider": "transformers", "model": model, "status": "complete", "config": config,
               "request_count": len(rows), "prompt_version": evaluation.PROMPT_VERSION,
               "prompt_template": evaluation.PROMPT, "evaluator_source_sha256": evaluation.evaluator_source_fingerprint(),
               "fingerprint": evaluation.run_fingerprint(suite_hash, "transformers", model, config, task_ids),
               "selection": {"task_ids": task_ids, "task_count": len(tasks), "group_count": 1}}
        (directory / "run.json").write_text(json.dumps(run), encoding="utf-8")
        (directory / "responses.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        (directory / "metrics.json").write_text(json.dumps(compute_metrics(tasks, rows)), encoding="utf-8")
    # Never package unlisted files, even when they resemble source or artifacts.
    (root / "kaggle-nilesh.json").write_text("SENTINEL-CREDENTIAL", encoding="utf-8")
    (root / ".env").write_text("SENTINEL-SECRET", encoding="utf-8")
    (suite_dir / "private.json").write_text("SENTINEL-PRIVATE", encoding="utf-8")
    return root, suite["id"], ("test-fixture-model-1", "test-fixture-model-2")


def build_fixture(evidence, destination):
    root, suite_id, runs = evidence
    return builder.build_bundle(destination, root=root, suite_ids=(suite_id,), run_ids=runs)


def rewrite_bundle(source, target, mutate, *, rehash=False):
    with zipfile.ZipFile(source) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    mutate(files)
    if rehash:
        manifest = json.loads(files["bundle-manifest.json"])
        manifest["files"] = {name: {"bytes": len(data), "sha256": verifier.digest(data)}
                             for name, data in files.items() if name != "bundle-manifest.json"}
        files["bundle-manifest.json"] = json.dumps(manifest).encode()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def test_portable_bundle_allowlist_metrics_and_no_overwrite(evidence, tmp_path):
    output = tmp_path / "evidence.zip"
    receipt = build_fixture(evidence, output)
    report = verifier.verify_bundle(output, expected_sha256=receipt["sha256"])
    assert report["accepted"] and report["task_count"] == 3 and report["run_count"] == 2
    assert all(run["correct"] == 3 for run in report["runs"])
    assert report["missing_original_sources"]["evaluator_sha256"]
    with zipfile.ZipFile(output) as archive:
        assert all(verifier.allowed_name(name) for name in archive.namelist())
        assert b"SENTINEL" not in b"".join(archive.read(name) for name in archive.namelist())
    original = output.read_bytes()
    with pytest.raises(FileExistsError, match="already exists"):
        build_fixture(evidence, output)
    assert output.read_bytes() == original
    with pytest.raises(ValueError, match="archive SHA-256"):
        verifier.verify_bundle(output, expected_sha256="0" * 64)


def test_bundle_rejects_modified_file_before_extracting(evidence, tmp_path):
    output = tmp_path / "original.zip"
    build_fixture(evidence, output)
    altered = tmp_path / "altered.zip"
    rewrite_bundle(output, altered, lambda files: files.__setitem__("README.md", b"altered"))
    with pytest.raises(ValueError, match="hash or size"):
        verifier.verify_bundle(altered)


def test_bundle_rescores_evidence_even_when_outer_hash_is_updated(evidence, tmp_path):
    output = tmp_path / "original.zip"
    build_fixture(evidence, output)
    def mutate(files):
        name = next(n for n in files if n.endswith("responses.jsonl"))
        rows = [json.loads(line) for line in files[name].decode().splitlines()]
        rows[0]["correct"] = False
        files[name] = "".join(json.dumps(row) + "\n" for row in rows).encode()
    altered = tmp_path / "forged-score.zip"
    rewrite_bundle(output, altered, mutate, rehash=True)
    with pytest.raises(ValueError, match="score disagrees"):
        verifier.verify_bundle(altered)


def test_bundle_requires_matching_prompt_and_scorer_cohorts(evidence, tmp_path):
    output = tmp_path / "original.zip"
    build_fixture(evidence, output)
    def mutate(files):
        name = next(n for n in files if n.endswith("run.json"))
        run = json.loads(files[name])
        run["prompt_version"] = "different-prompt"
        run["fingerprint"] = verifier.digest(verifier.canonical({"suite": run["suite_fingerprint"],
            "provider": run["provider"], "model": run["model"], "config": run["config"],
            "task_ids": run["selection"]["task_ids"], "prompt_version": run["prompt_version"],
            "prompt_template": run["prompt_template"], "evaluator_source_sha256": run["evaluator_source_sha256"]}))
        files[name] = json.dumps(run).encode()
    altered = tmp_path / "different-cohort.zip"
    rewrite_bundle(output, altered, mutate, rehash=True)
    with pytest.raises(ValueError, match="No complete matched"):
        verifier.verify_bundle(altered)


@pytest.mark.parametrize("name", ["../escape.json", "data/suites/suite/../../escape.json", "C:/escape.json", "data\\escape.json", "unrelated.py"])
def test_bundle_rejects_unsafe_or_unlisted_members(tmp_path, name):
    output = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(output, "w") as archive:
        info = zipfile.ZipInfo("placeholder")
        info.filename = name
        archive.writestr(info, "untrusted")
    with pytest.raises(ValueError, match="Unsafe|Unexpected"):
        verifier.verify_bundle(output)


def test_bundle_rejects_duplicate_link_and_oversized_members(tmp_path, monkeypatch):
    output = tmp_path / "duplicate.zip"
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("README.md", "one")
        with pytest.warns(UserWarning, match="Duplicate"):
            archive.writestr("README.md", "two")
    with pytest.raises(ValueError, match="Duplicate"):
        verifier.verify_bundle(output)
    with zipfile.ZipFile(output, "w") as archive:
        linked = zipfile.ZipInfo("README.md")
        linked.external_attr = 0o120777 << 16
        archive.writestr(linked, "outside")
    with pytest.raises(ValueError, match="linked"):
        verifier.verify_bundle(output)
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("README.md", "0123456789")
    monkeypatch.setattr(verifier, "MAX_MEMBER_BYTES", 5)
    with pytest.raises(ValueError, match="size exceeds"):
        verifier.verify_bundle(output)


def test_failed_bundle_validation_preserves_prior_archive(evidence, tmp_path):
    output = tmp_path / "evidence.zip"
    build_fixture(evidence, output)
    original = output.read_bytes()
    root, _, runs = evidence
    metrics = root / "data/runs" / runs[0] / "metrics.json"
    metrics.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="metrics"):
        builder.build_bundle(output, root=root, suite_ids=(evidence[1],), run_ids=runs, overwrite=True)
    assert output.read_bytes() == original
    assert not list(output.parent.glob("*.tmp-*"))


def test_notebook_source_is_literal_hash_checked_and_never_executed(tmp_path):
    source = {name: b"# historic source\n" for name in verifier.ORIGINAL_FILES - {"bundle-manifest.json"}}
    manifest = {"files": {name: {"sha256": verifier.digest(data), "bytes": len(data)} for name, data in source.items()}}
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, data in source.items():
            archive.writestr(name, data)
        archive.writestr("bundle-manifest.json", json.dumps(manifest))
        archive.writestr("private.txt", "SENTINEL-DO-NOT-READ")
    payload = stream.getvalue()
    notebook = tmp_path / "plotproof.ipynb"
    code = "PAYLOAD = " + repr(base64.b64encode(payload).decode()) + "\nPAYLOAD_SHA256 = " + repr(verifier.digest(payload)) + "\nraise RuntimeError('must never execute')"
    notebook.write_text(json.dumps({"cells": [{"cell_type": "code", "source": code}]}), encoding="utf-8")
    _, snapshot, record = builder.original_snapshot(notebook)
    assert "private.txt" not in snapshot and record["generator_source_fingerprint"]
    notebook.write_text(json.dumps({"cells": [{"cell_type": "code", "source": code.replace(verifier.digest(payload), "0" * 64)}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="archive hash"):
        builder.original_snapshot(notebook)
