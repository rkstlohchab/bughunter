"""Nuclei is fed the discovered endpoint set and its matches fold into the finding pipeline.

The nuclei binary is not run here; ToolService.nuclei is stubbed to return canned JSONL
observations, which is enough to prove the scanner wiring, ranking and evidence handling.
"""
import threading
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

import bughunter.website_scanner as ws
from bughunter.adapters import ToolService
from bughunter.policy import PolicyService
from bughunter.reports import ReportService
from bughunter.store import Store
from bughunter.website_audit import WebsiteAudit
from bughunter.website_nuclei import nuclei_issues, tech_fingerprint
from bughunter.website_scanner import WebsiteScanner

SEED = 'https://site.example.test/'


def test_nuclei_issues_keep_only_low_plus_severity_with_their_own_recipe():
    obs = [
        {'template-id': 'tech-detect', 'info': {'name': 'Tech', 'severity': 'info'}, 'matched-at': SEED, 'extracted-results': ['nginx']},
        {'template-id': 'exposed-git', 'info': {'name': 'Exposed .git directory', 'severity': 'medium'}, 'matched-at': SEED + '.git/config'},
    ]
    issues = nuclei_issues(obs)
    assert len(issues) == 1  # the info metadata match is not a finding
    issue = issues[0]
    assert issue['title'] == 'Nuclei: Exposed .git directory' and issue['severity'] == 'medium'
    assert issue['kind'] == 'nuclei' and any('nuclei -id exposed-git' in step for step in issue['verification'])
    assert tech_fingerprint(obs) == ['nginx']


@pytest.fixture
def site(tmp_path):
    store = Store(tmp_path)
    policy = PolicyService(store)
    policy.save_project({'id': 'surface', 'name': 'Nuclei fixture', 'scope': [SEED],
        'authorization': 'Local transport fixture', 'read_only_paths': ['/*'], 'exclusions': []})
    store.set_setting('gateway', {'verified_at': time.time(), 'verified_protocols': ['http', 'https']})
    app = SimpleNamespace(store=store, policy=policy, tools=ToolService(store, policy, None),
                          reports=ReportService(store), tasks=SimpleNamespace(describe=lambda row: row))
    docs = {'/': ('text/html', '<a href="/about">about</a>'), '/about': ('text/html', 'about')}

    def execute(action_id):
        parts = urlsplit(store.get('action', action_id)['request']['url'])
        ctype, body = docs.get(parts.path, ('text/plain', 'nf'))
        return policy.finish(action_id, {'status': 200 if parts.path in docs else 404,
                                         'headers': {'content-type': ctype}, 'body': body}, transmitted=False)

    policy.execute = execute
    app.audit = WebsiteAudit(app)
    return app


def run(app, run_nuclei=True):
    app.store.put('work_task', {'kind': 'website_audit', 'project_id': 'surface', 'status': 'starting', 'events': [], 'result': {}},
                  id='scan1', create_only=True)
    cancel = threading.Event()
    app.audit._active['scan1'] = cancel
    WebsiteScanner(app.audit, 'scan1', 'surface', SEED, 30, 120, 3, False, cancel, retry_backoff=0, run_nuclei=run_nuclei).run()
    return app.store.get('work_task', 'scan1')


def titles(app, task):
    return {app.store.get('finding', fid)['title'] for fid in task['result']['findings']}


def test_scan_feeds_discovered_endpoints_to_nuclei_and_folds_matches(site, monkeypatch):
    monkeypatch.setattr(ws.shutil, 'which', lambda name: '/usr/bin/nuclei')
    # One gateway receipt for nuclei-session evidence.
    site.store.put('traffic', {'project_id': 'surface', 'session_id': 'nuclei', 'trusted_observation': True,
                               'response': {'status': 200}, 'evidence_ids': ['e']}, id='nuc_receipt_1')
    captured = {}

    def fake_nuclei(project_id, urls, run_id=None, template_names=None):
        captured['urls'] = list(urls)
        return {'observations': [
            {'template-id': 'tech-detect', 'info': {'name': 'Tech', 'severity': 'info'}, 'matched-at': urls[0], 'extracted-results': ['nginx/1.25']},
            {'template-id': 'exposed-git', 'info': {'name': 'Exposed .git directory', 'severity': 'medium'}, 'matched-at': urls[0] + '.git/config'},
        ], 'gateway_receipts': 1, 'confirmed_findings': 0, 'message': 'ok'}

    monkeypatch.setattr(site.tools, 'nuclei', fake_nuclei)
    task = run(site, run_nuclei=True)
    assert task['status'] == 'completed', task.get('error')
    # Nuclei received the discovered endpoints (the crawl surface), not just the seed.
    assert captured['urls'] and all(u.startswith(SEED) for u in captured['urls']) and SEED in captured['urls']
    assert task['result']['detected_technologies'] == ['nginx/1.25']
    finding = next(site.store.get('finding', fid) for fid in task['result']['findings']
                   if site.store.get('finding', fid)['title'] == 'REVIEW: Nuclei: Exposed .git directory')
    assert finding['evidence_ids'] == ['nuc_receipt_1'] and finding['status'] == 'hypothesis'
    top = [row['title'] for row in task['result']['outcome']['top_issues']]
    assert 'Nuclei: Exposed .git directory' == top[0]  # medium x (tentative) still outranks the passive low gaps
    check = next(c for c in task['result']['checks'] if c['name'] == 'nuclei')
    assert check['outcome'] == 'review' and check['evidence_ids'] == ['nuc_receipt_1']


def test_scan_without_nuclei_binary_records_skip_and_still_completes(site, monkeypatch):
    monkeypatch.setattr(ws.shutil, 'which', lambda name: None)
    task = run(site, run_nuclei=True)
    assert task['status'] == 'completed'
    skip = next(c for c in task['result']['checks'] if c['name'] == 'nuclei')
    assert skip['outcome'] == 'skipped' and 'not installed' in skip['detail']
    assert not any('Nuclei:' in t for t in titles(site, task))
