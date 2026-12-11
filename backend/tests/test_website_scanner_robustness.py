"""Per-endpoint failure tolerance, retries, rate control, finding dedupe, truncated assets and crawl diff."""
import threading
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from bughunter.adapters import ToolService
from bughunter.policy import PolicyService
from bughunter.reports import ReportService
from bughunter.store import Store
from bughunter.website_audit import WebsiteAudit
from bughunter.website_scanner import WebsiteScanner, crawl_diff, path_template, retry_after_seconds, truncated_routes

SEED = 'https://site.example.test/'
ERROR_PAGE = ('text/html', 'Traceback (most recent call last): example error')


class RecordingEvent(threading.Event):
    def __init__(self):
        super().__init__()
        self.waits = []

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return self.is_set()


@pytest.fixture
def site(tmp_path):
    store = Store(tmp_path)
    policy = PolicyService(store)
    policy.save_project({'id': 'surface', 'name': 'Website fixture', 'scope': [SEED],
        'authorization': 'Local transport fixture', 'read_only_paths': ['/*'], 'exclusions': []})
    store.set_setting('gateway', {'verified_at': time.time(), 'verified_protocols': ['http', 'https']})
    app = SimpleNamespace(store=store, policy=policy, tools=ToolService(store, policy, None), reports=ReportService(store),
                          tasks=SimpleNamespace(describe=lambda row: row))
    app.docs = {'/': ('text/html', '<a href="/docs">Docs</a>'), '/docs': ('text/html', 'ok')}
    app.sent, app.fail, app.extra = [], {}, {}

    def execute(action_id):
        request = store.get('action', action_id)['request']
        path = urlsplit(request['url']).path
        app.sent.append(path)
        if app.fail.get(path):
            app.fail[path] -= 1
            return policy.cancel(action_id) or {'status': 'failed'}
        if path in app.extra and app.extra[path]:
            status, headers, body, truncated = app.extra[path].pop(0)
            response = {'status': status, 'headers': headers, 'body': body}
            if truncated:
                response['truncated'] = True
            return policy.finish(action_id, response, transmitted=False)
        ctype, body = app.docs.get(path, ('text/plain', 'not found'))
        return policy.finish(action_id, {'status': 200 if path in app.docs else 404, 'headers': {'content-type': ctype}, 'body': body},
                             transmitted=False)

    policy.execute = execute
    app.audit = WebsiteAudit(app)
    return app


def scan(app, task_id='scan1', cancel=None, **options):
    app.store.put('work_task', {'kind': 'website_audit', 'project_id': 'surface', 'status': 'starting', 'events': [], 'result': {}},
                  id=task_id, create_only=True)
    cancel = cancel or RecordingEvent()
    app.audit._active[task_id] = cancel
    scanner = WebsiteScanner(app.audit, task_id, 'surface', SEED, options.pop('max_urls', 30), options.pop('max_requests', 60),
                             options.pop('max_depth', 3), options.pop('check_cors', False), cancel, **{'retry_backoff': 0, **options})
    scanner.run()
    return app.store.get('work_task', task_id), cancel


def rows(task):
    return {row['path']: row for row in task['result']['endpoints'] if row['method'] == 'GET'}


def test_path_template_normalizes_ids_uuids_and_long_hex():
    assert path_template('/users/42/orders/550e8400-e29b-41d4-a716-446655440000') == '/users/{id}/orders/{id}'
    assert path_template('/blob/0123456789abcdef0123') == '/blob/{id}'
    assert path_template('/v2/docs/cafe') == '/v2/docs/cafe'
    assert path_template('') == '/'


def test_retry_after_parses_seconds_caps_and_rejects_garbage():
    assert retry_after_seconds({'Retry-After': '2'}) == 2
    assert retry_after_seconds({'retry-after': '3600'}) == 30
    assert retry_after_seconds({'retry-after': 'Wed, 21 Oct 2015 07:28:00 GMT'}, default=1.5) == 1.5
    assert retry_after_seconds({'retry-after': '-4'}, default=1) == 1
    assert retry_after_seconds({'retry-after': 'nan'}, default=1) == 1
    assert retry_after_seconds(None, default=0.25) == 0.25


def test_crawl_diff_reports_new_removed_parameters_and_scripts():
    old = [{'method': 'GET', 'url': 'https://s.test/a', 'parameters': [{'in': 'query', 'name': 'q'}], 'sources': [{'kind': 'link'}]},
           {'method': 'GET', 'url': 'https://s.test/gone', 'parameters': [], 'sources': [{'kind': 'link'}]},
           {'method': 'GET', 'url': 'https://s.test/old.js', 'parameters': [], 'sources': [{'kind': 'script_asset'}]}]
    new = [{'method': 'GET', 'url': 'https://s.test/a', 'parameters': [{'in': 'query', 'name': 'q'}, {'in': 'query', 'name': 'page'}],
            'sources': [{'kind': 'link'}]},
           {'method': 'GET', 'url': 'https://s.test/old.js', 'parameters': [], 'sources': [{'kind': 'script_asset'}]},
           {'method': 'GET', 'url': 'https://s.test/chunk.mjs', 'parameters': [], 'sources': [{'kind': 'script_import'}]}]
    diff = crawl_diff(old, new)
    assert diff['new_endpoints'] == [{'method': 'GET', 'url': 'https://s.test/chunk.mjs'}]
    assert diff['removed_endpoints'] == [{'method': 'GET', 'url': 'https://s.test/gone'}]
    assert diff['new_parameters'] == [{'method': 'GET', 'url': 'https://s.test/a', 'in': 'query', 'name': 'page'}]
    assert diff['new_script_assets'] == ['https://s.test/chunk.mjs']
    assert crawl_diff(None, new)['baseline_scan_id'] is None and crawl_diff(None, new)['new_endpoints'] == []


def test_truncated_routes_use_available_prefix_for_js_and_openapi_json():
    js = {'headers': {'content-type': 'application/javascript'}, 'body': "fetch('/api/one'); fetch('/api/tw", 'truncated': True}
    assert [r[0] for r in truncated_routes('https://s.test/app.js', js)] == ['/api/one']
    spec = {'headers': {'content-type': 'application/json'}, 'body': '{"openapi":"3.0.0","paths":{"/api/a":{"get":{}},"/api/b":{"po'}
    assert [(r[0], r[1]) for r in truncated_routes('https://s.test/openapi.json', spec)] == [
        ('https://s.test/api/a', 'UNKNOWN'), ('https://s.test/api/b', 'UNKNOWN')]
    assert truncated_routes('https://s.test/data.json', {'headers': {'content-type': 'application/json'}, 'body': '{"x": "/a"'}) == []
    assert truncated_routes('https://s.test/page', {'headers': {'content-type': 'text/html'}, 'body': '<a href="/x">'}) == []


def test_endpoint_failure_marks_only_that_row_after_one_retry(site):
    site.fail['/docs'] = 2
    task, cancel = scan(site, retry_backoff=0.25)
    assert task['status'] == 'completed', task.get('error')
    docs = rows(task)['/docs']
    assert docs['status'] == 'error' and 'no trustworthy receipt' in docs['error']
    assert rows(task)['/']['status'] == 'observed'
    assert site.sent.count('/docs') == 2
    assert task['result']['errors'] == 1 and task['result']['retries'] >= 1
    assert task['result']['requests_sent'] == len(site.sent)
    assert 0.25 in cancel.waits


def test_transient_failure_recovers_on_retry(site):
    site.fail['/docs'] = 1
    task, _ = scan(site)
    assert rows(task)['/docs']['status'] == 'observed'
    assert task['result']['errors'] == 0 and task['result']['retries'] == 1


def test_execute_exception_is_tolerated_per_endpoint(site):
    execute = site.policy.execute

    def raising(action_id):
        if urlsplit(site.store.get('action', action_id)['request']['url']).path == '/docs':
            site.sent.append('/docs')
            raise ConnectionError('upstream reset')
        return execute(action_id)

    site.policy.execute = raising
    task, _ = scan(site)
    assert task['status'] == 'completed'
    assert 'ConnectionError' in rows(task)['/docs']['error']
    assert task['result']['requests_sent'] == len(site.sent)


def test_retry_counts_toward_request_budget(site):
    site.fail['/'] = 1
    task, _ = scan(site, max_requests=1)
    assert len(site.sent) == task['result']['requests_sent'] == 1
    assert rows(task)['/']['status'] == 'error'


def test_consecutive_failures_abort_the_scan(site):
    site.docs.update({'/a': ERROR_PAGE, '/b': ERROR_PAGE})
    site.docs['/'] = ('text/html', '<a href="/docs">d</a><a href="/a">a</a><a href="/b">b</a>')
    site.fail.update({'/docs': 9, '/a': 9, '/b': 9, '/robots.txt': 9, '/sitemap.xml': 9})
    task, _ = scan(site, max_consecutive_failures=2)
    assert task['status'] == 'failed' and 'consecutive gateway failures' in task['error']
    assert task['result']['errors'] == 2


def test_read_only_mismatch_still_aborts(site):
    queue = site.policy.queue

    def mismatch(project_id, request, **kwargs):
        action = queue(project_id, request, **kwargs)
        return {**action, 'effect': 'state_change'} if urlsplit(request['url']).path == '/docs' else action

    site.policy.queue = mismatch
    task, _ = scan(site)
    assert task['status'] == 'failed' and 'read-only' in task['error']


def test_cancel_during_retry_wait_aborts(site):
    site.extra['/'] = [(429, {'retry-after': '5'}, '', False)]

    class CancelOnWait(RecordingEvent):
        def wait(self, timeout=None):
            self.set()
            return True

    task, _ = scan(site, cancel=CancelOnWait())
    assert task['status'] == 'cancelled'
    assert site.sent == ['/']


def test_429_honors_capped_retry_after_then_retries_once(site):
    site.extra['/'] = [(429, {'retry-after': '120'}, '', False), (429, {'retry-after': '1'}, '', False)]
    task, cancel = scan(site)
    assert 30 in cancel.waits
    assert site.sent.count('/') == 2
    assert rows(task)['/']['response_status'] == 429
    assert task['result']['retries'] == 1


def test_503_retry_success_is_observed(site):
    site.extra['/'] = [(503, {'retry-after': '2'}, '', False)]
    task, cancel = scan(site)
    assert 2 in cancel.waits and rows(task)['/']['response_status'] == 200
    assert rows(task)['/docs']['status'] == 'observed'


def test_per_host_minimum_interval_waits_between_requests(site):
    task, cancel = scan(site, min_host_interval=0.5)
    positive = [w for w in cancel.waits if w and w > 0]
    assert task['status'] == 'completed'
    assert len(positive) == len(site.sent) - 1 and all(0 < w <= 0.5 for w in positive)
    _, untimed = scan(site, task_id='scan2')
    assert not [w for w in untimed.waits if w and w > 0]


def test_findings_dedupe_by_path_template(site):
    site.docs.update({'/items/1': ERROR_PAGE, '/items/2': ERROR_PAGE, '/other': ERROR_PAGE})
    site.docs['/'] = ('text/html', '<a href="/items/1">1</a><a href="/items/2">2</a><a href="/other">o</a>')
    task, _ = scan(site)
    findings = [site.store.get('finding', fid) for fid in task['result']['findings']]
    verbose = [f for f in findings if f['title'] == 'REVIEW: Verbose error details observed']
    assert sorted(f['path_template'] for f in verbose) == ['/items/{id}', '/other']
    items = next(f for f in verbose if f['path_template'] == '/items/{id}')
    assert items['affected_paths'] == ['/items/1', '/items/2'] and items['status'] == 'hypothesis'
    assert len(items['evidence_ids']) == 2


def test_truncated_script_still_yields_partial_routes(site):
    site.docs['/'] = ('text/html', '<script src="/app.js"></script>')
    site.extra['/app.js'] = [(200, {'content-type': 'application/javascript'}, "fetch('/api/products'); fetch('/api/x", True)]
    site.docs['/api/products'] = ('application/json', '{}')
    task, _ = scan(site)
    found = rows(task)
    assert found['/app.js']['truncated'] is True
    assert found['/api/products']['partial'] is True and found['/api/products']['status'] == 'observed'
    assert not found['/'].get('partial')


def test_crawl_diff_against_previous_completed_scan_for_same_seed(site):
    first, _ = scan(site, task_id='scan1')
    assert first['result']['diff']['baseline_scan_id'] is None
    site.docs['/'] = ('text/html', '<a href="/new?page=1">n</a><script src="/fresh.js"></script>')
    site.docs['/fresh.js'] = ('application/javascript', '')
    second, _ = scan(site, task_id='scan2')
    diff = second['result']['diff']
    assert diff['baseline_scan_id'] == 'scan1'
    assert {'method': 'GET', 'url': SEED + 'docs'} in diff['removed_endpoints']
    assert {'method': 'GET', 'url': SEED + 'fresh.js'} in diff['new_endpoints']
    assert diff['new_script_assets'] == [SEED + 'fresh.js']
