"""Local evidence dashboard API. Heavy computation is routed to Kaggle."""
from __future__ import annotations

from contextlib import asynccontextmanager
from copy import deepcopy
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import secrets
import uuid
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .jobs import BoundedJobExecutor, JobCapacityError, api_job_identity, mark_api_job_failed, recover_api_jobs
from .storage import (DIFFICULTIES, FAMILIES, OPERATIONS, ROOT, artifact_dir, create_suite,
                      confined_path, data_root, export_artifact, list_artifacts, load_suite, read_json,
                      read_jsonl, safe_id, utc_now, verified_image_path, write_json)

pool = BoundedJobExecutor(max_workers=2, max_pending=6)


@asynccontextmanager
async def lifespan(application: FastAPI):
    global pool
    if pool.closed:
        pool = BoundedJobExecutor(max_workers=2, max_pending=6)
    recover_api_jobs()
    try:
        yield
    finally:
        pool.shutdown(wait=False)


app = FastAPI(title="PlotProof", version=__version__, lifespan=lifespan)


def authorized_workbench(authorization: str, password: str) -> bool:
    """Check browser-compatible Basic credentials without logging their contents."""
    if not authorization or len(authorization) > 8192:
        return False
    scheme, separator, encoded = authorization.partition(" ")
    if not separator or scheme.casefold() != "basic":
        return False
    try:
        username, separator, supplied = base64.b64decode(encoded, validate=True).partition(b":")
    except (binascii.Error, ValueError):
        return False
    # Evaluate both comparisons so a username mismatch does not short-circuit
    # the password comparison. UTF-8 matches the advertised Basic charset.
    valid_user = secrets.compare_digest(username, b"plotproof")
    valid_password = secrets.compare_digest(supplied, password.encode("utf-8"))
    return bool(separator) and valid_user & valid_password


@app.middleware("http")
async def local_request_boundary(request: Request, call_next):
    """Enforce local Host/Origin checks and optional whole-workbench login."""
    authority = request.headers.get("host", "")
    allowed_hosts = {"localhost", "127.0.0.1", "::1", "testserver"}
    allowed_hosts.update(value.strip().casefold() for value in os.environ.get("PLOTPROOF_ALLOWED_HOSTS", "").split(",") if value.strip())
    try:
        parsed_host = urlsplit("//" + authority)
        parsed_host.port  # Validate ports, including malformed IPv6 authorities.
        valid_host = (parsed_host.hostname in allowed_hosts and not parsed_host.username and not parsed_host.password
                      and not parsed_host.path and not parsed_host.query and not parsed_host.fragment)
    except ValueError:
        valid_host = False
    if not valid_host:
        return JSONResponse({"detail": "Host is not allowed for this local workbench"}, status_code=400)
    origin = request.headers.get("origin")
    if origin is not None and request.method not in {"GET", "HEAD", "OPTIONS"}:
        allowed_origins = {f"{request.url.scheme}://{authority}"}
        allowed_origins.update(f"http://{host}:5173" for host in ("localhost", "127.0.0.1", "[::1]"))
        allowed_origins.update(value.strip().rstrip("/") for value in os.environ.get("PLOTPROOF_ALLOWED_ORIGINS", "").split(",") if value.strip())
        if origin.rstrip("/") not in allowed_origins:
            return JSONResponse({"detail": "This browser origin is not allowed to change the local workbench"}, status_code=403)
    password = os.environ.get("PLOTPROOF_ACCESS_PASSWORD", "")
    public_health = request.url.path == "/api/health" and request.method in {"GET", "HEAD"}
    if password and not public_health:
        if not authorized_workbench(request.headers.get("authorization", ""), password):
            return JSONResponse({"detail": "Workbench authentication required"}, status_code=401,
                                headers={"WWW-Authenticate": 'Basic realm="PlotProof", charset="UTF-8"',
                                         "Cache-Control": "no-store"})
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers.append("Vary", "Authorization")
        return response
    return await call_next(request)


class SuiteRequest(BaseModel):
    seed: int = Field(default=20261130, ge=0, le=2**32 - 1)
    groups: int = Field(default=6, ge=1, le=400)
    difficulty: str = "medium"
    split: str = "test"


class RunRequest(BaseModel):
    suite_id: str
    provider: str = "openai-compatible"
    model: str
    base_url: str | None = None
    api_key_env: str = "PLOTPROOF_API_KEY"
    limit: int | None = Field(default=None, ge=3, multiple_of=3)


class AuditRequest(BaseModel):
    suite_id: str
    task_id: str
    mutation: str = "wrong_answer"


def fail(error: Exception):
    if isinstance(error, FileNotFoundError):
        raise HTTPException(404, "Artifact not found") from error
    raise HTTPException(422, str(error)) from error


def public_task(task: dict, suite_id: str) -> dict:
    return {**task, "image_url": f"/api/suites/{suite_id}/images/{task['id']}.png"}


@app.get("/api/health")
def health():
    return {"status": "ok", "version": __version__}


@app.get("/api/overview")
def overview():
    suites, runs = list_artifacts("suites"), list_artifacts("runs")
    return {"suites": suites, "runs": runs,
            "totals": {"suites": len(suites), "tasks": sum(row.get("task_count", 0) for row in suites),
                       "groups": sum(row.get("group_count", 0) for row in suites), "runs": len(runs)},
            "capabilities": {"families": FAMILIES, "operations": OPERATIONS, "difficulties": DIFFICULTIES},
            "compute": {"batch_target": "Kaggle CPU", "model_target": "Kaggle T4x2",
                        "local_preview_max_groups": 18, "credentials": "Environment variables only",
                        "gpu_status": "Verify allocated devices inside each Kaggle run"}}


@app.post("/api/suites")
def generate_suite(request: SuiteRequest):
    if request.groups > 18:
        raise HTTPException(422, "Use the Kaggle CPU notebook for bulk batches. Local previews support up to 18 groups.")
    try:
        return create_suite(**request.model_dump())
    except (ValueError, FileNotFoundError) as error:
        fail(error)


@app.get("/api/suites/{suite_id}")
def get_suite(suite_id: str):
    try:
        _, manifest, tasks = load_suite(suite_id, verify_images=True)
        return {"manifest": manifest, "tasks": [public_task(task, suite_id) for task in tasks],
                "integrity": {"accepted": True, "scope": "Frozen task records and PNG byte hashes; recorded raster acceptance is historical."}}
    except (ValueError, FileNotFoundError) as error:
        fail(error)


@app.get("/api/suites/{suite_id}/tasks/{task_id}")
def get_task(suite_id: str, task_id: str):
    try:
        safe_id(task_id)
        directory, _, tasks = load_suite(suite_id)
        task = next((task for task in tasks if task["id"] == task_id), None)
        if task is None:
            raise FileNotFoundError()
        verified_image_path(directory, task)
        return public_task(task, suite_id)
    except (ValueError, FileNotFoundError) as error:
        fail(error)


@app.get("/api/suites/{suite_id}/images/{task_id}.png")
def get_image(suite_id: str, task_id: str):
    try:
        safe_id(task_id)
        directory, _, tasks = load_suite(suite_id)
        task = next((task for task in tasks if task["id"] == task_id), None)
        if task is None:
            raise FileNotFoundError()
        image_path = verified_image_path(directory, task)
        return FileResponse(image_path, media_type="image/png")
    except (ValueError, FileNotFoundError) as error:
        fail(error)


@app.get("/api/suites/{suite_id}/export")
def suite_export(suite_id: str):
    try:
        return FileResponse(export_artifact("suites", suite_id), media_type="application/zip", filename=f"{suite_id}.zip")
    except (ValueError, FileNotFoundError) as error:
        fail(error)


def run_evaluation(run_dir: Path, request: RunRequest, identity: dict):
    from .evaluation import evaluate_suite
    try:
        directory, _, _ = load_suite(request.suite_id)
        options = {key: value for key, value in {"base_url": request.base_url, "api_key_env": request.api_key_env}.items() if value is not None}
        evaluate_suite(directory, run_dir, request.provider, request.model, limit=request.limit, api_job_owner=identity, **options)
    except Exception as error:
        metadata = read_json(run_dir / "run.json")
        message = str(error)
        secret = os.environ.get(request.api_key_env, "")
        if secret:
            message = message.replace(secret, "[REDACTED]")
        metadata.update(status="failed", completed_at=utc_now(), error=message)
        write_json(run_dir / "run.json", metadata)
        write_json(run_dir / "error.json", {"error": message})


def cancel_pending_run(run_dir: Path, identity: dict):
    try:
        mark_api_job_failed(run_dir, identity, "API evaluation was cancelled during server shutdown before it started. No model requests were retried.")
    except (OSError, ValueError):
        # Startup reconciliation can recover this record after the owner exits.
        pass


def preflight_run(request: RunRequest) -> RunRequest:
    from .evaluation import DEFAULT_CONFIG, _configuration, _selection

    if request.provider not in {"openai-compatible", "transformers"}:
        raise ValueError("Unsupported provider")
    model = request.model.strip()
    if not model:
        raise ValueError("Model identifier must not be blank")
    if request.provider == "transformers" and os.environ.get("PLOTPROOF_ALLOW_LOCAL_INFERENCE") != "1":
        raise ValueError("Run pretrained model inference in the Kaggle GPU notebook, then import its artifacts. Hosted API evaluation is available here.")
    options = {"base_url": DEFAULT_CONFIG["base_url"], "api_key_env": "PLOTPROOF_API_KEY"}
    if request.provider == "openai-compatible":
        endpoint = os.environ.get("PLOTPROOF_BASE_URL", DEFAULT_CONFIG["base_url"]).rstrip("/")
        if request.api_key_env != "PLOTPROOF_API_KEY":
            raise ValueError("Dashboard evaluations use only the server-configured PLOTPROOF_API_KEY")
        if request.base_url is not None and request.base_url.rstrip("/") != endpoint:
            raise ValueError("Dashboard endpoint is configured by the server with PLOTPROOF_BASE_URL")
        options = {"base_url": endpoint, "api_key_env": "PLOTPROOF_API_KEY"}
        if not os.environ.get("PLOTPROOF_API_KEY"):
            raise ValueError("Set the server environment variable PLOTPROOF_API_KEY before a hosted evaluation.")
    resolved = _configuration(options)
    _, _, tasks = load_suite(request.suite_id, verify_images=True)
    _selection(tasks, request.limit, resolved)
    return request.model_copy(update={"model": model, **options})


@app.post("/api/runs")
def start_run(request: RunRequest):
    try:
        request = preflight_run(request)
    except (ValueError, FileNotFoundError) as error:
        fail(error)
    try:
        reservation = pool.reserve()
    except JobCapacityError as error:
        raise HTTPException(429, str(error), headers={"Retry-After": "5"}) from error
    run_dir = None
    identity = None
    try:
        run_id = "run-" + uuid.uuid4().hex[:16]
        run_dir = artifact_dir("runs", run_id)
        identity = api_job_identity()
        metadata = {"id": run_id, "suite_id": request.suite_id, "provider": request.provider, "model": request.model,
                    "status": "pending", "created_at": utc_now(), "completed_at": None,
                    "config": request.model_dump(exclude={"suite_id", "model", "provider"}), "request_count": 0,
                    "api_job": identity}
        write_json(run_dir / "run.json", metadata)
        pool.submit_reserved(reservation, run_evaluation, run_dir, request, identity,
                             on_cancel=lambda: cancel_pending_run(run_dir, identity))
    except Exception as error:
        reservation.release()
        try:
            if run_dir is not None and identity is not None:
                mark_api_job_failed(run_dir, identity, "API evaluation could not be queued. No model requests were started.")
        except (OSError, ValueError):
            pass
        raise HTTPException(503, "Evaluation could not be queued; retry when the server is available") from error
    return metadata


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    try:
        directory = artifact_dir("runs", run_id)
        run = read_json(confined_path(directory, "run.json"))
        metrics_path = confined_path(directory, "metrics.json")
        metrics = read_json(metrics_path) if metrics_path.exists() else None
        responses = read_jsonl(confined_path(directory, "responses.jsonl"),
                               complete_lines_only=isinstance(run, dict) and run.get("status") in {"pending", "running"})
        if (not isinstance(run, dict) or (metrics is not None and not isinstance(metrics, dict))
                or any(not isinstance(response, dict) for response in responses)):
            raise ValueError("Run metadata, metrics and responses must be JSON objects")
        return {"run": run, "metrics": metrics, "responses": responses}
    except (ValueError, FileNotFoundError) as error:
        fail(error)


@app.get("/api/runs/{run_id}/export")
def run_export(run_id: str):
    try:
        return FileResponse(export_artifact("runs", run_id), media_type="application/zip", filename=f"{run_id}.zip")
    except (ValueError, FileNotFoundError) as error:
        fail(error)


@app.post("/api/audit-demo")
def audit_demo(request: AuditRequest):
    from PIL import Image, ImageDraw
    from .core import task_fingerprint
    from .validation import validate_task
    try:
        directory, _, tasks = load_suite(request.suite_id)
        original = next((task for task in tasks if task["id"] == request.task_id), None)
        if original is None:
            raise FileNotFoundError()
        safe_id(request.task_id)
        if request.mutation not in {"wrong_answer", "missing_label", "bar_geometry", "missing_legend", "clipped_label"}:
            raise ValueError("Unsupported audit mutation")
        task = deepcopy(original)
        manifest = read_json(confined_path(directory, Path("render") / f"{task['id']}.json"))
        audit_id = "audit-" + uuid.uuid4().hex[:12]
        image_path = confined_path(data_root(), Path("audits") / f"{audit_id}.png")
        image_path.parent.mkdir(exist_ok=True)
        with Image.open(verified_image_path(directory, task), formats=["PNG"]) as image:
            if image.size != (1280, 800) or image.mode != "RGB":
                raise ValueError("Expected a 1280x800 RGB PNG chart")
            image = image.convert("RGB")
            if request.mutation == "wrong_answer":
                task["answer"] = task["answer"] + 1 if isinstance(task["answer"], int) else "INVALID ANSWER"
            else:
                regions = manifest.get("shapes", []) if request.mutation == "bar_geometry" else manifest.get("text_regions", [])
                if not regions:
                    raise ValueError("No matching region in this renderer manifest")
                if request.mutation == "bar_geometry":
                    region = next((row for row in regions if row.get("kind") == "rectangle"), None)
                    if region is None:
                        raise ValueError("Select a grouped or stacked bar task for a bar-geometry mutation")
                elif request.mutation == "missing_legend":
                    region = next((row for row in regions if row.get("role") == "legend"), None)
                    if region is None:
                        raise ValueError("No legend label available to remove")
                else:
                    region = next((row for row in regions if row.get("role") == "value"), regions[0])
                box = region.get("bbox") or region.get("bounds")
                if not box or len(box) != 4:
                    raise ValueError("Renderer region has no valid bounding box")
                surface = manifest.get("background", "white")
                if request.mutation == "missing_label" and task["family"] == "stacked_bar" and "series_index" in region:
                    surface = task["style"]["palette"][region["series_index"]]
                if request.mutation == "clipped_label":
                    # Erase half of a required category glyph region.
                    region = next(row for row in regions if row.get("role") == "category")
                    box = list(region["bbox"])
                    box[0] = (box[0] + box[2]) // 2
                ImageDraw.Draw(image).rectangle(box, fill=surface)
            image.save(image_path)
        # Update checksums to demonstrate semantic/raster rejection independently
        # of a simple file-integrity mismatch, without changing the frozen suite.
        task["task_sha256"] = task_fingerprint(task)
        task["image_sha256"] = hashlib.sha256(image_path.read_bytes()).hexdigest()
        manifest["image_sha256"] = task["image_sha256"]
        result = validate_task(task, image_path, manifest)
        return {"original": public_task(original, request.suite_id), "mutation": request.mutation,
                "mutated_image_url": f"/api/audits/{audit_id}.png", "validation": result}
    except (ValueError, OSError) as error:
        fail(error)


@app.get("/api/audits/{audit_id}.png")
def get_audit_image(audit_id: str):
    try:
        path = confined_path(data_root(), Path("audits") / f"{safe_id(audit_id)}.png")
        if not path.exists():
            raise FileNotFoundError()
        return FileResponse(path, media_type="image/png")
    except (ValueError, FileNotFoundError) as error:
        fail(error)


dist = ROOT / "web" / "dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True), name="dashboard")
