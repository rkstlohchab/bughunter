"""Discovery, evidence and failure paths without contacting external websites."""
import json
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from bughunter.adapters import ToolService
from bughunter.policy import PolicyService
from bughunter.reports import ReportService
from bughunter.store import Store
from bughunter.website_audit import WebsiteAudit
from bughunter.website_scanner import CORS_ORIGIN
from bughunter.website_surface import extract_routes, script_routes


@pytest.fixture
def surface(tmp_path):
    store = Store(tmp_path)
    policy = PolicyService(store)
    project = policy.save_project({'id': 'surface', 'name': 'Website fixture', 'scope': ['https://site.example.test/'],
        'authorization': 'Local transport fixture', 'read_only_paths': ['/*'], 'exclusions': ['https://site.example.test/excluded']})
    store.set_setting('gateway', {'verified_at': time.time(), 'verified_protocols': ['http','https']})
    docs = {
        '/': ('text/html', '<script src="/app.js"></script><a href="/docs">Docs</a><a href="https://other.example.test/">Offsite</a><a href="/search?token=DO_NOT_STORE">Search</a><form action="/checkout" method="POST"><input name="quantity" value="DO_NOT_STORE"></form>'),
        '/app.js': ('application/javascript', "fetch('/api/products'); fetch('/api/cors'); axios.post('/api/orders'); fetch('/api/ambiguous', {headers:{x:'y'}, method:'POST'});"),
        '/docs': ('text/html', 'Traceback (most recent call last): example error'),
        '/robots.txt': ('text/plain', 'Sitemap: /sitemap.xml\nDisallow: /admin'),
        '/sitemap.xml': ('application/xml', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://site.example.test/listing</loc></url></urlset>'),
        '/listing': ('text/html', '<title>Index of /listing</title><a href="../">Parent Directory</a>'),
        '/openapi.json': ('application/json', json.dumps({'openapi': '3.0.0', 'paths': {
            '/api/products': {'get': {}}, '/api/users/{id}': {'get': {'parameters': [{'name': 'id', 'in': 'path', 'required': True}]}},
            '/api/orders': {'post': {}}, '/excluded': {'get': {}}}})),
        '/api/products': ('application/json', '{"products":[]}'), '/api/cors': ('application/json', '{"public":true}'),
    }
    sent = []

    def execute(action_id):
        action = store.get('action', action_id)
        request = action['request']
        assert action['effect'] == 'read_only' and request['method'] == 'GET'
        parsed = urlsplit(request['url'])
        assert parsed.hostname == 'site.example.test' and not parsed.query
        sent.append(request)
        ctype, body = docs.get(parsed.path, ('text/plain', 'not found'))
        headers = {'content-type': ctype}
        if parsed.path == '/api/cors' and request['headers'].get('origin') == CORS_ORIGIN:
            headers.update({'access-control-allow-origin': CORS_ORIGIN, 'access-control-allow-credentials': 'true'})
        return policy.finish(action_id, {'status': 200 if parsed.path in docs else 404, 'headers': headers, 'body': body}, transmitted=False)

    policy.execute = execute
    app = SimpleNamespace(store=store, policy=policy, tools=ToolService(store,policy,None), reports=ReportService(store), tasks=SimpleNamespace(describe=lambda row: row))
    app.audit, app.sent, app.project = WebsiteAudit(app), sent, project
    return app


def wait(app, task):
    for _ in range(250):
        result = app.store.get('work_task', task['id'])
        if result['status'] in {'completed', 'failed', 'cancelled'} and task['id'] not in app.audit._active:
            return result
        time.sleep(.02)
    pytest.fail('scan did not finish')


def test_scan_discovers_methods_and_parameters_and_runs_evidence_backed_checks(surface):
    app = surface
    done = wait(app, app.audit.start('surface', approved=True, discover_endpoints=True, check_cors=True, max_pages=30))
    assert done['status'] == 'completed', done.get('error')
    report = done['result']
    rows = {(row['method'], row['path']): row for row in report['endpoints']}
    assert rows['GET', '/api/products']['status'] == 'observed'
    assert rows['POST', '/api/orders']['skip_reason'] == 'method_requires_review'
    template = next(row for row in report['endpoints'] if row['templated'])
    assert template['skip_reason'] == 'template_requires_values'
    assert template['parameters'][0]['name'] == 'id'
    assert rows['GET', '/excluded']['status'] == 'skipped'
    assert rows['GET', '/search']['skip_reason'] == 'parameters_require_review'
    assert rows['UNKNOWN', '/api/ambiguous']['status'] == 'skipped'
    assert any(issue['title'] == 'Credentialed CORS reflects an unrelated origin' for issue in report['observations'])
    assert any(issue['title'] == 'Directory index observed' for issue in report['observations'])
    assert any(issue['title'] == 'Verbose error details observed' for issue in report['observations'])
    assert all(check['evidence_ids'] for check in report['checks'])
    assert not any(urlsplit(request['url']).path in {'/excluded', '/checkout', '/admin', '/api/orders', '/api/ambiguous'} for request in app.sent)
    assert 'DO_NOT_STORE' not in json.dumps(report)
    assert all(app.store.get('finding', fid)['status'] == 'hypothesis' for fid in report['findings'])
    assert app.audit.dispatch('website.audit.endpoints', {'project_id': 'surface'})
    exported = app.audit.report(done['id'])['content']
    assert '## Discovered routes and endpoints' in exported and 'cors_origin_comparison' in exported


def test_scan_request_budget_is_shared_by_discovery_and_checks(surface):
    done = wait(surface, surface.audit.start('surface', approved=True, discover_endpoints=True, check_cors=True, max_requests=3))
    assert done['status'] == 'completed'
    assert len(surface.sent) == done['result']['requests_sent'] == 3
    assert done['result']['limited'] is True
    assert any(row.get('skip_reason') == 'scan_budget_reached' for row in done['result']['endpoints'])


def test_scope_change_stops_discovery_without_expanding_it(surface):
    execute = surface.policy.execute

    def changed(action_id):
        result = execute(action_id)
        surface.policy.save_project({**surface.project, 'scope': ['https://site.example.test/docs']})
        return result

    surface.policy.execute = changed
    done = wait(surface, surface.audit.start('surface', approved=True, discover_endpoints=True))
    assert done['status'] == 'failed'
    assert 'scope or GET rules changed' in done['error']
    assert len(surface.sent) == 1


def test_cancel_scan_prevents_later_requests(surface):
    execute = surface.policy.execute

    def slow(action_id):
        time.sleep(.08)
        return execute(action_id)

    surface.policy.execute = slow
    task = surface.audit.start('surface', approved=True, discover_endpoints=True)
    surface.audit.cancel(task['id'])
    assert wait(surface, task)['status'] == 'cancelled'
    assert len(surface.sent) <= 1


def test_script_method_resolution_and_xml_entities_remain_unresolved():
    routes = list(script_routes("fetch('/post', {method:'POST'}); fetch('/dynamic', options); fetch(`/api/${id}`);"))
    assert routes[0][1] == 'POST' and routes[1][1] == 'UNKNOWN'
    assert '/api/${id}' == routes[2][0]
    assert ('./chunk.js', 'GET', 'script_import', []) in list(script_routes('import("./chunk.js")'))
    assert extract_routes('https://site.example.test/sitemap.xml', {'headers': {'content-type': 'application/xml'},
        'body': '<!DOCTYPE x [<!ENTITY value SYSTEM "file:///etc/passwd">]><x><loc>&value;</loc></x>'}) == []


def test_html_base_url_and_relative_calls_use_document_context():
    from bughunter.website_audit import inspect_page
    url = 'https://site.example.test/docs/index.html'
    response = {'status': 200, 'headers': {'content-type': 'text/html'},
                'body': '<base href="/v2/"><script src="assets/app.js"></script><script>fetch("api/products")</script>'}
    routes = extract_routes(url, response)
    assert ('https://site.example.test/v2/api/products', 'GET', 'script', []) in routes
    assert ('https://site.example.test/v2/assets/app.js', 'GET', 'script_asset', []) in routes
    assert inspect_page(url, response)[2]['document_base'] == 'https://site.example.test/v2/'
