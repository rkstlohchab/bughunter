"""Active, read-only checks end to end: open redirect, reflected input, forwarded host.

These drive the real scanner and policy gateway over an in-process fixture; no
external website is contacted. Crafted probes must stay classified read-only and
must never abort the crawl when a single probe does not qualify.
"""
import threading
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from bughunter.adapters import ToolService
from bughunter.policy import PolicyService
from bughunter.reports import ReportService
from bughunter.store import Store
from bughunter.website_audit import WebsiteAudit
from bughunter.website_checks import FORWARDED_HOST_PROBE, REDIRECT_PROBE_HOST, REFLECTION_MARKER
from bughunter.website_scanner import WebsiteScanner

SEED = 'https://site.example.test/'
INDEX = ('<a href="/go?next=x">go</a><a href="/search?q=x">s</a>'
         '<a href="/page">p</a><a href="/safe?token=x">t</a>')


@pytest.fixture
def site(tmp_path):
    store = Store(tmp_path)
    policy = PolicyService(store)
    policy.save_project({'id': 'surface', 'name': 'Active fixture', 'scope': [SEED],
        'authorization': 'Local transport fixture', 'read_only_paths': ['/*'], 'exclusions': []})
    store.set_setting('gateway', {'verified_at': time.time(), 'verified_protocols': ['http', 'https']})
    app = SimpleNamespace(store=store, policy=policy, tools=ToolService(store, policy, None),
                          reports=ReportService(store), tasks=SimpleNamespace(describe=lambda row: row))
    app.sent = []

    def execute(action_id):
        request = store.get('action', action_id)['request']
        parts = urlsplit(request['url'])
        path, query = parts.path, parse_qs(parts.query)
        headers = {str(k).lower(): str(v) for k, v in (request.get('headers') or {}).items()}
        app.sent.append((path, parts.query))
        status, resp_headers, body = 200, {'content-type': 'text/html'}, 'ok'
        if path == '/':
            body = INDEX
        elif path == '/go' and REDIRECT_PROBE_HOST in query.get('next', [''])[0]:
            status, resp_headers, body = 302, {'location': query['next'][0]}, ''
        elif path == '/search' and REFLECTION_MARKER in query.get('q', [''])[0]:
            body = '<p>Results for ' + query['q'][0] + '</p>'
        elif path == '/page':
            body = ('<a href="https://' + FORWARDED_HOST_PROBE + '/x">home</a>'
                    if headers.get('x-forwarded-host') == FORWARDED_HOST_PROBE else '<p>page</p>')
        elif path not in {'/go', '/search', '/safe'}:
            status, body = 404, 'nf'
        return policy.finish(action_id, {'status': status, 'headers': resp_headers, 'body': body}, transmitted=False)

    policy.execute = execute
    app.audit = WebsiteAudit(app)
    return app


def scan(app, active_checks=True, **options):
    app.store.put('work_task', {'kind': 'website_audit', 'project_id': 'surface', 'status': 'starting', 'events': [], 'result': {}},
                  id='scan1', create_only=True)
    cancel = threading.Event()
    app.audit._active['scan1'] = cancel
    scanner = WebsiteScanner(app.audit, 'scan1', 'surface', SEED, options.pop('max_urls', 30),
                             options.pop('max_requests', 120), options.pop('max_depth', 3),
                             options.pop('check_cors', False), cancel, retry_backoff=0, active_checks=active_checks, **options)
    scanner.run()
    return app.store.get('work_task', 'scan1')


def titles(app, task):
    return {app.store.get('finding', fid)['title'] for fid in task['result']['findings']}


def test_active_checks_find_open_redirect_reflection_and_forwarded_host(site):
    task = scan(site, active_checks=True)
    assert task['status'] == 'completed', task.get('error')
    found = titles(site, task)
    assert 'REVIEW: Open redirect: a parameter controls the Location header' in found
    assert 'REVIEW: Request parameter reflected in the response' in found
    assert 'REVIEW: Controlled forwarded-host header reflected in the response' in found
    names = {check['name'] for check in task['result']['checks']}
    assert {'open_redirect', 'reflected_input', 'forwarded_host'} <= names
    # Crafted probes were actually sent, with the expected query values.
    assert any(REFLECTION_MARKER in q for p, q in site.sent if p == '/search')
    assert any(REDIRECT_PROBE_HOST in q for p, q in site.sent if p == '/go')
    # Every active finding is an unconfirmed hypothesis, never auto-confirmed.
    assert all(site.store.get('finding', fid)['status'] == 'hypothesis' for fid in task['result']['findings'])


def test_findings_carry_verification_recipe_and_report_shows_how_to_exploit(site):
    from bughunter.scan_summary import markdown
    task = scan(site, active_checks=True)
    redirect = next(site.store.get('finding', fid) for fid in task['result']['findings']
                    if site.store.get('finding', fid)['title'].startswith('REVIEW: Open redirect'))
    steps = '\n'.join(redirect['steps'])
    assert 'curl' in steps and 'next=https://attacker.example/' in steps  # concrete, uses the real param
    assert any('Confirms real:' in s for s in redirect['steps'])
    assert 'phishing' in redirect['impact'].lower()
    report = markdown(task['result'], task['status'])
    assert 'How to verify / exploit:' in report and 'Real if:' in report and 'Impact:' in report


def test_active_checks_rank_above_passive_in_the_chat_summary(site):
    task = scan(site, active_checks=True)
    top = [row['title'] for row in task['result']['outcome']['top_issues']]
    # Open redirect (medium x firm) ranks first among the active/passive mix.
    assert top and top[0] == 'Open redirect: a parameter controls the Location header'


def test_report_answers_what_was_accessed_and_what_changed(site):
    from bughunter.scan_summary import access_impact, markdown
    task = scan(site, active_checks=True)
    access = access_impact(task['result'])
    assert access['accessed_count'] >= 1 and access['state_changed'] is False
    demonstrated = {d['title'] for d in access['demonstrated']}
    assert 'Open redirect: a parameter controls the Location header' in demonstrated
    assert 'Content Security Policy header not observed' not in demonstrated  # passive gaps are not "impact"
    report = markdown(task['result'], task['status'])
    assert '### Access and impact' in report and 'Changed or damaged: none' in report


def test_active_checks_off_sends_no_crafted_query(site):
    task = scan(site, active_checks=False)
    assert task['status'] == 'completed'
    assert not any(query for _, query in site.sent)  # the passive crawl never sends a query string
    assert not any('Open redirect' in t or 'reflected' in t.lower() for t in titles(site, task))


def test_read_only_mismatch_skips_one_probe_without_aborting(site):
    queue = site.policy.queue

    def mismatch(project_id, request, **kwargs):
        action = queue(project_id, request, **kwargs)
        # Force exactly the reflected-input probe on /search to look state-changing.
        if urlsplit(request['url']).path == '/search' and request['url'].find('q=') >= 0:
            return {**action, 'effect': 'state_change'}
        return action

    site.policy.queue = mismatch
    task = scan(site, active_checks=True)
    assert task['status'] == 'completed', task.get('error')
    skipped = [c for c in task['result']['checks'] if c['name'] == 'reflected_input' and c['outcome'] == 'skipped']
    assert skipped and all(not c['evidence_ids'] for c in skipped)
    # The open-redirect probe on a different endpoint still ran and still found the issue.
    assert 'REVIEW: Open redirect: a parameter controls the Location header' in titles(site, task)
