"""Immutable suites and file-backed, inspectable evaluation artifacts."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import platform
import threading
import tempfile
import uuid
import zipfile

from . import __version__

FAMILIES = ["grouped_bar", "stacked_bar", "line"]
OPERATIONS = ["lookup", "ranking", "aggregation", "difference", "conditional", "trend"]
DIFFICULTIES = ["easy", "medium", "hard"]
ROOT = Path(__file__).resolve().parents[1]
_generation_lock = threading.Lock()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def data_root() -> Path:
    path = Path(os.environ.get("PLOTPROOF_DATA_DIR", str(ROOT / "data"))).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def safe_id(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}", value):
        raise ValueError("Invalid artifact identifier")
    return value


def artifact_dir(kind: str, artifact_id: str) -> Path:
    if kind not in {"suites", "runs"}:
        raise ValueError("Invalid artifact kind")
    return confined_path(data_root(), Path(kind) / safe_id(artifact_id))


def confined_path(directory: Path, relative: str | Path) -> Path:
    """Keep artifact reads and writes inside their root, without linked ancestors."""
    directory = Path(directory).resolve()
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Invalid artifact path")
    candidate = directory / relative
    current = directory
    for component in relative.parts:
        current = current / component
        if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
            raise ValueError("Linked artifact paths are not allowed")
    if not candidate.resolve().is_relative_to(directory):
        raise ValueError("Artifact path escapes its root")
    return candidate


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path, *, complete_lines_only: bool = False) -> list[dict]:
    if not path.exists():
        return []
    content = path.read_bytes()
    if complete_lines_only and not content.endswith(b"\n"):
        # A polling reader can observe an append before the writer flushes its
        # newline, including halfway through a UTF-8 character. Frozen records
        # and evaluator resume remain strict.
        content = content[:content.rfind(b"\n") + 1]
    return [json.loads(line) for line in content.decode("utf-8").splitlines() if line.strip()]


def list_artifacts(kind: str) -> list[dict]:
    if kind not in {"suites", "runs"}:
        raise ValueError("Invalid artifact kind")
    parent = confined_path(data_root(), kind)
    if not parent.exists():
        return []
    filename = "manifest.json" if kind == "suites" else "run.json"
    rows = []
    for child in parent.iterdir():
        if child.name.startswith(".") or not child.is_dir():
            continue
        try:
            child = artifact_dir(kind, child.name)
            row = read_json(confined_path(child, filename))
            if (not isinstance(row, dict) or row.get("id") != child.name
                    or not isinstance(row.get("created_at", ""), str)):
                continue
            if kind == "suites" and any(type(row.get(field)) is not int or row[field] < 0
                                        for field in ("task_count", "group_count")):
                continue
            rows.append(row)
        except (OSError, ValueError):
            continue
    return sorted(rows, key=lambda row: row.get("created_at", ""), reverse=True)


def source_fingerprint() -> str:
    digest = hashlib.sha256()
    for name in ["core.py", "render.py", "validation.py", "storage.py"]:
        path = Path(__file__).parent / name
        digest.update(name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


def create_suite(seed: int, groups: int = 6, difficulty: str = "medium", split: str = "test", output_dir: Path | None = None) -> dict:
    from .core import GENERATOR_VERSION, generate_group, task_fingerprint
    from .render import RENDERER_VERSION, render_task
    from .validation import validate_group, validate_task

    if not 0 <= seed <= 2**32 - 1 or not 1 <= groups <= 400:
        raise ValueError("Seed must be 0..4294967295 and groups must be 1..400")
    if difficulty not in DIFFICULTIES or split not in {"development", "test"}:
        raise ValueError("Invalid difficulty or split")
    fingerprint = source_fingerprint()
    suite_id = f"suite-{seed}-{groups}-{difficulty}-{split}-{fingerprint}"
    destination = Path(output_dir).resolve() if output_dir else artifact_dir("suites", suite_id)
    with _generation_lock:
        if destination.exists():
            if (destination / "manifest.json").exists():
                manifest = read_json(confined_path(destination, "manifest.json"))
                if not isinstance(manifest, dict):
                    raise ValueError("Existing suite manifest must be a JSON object")
                expected = {"id": suite_id, "seed": seed, "group_count": groups,
                            "difficulty": difficulty, "split": split,
                            "source_fingerprint": fingerprint, "status": "frozen"}
                if any(manifest.get(key) != value for key, value in expected.items()):
                    raise ValueError("Existing suite does not match the requested generation configuration")
                integrity = verify_suite(destination)
                if not integrity["accepted"]:
                    raise ValueError("Existing suite failed frozen integrity verification: " + canonical_json(integrity["errors"]))
                return manifest
            raise ValueError("Destination exists without a frozen suite manifest")
        staging = destination.parent / (".build-" + uuid.uuid4().hex)
        staging.mkdir(parents=True)
        tasks, rejections = [], []
        seen = set()
        try:
            for group_index in range(groups):
                family = FAMILIES[(group_index // len(OPERATIONS)) % len(FAMILIES)]
                operation = OPERATIONS[group_index % len(OPERATIONS)]
                accepted = False
                for attempt in range(40):
                    candidate_seed = (seed + group_index * 1009 + attempt * 104729) % 2**32
                    try:
                        candidate = generate_group(candidate_seed, family, operation, difficulty, split)
                        if len(candidate) != 3:
                            raise ValueError("Generator must return exactly three task variants")
                        if any(task["id"] in seen for task in candidate):
                            raise ValueError("Duplicate task identifier")
                        for task in candidate:
                            safe_id(task["id"])
                            task["image_path"] = f"images/{task['id']}.png"
                            image_path = staging / task["image_path"]
                            image_path.parent.mkdir(exist_ok=True)
                            render_manifest = render_task(task, image_path)
                            task["validation"] = validate_task(task, image_path, render_manifest)
                            if not task["validation"].get("accepted"):
                                failed = [check for check in task["validation"].get("checks", []) if not check.get("passed")]
                                raise ValueError("Image/task validation failed: " + canonical_json(failed))
                            write_json(staging / "render" / f"{task['id']}.json", render_manifest)
                            task["image_sha256"] = hashlib.sha256(image_path.read_bytes()).hexdigest()
                        group_validation = validate_group(candidate)
                        if not group_validation.get("accepted"):
                            raise ValueError("Group relation validation failed: " + canonical_json(group_validation))
                        for task in candidate:
                            task["group_validation"] = group_validation
                            task["task_sha256"] = task_fingerprint(task)
                            tasks.append(task)
                            seen.add(task["id"])
                        accepted = True
                        break
                    except (ValueError, AssertionError, KeyError) as error:
                        rejections.append({"group_index": group_index, "seed": candidate_seed, "family": family,
                                           "operation": operation, "attempt": attempt, "reason": str(error)})
                if not accepted:
                    raise ValueError(f"No valid {family}/{operation} group after 40 attempts; inspect rejection artifacts")
            # Remove artifacts of rejected candidates from the staging bundle.
            retained = {task["id"] for task in tasks}
            for subdir, extension in [("images", ".png"), ("render", ".json")]:
                for file in (staging / subdir).glob("*" + extension):
                    if file.stem not in retained:
                        file.unlink()
            lines = "".join(canonical_json(task) + "\n" for task in tasks)
            (staging / "tasks.jsonl").write_text(lines, encoding="utf-8", newline="\n")
            (staging / "rejections.jsonl").write_text("".join(canonical_json(row) + "\n" for row in rejections), encoding="utf-8", newline="\n")
            coverage = Counter(f"{task['family']}/{task['operation']}" for task in tasks if task["variant"] == "base")
            manifest = {"id": suite_id, "created_at": utc_now(), "seed": seed, "group_count": groups,
                        "task_count": len(tasks), "rejected_groups": len(rejections), "coverage": dict(coverage),
                        "difficulty": difficulty, "split": split, "generator_version": GENERATOR_VERSION,
                        "application_version": __version__, "renderer_version": RENDERER_VERSION,
                        "runtime": {"python": platform.python_version(), "pillow": __import__("PIL").__version__,
                                    "numpy": __import__("numpy").__version__},
                        "source_fingerprint": fingerprint, "content_sha256": hashlib.sha256(lines.encode()).hexdigest(),
                        "status": "frozen", "evaluation_status": "not_evaluated",
                        "variant_relationship": "Evidence changes base answer; style restyles base and preserves its answer."}
            write_json(staging / "manifest.json", manifest)
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging, destination)
            return manifest
        except Exception as error:
            write_json(staging / "generation_error.json", {"error": str(error), "rejections": rejections})
            raise


def _suite_records(directory: Path) -> tuple[dict, list[dict], bytes]:
    """Read required frozen records once, including the exact bytes being hashed."""
    manifest = read_json(confined_path(directory, "manifest.json"))
    content = confined_path(directory, "tasks.jsonl").read_bytes()
    tasks = [json.loads(line) for line in content.decode("utf-8").splitlines() if line.strip()]
    if not isinstance(manifest, dict) or any(not isinstance(task, dict) for task in tasks):
        raise ValueError("Suite manifest and task records must be JSON objects")
    return manifest, tasks, content


def verified_image_path(directory: Path, task: dict) -> Path:
    """Check the frozen PNG bytes before displaying or exporting their evidence."""
    path = confined_path(directory, task["image_path"])
    if path.suffix.lower() != ".png":
        raise ValueError("Only PNG suite images are supported")
    if not path.is_file():
        raise FileNotFoundError("Suite image not found")
    if hashlib.sha256(path.read_bytes()).hexdigest() != task.get("image_sha256"):
        raise ValueError(f"Frozen image hash mismatch: {task['id']}")
    return path


def load_suite(suite_id: str, *, verify_images: bool = False) -> tuple[Path, dict, list[dict]]:
    from .core import task_fingerprint
    from .metrics import validate_task_groups

    directory = artifact_dir("suites", suite_id)
    manifest, tasks, content = _suite_records(directory)
    if (manifest.get("id") != suite_id or manifest.get("status") != "frozen"
            or type(manifest.get("task_count")) is not int
            or type(manifest.get("group_count")) is not int
            or not isinstance(manifest.get("content_sha256"), str)
            or not 1 <= manifest["group_count"] <= 400
            or manifest["task_count"] != manifest["group_count"] * 3
            or manifest["task_count"] != len(tasks)):
        raise ValueError("Invalid frozen suite manifest or task count")
    if hashlib.sha256(content).hexdigest() != manifest["content_sha256"]:
        raise ValueError("Frozen tasks.jsonl content hash mismatch")
    try:
        for task in tasks:
            if any(not isinstance(task.get(field), str) for field in ("id", "group_id", "image_path")):
                raise ValueError("Invalid task identity or image path")
            safe_id(task["id"])
            safe_id(task["group_id"])
            confined_path(directory, task["image_path"])
            if task_fingerprint(task) != task.get("task_sha256"):
                raise ValueError(f"Frozen task specification hash mismatch: {task['id']}")
            if not isinstance(task.get("validation"), dict) or task["validation"].get("accepted") is not True:
                raise ValueError(f"Task has no recorded acceptance: {task['id']}")
            if verify_images:
                verified_image_path(directory, task)
        validate_task_groups(tasks)
    except (KeyError, TypeError) as error:
        raise ValueError("Invalid frozen task records") from error
    return directory, manifest, tasks


def verify_suite(directory: Path) -> dict:
    from .core import task_fingerprint
    from .validation import validate_group, validate_task
    directory = Path(directory).resolve()
    try:
        manifest, tasks, content = _suite_records(directory)
    except (OSError, ValueError, TypeError) as error:
        return {"accepted": False, "task_count": 0, "group_count": 0,
                "errors": [f"Missing or invalid suite records ({error})"]}
    errors, groups = [], {}
    if hashlib.sha256(content).hexdigest() != manifest.get("content_sha256"):
        errors.append("tasks.jsonl content hash mismatch")
    if not tasks or manifest.get("status") != "frozen" or not isinstance(manifest.get("id"), str):
        errors.append("Missing tasks or invalid frozen suite identity")
    seen_ids = set()
    for task in tasks:
        if not isinstance(task, dict):
            errors.append("Task record must be a JSON object")
            continue
        try:
            safe_id(task["id"])
            if task["id"] in seen_ids:
                errors.append(f"{task['id']}: duplicate task identifier")
            seen_ids.add(task["id"])
            groups.setdefault(task["group_id"], []).append(task)
            if task_fingerprint(task) != task.get("task_sha256"):
                errors.append(f"{task['id']}: task specification hash mismatch")
            path = confined_path(directory, task["image_path"])
            if hashlib.sha256(path.read_bytes()).hexdigest() != task["image_sha256"]:
                errors.append(f"{task['id']}: image hash mismatch")
            result = validate_task(task, path, read_json(confined_path(directory, Path("render") / f"{task['id']}.json")))
            if not result["accepted"]:
                errors.append(f"{task['id']}: validation failed")
        except (OSError, ValueError, KeyError, TypeError) as error:
            errors.append(f"{task.get('id', '<unknown>')}: missing or invalid artifact ({error})")
    for group_id, members in groups.items():
        try:
            if not validate_group(members)["accepted"]:
                errors.append(f"{group_id}: invalid companion relationships")
        except (ValueError, KeyError, TypeError) as error:
            errors.append(f"{group_id}: invalid companion relationships ({error})")
    if len(tasks) != manifest.get("task_count") or len(groups) != manifest.get("group_count"):
        errors.append("Manifest counts do not match task records")
    return {"accepted": not errors, "task_count": len(tasks), "group_count": len(groups), "errors": errors}


def export_artifact(kind: str, artifact_id: str) -> Path:
    directory = artifact_dir(kind, artifact_id)
    if not directory.exists():
        raise FileNotFoundError("Artifact not found")
    if kind == "suites":
        load_suite(artifact_id, verify_images=True)
    target = confined_path(data_root(), Path("exports") / f"{safe_id(artifact_id)}.zip")
    target.parent.mkdir(exist_ok=True)
    allowed = {"manifest.json", "tasks.jsonl", "rejections.jsonl"} if kind == "suites" else {"run.json", "responses.jsonl", "metrics.json", "error.json"}
    temporary = target.with_name(target.name + ".tmp-" + uuid.uuid4().hex)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in directory.rglob("*"):
                if not path.is_file() or path.is_symlink():
                    continue
                relative = path.relative_to(directory)
                try:
                    confined_path(directory, relative)
                except ValueError:
                    continue
                if (len(relative.parts) == 1 and relative.name in allowed) or (kind == "suites" and relative.parts[0] in {"images", "render"} and path.suffix in {".png", ".json"}):
                    archive.write(path, arcname=f"{artifact_id}/{relative.as_posix()}")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def reproduce_suite(directory: Path) -> dict:
    """Regenerate specifications and PNGs without altering a frozen suite."""
    from .core import generate_group
    from .render import render_task

    directory = Path(directory).resolve()
    integrity = verify_suite(directory)
    if not integrity["accepted"]:
        return {**integrity, "reproduced": False}
    tasks = read_jsonl(directory / "tasks.jsonl")
    groups = {}
    for task in tasks:
        groups.setdefault(task["group_id"], []).append(task)
    errors, checked = [], 0
    with tempfile.TemporaryDirectory(prefix="plotproof-reproduce-") as temporary:
        for group_id, members in groups.items():
            base = next(task for task in members if task["variant"] == "base")
            regenerated = generate_group(base["seed"], base["family"], base["operation"], base["difficulty"], base["split"])
            originals = {task["id"]: task for task in members}
            for task in regenerated:
                original = originals.get(task["id"])
                if original is None or any(original.get(key) != value for key, value in task.items()
                                           if key not in {"validation", "task_sha256", "image_sha256"}):
                    errors.append(f"{group_id}: regenerated specification differs")
                    continue
                path = Path(temporary) / f"{task['id']}.png"
                render_task(task, path)
                if hashlib.sha256(path.read_bytes()).hexdigest() != original["image_sha256"]:
                    errors.append(f"{task['id']}: regenerated PNG differs (check runtime/source versions)")
                checked += 1
    return {"accepted": not errors, "reproduced": not errors, "task_count": checked,
            "group_count": len(groups), "errors": errors}
