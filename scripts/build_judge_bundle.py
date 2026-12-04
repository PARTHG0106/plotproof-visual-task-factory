"""Package only named PlotProof evidence and source files; never read credentials.

Creates a new atomic ZIP by default. It neither changes frozen artifacts nor
launches notebooks, model requests, publication, or other remote work.
"""
from __future__ import annotations

import argparse
import ast
import base64
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("judge_verifier", Path(__file__).with_name("verify_judge_bundle.py"))
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)

DEFAULT_SUITES = (
    "suite-11302026-120-medium-test-6ff0b92670",
    "suite-21302026-120-easy-development-6ff0b92670",
    "suite-31302026-120-hard-development-6ff0b92670",
)
DEFAULT_RUNS = ("Qwen--Qwen3-VL-2B-Instruct-79f442b800", "Qwen--Qwen3-VL-4B-Instruct-79f442b800")
CURRENT_FILES = (
    "plotproof/__init__.py", "plotproof/core.py", "plotproof/render.py", "plotproof/validation.py",
    "plotproof/storage.py", "plotproof/evaluation.py", "plotproof/metrics.py", "plotproof/api.py", "plotproof/cli.py",
    "plotproof/jobs.py", "notebooks/templates/runtime.py", ".dockerignore", ".env.example", ".gitignore",
    "requirements.txt", "requirements-dev.txt", "requirements-gpu.txt", "pyproject.toml", "Dockerfile", "compose.yaml", "README.md",
    "scripts/build_kaggle.py", "scripts/kaggle_remote.py", "scripts/build_evidence_report.py", "scripts/build_judge_bundle.py", "scripts/verify_judge_bundle.py",
    "tests/test_core.py", "tests/test_api_storage.py", "tests/test_evaluation.py", "tests/test_kaggle_packaging.py",
    "tests/test_judge_bundle.py", "tests/test_api_jobs.py", "tests/test_api_auth.py", "tests/test_image_safety.py", "web/tests/evidence.test.mjs",
    "web/package.json", "web/package-lock.json", "web/index.html", "web/tsconfig.json", "web/tsconfig.app.json",
    "web/tsconfig.node.json", "web/vite.config.ts", "web/src/App.tsx", "web/src/main.tsx", "web/src/types.ts",
    "web/src/runEvidence.ts", "web/src/styles.css",
)
REPORT_FILES = (
    "docs/TECHNICAL_REPORT.md", "docs/MEASURED_RESULTS.md", "docs/VALIDATION_REPORT.md", "docs/DEMO_SCRIPT.md",
    "docs/ENGINEERING_AUDIT_20261202.md", "docs/DEPLOYMENT_SECURITY.md", "docs/GPU_COMPATIBILITY_20261204.md",
    "docs/DELIVERY_20261204.md",
    "output/audit/retained-suite-recheck-20261201.json", "output/audit/heldout-2b-verification-20261201.json",
    "output/audit/heldout-4b-verification-20261201.json", "output/audit/heldout-model-comparison-20261201.json",
    "output/audit/full-test-results-20261201.xml", "output/audit/docker-smoke-20261201.json",
    "output/audit/full-test-results-20261202.xml", "output/audit/retained-suite-recheck-20261202.json",
    "output/audit/final-verification-20261202.json", "output/audit/performance-20261202.json",
    "output/audit/font-benchmark-20261202.json", "output/audit/dependency-advisories-20261202.json",
    "output/audit/docker-smoke-20261202.json", "output/audit/frozen-preservation-20261202.json",
    "output/audit/modifications-20261202.json",
    "output/audit/frontend-advisories-20261202.json", "output/audit/optional-gpu-advisories-20261202.json",
    "output/audit/optional-inference-compatibility-20261202.json",
    "output/audit/full-test-results-20261204.xml", "output/audit/gpu-compatibility-20261204.json",
    "output/audit/deck-verification-20261204.json", "output/audit/submission-readiness-20261204.json",
    "output/audit/frozen-preservation-20261204.json", "output/audit/dashboard-export-verification-20261204.json",
    "output/audit/demo-verification-20261204.json",
)


def read_confined(root: Path, relative: str) -> bytes:
    verifier.checked_name(relative)
    root = Path(root).resolve()
    path = root
    for part in relative.split("/"):
        path /= part
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Linked source or artifact paths are forbidden")
    if not path.resolve().is_relative_to(root) or not path.is_file():
        raise ValueError(f"Missing or unsafe required file: {relative}")
    if path.stat().st_size > verifier.MAX_MEMBER_BYTES:
        raise ValueError("Source or artifact exceeds bundle member limit")
    return path.read_bytes()


def original_snapshot(path: Path) -> tuple[str, dict[str, bytes], dict]:
    """Read literal embedded bytes without executing notebook code or outputs."""
    notebook = json.loads(path.read_text(encoding="utf-8"))
    assignments = {}
    for cell in notebook.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        source = cell.get("source", "")
        if isinstance(source, list):
            source = "".join(source)
        for node in ast.parse(source).body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id in {"PAYLOAD", "PAYLOAD_SHA256"}):
                assignments[node.targets[0].id] = ast.literal_eval(node.value)
        if {"PAYLOAD", "PAYLOAD_SHA256"} <= set(assignments):
            break
    encoded, expected = assignments["PAYLOAD"], assignments["PAYLOAD_SHA256"]
    if not isinstance(encoded, str) or len(encoded) > 12 * 1024 * 1024:
        raise ValueError("Oversized embedded historical source")
    payload = base64.b64decode(encoded, validate=True)
    if verifier.digest(payload) != expected:
        raise ValueError("Historical notebook archive hash mismatch")
    files, seen, total = {}, set(), 0
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if len(archive.infolist()) > 10000:
            raise ValueError("Historical source has too many members")
        for info in archive.infolist():
            name = verifier.checked_name(info.orig_filename)
            if name.casefold() in seen or info.file_size > verifier.MAX_MEMBER_BYTES:
                raise ValueError("Duplicate or oversized historical source")
            seen.add(name.casefold())
            if name not in verifier.ORIGINAL_FILES:
                continue
            total += info.file_size
            if total > 16 * 1024 * 1024 or info.is_dir() or (info.external_attr >> 16 & 0o170000) == 0o120000:
                raise ValueError("Unsafe historical source member")
            files[name] = verifier.read_member(archive, info)
    manifest = json.loads(files["bundle-manifest.json"])
    for name, data in files.items():
        if name != "bundle-manifest.json" and (manifest["files"][name]["sha256"] != verifier.digest(data)
                                                or manifest["files"][name]["bytes"] != len(data)):
            raise ValueError("Historical source manifest hash mismatch")
    generator, evaluator = verifier.source_identity(files)
    return expected, files, {"archive_sha256": expected, "generator_source_fingerprint": generator,
                             "evaluator_source_sha256": evaluator,
                             "source": "Hash-verified literal source payload from " + path.parent.name + "/plotproof.ipynb",
                             "execution": "Retained historical source; never executed by offline verification"}


def collect_files(root: Path, suite_ids: tuple[str, ...], run_ids: tuple[str, ...]) -> tuple[dict[str, bytes], dict]:
    root = Path(root).resolve()
    files, suites, runs = {}, {}, {}
    for suite_id in suite_ids:
        if not verifier.ID.fullmatch(suite_id):
            raise ValueError("Invalid suite identifier")
        prefix = f"data/suites/{suite_id}"
        suite = json.loads(read_confined(root, prefix + "/manifest.json"))
        tasks = [json.loads(line) for line in read_confined(root, prefix + "/tasks.jsonl").decode("utf-8").splitlines() if line.strip()]
        suites[suite_id] = suite
        relative = {"manifest.json", "tasks.jsonl"}
        if (root / prefix / "rejections.jsonl").exists():
            relative.add("rejections.jsonl")
        for task in tasks:
            task_id = task["id"]
            if not verifier.ID.fullmatch(task_id) or task.get("image_path") != f"images/{task_id}.png":
                raise ValueError("Unexpected frozen suite image path")
            relative.update({task["image_path"], f"render/{task_id}.json"})
        for name in sorted(relative):
            files[prefix + "/" + name] = read_confined(root, prefix + "/" + name)
    for run_id in run_ids:
        if not verifier.ID.fullmatch(run_id):
            raise ValueError("Invalid run identifier")
        prefix = f"data/runs/{run_id}"
        for name in ("run.json", "responses.jsonl", "metrics.json"):
            files[prefix + "/" + name] = read_confined(root, prefix + "/" + name)
        runs[run_id] = json.loads(files[prefix + "/run.json"])
    for relative in CURRENT_FILES:
        if (root / relative).exists():
            files["source/current/" + relative] = read_confined(root, relative)
    for relative in REPORT_FILES:
        if (root / relative).exists():
            files["reports/" + Path(relative).name] = read_confined(root, relative)
    needed_generators = {s.get("source_fingerprint") for s in suites.values()}
    needed_evaluators = {r.get("evaluator_source_sha256") for r in runs.values()}
    original_records, found_generators, found_evaluators = [], set(), set()
    for notebook in sorted((root / "notebooks").glob("*/plotproof.ipynb")):
        if needed_generators <= found_generators and needed_evaluators <= found_evaluators:
            break
        if notebook.is_symlink() or notebook.stat().st_size > 16 * 1024 * 1024:
            continue
        try:
            read_confined(root, notebook.relative_to(root).as_posix())
            archive_hash, snapshot, record = original_snapshot(notebook)
        except (OSError, ValueError, KeyError, TypeError, SyntaxError, zipfile.BadZipFile):
            continue
        generator, evaluator = record["generator_source_fingerprint"], record["evaluator_source_sha256"]
        if generator not in needed_generators - found_generators and evaluator not in needed_evaluators - found_evaluators:
            continue
        for name, data in snapshot.items():
            files[f"source/original/{archive_hash}/{name}"] = data
        original_records.append(record)
        found_generators.add(generator)
        found_evaluators.add(evaluator)
    # Always use the audited verifier itself, never arbitrary root-file content.
    files["verify_judge_bundle.py"] = Path(verifier.__file__).read_bytes()
    files["README.md"] = ("# PlotProof judge evidence\n\n"
        "This package retains frozen generated tasks and actual recorded model responses. It does not run inference or contact a service.\n\n"
        "Extract into a new folder. With the project dependencies installed, run:\n\n"
        "```sh\npython verify_judge_bundle.py /path/to/this-bundle.zip\n```\n\n"
        "The verifier uses source/current for scoring and checks historical snapshots as bytes without executing them. "
        "It rechecks file/content/image/task hashes, group completeness, raw scores, all stored metrics and matched prompt/scorer provenance. "
        "It does not rerun raster acceptance or establish independent provider attestation. "
        "For authenticity, compare the archive SHA-256 with a separately trusted receipt.\n\n"
        "Original generation/evaluation source is included only when its fingerprint matches retained provenance. "
        "source/current is the shipping implementation, not a claim about historical execution. "
        "Reports retain their dates and should be read with their stated scope. "
        "Frozen rendering reproduction requires the original recorded source and library versions; never rewrite old outputs to hide a mismatch.\n\n"
        "To load evidence in the dashboard, copy verified data/suites and data/runs directories into the project data directory without overwriting existing artifacts.\n").encode()
    manifest = {"format": verifier.FORMAT, "created_at": datetime.now(timezone.utc).isoformat(),
        "suites": list(suite_ids), "runs": list(run_ids), "original_sources": original_records,
        "missing_original_sources": {"generator_fingerprints": sorted(needed_generators - found_generators),
                                     "evaluator_sha256": sorted(needed_evaluators - found_evaluators)},
        "source_scope": "Current shipping sources and separately identified hash-matching historical source payloads. No historical code is executed by the verifier."}
    return files, manifest


def build_bundle(output: Path, *, root: Path = ROOT, suite_ids: tuple[str, ...] = DEFAULT_SUITES,
                 run_ids: tuple[str, ...] = DEFAULT_RUNS, overwrite: bool = False) -> dict:
    output = Path(output).absolute()
    current = output
    while current != current.parent:
        if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
            raise ValueError("Linked bundle destinations are forbidden")
        current = current.parent
    if output.exists() and not overwrite:
        raise FileExistsError("Bundle already exists; choose a new path or use --overwrite explicitly")
    files, manifest = collect_files(root, suite_ids, run_ids)
    if len(files) + 1 > verifier.MAX_MEMBERS or sum(map(len, files.values())) > verifier.MAX_TOTAL_BYTES:
        raise ValueError("Bundle inventory exceeds limits")
    for name in files:
        if not verifier.allowed_name(name):
            raise ValueError("Unexpected bundle file")
    manifest["files"] = {name: {"sha256": verifier.digest(data), "bytes": len(data)} for name, data in sorted(files.items())}
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=output.name + ".tmp-", dir=output.parent)
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(files.items()):
                archive.writestr(name, data)
            archive.writestr("bundle-manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
        verification = verifier.verify_bundle(temporary)
        archive_hash = verifier.file_digest(temporary)
        if overwrite:
            os.replace(temporary, output)
        else:
            # Creating the final directory entry must fail atomically if another
            # writer won the destination while this package was being checked.
            os.link(temporary, output)
            temporary.unlink()
        return {"bundle": str(output), "sha256": archive_hash, "bytes": output.stat().st_size,
                "file_count": len(files) + 1, "verification": verification}
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(build_bundle(args.output, overwrite=args.overwrite), indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile) as error:
        print(json.dumps({"accepted": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
