"""Real loopback HTTP traffic through the packaged gateway implementation.

These prove gateway enforcement; they do not stand in for a live Burp test.
"""
import importlib.util
import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from bughunter.adapters import ToolService
from bughunter.policy import APP_HEADER, PolicyService
from bughunter.store import Store
from bughunter.traffic import TrafficService

pytestmark = pytest.mark.skipif(importlib.util.find_spec("mitmproxy") is None, reason="Install the tools extra for gateway integration tests")


@pytest.fixture
def gateway(tmp_path):
    hits = []
    class Target(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_GET(self):
            hits.append((self.command, self.path, dict(self.headers)))
            if self.path == "/api/redirect":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/excluded")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path == "/api/qa":
                body = b'<html lang="en"><body><a href="/api/qa/broken">Broken link</a><a href="/api/qa/data">Data</a><a href="/excluded">Excluded</a><img src="/image" alt=""></body></html>'
            elif self.path == "/api/qa/data":
                body = b'{"value":'
            elif self.path == "/api/page":
                body = b'<html><title>Owned shop</title><form action="/api/cart" method="POST"><input name="quantity" value="1"><button>Update cart</button></form></html>'
            elif self.path == '/api/discovery':
                body = b'<html><script src="/api/public/discover.js"></script><form action="/api/cart" method="POST"></form><a href="/excluded">Excluded</a></html>'
            elif self.path == '/api/public/discover.js':
                body = b'fetch("/api/products"); axios.post("/api/cart");'
            elif self.path == '/api/public-page':
                body = b'<html><title>Public fixture</title><body><div id="output"></div><script type="module" src="/api/public/a.js"></script><link rel="modulepreload" href="/api/public/b.js"><script>fetch("/api/cart",{method:"POST"});fetch("/excluded");</script></body></html>'
            elif self.path == '/api/public/a.js':
                body = b'import "./b.js"; document.getElementById("output").textContent += "Rendered asset. ";'
            elif self.path.startswith('/api/public/'):
                body = b'document.getElementById("output").textContent += "Rendered asset. ";'
            else:
                body = json.dumps({"method": self.command, "path": self.path}).encode()
            self.send_response(404 if self.path == '/api/qa/broken' else 200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Type", "text/html" if self.path in {"/api/page", '/api/public-page', '/api/discovery', '/api/qa'} else 'application/javascript' if self.path.endswith('.js') else "application/json")
            if self.path == '/api/products' and self.headers.get('Origin'):
                self.send_header('Access-Control-Allow-Origin', self.headers['Origin'])
                self.send_header('Access-Control-Allow-Credentials', 'true')
            self.end_headers()
            self.wfile.write(body)
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.do_GET()
    target = ThreadingHTTPServer(("127.0.0.1", 0), Target)
    threading.Thread(target=target.serve_forever, daemon=True).start()
    store = Store(tmp_path)
    store.set_setting('autonomy_mode', False)  # these tests exercise the opt-in approval gate
    policy = PolicyService(store)
    origin = f"http://127.0.0.1:{target.server_port}"
    policy.save_project({"id":"p", "name":"Owned loopback target", "scope":[origin+"/api"],
        "authorization":"Local integration fixture", "allow_private":True,
        "read_only_paths":["/api/products", "/api/redirect", "/api/page"], "requests_per_second":20})
    tools = ToolService(store, policy, TrafficService(store))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    try:
        tools.gateway_start(port)
        with httpx.Client(proxy=f"http://127.0.0.1:{port}", trust_env=False, timeout=10) as client:
            yield store, policy, tools, client, origin, hits
    finally:
        tools.close()
        target.shutdown()
        target.server_close()


def send_claim(policy, client, origin, path="/api/products"):
    action = policy.queue("p", {"method":"GET", "url":origin+path, "headers":{}, "body":""})
    action, ticket = policy._claim(action["id"])
    result = client.get(origin+path, headers={APP_HEADER:ticket})
    return action, ticket, result


def test_verified_gateway_recovers_from_a_stale_runtime_without_target_traffic(tmp_path):
    store = Store(tmp_path)
    service = ToolService(store, PolicyService(store), TrafficService(store))
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    store.set_setting('gateway_runtime', {'port': port, 'pid': -1})
    store.set_setting('gateway', {'mode': 'built_in', 'port': port, 'verified_at': time.time(),
                                  'verified_protocols': ['http', 'https']})
    try:
        assert not service.gateway_ready()
        assert service.ensure_gateway(port)['protocols'] == ['http', 'https']
        assert service.gateway_ready()
        assert store.setting('gateway_runtime')['pid'] != -1
        assert store.setting('gateway_last_probe')['scheme'] == 'https'
        assert store.list('traffic') == []
    finally:
        service.close()


def test_routine_qa_keeps_one_run_and_scoped_evidence(gateway):
    from types import SimpleNamespace
    from bughunter.chat import ChatService
    from bughunter.conversation_memory import ConversationMemory
    from bughunter.tasks import TaskService
    from bughunter.website_audit import WebsiteAudit
    store, policy, tools, _, origin, hits = gateway
    project = policy.project('p')
    policy.save_project({**project, 'read_only_paths': ['/api/qa', '/api/qa/*']})
    app = SimpleNamespace(store=store, policy=policy, tools=tools, settings=SimpleNamespace(get=lambda: {}),
                          conversation_memory=ConversationMemory(store))
    app.tasks = TaskService(app)
    app.website_audit = WebsiteAudit(app)
    chat = ChatService(store, app.settings, tasks=app.tasks)
    tools.gateway_verify_direct()
    request = {'message': f'Test this website {origin}/api/qa', 'project_id': 'p',
               'request_id': 'fixture-website-qa', 'routine_qa': True}
    saved = chat.dispatch('chat.website_scan', request)
    assert chat.dispatch('chat.website_scan', request)['task_id'] == saved['task_id']
    task_id = saved['task_id']
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        task = app.tasks.dispatch('tasks.get', {'id': task_id})
        if task['status'] not in {'starting', 'running'} and store.get('conversation_memory', 'cm_qa_' + task_id):
            break
        time.sleep(.02)
    assert task['status'] == 'completed', task.get('error')
    checks = task['result']['checks']
    assert len([row for row in checks if row['outcome'] == 'failed']) == 2
    assert all(row['evidence_ids'] for row in checks)
    assert [hit[:2] for hit in hits] == [('GET', '/api/qa'), ('GET', '/api/qa/broken'), ('GET', '/api/qa/data')]
    assert app.conversation_memory.retrieve('website QA', 'p')[0]['task_id'] == task_id
    assert app.conversation_memory.retrieve('website QA', 'other-project') == []
    report = app.website_audit.report(task_id)['content']
    assert '2 failed' in report
    assert '0 confirmed vulnerabilities' in report
    assert 'without a model call' in report
    assert 'Saved HTTP responses' in report
    assert 'Content Security Policy header not observed' in report
    assert task['result']['qa_summary']['responses'] == {'200': 2, '404': 1}
    assert task['result']['qa_summary']['configuration_reviewed_pages'] == 2
    assert task['result']['findings'] == []
    summary = chat.task_result({'id': saved['id'], 'task_id': task_id})
    assert summary['messages'][-1]['source'] == 'website_qa'
    assert chat.task_result({'id': saved['id'], 'task_id': task_id})['messages'] == summary['messages']
    restored = ChatService(store, app.settings, tasks=app.tasks)
    assert restored.dispatch('chat.website_scan', request)['task_id'] == task_id
    assert len(store.list('work_task', project_id='p')) == 1


def test_qa_waits_for_verified_browser_dependency_only_when_enabled(tmp_path):
    from types import SimpleNamespace
    from bughunter.website_audit import WebsiteAudit

    store = Store(tmp_path)
    installs = []

    def install(package, *, approved, join_existing):
        installs.append((package, approved, join_existing))
        return store.put('setup_job', {'status': 'completed', 'installed_verified': True})

    service = WebsiteAudit(SimpleNamespace(store=store, tool_installer=SimpleNamespace(
        installed=lambda _: False, install=install)))
    with pytest.raises(ValueError, match='Settings'):
        service._browser_dependency('test', threading.Event())
    assert installs == []
    store.set_setting('qa_auto_install_browser', True)
    service._browser_dependency('test', threading.Event())
    assert installs == [('browser-runtime', True, True)]


def test_website_scan_sends_real_gets_and_records_routes_and_cors_receipts(gateway):
    from types import SimpleNamespace
    from bughunter.autopilot import Autopilot
    from bughunter.chat import ChatService
    from bughunter.reports import ReportService
    from bughunter.website_audit import WebsiteAudit
    store, policy, tools, _, origin, hits = gateway
    project = policy.project('p')
    policy.save_project({**project, 'read_only_paths': ['/api/*'], 'max_requests': 40})
    tools.gateway_verify_direct()
    app = SimpleNamespace(store=store, policy=policy, tools=tools, reports=ReportService(store), settings=SimpleNamespace(get=lambda: {}))
    app.tasks = SimpleNamespace(app=app, describe=lambda row: row)
    audit = WebsiteAudit(app)
    app.website_audit, app.autopilot = audit, Autopilot(app)
    chat = ChatService(store, app.settings, tasks=app.tasks)
    session = chat.dispatch('chat.website_scan', {'message': '/scan ' + origin + '/api/discovery', 'project_id': 'p',
        'request_id': 'local_gateway_scan_001'})
    task = store.get('work_task', session['task_id'])
    assert task['scan_options']['discover_endpoints'] is True
    assert task['scan_options']['max_pages'] == 60 and task['scan_options']['max_requests'] == 120
    until = time.monotonic() + 20
    while time.monotonic() < until:
        done = store.get('work_task', task['id'])
        if done['status'] in {'completed', 'failed', 'cancelled'}:
            break
        time.sleep(.05)
    assert done['status'] == 'completed', done.get('error')
    rows = {(row['method'], row['path']): row for row in done['result']['endpoints']}
    assert rows['GET', '/api/products']['status'] == 'observed'
    assert rows['POST', '/api/cart']['status'] == 'skipped'
    assert all(hit[0] == 'GET' for hit in hits)
    assert '/excluded' not in [hit[1] for hit in hits] and '/api/cart' not in [hit[1] for hit in hits]
    assert any(issue['kind'] == 'cors' for issue in done['result']['observations'])
    assert all(store.get('traffic', eid)['trusted_observation'] for check in done['result']['checks'] for eid in check['evidence_ids'])


def test_gateway_requires_ticket_and_records_real_evidence(gateway):
    store, policy, tools, client, origin, hits = gateway
    assert client.get(origin+"/api/products").status_code == 403
    assert hits == []
    action, ticket, result = send_claim(policy, client, origin)
    assert result.status_code == 200, result.text
    assert len(hits) == 1
    assert not any(k.lower().startswith("x-bughunter-") for k in hits[0][2])
    final = store.get("action", action["id"])
    assert final["status"] == "completed"
    evidence = store.get("traffic", final["evidence_ids"][0])
    assert evidence["trusted_observation"] is True
    assert client.get(origin+"/api/products", headers={APP_HEADER:ticket}).status_code == 403
    assert len(hits) == 1


def test_out_of_scope_redirect_and_background_requests_never_reach_target(gateway):
    store, policy, tools, client, origin, hits = gateway
    ticket = tools._adapter_ticket("p", "managed-probe")
    response = client.get(origin+"/api/redirect", headers={"X-BugHunter-Adapter":ticket}, follow_redirects=True)
    assert response.status_code == 403
    assert [h[1] for h in hits] == ["/api/redirect"]
    assert client.get(origin+"/excluded", headers={"X-BugHunter-Adapter":ticket}).status_code == 403
    assert len(hits) == 1


def test_browser_write_is_held_until_approval_and_separate_release(gateway):
    store, policy, tools, client, origin, hits = gateway
    ticket = tools._adapter_ticket("p", "browser:account-a")
    with ThreadPoolExecutor() as pool:
        response = pool.submit(client.post, origin+"/api/cart", headers={"X-BugHunter-Adapter":ticket}, content='{"price":1}')
        deadline = time.monotonic()+5
        while time.monotonic() < deadline:
            pending = store.list("action", status="pending_approval")
            if pending and pending[0].get("gateway_held"): break
            time.sleep(.02)
        assert pending and pending[0]["gateway_held"]
        action = pending[0]
        assert hits == []
        assert not response.done()
        policy.approve(action["id"])
        time.sleep(.25)
        assert hits == []
        policy.execute(action["id"])
        actual = response.result(timeout=5)
        assert actual.status_code == 200, actual.text
    assert len(hits) == 1
    assert hits[0][0] == "POST"
    assert store.get("action",action["id"])["approval"]["consumed"]
    with pytest.raises(ValueError): policy.execute(action["id"])
    assert len(hits) == 1


def test_emergency_stop_cancels_held_browser_write(gateway):
    store, policy, tools, client, origin, hits = gateway
    ticket = tools._adapter_ticket("p", "browser:account-b")
    with ThreadPoolExecutor() as pool:
        response = pool.submit(client.post, origin+"/api/cart", headers={"X-BugHunter-Adapter":ticket}, content='{"price":1}')
        deadline = time.monotonic()+5
        while not store.list("action") and time.monotonic() < deadline: time.sleep(.02)
        policy.stop()
        assert response.result(timeout=5).status_code == 403
    assert hits == []
    assert store.list("action")[0]["status"] == "cancelled"


def test_https_probe_terminates_locally_without_target_access(gateway):
    store, policy, tools, client, origin, hits = gateway
    gateway_port = store.setting("gateway")["port"]
    result = tools.gateway_verify(f"http://127.0.0.1:{gateway_port}", str(store.root/"gateway/mitmproxy-ca-cert.pem"))
    assert result["protocols"] == ["http", "https"]
    assert hits == []


def test_managed_chromium_uses_gateway_and_preserves_held_form_response(gateway):
    if importlib.util.find_spec("playwright") is None: pytest.skip("Playwright tools extra is required")
    store, policy, tools, client, origin, hits = gateway
    gateway_port = store.setting("gateway")["port"]
    tools.gateway_verify(f"http://127.0.0.1:{gateway_port}", str(store.root/"gateway/mitmproxy-ca-cert.pem"))
    with ThreadPoolExecutor() as pool:
        browser = pool.submit(tools.browser,"p",origin+"/api/page",[{"action":"click","selector":"button"}],"alice")
        deadline = time.monotonic()+20
        pending = []
        while time.monotonic() < deadline:
            if browser.done(): browser.result()  # Surface a transport failure immediately.
            pending = [a for a in store.list("action",status="pending_approval") if a.get("gateway_held") and a["request"]["method"] == "POST"]
            if pending: break
            time.sleep(.05)
        assert pending, "Browser form request must pause for review"
        assert all(h[0] == "GET" for h in hits)
        policy.approve(pending[0]["id"])
        policy.execute(pending[0]["id"])
        result = browser.result(timeout=10)
    assert result["url"] == origin+"/api/cart"
    assert sum(h[0] == "POST" for h in hits) == 1
    assert store.get("action",pending[0]["id"])["status"] == "completed"


def test_public_render_serializes_assets_and_blocks_writes_before_gateway(gateway):
    if importlib.util.find_spec('playwright') is None: pytest.skip('Playwright required')
    store, policy, tools, client, origin, hits = gateway
    project = policy.project('p')
    policy.save_project({**project, 'read_only_paths':['/api/public-page','/api/public/*'],
                         'max_concurrency':1, 'requests_per_second':2})
    tools.gateway_verify_direct()
    result = tools.browser('p', origin+'/api/public-page', session_id='public-fixture', public_only=True)
    assert result['text'].count('Rendered asset.') == 2
    assert len(result['evidence_ids']) == 3
    assert not result['failed_requests']
    assert result['coverage'] == 'partial'  # Excluded/write requests were blocked.
    assert {h[1] for h in hits} == {'/api/public-page','/api/public/a.js','/api/public/b.js'}
    assert all(h[0] == 'GET' for h in hits)
    assert any(r['method'] == 'POST' for r in result['blocked_requests'])
    assert not store.list('action', status='pending_approval')
    assert not list((store.root/'workspaces').glob('browser-*.json'))
