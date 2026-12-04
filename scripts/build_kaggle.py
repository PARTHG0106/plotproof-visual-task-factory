"""Build private Kaggle notebooks from an explicit allowlist, never credentials.

This command creates reviewable notebook files; it does not launch compute or read
a Kaggle authentication profile. The existing kaggle_remote.py wrapper handles
authenticated launches separately.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ALLOWLIST = (
    "plotproof/__init__.py", "plotproof/core.py", "plotproof/render.py", "plotproof/validation.py",
    "plotproof/storage.py", "plotproof/evaluation.py", "plotproof/metrics.py",
    "requirements.txt", "requirements-gpu.txt",
)
CPU_REQUIREMENTS = "numpy==2.2.6\nPillow==13.0.0\n"
MAX_EMBEDDED_BYTES = 8 * 1024 * 1024


def discover_t4_identifier() -> dict:
    """Discover the documented CLI machine_shape from the installed official SDK."""
    spec = importlib.util.find_spec("kagglesdk")
    if not spec or not spec.origin:
        raise RuntimeError("Install the official Kaggle CLI to discover its documented accelerator identifier")
    path = Path(spec.origin).parent / "kernels" / "types" / "kernels_api_service.py"
    text = path.read_text(encoding="utf-8")
    if "def machine_shape(" not in text or not re.search(r"\*\s+NvidiaTeslaT4\b", text):
        raise RuntimeError("Installed SDK does not document the NVIDIA T4 machine_shape; inspect current official documentation")
    return {"identifier": "NvidiaTeslaT4", "source": "installed official kagglesdk machine_shape documentation",
            "source_file": str(path), "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "verification": "Notebook verifies actual device count and Tesla T4 names before loading models"}


def _read_allowed(root: Path, relative: str) -> bytes:
    path = root / relative
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(f"Missing or unsafe allowlisted source: {relative}")
    return path.read_bytes()


def _suite_files(suite_dir: Path) -> dict[str, bytes]:
    sys.path.insert(0, str(ROOT))
    from plotproof.evaluation import inspect_suite
    manifest, tasks, _ = inspect_suite(suite_dir)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}", manifest["id"]):
        raise ValueError("Unsafe suite identifier")
    prefix = f"data/suites/{manifest['id']}"
    content = {}
    relative_paths = {"manifest.json", "tasks.jsonl"}
    if (suite_dir / "rejections.jsonl").exists():
        relative_paths.add("rejections.jsonl")
    for task in tasks:
        relative_paths.add(task["image_path"])
        render = f"render/{task['id']}.json"
        if (suite_dir / render).exists():
            relative_paths.add(render)
    for relative in sorted(relative_paths):
        path = suite_dir / relative
        if path.is_symlink() or not path.resolve().is_relative_to(suite_dir.resolve()):
            raise ValueError("Unsafe suite file")
        content[f"{prefix}/{relative}"] = path.read_bytes()
    return content


def build_payload(root: Path, suite_dir: Path | None = None) -> tuple[bytes, dict]:
    """Read only named source/dependency files and manifest-referenced suite files."""
    root = Path(root).resolve()
    files = {relative: _read_allowed(root, relative) for relative in SOURCE_ALLOWLIST}
    files["kaggle_runtime.py"] = _read_allowed(root, "notebooks/templates/runtime.py")
    files["requirements-cpu.txt"] = CPU_REQUIREMENTS.encode()
    if suite_dir:
        files.update(_suite_files(Path(suite_dir).resolve()))
    manifest = {"format": "plotproof-allowlisted-bundle-v1", "files": {
        name: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)} for name, data in sorted(files.items())}}
    files["bundle-manifest.json"] = json.dumps(manifest, sort_keys=True).encode()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    payload = stream.getvalue()
    if len(payload) > MAX_EMBEDDED_BYTES:
        raise ValueError("Embedded bundle exceeds 8 MiB; generate the bulk suite in Kaggle CPU and attach that private kernel output instead")
    manifest["archive_sha256"] = hashlib.sha256(payload).hexdigest()
    manifest["archive_bytes"] = len(payload)
    return payload, manifest


def build_notebook(output: Path, *, account: str, slug: str, mode: str,
                   suite_dir: Path | None = None, input_kernel: str | None = None, suite_id: str | None = None,
                   models: list[str] | None = None, limit: int | None = None, replicas: int = 1,
                   required_gpus: int = 2, seed: int = 6072026, groups: int = 18, batches: int = 1,
                   difficulty: str = "medium", split: str = "test", workers: int = 2,
                   max_pixels: int = 1048576, max_new_tokens: int = 128, attention: str = "sdpa",
                   revision: str | None = None, quantization: str | None = None,
                   root: Path = ROOT) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", account) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        raise ValueError("Supply a valid Kaggle account and lowercase kernel slug; no credential file is read")
    if mode not in {"generate", "audit", "evaluate"}:
        raise ValueError("Mode must be generate, audit or evaluate")
    if input_kernel and (suite_dir or not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_-]+(?:/\d+)?", input_kernel)):
        raise ValueError("Use one attached private kernel or one embedded local suite")
    if mode in {"audit", "evaluate"} and not (suite_dir or input_kernel):
        raise ValueError("Evaluation/audit requires an immutable suite or attached CPU kernel output")
    if mode == "generate" and (suite_dir or input_kernel):
        raise ValueError("Generation notebooks package source only")
    if limit is not None and (limit < 3 or limit % 3):
        raise ValueError("Evaluation limit must be a multiple of 3")
    if not 0 <= seed <= 2**32 - 1 or not 1 <= groups <= 400 or not 1 <= batches <= 8 or not 1 <= workers <= 8:
        raise ValueError("Invalid bounded CPU batch settings")
    if replicas not in {1, 2} or required_gpus not in {1, 2} or replicas > required_gpus:
        raise ValueError("Use one or two replicas, no more than required GPU count")
    if quantization not in {None, "int4"} or attention not in {"sdpa", "eager"}:
        raise ValueError("Unsupported precision or attention")
    if difficulty not in {"easy", "medium", "hard"} or split not in {"development", "test"}:
        raise ValueError("Invalid difficulty/split")
    if max_pixels < 16384 or max_new_tokens < 1:
        raise ValueError("Invalid bounded image/output settings")
    accelerator = discover_t4_identifier() if mode == "evaluate" else None
    payload, manifest = build_payload(root, suite_dir)
    output = Path(output).resolve()
    if output.exists() and any(output.iterdir()):
        raise ValueError("Notebook output directory must be new or empty; do not upload a workspace directory")
    output.mkdir(parents=True, exist_ok=True)
    job = {"mode": mode, "models": models or ["Qwen/Qwen3-VL-4B-Instruct"], "limit": limit,
           "replicas": replicas, "required_gpus": required_gpus, "seed": seed, "groups": groups,
           "batches": batches, "difficulty": difficulty, "split": split, "workers": workers,
           "max_pixels": max_pixels, "max_new_tokens": max_new_tokens, "attention": attention,
           "revision": revision, "quantization": quantization, "input_kernel": input_kernel,
           "suite_id": suite_id, "requested_accelerator": accelerator["identifier"] if accelerator else "CPU"}
    encoded = base64.b64encode(payload).decode("ascii")
    bootstrap = '''import base64, hashlib, io, json, sys, subprocess, zipfile
from pathlib import Path
root = Path("/kaggle/working/plotproof")
root.mkdir(parents=True, exist_ok=True)
payload = base64.b64decode(PAYLOAD)
assert hashlib.sha256(payload).hexdigest() == PAYLOAD_SHA256, "Uploaded bundle hash mismatch"
with zipfile.ZipFile(io.BytesIO(payload)) as archive:
    manifest = json.loads(archive.read("bundle-manifest.json"))
    assert set(archive.namelist()) == set(manifest["files"]) | {"bundle-manifest.json"}
    for info in archive.infolist():
        target = (root / info.filename).resolve()
        assert target.is_relative_to(root.resolve()), "Unsafe uploaded path"
        assert not (info.external_attr >> 16 & 0o170000 == 0o120000), "Symlinks are not allowed"
        data = archive.read(info)
        if info.filename != "bundle-manifest.json":
            assert hashlib.sha256(data).hexdigest() == manifest["files"][info.filename]["sha256"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
requirements = root / ("requirements-gpu.txt" if JOB["mode"] == "evaluate" else "requirements-cpu.txt")
subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r", str(requirements)], check=True, cwd=root)
sys.path.insert(0, str(root))
print("Verified allowlisted source bundle", PAYLOAD_SHA256)
'''
    bootstrap = "PAYLOAD = " + repr(encoded) + "\nPAYLOAD_SHA256 = " + repr(manifest["archive_sha256"]) + "\nJOB = " + repr(job) + "\n" + bootstrap
    cells = [
        {"cell_type": "markdown", "id": "plotproof-intro", "metadata": {}, "source": "# PlotProof private " + mode + "\nSource and suite files are allowlisted and hashed. No credentials are embedded. GPU jobs verify actual T4 devices before loading a pretrained model. Model results are measured, not simulated."},
        {"cell_type": "code", "id": "plotproof-bootstrap", "execution_count": None, "metadata": {}, "outputs": [], "source": bootstrap},
        {"cell_type": "code", "id": "plotproof-run", "execution_count": None, "metadata": {}, "outputs": [], "source":
         "# Use a fresh interpreter after installation; notebook kernels may cache older library modules.\n"
         "(root / 'job.json').write_text(json.dumps(JOB), encoding='utf-8')\n"
         "subprocess.run([sys.executable, '-c', \"from pathlib import Path; import json; from kaggle_runtime import run; root = Path.cwd(); run(root, json.loads((root / 'job.json').read_text()))\"], cwd=root, check=True)\n"
         "print('Artifacts: /kaggle/working/plotproof-artifacts.zip and plotproof-environment.json')"},
    ]
    notebook = {"nbformat": 4, "nbformat_minor": 5, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}}, "cells": cells}
    metadata = {"id": f"{account}/{slug}", "title": slug.replace("-", " ").title(), "code_file": "plotproof.ipynb",
                "language": "python", "kernel_type": "notebook", "is_private": True,
                "enable_gpu": mode == "evaluate", "enable_tpu": False, "enable_internet": True,
                "dataset_sources": [], "competition_sources": [], "kernel_sources": [input_kernel] if input_kernel else [], "model_sources": []}
    if accelerator:
        metadata["machine_shape"] = accelerator["identifier"]
    (output / "plotproof.ipynb").write_text(json.dumps(notebook, ensure_ascii=False), encoding="utf-8")
    (output / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (output / "source-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    launch = {"kernel": metadata["id"], "mode": mode, "job": job, "accelerator_discovery": accelerator,
              "notebook_sha256": hashlib.sha256((output / "plotproof.ipynb").read_bytes()).hexdigest(),
              "push_arguments": ["kernels", "push", "-p", str(output), "-t", "3600"] +
              (["--accelerator", accelerator["identifier"]] if accelerator else []),
              "status": "built_not_launched"}
    (output / "launch.json").write_text(json.dumps(launch, indent=2), encoding="utf-8")
    return launch


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["generate", "audit", "evaluate"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--suite", dest="suite_dir", type=Path)
    parser.add_argument("--input-kernel")
    parser.add_argument("--suite-id")
    parser.add_argument("--models", nargs="+", default=None)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--replicas", type=int, default=1)
    parser.add_argument("--required-gpus", type=int, default=2)
    parser.add_argument("--seed", type=int, default=6072026)
    parser.add_argument("--groups", type=int, default=18)
    parser.add_argument("--batches", type=int, default=1)
    parser.add_argument("--difficulty", choices=["easy", "medium", "hard"], default="medium")
    parser.add_argument("--split", choices=["development", "test"], default="test")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--max-pixels", type=int, default=1048576)
    parser.add_argument("--max-new-tokens", type=int, default=128)
    parser.add_argument("--attention", choices=["sdpa", "eager"], default="sdpa")
    parser.add_argument("--revision")
    parser.add_argument("--quantization", choices=["int4"])
    options = vars(parser.parse_args())
    output = options.pop("output")
    try:
        launch = build_notebook(output, **options)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(launch, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
