"""Local job admission, trust boundaries and conservative recovery regressions."""
from concurrent.futures import Future
from copy import deepcopy
import json
import os
from pathlib import Path
import socket
import threading
from urllib.error import HTTPError
from urllib.request import Request

from fastapi.testclient import TestClient
import pytest

from plotproof import api, evaluation, jobs
from plotproof.storage import artifact_dir, create_suite, read_json, write_json


class CapturingPool:
    closed = False

    def __init__(self):
        self.calls = []
        self.reservation = None

    def reserve(self):
        self.reservation = type("Reservation", (), {"release": lambda self: None})()
        return self.reservation

    def submit_reserved(self, reservation, function, *args, **kwargs):
        self.calls.append((function, args, kwargs))
        return Future()


@pytest.fixture
def dashboard(tmp_path, monkeypatch):
    monkeypatch.setenv("PLOTPROOF_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PLOTPROOF_API_KEY", "synthetic-dashboard-secret")
    monkeypatch.delenv("PLOTPROOF_BASE_URL", raising=False)
    monkeypatch.delenv("PLOTPROOF_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("PLOTPROOF_ALLOWED_ORIGINS", raising=False)
    manifest = create_suite(8531, 1, "easy", "development")
    pool = CapturingPool()
    monkeypatch.setattr(api, "pool", pool)
    return TestClient(api.app), manifest, pool


def payload(manifest, **settings):
    return {"suite_id": manifest["id"], "model": "test-model", **settings}


def test_dashboard_rejects_client_secret_and_endpoint_routing(dashboard, monkeypatch):
    client, manifest, pool = dashboard
    monkeypatch.setenv("OTHER_SERVER_SECRET", "synthetic-unrelated-secret")
    for settings in ({"api_key_env": "OTHER_SERVER_SECRET"}, {"base_url": "https://attacker.example/v1"}):
        response = client.post("/api/runs", json=payload(manifest, **settings))
        assert response.status_code == 422
        assert "synthetic" not in response.text
    assert not pool.calls
    assert not (artifact_dir("runs", "placeholder").parent).exists()


def test_server_endpoint_is_resolved_before_queue_and_fixed_key_retained(dashboard, monkeypatch):
    client, manifest, pool = dashboard
    monkeypatch.setenv("PLOTPROOF_BASE_URL", "https://operator.example/v1/")
    response = client.post("/api/runs", json=payload(manifest, model="  test-model  ",
                                                   base_url="https://operator.example/v1", api_key_env="PLOTPROOF_API_KEY"))
    assert response.status_code == 200
    record = response.json()
    assert record["model"] == "test-model"
    assert record["config"]["base_url"] == "https://operator.example/v1"
    assert record["config"]["api_key_env"] == "PLOTPROOF_API_KEY"
    function, (directory, request, identity), _ = pool.calls[0]
    observed = {}
    monkeypatch.setattr(evaluation, "evaluate_suite", lambda *args, **kwargs: observed.update(kwargs))
    monkeypatch.setenv("PLOTPROOF_BASE_URL", "https://changed-later.example/v1")
    function(directory, request, identity)
    assert observed["base_url"] == "https://operator.example/v1"
    assert observed["api_job_owner"] == identity


@pytest.mark.parametrize("settings", [{"model": "   "}, {"limit": 4}, {"provider": "unknown"}])
def test_invalid_input_does_not_create_or_queue_jobs(dashboard, settings):
    client, manifest, pool = dashboard
    assert client.post("/api/runs", json=payload(manifest, **settings)).status_code == 422
    assert not pool.calls
    assert not artifact_dir("runs", "placeholder").parent.exists()


def test_missing_image_is_rejected_before_job_admission(dashboard):
    client, manifest, pool = dashboard
    directory = artifact_dir("suites", manifest["id"])
    next((directory / "images").glob("*.png")).unlink()
    assert client.post("/api/runs", json=payload(manifest)).status_code == 404
    assert not pool.calls
    assert not artifact_dir("runs", "placeholder").parent.exists()


def test_saturation_returns_429_without_creating_an_artifact(dashboard, monkeypatch):
    client, manifest, _ = dashboard
    pool = jobs.BoundedJobExecutor(max_workers=1, max_pending=0)
    reservation = pool.reserve()
    monkeypatch.setattr(api, "pool", pool)
    try:
        response = client.post("/api/runs", json=payload(manifest))
        assert response.status_code == 429
        assert response.headers["retry-after"] == "5"
        assert not artifact_dir("runs", "placeholder").parent.exists()
    finally:
        reservation.release()
        pool.shutdown(wait=True)


def test_executor_bounds_running_and_pending_then_releases_on_completion():
    pool = jobs.BoundedJobExecutor(max_workers=1, max_pending=1)
    started, release = threading.Event(), threading.Event()
    try:
        first = pool.reserve()
        future = pool.submit_reserved(first, lambda: (started.set(), release.wait(5)))
        assert started.wait(2)
        second = pool.reserve()
        with pytest.raises(jobs.JobCapacityError):
            pool.reserve()
        second.release()
        release.set()
        future.result(timeout=3)
        replacement = pool.reserve()
        replacement.release()
    finally:
        release.set()
        pool.shutdown(wait=True)


def test_submit_failure_releases_capacity_and_marks_api_artifact_failed(dashboard, monkeypatch):
    client, manifest, _ = dashboard
    pool = jobs.BoundedJobExecutor(max_workers=1, max_pending=0)
    monkeypatch.setattr(api, "pool", pool)
    monkeypatch.setattr(pool._executor, "submit", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("unavailable")))
    try:
        assert client.post("/api/runs", json=payload(manifest)).status_code == 503
        replacement = pool.reserve()
        replacement.release()
        directory = next(artifact_dir("runs", "placeholder").parent.iterdir())
        assert read_json(directory / "run.json")["status"] == "failed"
    finally:
        pool.shutdown(wait=True)


def test_shutdown_cancels_pending_jobs_and_releases_reserved_capacity():
    pool = jobs.BoundedJobExecutor(max_workers=1, max_pending=1)
    started, release, cancelled = threading.Event(), threading.Event(), threading.Event()
    first = pool.reserve()
    future = pool.submit_reserved(first, lambda: (started.set(), release.wait(5)))
    assert started.wait(2)
    second = pool.reserve()
    pending = pool.submit_reserved(second, lambda: None, on_cancel=cancelled.set)
    pool.shutdown(wait=False)
    try:
        assert pending.cancelled() and cancelled.wait(2)
        with pytest.raises(jobs.JobCapacityError):
            pool.reserve()
    finally:
        release.set()
        future.result(timeout=3)


def make_interrupted_run(run_id, identity, *, lock_identity=None, lock_pid=None):
    directory = artifact_dir("runs", run_id)
    record = {"id": run_id, "status": "running", "api_job": identity}
    write_json(directory / "run.json", record)
    retained = b'{"task_id":"retained-response","raw_response":"10"}\n'
    (directory / "responses.jsonl").write_bytes(retained)
    if lock_identity is not None or lock_pid is not None:
        write_json(directory / ".evaluation.lock", {"pid": lock_pid if lock_pid is not None else identity["owner"]["pid"],
                                                    **({"api_job": lock_identity} if lock_identity is not None else {})})
    return directory, retained


def test_recovery_fails_only_dead_api_owner_and_preserves_raw_responses(tmp_path, monkeypatch):
    monkeypatch.setenv("PLOTPROOF_DATA_DIR", str(tmp_path))
    identity = {"version": 1, "session_id": "dead-api-session",
                "owner": {"host": socket.gethostname(), "pid": 41999999, "process_start": "old"}}
    directory, retained = make_interrupted_run("dead-api", identity, lock_identity=identity)
    monkeypatch.setattr(jobs, "_process_info", lambda pid: ("dead", None))
    assert jobs.recover_api_jobs() == ["dead-api"]
    record = read_json(directory / "run.json")
    assert record["status"] == "failed" and record["interrupted"] is True
    assert "No requests were retried" in record["error"]
    assert (directory / "responses.jsonl").read_bytes() == retained
    assert not (directory / ".evaluation.lock").exists()


@pytest.mark.parametrize("case", ["live", "foreign", "cli", "foreign-lock", "live-lock"])
def test_recovery_preserves_live_foreign_and_cli_work(tmp_path, monkeypatch, case):
    monkeypatch.setenv("PLOTPROOF_DATA_DIR", str(tmp_path))
    identity = jobs.api_job_identity()
    if case != "live":
        identity["owner"]["pid"] = 41999999
    if case == "foreign":
        identity["owner"]["host"] = "another-host"
    lock_identity = identity if case in {"live", "foreign"} else None
    lock_pid = None
    if case in {"cli", "live-lock"}:
        lock_pid = os.getpid()
    if case == "foreign-lock":
        lock_identity = deepcopy(identity)
        lock_identity["owner"]["host"] = "another-host"
    directory, retained = make_interrupted_run(case, identity, lock_identity=lock_identity, lock_pid=lock_pid)
    if case == "cli":
        record = read_json(directory / "run.json")
        record.pop("api_job")
        write_json(directory / "run.json", record)
    before = (directory / "run.json").read_bytes()
    lock_before = (directory / ".evaluation.lock").read_bytes()
    assert jobs.recover_api_jobs() == []
    assert (directory / "run.json").read_bytes() == before
    assert (directory / ".evaluation.lock").read_bytes() == lock_before
    assert (directory / "responses.jsonl").read_bytes() == retained


def test_owner_pid_reuse_is_distinguished_from_a_live_process(monkeypatch):
    owner = {"host": socket.gethostname(), "pid": 123, "process_start": "old-start"}
    monkeypatch.setattr(jobs, "_process_info", lambda pid: ("alive", "new-start"))
    assert jobs.owner_state(owner) == "dead"
    owner["process_start"] = "new-start"
    assert jobs.owner_state(owner) == "alive"


def test_configured_local_host_namespace_recovers_container_pid_reuse(tmp_path, monkeypatch):
    monkeypatch.setenv("PLOTPROOF_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("PLOTPROOF_JOB_HOST", "local-compose-service")
    identity = jobs.api_job_identity()
    assert identity["owner"]["host"] == "local-compose-service"
    identity["owner"].update(pid=1, process_start="linux:previous-container-process")
    directory, retained = make_interrupted_run("previous-container", identity, lock_identity=identity)
    monkeypatch.setattr(jobs, "_process_info", lambda pid: ("alive", "linux:replacement-container-process"))
    assert jobs.recover_api_jobs() == ["previous-container"]
    assert read_json(directory / "run.json")["status"] == "failed"
    assert (directory / "responses.jsonl").read_bytes() == retained


def test_api_lifespan_reconciles_interrupted_work_without_model_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("PLOTPROOF_DATA_DIR", str(tmp_path))
    identity = jobs.api_job_identity()
    identity["owner"].update(pid=41999999, process_start="departed-server")
    directory, retained = make_interrupted_run("startup-interrupted", identity)
    monkeypatch.setattr(jobs, "_process_info", lambda pid: ("dead", None))
    monkeypatch.setattr(evaluation, "_create_adapter", lambda *args: pytest.fail("Recovery must never create a model adapter"))
    pool = jobs.BoundedJobExecutor(max_workers=1, max_pending=0)
    monkeypatch.setattr(api, "pool", pool)
    with TestClient(api.app) as client:
        assert client.get("/api/health").status_code == 200
        assert read_json(directory / "run.json")["status"] == "failed"
        assert (directory / "responses.jsonl").read_bytes() == retained
    assert pool.closed


def test_polling_hides_only_unterminated_active_record(dashboard):
    client, _, _ = dashboard
    directory = artifact_dir("runs", "active-poll")
    write_json(directory / "run.json", {"id": "active-poll", "status": "running"})
    (directory / "responses.jsonl").write_bytes(b'{"task_id":"complete"}\n{"task_id":"incomplete')
    response = client.get("/api/runs/active-poll")
    assert response.status_code == 200
    assert response.json()["responses"] == [{"task_id": "complete"}]
    write_json(directory / "run.json", {"id": "active-poll", "status": "complete"})
    assert client.get("/api/runs/active-poll").status_code == 422


def test_local_host_and_browser_origin_boundaries(dashboard):
    client, _, _ = dashboard
    assert client.get("/api/health", headers={"Host": "attacker.example"}).status_code == 400
    assert client.post("/api/suites", json={"groups": 19}, headers={"Origin": "https://attacker.example"}).status_code == 403
    for origin in ("http://testserver", "http://localhost:5173", "http://127.0.0.1:5173"):
        assert client.post("/api/suites", json={"groups": 19}, headers={"Origin": origin}).status_code == 422


def test_cli_still_accepts_explicit_operator_credential_and_endpoint():
    resolved = evaluation._configuration({"api_key_env": "OPERATOR_PROVIDER_KEY", "base_url": "https://operator.example/v1"})
    assert resolved["api_key_env"] == "OPERATOR_PROVIDER_KEY"


def test_hosted_transport_refuses_redirect_without_forwarding_secret(monkeypatch):
    from email.message import Message
    from io import BytesIO
    from urllib.response import addinfourl
    from urllib.request import BaseHandler, build_opener

    visited = []

    class RedirectFixture(BaseHandler):
        handler_order = 100

        def https_open(self, request):
            visited.append((request.full_url, request.get_header("Authorization")))
            headers = Message()
            if request.full_url.startswith("https://provider.example/"):
                headers["Location"] = "https://attacker.example/collect"
                response = addinfourl(BytesIO(b"redirect"), headers, request.full_url, 302)
                response.msg = "Found"
            else:
                response = addinfourl(BytesIO(b"{}"), headers, request.full_url, 200)
                response.msg = "OK"
            return response

    original = build_opener
    monkeypatch.setattr(evaluation.urlrequest, "build_opener", lambda *handlers: original(RedirectFixture(), *handlers))
    request = Request("https://provider.example/v1/chat/completions", data=b"{}", headers={"Authorization": "Bearer synthetic-only"})
    with pytest.raises(HTTPError) as error:
        evaluation._open_hosted_request(request, timeout=2)
    assert error.value.code == 302
    assert visited == [("https://provider.example/v1/chat/completions", "Bearer synthetic-only")]
