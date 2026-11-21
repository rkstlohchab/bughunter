import json
from types import SimpleNamespace

import pytest

from bughunter.haddix_methodology import checklist
from bughunter.pentagi_bridge import PentagiBridge, _endpoint
from bughunter.store import Store as RealStore


class Store:
    def get(self, kind, id):
        if kind == "project" and id == "p1":
            return {"id": "p1", "authorization": "recorded", "scope": ["https://shop.example.test/"],
                    "exclusions": ["https://shop.example.test/admin"]}
        return None


def test_endpoint_requires_tls_except_loopback():
    assert _endpoint("https://127.0.0.1:8443") == "https://127.0.0.1:8443"
    assert _endpoint("http://localhost:8443/") == "http://localhost:8443"
    for value in ("http://remote.example", "https://a.example/x", "https://x:y@a.example",
                  "https://a.example?token=unsafe", ""):
        with pytest.raises(ValueError):
            _endpoint(value)


def test_plan_stays_review_only_and_cites_haddix():
    result = PentagiBridge(Store()).plan("p1")
    assert result["launch_available"] is False
    assert "https://shop.example.test/" in result["prompt"]
    assert "https://shop.example.test/admin" in result["prompt"]
    assert "coupon" in result["prompt"].lower()
    assert "checkout" in result["prompt"].lower()
    assert len(checklist()) >= 6
    assert all(item["reference"].startswith("https://") for item in checklist())
    with pytest.raises(ValueError):
        PentagiBridge(Store()).plan("missing")


@pytest.mark.parametrize("wrap", [
    lambda flows: {"data": {"flows": flows, "total": len(flows)}},
    lambda flows: {"flows": flows},
    lambda flows: flows,
])
def test_flows_uses_bearer_and_sanitizes_response(monkeypatch, wrap):
    import bughunter.pentagi_bridge as bridge
    monkeypatch.setenv("PENTAGI_API_URL", "https://127.0.0.1:8443")
    monkeypatch.setenv("PENTAGI_API_TOKEN", "private-test-token")
    received = {}

    def fake_get(url, **kwargs):
        received.update(url=url, **kwargs)
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: wrap([{"id": 4, "title": "Review only", "status": "finished",
                                "secret": "should not appear"}]))
    monkeypatch.setattr(bridge.httpx, "get", fake_get)
    rows = PentagiBridge(Store()).flows()
    assert received["url"] == "https://127.0.0.1:8443/api/v1/flows/"
    assert received["params"]["type"] == "init"
    assert received["params"]["page"] == 1
    assert received["params"]["pageSize"] == 40
    assert json.loads(received["params"]["sort[]"]) == {"prop": "id", "order": "descending"}
    assert received["headers"]["Authorization"] == "Bearer private-test-token"
    assert received["verify"] is True
    assert received["follow_redirects"] is False
    assert rows == [{"id": "4", "title": "Review only", "status": "finished"}]


@pytest.mark.parametrize("payload,empty", [
    ({"data": {"flows": [], "total": 0}}, True),
    ({"data": {"flows": None, "total": 0}}, True),
    ({"data": {"flows": None, "total": 1}}, False),
    ({"data": {"total": 0}}, False),
])
def test_flows_distinguishes_empty_from_malformed_response(monkeypatch, payload, empty):
    import bughunter.pentagi_bridge as bridge
    monkeypatch.setenv("PENTAGI_API_URL", "http://127.0.0.1:8443")
    monkeypatch.setenv("PENTAGI_API_TOKEN", "private-test-token")
    monkeypatch.setattr(bridge.httpx, "get", lambda *args, **kwargs: SimpleNamespace(
        raise_for_status=lambda: None, json=lambda: payload))
    if empty:
        assert PentagiBridge.flows() == []
    else:
        with pytest.raises(ValueError, match="Unexpected PentAGI flow-list response"):
            PentagiBridge.flows()


def test_bridge_exposes_no_mutation_commands():
    bridge = PentagiBridge(Store())
    with pytest.raises(ValueError):
        bridge.dispatch("pentagi.start", {"project_id": "p1"})

def test_selected_model_uses_subscription_without_new_key():
    from types import SimpleNamespace
    app = SimpleNamespace(store=Store(), settings=SimpleNamespace(
        get=lambda: {"provider": "codex", "model": "gpt-6", "local_only": False}),
        runs=SimpleNamespace())
    bridge = PentagiBridge(app)
    selection = bridge.dispatch("pentagi.selected_model", {})
    assert selection["provider"] == "codex"
    assert selection["kind"] == "subscription"
    assert selection["engine"] == "bughunter"
    assert "CLI subscriptions" in selection["external_pentagi_note"]


def test_native_run_reuses_selected_model_and_respects_explicit_launch(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.delenv("PENTAGI_API_TOKEN", raising=False)
    requests = []
    def start(**kwargs):
        requests.append(kwargs)
        return {"id": "run_example", "status": "starting",
                "provider": "ollama", "model": "qwen-local"}
    app = SimpleNamespace(store=Store(), settings=SimpleNamespace(
        get=lambda: {"provider": "ollama", "model": "qwen-local", "local_only": True}),
        runs=SimpleNamespace(start=start))
    bridge = PentagiBridge(app)
    assert bridge.selected_model()["local_only"] is True
    with pytest.raises(ValueError, match="explicitly"):
        bridge.run_native("p1")
    assert requests == []
    result = bridge.dispatch("pentagi.run_native", {"project_id": "p1", "approved": True})
    assert result["engine"] == "bughunter"
    assert result["model"] == "qwen-local"
    assert len(requests) == 1
    assert requests[0]["project_id"] == "p1"
    assert "Haddix" in requests[0]["prompt"]
    with pytest.raises(ValueError, match="scope"):
        bridge.run_native("not-found", approved=True)
    assert len(requests) == 1


def test_local_external_flow_launch_status_and_stop(tmp_path, monkeypatch):
    import bughunter.pentagi_bridge as bridge_module
    store = RealStore(tmp_path)
    store.put("project", {"id": "local", "authorization": "local lab", "scope": ["http://host.docker.internal:9000/shop"],
                          "exclusions": ["http://host.docker.internal:9000/shop/admin"]})
    monkeypatch.setenv("PENTAGI_API_URL", "https://127.0.0.1:8443")
    monkeypatch.setenv("PENTAGI_API_TOKEN", "private-test-token")
    monkeypatch.setenv("PENTAGI_MODEL_PROVIDER", "local-ollama")
    calls = []

    def response(data):
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"data": data})

    def post(url, **kwargs):
        calls.append(("post", url, kwargs))
        return response({"id": 42, "status": "created", "title": "Lab scan"})

    def get(url, **kwargs):
        calls.append(("get", url, kwargs))
        return response({"id": 42, "status": "running", "title": "Lab scan"})

    def put(url, **kwargs):
        calls.append(("put", url, kwargs))
        return response({"id": 42, "status": "finished", "title": "Lab scan"})

    monkeypatch.setattr(bridge_module.httpx, "post", post)
    monkeypatch.setattr(bridge_module.httpx, "get", get)
    monkeypatch.setattr(bridge_module.httpx, "put", put)
    bridge = PentagiBridge(store)
    assert bridge.status()["launch_available"] is True
    assert bridge.plan("local")["launch_available"] is True
    with pytest.raises(ValueError, match="Confirm"):
        bridge.dispatch("pentagi.launch", {"project_id": "local"})
    assert calls == []
    launch = bridge.dispatch("pentagi.launch", {"project_id": "local", "approved": True})
    assert launch["flow_id"] == "42"
    assert bridge.dispatch("pentagi.launches", {"project_id": "local"})[0]["id"] == launch["id"]
    assert calls[0][1] == "https://127.0.0.1:8443/api/v1/flows/"
    assert calls[0][2]["json"]["provider"] == "local-ollama"
    assert "host.docker.internal:9000/shop" in calls[0][2]["json"]["input"]
    assert calls[0][2]["headers"]["Authorization"] == "Bearer private-test-token"
    assert calls[0][2]["follow_redirects"] is False
    monkeypatch.delenv("PENTAGI_MODEL_PROVIDER")
    assert bridge.dispatch("pentagi.launch_status", {"project_id": "local", "launch_id": launch["id"]})["status"] == "running"
    assert calls[1][1].endswith("/api/v1/flows/42")
    assert bridge.dispatch("pentagi.launch_stop", {"project_id": "local", "launch_id": launch["id"]})["status"] == "finished"
    assert calls[2][2]["json"] == {"action": "stop"}
    with pytest.raises(ValueError, match="Unknown PentAGI launch"):
        bridge.launch_stop("different", launch["id"])


def test_external_launch_accepts_deployed_scope_and_https_engine_with_configured_provider(tmp_path, monkeypatch):
    import bughunter.pentagi_bridge as bridge_module
    store = RealStore(tmp_path)
    store.put("project", {"id": "remote", "authorization": "recorded", "scope": ["https://example.test/"]})
    store.put("project", {"id": "local", "authorization": "local lab", "scope": ["http://127.0.0.1:9000/"]})
    monkeypatch.setenv("PENTAGI_API_URL", "https://127.0.0.1:8443")
    monkeypatch.setenv("PENTAGI_API_TOKEN", "private-test-token")
    monkeypatch.delenv("PENTAGI_MODEL_PROVIDER", raising=False)
    monkeypatch.setattr(bridge_module.httpx, "post", lambda *args, **kwargs: pytest.fail("unexpected network request"))
    client = PentagiBridge(store)
    with pytest.raises(ValueError, match="PENTAGI_MODEL_PROVIDER"):
        client.launch("remote", approved=True)
    assert client.plan("remote")["launch_available"] is False
    with pytest.raises(ValueError, match="PENTAGI_MODEL_PROVIDER"):
        client.launch("local", approved=True)
    monkeypatch.setenv("PENTAGI_MODEL_PROVIDER", "local-ollama")
    monkeypatch.setenv("PENTAGI_API_URL", "https://pentagi.example.test")
    assert client.status()['launch_available'] is True
    assert client.plan('remote')['launch_available'] is True
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            'data': {'id': 43, 'status': 'created', 'title': 'Deployed scan'},
        })

    monkeypatch.setattr(bridge_module.httpx, 'post', post)
    launch = client.launch('remote', approved=True)
    assert launch['targets'] == ['https://example.test/']
    assert calls[0][0] == 'https://pentagi.example.test/api/v1/flows/'
    assert 'https://example.test/' in calls[0][1]['json']['input']
    assert calls[0][1]['verify'] is True
    assert calls[0][1]['follow_redirects'] is False
