"""Modo demo: solo los incidentes de ejemplo, sin llamar al modelo."""
import importlib
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import demo  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CLIENT = {"X-Client-Id": "alice-0000000000000000"}


@pytest.fixture
def demo_app(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("DEMO_MODE", "true")
    for name in [m for m in sys.modules if m in ("config", "app") or m.startswith(("models", "routes", "services"))]:
        del sys.modules[name]
    app_module = importlib.import_module("app")
    app_module.limiter.enabled = False
    import routes.analyze as analyze_route

    def no_model(*_args, **_kwargs):
        raise AssertionError("demo mode must not call the model")

    monkeypatch.setattr(analyze_route, "analyze_logs", no_model)
    monkeypatch.setattr(analyze_route, "analyze_logs_stream", no_model)
    return app_module.app.test_client()


def test_every_example_has_both_languages_with_the_same_severity():
    examples = demo._load()
    assert len(examples) == 6
    for ex in examples:
        es, en = ex["postmortem"]["es"], ex["postmortem"]["en"]
        assert es["language"] == "es"
        assert en["language"] == "en"
        assert es["severity"] == en["severity"], ex["id"]
        for pm in (es, en):
            for key in ("title", "summary", "timeline", "root_cause", "impact", "action_items"):
                assert pm.get(key), (ex["id"], key)


def test_demo_logs_match_examples_folder():
    """backend/demo copia examples/logs (el Docker solo lleva backend/): deben coincidir."""
    by_id = {ex["id"]: ex["logs"] for ex in demo._load()}
    for path in sorted((ROOT / "examples" / "logs").glob("*.log")):
        assert demo._normalize(by_id[path.stem]) == demo._normalize(path.read_text()), path.name


def test_queue_backlog_fixture_requires_analysis():
    from services.local_filtering import process_with_local_filter

    path = ROOT / "examples" / "logs" / "05-queue-backlog.log"
    postmortem, should_analyze, severity, cleaned = process_with_local_filter(path.read_text(), "en")
    assert should_analyze
    assert postmortem is None
    assert severity == "P2"
    assert "delivery SLA exceeded" in cleaned


def test_find_ignores_surrounding_whitespace():
    ex = demo._load()[1]
    padded = "\n\n" + "\n".join("  " + line for line in ex["logs"].splitlines()) + "\n"
    assert demo.find_postmortem(padded, "en")["title"] == ex["postmortem"]["en"]["title"]
    assert demo.find_postmortem("ERROR something else", "es") is None


def test_demo_endpoint_lists_examples(demo_app):
    body = demo_app.get("/api/demo").get_json()
    assert body["enabled"] is True
    assert [e["id"] for e in body["examples"]][0] == "00-checkout-stripe-timeout"
    assert set(body["examples"][0]["title"]) == {"es", "en"}
    assert demo_app.get("/api/health").get_json()["demo"] is True


@pytest.mark.parametrize("example_id", ["03-tls-certificate-expired", "05-queue-backlog"])
def test_demo_analyze_returns_stored_postmortem_in_requested_language(demo_app, example_id):
    ex = next(item for item in demo._load() if item["id"] == example_id)
    resp = demo_app.post("/api/analyze", json={"content": ex["logs"], "language": "en"}, headers=CLIENT)
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["_source"] == "demo"
    assert body["postmortem"]["title"] == ex["postmortem"]["en"]["title"]
    # Se guarda como cualquier otro: aparece en el historial y se abre por enlace.
    assert body["id"] in [p["id"] for p in demo_app.get("/api/postmortems", headers=CLIENT).get_json()]
    assert demo_app.get(f"/api/postmortems/{body['id']}").status_code == 200


def test_demo_rejects_other_logs_without_storing(demo_app):
    resp = demo_app.post("/api/analyze", json={"content": "2026-01-01 ERROR my real outage"}, headers=CLIENT)
    assert resp.status_code == 403
    assert resp.get_json() == {"error": "demo_only"}
    assert demo_app.get("/api/postmortems", headers=CLIENT).get_json() == []


def test_demo_is_off_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "t.db"))
    for name in [m for m in sys.modules if m in ("config", "app") or m.startswith(("models", "routes", "services"))]:
        del sys.modules[name]
    client = importlib.import_module("app").app.test_client()
    assert client.get("/api/demo").get_json() == {"enabled": False, "examples": []}
