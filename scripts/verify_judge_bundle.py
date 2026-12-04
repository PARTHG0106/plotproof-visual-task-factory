"""Verify a PlotProof judge ZIP without network access or model inference.

Run from the project, or extract the supplied verifier and source/current first.
Only the installed/shipped current verifier code is executed; archived historical
sources are checked as bytes. This verifies retained evidence, not provider attestation.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
import zipfile

FORMAT = "plotproof-judge-evidence-v1"
MAX_MEMBERS = 12000
MAX_MEMBER_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}")
SHA256 = re.compile(r"[0-9a-f]{64}")
SUITE_RECORDS = {"manifest.json", "tasks.jsonl", "rejections.jsonl"}
RUN_RECORDS = {"run.json", "responses.jsonl", "metrics.json", "error.json"}
ORIGINAL_FILES = {"plotproof/__init__.py", "plotproof/core.py", "plotproof/render.py",
                  "plotproof/validation.py", "plotproof/storage.py", "plotproof/evaluation.py",
                  "plotproof/metrics.py", "requirements.txt", "requirements-gpu.txt",
                  "requirements-cpu.txt", "kaggle_runtime.py", "bundle-manifest.json"}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def checked_name(name: str) -> str:
    if (not isinstance(name, str) or not name or "\\" in name or ":" in name
            or any(part in {"", ".", ".."} for part in name.split("/"))
            or PurePosixPath(name).is_absolute()):
        raise ValueError("Unsafe bundle path")
    return name


def allowed_name(name: str) -> bool:
    checked_name(name)
    parts = PurePosixPath(name).parts
    if name in {"README.md", "verify_judge_bundle.py", "bundle-manifest.json"}:
        return True
    if parts[:2] == ("data", "suites") and len(parts) >= 4 and ID.fullmatch(parts[2]):
        return ((len(parts) == 4 and parts[3] in SUITE_RECORDS)
                or (len(parts) == 5 and ID.fullmatch(PurePosixPath(parts[4]).stem)
                    and ((parts[3] == "images" and parts[4].endswith(".png"))
                         or (parts[3] == "render" and parts[4].endswith(".json")))))
    if parts[:2] == ("data", "runs") and len(parts) == 4 and ID.fullmatch(parts[2]):
        return parts[3] in RUN_RECORDS
    if parts[:2] == ("source", "original") and len(parts) >= 4 and SHA256.fullmatch(parts[2]):
        return "/".join(parts[3:]) in ORIGINAL_FILES
    if parts[:2] == ("source", "current"):
        relative = "/".join(parts[2:])
        return ((len(parts) == 4 and parts[2] == "plotproof" and parts[3].endswith(".py"))
                or relative in {"requirements.txt", "requirements-dev.txt", "requirements-gpu.txt", "pyproject.toml",
                                "Dockerfile", "compose.yaml", "README.md", ".dockerignore", ".env.example", ".gitignore",
                                "notebooks/templates/runtime.py", "web/tests/evidence.test.mjs"}
                or (len(parts) == 4 and parts[2] == "scripts" and parts[3] in {
                    "build_kaggle.py", "kaggle_remote.py", "build_evidence_report.py", "build_judge_bundle.py", "verify_judge_bundle.py"})
                or (len(parts) == 4 and parts[2] == "tests" and parts[3] in {
                    "test_core.py", "test_api_storage.py", "test_evaluation.py", "test_kaggle_packaging.py", "test_judge_bundle.py",
                    "test_api_jobs.py", "test_api_auth.py", "test_image_safety.py"})
                or (len(parts) == 4 and parts[2] == "web" and parts[3] in {"package.json", "package-lock.json", "index.html", "tsconfig.json", "tsconfig.app.json", "tsconfig.node.json", "vite.config.ts"})
                or (len(parts) == 5 and parts[2:4] == ("web", "src") and PurePosixPath(parts[4]).suffix in {".ts", ".tsx", ".css"}))
    if len(parts) == 2 and parts[0] == "reports":
        return parts[1].endswith((".md", ".json", ".xml")) and not parts[1].startswith(".")
    return False


def archive_inventory(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise ValueError("Bundle member count exceeds limit")
    members, folded, total = {}, set(), 0
    for info in infos:
        name = checked_name(info.orig_filename)
        kind = stat.S_IFMT(info.external_attr >> 16)
        if (not allowed_name(name) or info.is_dir() or kind not in {0, stat.S_IFREG}
                or info.flag_bits & 1):
            raise ValueError("Unexpected, linked, or encrypted bundle member")
        if name.casefold() in folded:
            raise ValueError("Duplicate bundle member")
        if info.file_size < 0 or info.file_size > MAX_MEMBER_BYTES:
            raise ValueError("Bundle member size exceeds limit")
        total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise ValueError("Bundle total size exceeds limit")
        members[name] = info
        folded.add(name.casefold())
    return members


def read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    with archive.open(info) as handle:
        data = handle.read(MAX_MEMBER_BYTES + 1)
    if len(data) != info.file_size or len(data) > MAX_MEMBER_BYTES:
        raise ValueError("Bundle member decompression size mismatch")
    return data


def source_identity(files: dict[str, bytes]) -> tuple[str, str]:
    generator = hashlib.sha256()
    for name in ("core.py", "render.py", "validation.py", "storage.py"):
        generator.update(name.encode())
        generator.update(files["plotproof/" + name])
    return generator.hexdigest()[:10], digest(files["plotproof/evaluation.py"] + files["plotproof/metrics.py"])


def verification_modules():
    here = Path(__file__).resolve().parent
    # Do not import code from the ZIP being inspected. A user may deliberately
    # invoke the extracted, shipped verifier with its matching current snapshot.
    for candidate in (here / "source" / "current", here.parent):
        if (candidate / "plotproof" / "evaluation.py").is_file():
            sys.path.insert(0, str(candidate))
            break
    from plotproof.evaluation import inspect_suite, validate_response_records
    from plotproof.metrics import compute_metrics, validate_task_groups
    from plotproof.core import task_fingerprint
    return inspect_suite, validate_response_records, compute_metrics, validate_task_groups, task_fingerprint


def verify_bundle(path: Path, *, expected_sha256: str | None = None) -> dict:
    path = Path(path)
    if expected_sha256 is not None and (not SHA256.fullmatch(expected_sha256)
                                       or file_digest(path) != expected_sha256):
        raise ValueError("Bundle archive SHA-256 mismatch")
    inspect_suite, validate_responses, metrics_for, task_groups, task_fingerprint = verification_modules()
    with zipfile.ZipFile(path) as archive:
        members = archive_inventory(archive)
        if "bundle-manifest.json" not in members:
            raise ValueError("Bundle manifest is missing")
        manifest = json.loads(read_member(archive, members["bundle-manifest.json"]))
        files = manifest.get("files")
        if manifest.get("format") != FORMAT or not isinstance(files, dict):
            raise ValueError("Unsupported bundle manifest")
        if set(files) != set(members) - {"bundle-manifest.json"}:
            raise ValueError("Bundle inventory differs from manifest")
        for name, record in files.items():
            if (not isinstance(record, dict) or not SHA256.fullmatch(str(record.get("sha256", "")))
                    or type(record.get("bytes")) is not int or record["bytes"] != members[name].file_size
                    or digest(read_member(archive, members[name])) != record["sha256"]):
                raise ValueError(f"Bundle file hash or size mismatch: {name}")
        if not isinstance(manifest.get("suites"), list) or not isinstance(manifest.get("runs"), list):
            raise ValueError("Bundle cohort inventory is missing")
        suite_ids, run_ids = manifest["suites"], manifest["runs"]
        if (not suite_ids or not run_ids or any(not isinstance(sid, str) or not ID.fullmatch(sid) for sid in suite_ids + run_ids)
                or len(set(suite_ids)) != len(suite_ids) or len(set(run_ids)) != len(run_ids)):
            raise ValueError("Invalid bundle cohort identifiers")
        data_suite_ids = {PurePosixPath(n).parts[2] for n in files if n.startswith("data/suites/")}
        data_run_ids = {PurePosixPath(n).parts[2] for n in files if n.startswith("data/runs/")}
        if data_suite_ids != set(suite_ids) or data_run_ids != set(run_ids):
            raise ValueError("Bundle data disagrees with cohort inventory")
        original_sources = []
        for record in manifest.get("original_sources", []):
            prefix = "source/original/" + record["archive_sha256"] + "/"
            source = {n[len(prefix):]: read_member(archive, members[n]) for n in files if n.startswith(prefix)}
            saved = json.loads(source["bundle-manifest.json"])
            for name, content in source.items():
                if name != "bundle-manifest.json" and (name not in saved["files"]
                        or saved["files"][name]["sha256"] != digest(content)
                        or saved["files"][name]["bytes"] != len(content)):
                    raise ValueError("Original source snapshot disagrees with recorded source manifest")
            generator, evaluator = source_identity(source)
            if (generator != record.get("generator_source_fingerprint")
                    or evaluator != record.get("evaluator_source_sha256")):
                raise ValueError("Original source identity mismatch")
            original_sources.append((generator, evaluator))
        with tempfile.TemporaryDirectory(prefix="plotproof-judge-verify-") as temporary:
            root = Path(temporary)
            for name in files:
                if name.startswith("data/"):
                    target = root.joinpath(*PurePosixPath(name).parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(read_member(archive, members[name]))
            suites, run_reports = {}, []
            for suite_id in suite_ids:
                directory = root / "data" / "suites" / suite_id
                suite, tasks, fingerprint = inspect_suite(directory)
                if suite.get("id") != suite_id or suite.get("status") != "frozen":
                    raise ValueError("Invalid frozen suite identity")
                if suite.get("content_sha256") != file_digest(directory / "tasks.jsonl"):
                    raise ValueError("Frozen task-file content hash mismatch")
                for task in tasks:
                    if task_fingerprint(task) != task.get("task_sha256"):
                        raise ValueError("Frozen task specification hash mismatch")
                task_groups(tasks)
                suites[suite_id] = (suite, tasks, fingerprint)
            cohorts = defaultdict(list)
            for run_id in run_ids:
                directory = root / "data" / "runs" / run_id
                run = json.loads((directory / "run.json").read_text(encoding="utf-8"))
                if run.get("id") != run_id or run.get("status") != "complete" or run.get("suite_id") not in suites:
                    raise ValueError("Invalid complete run identity")
                suite, all_tasks, fingerprint = suites[run["suite_id"]]
                if run.get("suite_fingerprint") != fingerprint:
                    raise ValueError("Run frozen suite fingerprint mismatch")
                ids = run["selection"]["task_ids"]
                if not ids or len(ids) != len(set(ids)):
                    raise ValueError("Invalid run task selection")
                by_id = {task["id"]: task for task in all_tasks}
                selected = [by_id[task_id] for task_id in ids]
                rows = [json.loads(line) for line in (directory / "responses.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
                validate_responses(selected, rows, run["provider"], run["model"])
                recomputed = metrics_for(selected, rows)
                saved = json.loads((directory / "metrics.json").read_text(encoding="utf-8"))
                if (saved != recomputed or recomputed["missing_tasks"] or run.get("request_count") != len(rows)
                        or run["selection"].get("task_count") != len(selected)
                        or run["selection"].get("group_count") != len(selected) // 3):
                    raise ValueError("Retained run metrics or selection disagree with raw evidence")
                prompt, evaluator = run.get("prompt_version"), run.get("evaluator_source_sha256")
                if not prompt or not evaluator or not run.get("prompt_template"):
                    raise ValueError("Run prompt or evaluator provenance is missing")
                expected_fingerprint = digest(canonical({"suite": fingerprint, "provider": run["provider"], "model": run["model"],
                    "config": run["config"], "task_ids": ids, "prompt_version": prompt, "prompt_template": run["prompt_template"],
                    "evaluator_source_sha256": evaluator}))
                if run.get("fingerprint") != expected_fingerprint:
                    raise ValueError("Run recorded provenance fingerprint mismatch")
                cohorts[(fingerprint, tuple(sorted(ids)), prompt, run["prompt_template"], evaluator)].append(run)
                run_reports.append({"id": run_id, "correct": recomputed["correct"], "tasks": len(selected),
                                    "accuracy": recomputed["accuracy"], "historical_evaluator_snapshot_verified":
                                    any(value[1] == evaluator for value in original_sources)})
            if not any(len({(r["provider"], r["model"]) for r in group}) >= 2 for group in cohorts.values()):
                raise ValueError("No complete matched model comparison exists in the bundle")
            expected_generators = {suite[0].get("source_fingerprint") for suite in suites.values()}
            expected_evaluators = {r.get("evaluator_source_sha256") for group in cohorts.values() for r in group}
            missing_generators = expected_generators - {s[0] for s in original_sources}
            missing_evaluators = expected_evaluators - {s[1] for s in original_sources}
            declared = manifest.get("missing_original_sources", {})
            if set(declared.get("generator_fingerprints", [])) != missing_generators or set(declared.get("evaluator_sha256", [])) != missing_evaluators:
                raise ValueError("Original source availability claim disagrees with supplied snapshots")
            return {"accepted": True, "suite_count": len(suites), "task_count": sum(len(s[1]) for s in suites.values()),
                    "run_count": len(run_reports), "runs": run_reports,
                    "missing_original_sources": declared,
                    "verification_scope": "File hashes, frozen task/image identity, complete groups, raw-response scores, full metrics and matched provenance. No raster re-audit or model inference.",
                    "limitations": "Hashes detect changes relative to this manifest. Use a separately trusted archive SHA-256 to authenticate a received package. Sources/receipts are retained provenance, not independent proof of provider execution."}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--expected-sha256", help="Archive hash obtained through a separately trusted channel")
    args = parser.parse_args()
    try:
        print(json.dumps(verify_bundle(args.bundle, expected_sha256=args.expected_sha256), indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        print(json.dumps({"accepted": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
