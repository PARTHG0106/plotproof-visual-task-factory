"""Optional workbench access protects reads, writes, docs, and browser assets."""
import base64

from fastapi.testclient import TestClient
import pytest

from plotproof import api


PASSWORD = "synthetic-test-password:not-a-provider-key"


@pytest.fixture
def workbench(tmp_path, monkeypatch):
    monkeypatch.setenv("PLOTPROOF_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("PLOTPROOF_ACCESS_PASSWORD", raising=False)
    monkeypatch.delenv("PLOTPROOF_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("PLOTPROOF_ALLOWED_ORIGINS", raising=False)
    return TestClient(api.app)


def test_local_workbench_without_password_preserves_anonymous_access(workbench, monkeypatch):
    for configured in (None, ""):
        if configured is None:
            monkeypatch.delenv("PLOTPROOF_ACCESS_PASSWORD", raising=False)
        else:
            monkeypatch.setenv("PLOTPROOF_ACCESS_PASSWORD", configured)
        assert workbench.get("/api/overview").status_code == 200
        assert workbench.get("/docs").status_code == 200


@pytest.mark.parametrize("path", ["/", "/docs", "/openapi.json", "/api/overview",
                                 "/assets/dashboard.js", "/api/suites/private/images/task.png",
                                 "/api/runs/private/export"])
def test_password_protects_all_workbench_surfaces(workbench, monkeypatch, path):
    monkeypatch.setenv("PLOTPROOF_ACCESS_PASSWORD", PASSWORD)
    response = workbench.get(path)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == 'Basic realm="PlotProof", charset="UTF-8"'
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"detail": "Workbench authentication required"}
    assert PASSWORD not in response.text


@pytest.mark.parametrize("authorization", [
    "", "Basic", "Basic ***", "Bearer synthetic-test-token",
    "Basic " + base64.b64encode(b"plotproof").decode(),
    "Basic " + base64.b64encode(b"plotproof:").decode(),
    "Basic " + base64.b64encode(b"plotproof:incorrect").decode(),
    "Basic " + base64.b64encode(("wrong-user:" + PASSWORD).encode()).decode(),
    "Basic " + base64.b64encode(("plotproof:" + PASSWORD).encode()).decode() + "extra",
    "Basic " + "a" * 8192,
    b"Basic \xc3\xa9",
])
def test_missing_empty_malformed_and_wrong_credentials_are_rejected(workbench, monkeypatch, authorization):
    monkeypatch.setenv("PLOTPROOF_ACCESS_PASSWORD", PASSWORD)
    response = workbench.get("/api/overview", headers={"Authorization": authorization})
    assert response.status_code == 401
    assert response.json() == {"detail": "Workbench authentication required"}


def test_correct_login_allows_browser_api_and_docs_with_private_caching(workbench, monkeypatch):
    monkeypatch.setenv("PLOTPROOF_ACCESS_PASSWORD", PASSWORD)
    for path in ("/api/overview", "/docs", "/openapi.json"):
        response = workbench.get(path, auth=("plotproof", PASSWORD))
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "private, no-store"
        assert "Authorization" in response.headers["Vary"]
        assert "WWW-Authenticate" not in response.headers
    # The same browser credential authenticates static routes, including missing
    # assets, rather than presenting the login challenge again.
    assert workbench.get("/assets/no-such-test-asset.js", auth=("plotproof", PASSWORD)).status_code == 404


def test_unauthenticated_write_is_rejected_before_creating_artifacts(workbench, monkeypatch, tmp_path):
    monkeypatch.setenv("PLOTPROOF_ACCESS_PASSWORD", PASSWORD)
    response = workbench.post("/api/suites", json={"seed": 10, "groups": 1})
    assert response.status_code == 401
    assert not (tmp_path / "suites").exists()


def test_health_is_public_but_write_and_lookalike_paths_remain_protected(workbench, monkeypatch):
    monkeypatch.setenv("PLOTPROOF_ACCESS_PASSWORD", PASSWORD)
    response = workbench.get("/api/health")
    assert response.status_code == 200
    assert set(response.json()) == {"status", "version"}
    assert response.json()["status"] == "ok"
    assert workbench.post("/api/health").status_code == 401
    assert workbench.get("/api/health/private").status_code == 401


def test_authenticated_requests_still_require_safe_host_and_origin(workbench, monkeypatch):
    monkeypatch.setenv("PLOTPROOF_ACCESS_PASSWORD", PASSWORD)
    assert workbench.get("/api/overview", auth=("plotproof", PASSWORD),
                         headers={"Host": "attacker.example"}).status_code == 400
    blocked = workbench.post("/api/suites", json={"groups": 19}, auth=("plotproof", PASSWORD),
                             headers={"Origin": "https://attacker.example"})
    assert blocked.status_code == 403
    allowed = workbench.post("/api/suites", json={"groups": 19}, auth=("plotproof", PASSWORD),
                             headers={"Origin": "http://testserver"})
    assert allowed.status_code == 422  # Reached normal preview validation.


def test_password_rotation_takes_effect_without_provider_key_reuse(workbench, monkeypatch):
    monkeypatch.setenv("PLOTPROOF_API_KEY", "synthetic-provider-only-key")
    monkeypatch.setenv("PLOTPROOF_ACCESS_PASSWORD", PASSWORD)
    assert workbench.get("/api/overview", auth=("plotproof", "synthetic-provider-only-key")).status_code == 401
    monkeypatch.setenv("PLOTPROOF_ACCESS_PASSWORD", "replacement-test-password")
    assert workbench.get("/api/overview", auth=("plotproof", PASSWORD)).status_code == 401
    assert workbench.get("/api/overview", auth=("plotproof", "replacement-test-password")).status_code == 200
