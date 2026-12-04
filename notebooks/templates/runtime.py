"""Kaggle runtime embedded by build_kaggle.py; contains no authentication data."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import subprocess
import sys
import tempfile
import time
import zipfile

MAX_IMPORT_MEMBERS = 25000
MAX_IMPORT_MEMBER_BYTES = 64 * 1024 * 1024
MAX_IMPORT_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
IMPORT_CHUNK_BYTES = 128 * 1024


def _write(path: Path, record: dict):
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")


def _archive_artifacts(root: Path, destination: Path):
    allowed = {"manifest.json", "tasks.jsonl", "rejections.jsonl", "run.json", "responses.jsonl", "metrics.json", "error.json"}
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for kind in ("suites", "runs"):
            for path in (root / "data" / kind).rglob("*"):
                if not path.is_file() or path.is_symlink():
                    continue
                relative = path.relative_to(root)
                if path.name in allowed or (kind == "suites" and path.suffix in {".png", ".json"} and path.parent.name in {"images", "render"}):
                    archive.write(path, relative.as_posix())


def _import_kernel_suite(root: Path, suite_id: str | None):
    if suite_id and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}", suite_id):
        raise ValueError("Unsafe suite identifier")
    # Kaggle mounts notebook outputs under either one-level or nested notebook paths.
    candidates = list(Path("/kaggle/input").rglob("plotproof-artifacts.zip"))
    if len(candidates) != 1:
        raise ValueError("Expected exactly one attached PlotProof CPU kernel artifact archive")
    root = root.resolve()
    files = []
    seen = set()
    suites = set()

    def target_path(parts):
        target = root
        for part in parts:
            target = target / part
            if target.is_symlink() or (hasattr(target, "is_junction") and target.is_junction()):
                raise ValueError("Unsafe path in remote suite artifact: linked ancestor")
        if not target.resolve().is_relative_to(root / "data" / "suites"):
            raise ValueError("Unsafe path in remote suite artifact")
        return target

    with zipfile.ZipFile(candidates[0]) as archive:
        members = archive.infolist()
        if len(members) > MAX_IMPORT_MEMBERS:
            raise ValueError("Remote artifact exceeds the archive member count limit")
        declared_total = 0
        for info in members:
            name = info.orig_filename
            parts = PurePosixPath(name).parts
            if parts[:2] != ("data", "suites"):
                continue
            if (len(parts) < 3 or "\\" in name or ":" in name or "\x00" in name
                    or any(part in {".", ".."} for part in name.split("/"))
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}", parts[2])):
                raise ValueError("Unsafe path in remote suite artifact")
            if suite_id and parts[2] != suite_id:
                continue
            target = target_path(parts)
            if info.external_attr >> 16 & 0o170000 == 0o120000:
                raise ValueError("Unsafe path in remote suite artifact")
            if info.is_dir():
                continue
            valid = (len(parts) == 4 and parts[-1] in {"manifest.json", "tasks.jsonl", "rejections.jsonl"}) or (
                len(parts) == 5 and ((parts[3] == "images" and target.suffix == ".png")
                                     or (parts[3] == "render" and target.suffix == ".json")))
            if not valid:
                raise ValueError("Unexpected file in remote suite artifact")
            if target in seen or target.exists():
                raise ValueError("Duplicate or existing file in remote suite artifact")
            if (root / "data" / "suites" / parts[2]).exists():
                raise ValueError("Remote suite already exists; frozen suites cannot be merged or overwritten")
            if not 0 <= info.file_size <= MAX_IMPORT_MEMBER_BYTES:
                raise ValueError("Remote artifact exceeds the individual uncompressed size limit")
            declared_total += info.file_size
            if declared_total > MAX_IMPORT_TOTAL_BYTES:
                raise ValueError("Remote artifact exceeds the total uncompressed size limit")
            seen.add(target)
            suites.add(parts[2])
            files.append((info, parts))
        if not files:
            raise ValueError("No matching frozen suite in remote artifact")

        # Allow up to eight supported 400-group batches, while keeping reads
        # bounded independently of compression ratios and ZIP header claims.
        # Stage on the destination filesystem so each suite publishes by rename.
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".plotproof-import-", dir=root.parent) as temporary:
            staging = Path(temporary)
            actual_total = 0
            for info, parts in files:
                staged = staging.joinpath(*parts[2:])
                staged.parent.mkdir(parents=True, exist_ok=True)
                actual_member = 0
                with archive.open(info) as source, staged.open("xb") as output:
                    while True:
                        remaining = min(MAX_IMPORT_MEMBER_BYTES - actual_member,
                                        MAX_IMPORT_TOTAL_BYTES - actual_total,
                                        info.file_size - actual_member)
                        chunk = source.read(min(IMPORT_CHUNK_BYTES, remaining + 1))
                        if not chunk:
                            break
                        actual_member += len(chunk)
                        actual_total += len(chunk)
                        if actual_member > MAX_IMPORT_MEMBER_BYTES or actual_total > MAX_IMPORT_TOTAL_BYTES:
                            raise ValueError("Remote artifact exceeds the actual uncompressed size limit")
                        if actual_member > info.file_size:
                            raise ValueError("Remote artifact member size differs from its ZIP metadata")
                        output.write(chunk)
                if actual_member != info.file_size:
                    raise ValueError("Remote artifact member size differs from its ZIP metadata")

            # CRC checks and every selected member read finish before any frozen
            # directory appears. Recheck destinations in case they changed.
            destinations = [(staging / name, target_path(("data", "suites", name)))
                            for name in sorted(suites)]
            if any(target.exists() for _, target in destinations):
                raise ValueError("Remote suite already exists; frozen suites cannot be overwritten")
            parent = root / "data" / "suites"
            parent.mkdir(parents=True, exist_ok=True)
            published = []
            try:
                for staged, target in destinations:
                    if target.exists():
                        raise ValueError("Remote suite already exists; frozen suites cannot be overwritten")
                    os.rename(staged, target)
                    published.append((staged, target))
            except Exception:
                for staged, target in reversed(published):
                    os.rename(target, staged)
                raise


def _generate_batch(job: dict):
    from plotproof.storage import create_suite, verify_suite, data_root
    manifest = create_suite(job["seed"], job["groups"], job["difficulty"], job["split"])
    output = data_root() / "suites" / manifest["id"]
    report = verify_suite(output)
    if not report["accepted"]:
        raise RuntimeError("Generated suite failed its final independent audit: " + json.dumps(report))
    return {"manifest": manifest, "audit": report, "path": str(output)}


def _evaluate_worker(config_path: Path, index: int):
    config = json.loads(config_path.read_text(encoding="utf-8"))
    from plotproof.evaluation import evaluate_suite
    return evaluate_suite(Path(config["suite"]), Path(config["shards"]) / str(index), "transformers", config["model"],
                          limit=config["limit"], dtype="float16", device="cuda:0", attention=config["attention"],
                          max_pixels=config["max_pixels"], max_new_tokens=config["max_new_tokens"],
                          revision=config.get("revision"), shard_count=config["replicas"], shard_index=index,
                          quantization=config.get("quantization"))


def run(root: Path, job: dict):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(root))
    os.environ["PLOTPROOF_DATA_DIR"] = str(root / "data")
    # Model weights and caches are temporary compute input, not exported artifacts.
    os.environ["HF_HOME"] = "/kaggle/temp/plotproof-model-cache"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ["OMP_NUM_THREADS"] = "2"
    report = {"created_at": datetime.now(timezone.utc).isoformat(), "mode": job["mode"],
              "python": sys.version, "platform": platform.platform(), "cpu_count": os.cpu_count(),
              "job": job, "source_bundle_manifest": json.loads((root / "bundle-manifest.json").read_text()),
              "libraries": {}}
    for library in ("numpy", "Pillow", "torch", "transformers", "accelerate"):
        try:
            report["libraries"][library] = importlib.metadata.version(library)
        except importlib.metadata.PackageNotFoundError:
            report["libraries"][library] = None
    started = time.perf_counter()
    output_report = Path("/kaggle/working/plotproof-environment.json")
    _write(output_report, report)
    try:
        if job["mode"] == "generate":
            workers = min(job["workers"], os.cpu_count() or 1, job["batches"])
            batches = [{"output": str(root / "data" / "suites" / f"cpu-batch-{index}"),
                        "seed": (job["seed"] + index * 10000000) % 2**32, "groups": job["groups"],
                        "difficulty": job["difficulty"], "split": job["split"]}
                       for index in range(job["batches"])]
            if workers == 1:
                generated = [_generate_batch(batch) for batch in batches]
            else:
                with ProcessPoolExecutor(max_workers=workers) as pool:
                    generated = list(pool.map(_generate_batch, batches))
            report["generation"] = generated
            report["workers"] = workers
        elif job["mode"] == "audit":
            if job.get("input_kernel"):
                _import_kernel_suite(root, job.get("suite_id"))
            from plotproof.storage import reproduce_suite
            from plotproof.evaluation import inspect_suite
            candidates = list((root / "data" / "suites").glob("*/manifest.json"))
            if job.get("suite_id"):
                candidates = [path for path in candidates if json.loads(path.read_text())["id"] == job["suite_id"]]
            if not candidates:
                raise ValueError("No frozen suites found for regeneration audit")
            reports = []
            for candidate in candidates:
                manifest, _, fingerprint = inspect_suite(candidate.parent)
                audit = reproduce_suite(candidate.parent)
                reports.append({"suite_id": manifest["id"], "suite_fingerprint": fingerprint, "regeneration": audit})
                report["audits"] = reports
                _write(output_report, report)
                if not audit["accepted"] or not audit["reproduced"]:
                    raise RuntimeError("Frozen-suite regeneration audit failed: " + json.dumps(audit))
        else:
            import torch
            devices = [{"index": index, "name": torch.cuda.get_device_name(index),
                        "memory_bytes": torch.cuda.get_device_properties(index).total_memory,
                        "capability": list(torch.cuda.get_device_capability(index))}
                       for index in range(torch.cuda.device_count())]
            report["devices"] = devices
            _write(output_report, report)
            if len(devices) != job["required_gpus"] or any("T4" not in device["name"] for device in devices):
                raise RuntimeError("Requested NVIDIA T4 allocation was not obtained; refusing model load")
            if job.get("input_kernel"):
                _import_kernel_suite(root, job.get("suite_id"))
            from plotproof.evaluation import inspect_suite, evaluate_suite, merge_sharded_runs
            candidates = list((root / "data" / "suites").glob("*/manifest.json"))
            if job.get("suite_id"):
                candidates = [path for path in candidates if json.loads(path.read_text())["id"] == job["suite_id"]]
            if len(candidates) != 1:
                raise ValueError("Select exactly one frozen suite for evaluation")
            suite = candidates[0].parent
            manifest, _, fingerprint = inspect_suite(suite)
            report["suite_fingerprint"] = fingerprint
            report["suite_id"] = manifest["id"]
            runs = []
            for model in job["models"]:
                run_name = model.replace("/", "--") + "-" + fingerprint[:10]
                destination = root / "data" / "runs" / run_name
                if job["replicas"] == 1:
                    run_metadata = evaluate_suite(suite, destination, "transformers", model, limit=job["limit"],
                                                  dtype="float16", device="cuda:0", attention=job["attention"],
                                                  max_pixels=job["max_pixels"], max_new_tokens=job["max_new_tokens"],
                                                  revision=job.get("revision"), quantization=job.get("quantization"))
                else:
                    config_path = root / "worker-config.json"
                    shards = root / "worker-runs" / run_name
                    _write(config_path, dict(job, model=model, suite=str(suite), shards=str(shards)))
                    processes = []
                    for index in range(job["replicas"]):
                        env = os.environ.copy()
                        env["CUDA_VISIBLE_DEVICES"] = str(index)
                        code = "from pathlib import Path; from kaggle_runtime import _evaluate_worker; _evaluate_worker(Path(" + repr(str(config_path)) + "), " + str(index) + ")"
                        handle = (root / f"worker-{index}-{run_name}.log").open("w", encoding="utf-8")
                        process = subprocess.Popen([sys.executable, "-c", code], cwd=root, env=env, stdout=handle, stderr=subprocess.STDOUT)
                        processes.append((process, handle))
                    failed = []
                    for index, (process, handle) in enumerate(processes):
                        code = process.wait()
                        handle.close()
                        if code:
                            failed.append(index)
                    if failed:
                        raise RuntimeError(f"Model workers failed: {failed}; inspect retained worker logs")
                    run_metadata = merge_sharded_runs(suite, [shards / str(index) for index in range(job["replicas"])], destination)
                runs.append(run_metadata)
                report["runs"] = runs
                _write(output_report, report)
            report["runs"] = runs
        report["status"] = "complete"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = f"{type(exc).__name__}: {str(exc)[:4000]}"
        raise
    finally:
        report["runtime_seconds"] = round(time.perf_counter() - started, 3)
        _write(output_report, report)
        _archive_artifacts(root, Path("/kaggle/working/plotproof-artifacts.zip"))
        # Worker checkpoints/logs remain in /kaggle/working for failed-run diagnosis.

