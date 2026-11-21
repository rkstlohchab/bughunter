"""Evidence-producing website discovery and GET checks through the policy gateway."""
from __future__ import annotations

import hashlib
import time
from collections import deque
from urllib.parse import urljoin, urlsplit

from .policy import _match_scope, classify_effect, scope_hash, validate_scope
from .scan_summary import outcome
from .website_audit import BLOCKED_ROUTE, SKIP_EXT, inspect_page
from .website_surface import MAX_ENDPOINTS, endpoint, extract_routes, response_checks

CORS_ORIGIN = 'https://bughunter-cors-check.invalid'


def skip_reason(project, row):
    try:
        validate_scope(project, row['url'], resolve=False)
    except ValueError:
        return 'outside_scope_or_excluded'
    if row['method'] != 'GET':
        return 'method_requires_review'
    if row['templated']:
        return 'template_requires_values'
    if row['has_query'] or any(p.get('required') or row['sources'][0]['kind'] == 'form' for p in row['parameters']):
        return 'parameters_require_review'
    path = urlsplit(row['url']).path
    if BLOCKED_ROUTE.search(path):
        return 'sensitive_or_state_changing_route'
    if SKIP_EXT.search(path) and not path.lower().endswith(('.js', '.mjs')):
        return 'non_document_asset'
    effect, _ = classify_effect(project, {'method': 'GET', 'url': row['url'], 'headers': {}, 'body': ''})
    return None if effect == 'read_only' else 'get_path_not_approved'


class WebsiteScanner:
    def __init__(self, audit, task_id, project_id, seed, max_urls, max_requests, max_depth, check_cors, cancel):
        self.audit, self.app, self.store = audit, audit.app, audit.store
        self.id, self.pid, self.seed = task_id, project_id, seed
        self.max_urls, self.max_requests, self.max_depth = max_urls, max_requests, max_depth
        self.check_cors, self.cancel = check_cors, cancel
        self.snapshot = scope_hash(self.app.policy.project(project_id))
        self.generation = self.store.setting('stop_generation', 0)
        self.deadline = time.monotonic() + 300
        self.entries, self.queue, self.seen_issues = {}, deque(), set()
        self.persisted = False
        self.report = {'pages': [], 'observations': [], 'findings': [], 'endpoints': [], 'checks': [],
                       'requests_sent': 0, 'links_discovered': 0, 'skipped': 0, 'discovery_enabled': True,
                       'limits': {'max_urls': max_urls, 'max_requests': max_requests, 'max_depth': max_depth, 'max_seconds': 300}}

    def check(self):
        self.store.require_desktop_owner()
        if self.cancel.is_set() or self.store.setting('emergency_stop', False) or self.store.setting('stop_generation', 0) != self.generation:
            raise InterruptedError('Website scan stopped.')
        if scope_hash(self.app.policy.project(self.pid)) != self.snapshot:
            raise ValueError('Project scope or GET rules changed; start a new scan for the updated scope.')
        if time.monotonic() >= self.deadline:
            raise TimeoutError('Website scan reached its five-minute time limit.')

    def add(self, raw, base, method='GET', source='seed', evidence=None, parameters=None, depth=0, source_url=None, document_base=None):
        row = endpoint(raw, base, method, source, evidence or [], parameters or [])
        if row is None:
            return
        if source_url:
            row['sources'][0]['url'] = source_url
        if document_base:
            row['document_base'] = document_base
        key = (row['method'], row['url'])
        if key in self.entries:
            old = self.entries[key]
            if row['sources'][0] not in old['sources'] and len(old['sources']) < 6:
                old['sources'].extend(row['sources'])
            known = {(param.get('in'), param.get('name')) for param in old['parameters']}
            for param in row['parameters']:
                if (param.get('in'), param.get('name')) not in known and len(old['parameters']) < 50:
                    old['parameters'].append(param)
                    known.add((param.get('in'), param.get('name')))
            return
        if len(self.entries) >= MAX_ENDPOINTS:
            self.report['inventory_truncated'] = True
            return
        row['depth'] = depth
        reason = skip_reason(self.app.policy.project(self.pid), row)
        if reason or depth > self.max_depth:
            row.update(status='skipped', skip_reason=reason or 'depth_limit')
            self.report['skipped'] += 1
        else:
            self.queue.append(key)
        self.entries[key] = row

    def publish(self):
        self.report['endpoints'] = list(self.entries.values())
        self.report['links_discovered'] = len(self.entries)
        self.report['outcome'] = outcome(self.report)
        self.report['summary'] = (f"Observed {len(self.report['pages'])} URLs, discovered {len(self.entries)} endpoints, "
                                  f"ran {len(self.report['checks'])} checks; {self.report['outcome']['unique_issues']} distinct review items. No exploit was demonstrated.")
        self.audit._update(self.id, result=self.report)

    def persist(self):
        for row in self.entries.values():
            digest = hashlib.sha256((row['method'] + ' ' + row['url']).encode()).hexdigest()[:24]
            try:
                self.store.put('web_endpoint', {**row, 'project_id': self.pid, 'scan_id': self.id}, id='endpoint_' + self.pid + '_' + digest)
            except ValueError:
                break  # Project deletion prevents further persistence.
        self.persisted = True

    def read(self, url, headers=None):
        self.check()
        if self.report['requests_sent'] >= self.max_requests:
            return None
        action = self.app.policy.queue(self.pid, {'method': 'GET', 'url': url, 'body': '',
            'headers': {'accept': 'text/html,application/json,application/javascript,application/xml,text/plain', **(headers or {})}},
            session_id='website-scan-' + self.id)
        if action['status'] != 'ready' or action.get('effect') != 'read_only':
            self.app.policy.cancel(action['id'])
            raise ValueError('A discovered GET no longer matches the approved read-only paths.')
        try:
            self.check()
        except Exception:
            self.app.policy.cancel(action['id'])
            raise
        self.audit._event(self.id, 'tool_call', 'GET ' + urlsplit(url).path[:180])
        result = self.app.policy.execute(action['id'])
        self.report['requests_sent'] += 1
        if result.get('status') != 'completed' or not result.get('evidence_ids'):
            raise RuntimeError('Gateway request failed or produced no trustworthy receipt; no retry was sent.')
        self.check()
        return result

    def issues(self, url, items, evidence):
        for issue in items:
            issue = {**issue, 'path': urlsplit(url).path, 'evidence_ids': evidence}
            self.report['observations'].append(issue)
            signature = (issue['kind'], issue['title'])
            if signature in self.seen_issues:
                continue
            self.seen_issues.add(signature)
            finding = self.app.reports.save({'project_id': self.pid, 'title': 'REVIEW: ' + issue['title'],
                'status': 'hypothesis', 'summary': issue['detail'], 'impact': 'Application-specific impact requires verification.',
                'steps': ['Review the saved baseline and check receipts.', 'Reproduce with controlled accounts or staging data when applicable.'],
                'evidence_ids': evidence, 'reviewed': False}, agent=True)
            self.report['findings'].append(finding['id'])

    def cors(self, row, baseline):
        result = self.read(row['url'], {'origin': CORS_ORIGIN})
        if result is None:
            return
        headers = {str(k).lower(): str(v) for k, v in (result['response'].get('headers') or {}).items()}
        reflected = headers.get('access-control-allow-origin') == CORS_ORIGIN
        credentials = headers.get('access-control-allow-credentials', '').lower() == 'true'
        evidence = list(dict.fromkeys(baseline['evidence_ids'] + result['evidence_ids']))
        self.report['checks'].append({'name': 'cors_origin_comparison', 'url': row['url'],
            'outcome': 'review' if reflected and credentials else 'not_observed', 'evidence_ids': evidence,
            'detail': 'A controlled Origin was sent without credentials. Private-data access was not tested.'})
        if reflected and credentials:
            self.issues(row['url'], [{'kind': 'cors', 'title': 'Credentialed CORS reflects an unrelated origin',
                'detail': 'The response allows the controlled unrelated Origin and credentials. Confirm whether authenticated sensitive responses share this policy.'}], evidence)

    def run(self):
        self.audit._update(self.id, status='running')
        self.add(self.seed, self.seed)
        matching_scopes = [scope for scope in self.app.policy.project(self.pid)['scope'] if _match_scope(self.seed, scope)]
        prefix = min(matching_scopes, key=len).rstrip('/') + '/' if matching_scopes else self.seed.rstrip('/') + '/'
        for path in ('robots.txt', 'sitemap.xml', 'openapi.json', 'swagger.json'):
            self.add(urljoin(prefix, path), self.seed, source='metadata_probe')
        try:
            while self.queue and len(self.report['pages']) < self.max_urls and self.report['requests_sent'] < self.max_requests:
                self.check()
                key = self.queue.popleft()
                row = self.entries[key]
                result = self.read(row['url'])
                if result is None:
                    break
                response, evidence = result['response'], result['evidence_ids']
                row.update(status='observed', response_status=response['status'], evidence_ids=evidence)
                _, observations, page = inspect_page(row['url'], response)
                page.update(path=row['path'], url=row['url'], action_id=result['id'], evidence_ids=evidence)
                self.report['pages'].append(page)
                checks = response_checks(row['url'], response)
                if int(response['status']) >= 400:
                    observations = [issue for issue in observations if issue['kind'] != 'configuration']
                self.issues(row['url'], observations + checks, evidence)
                self.report['checks'].append({'name': 'response_configuration_and_exposure', 'url': row['url'],
                    'outcome': 'review' if observations or checks else 'not_observed', 'evidence_ids': evidence})
                if 200 <= int(response['status']) < 300 and not response.get('truncated'):
                    for raw, method, source, parameters in extract_routes(row['url'], response):
                        context = page.get('document_base') if 'html' in str(page.get('content_type')) else row.get('document_base') or row['url']
                        resolution_base = context if source == 'script' else row['url']
                        self.add(raw, resolution_base, method, source, evidence, parameters, row['depth'] + 1,
                                 source_url=row['url'], document_base=context if source in {'script_asset', 'script_import'} else None)
                ctype = str(page.get('content_type') or '')
                if self.check_cors and 200 <= int(response['status']) < 300 and ('json' in ctype or any(s['kind'] in {'openapi', 'script'} for s in row['sources'])):
                    self.cors(row, result)
                self.publish()
            for row in self.entries.values():
                if row['status'] == 'discovered':
                    row.update(status='skipped', skip_reason='scan_budget_reached')
                    self.report['skipped'] += 1
            self.report['limited'] = bool(self.queue)
            self.publish()
            self.persist()
            self.audit._update(self.id, status='completed')
            self.audit._event(self.id, 'completed', self.report['summary'])
        except Exception as exc:  # noqa: BLE001 -- retain failures from the background worker in its task record
            self.publish()
            self.audit._update(self.id, status='cancelled' if isinstance(exc, InterruptedError) else 'failed', error=str(exc)[:250])
            self.audit._event(self.id, 'error', str(exc)[:250])
        finally:
            if not self.persisted:
                self.persist()
            with self.audit._mutex:
                self.audit._active.pop(self.id, None)
