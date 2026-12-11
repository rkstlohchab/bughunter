"""Evidence-producing website discovery and GET checks through the policy gateway."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from collections import deque
from urllib.parse import urljoin, urlsplit

from .policy import _match_scope, classify_effect, scope_hash, validate_scope
from .scan_summary import outcome
from .website_audit import BLOCKED_ROUTE, SKIP_EXT, inspect_page
from .website_checks import (FORWARDED_HOST_PROBE, REDIRECT_PROBE, REFLECTION_MARKER, forwarded_host_hit,
                             open_redirect_hit, redirect_param_names, reflection_hit, query_param_names,
                             with_single_query)
from .website_exploit import reproduction
from .website_nuclei import nuclei_issues, tech_fingerprint
from .website_surface import MAX_ENDPOINTS, endpoint, extract_routes, response_checks

CORS_ORIGIN = 'https://bughunter-cors-check.invalid'
RETRY_AFTER_CAP = 30.0
RETRY_STATUSES = {429, 503}
SCRIPT_SOURCES = {'script_asset', 'script_import'}
# Skip reasons whose route is deliberately not probed by active checks.
NO_ACTIVE_PROBE = {'outside_scope_or_excluded', 'sensitive_or_state_changing_route', 'non_document_asset'}
ACTIVE_PROBE_BUDGET = 80          # Upper bound on crafted probes per scan, also capped by max_requests.
ACTIVE_PARAMS_PER_ENDPOINT = 3    # Reflected-input probes per endpoint.
NUCLEI_MAX_TARGETS = 50           # Adapter caps nuclei at 50 scoped URLs per run.
_ID_SEGMENT = re.compile(r'^(?:\d+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,})$', re.IGNORECASE)
_OPENAPI_PATH_KEY = re.compile(r'"(/[^"\\\n]{0,1500})"\s*:\s*\{')


class GatewayFailure(RuntimeError):
    """One endpoint's request failed or produced no trustworthy receipt."""


class ReadOnlyMismatch(ValueError):
    """A crafted request no longer classified read-only; the active check skips it, not aborts."""


def path_template(path):
    """Collapse numeric ids, UUIDs and long hex segments so one route maps to one template."""
    return '/'.join('{id}' if _ID_SEGMENT.match(part) else part for part in str(path or '/').split('/')) or '/'


def retry_after_seconds(headers, default=1.0, cap=RETRY_AFTER_CAP):
    """Seconds from a Retry-After header (numeric form only), bounded to [0, cap]."""
    lowered = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    try:
        value = float(lowered.get('retry-after', '').strip())
    except ValueError:
        value = default
    if value != value or value < 0:  # NaN or negative
        value = default
    return min(value, cap)


def truncated_routes(url, response):
    """Routes from the available prefix of a truncated script or JSON body."""
    headers = {str(k).lower(): str(v) for k, v in (response.get('headers') or {}).items()}
    ctype, path = headers.get('content-type', '').lower(), urlsplit(url).path.lower()
    if 'javascript' in ctype or path.endswith(('.js', '.mjs')):
        return extract_routes(url, {**response, 'headers': {'content-type': 'application/javascript'}})
    if 'json' in ctype or path.endswith('.json'):
        body = str(response.get('body') or '')
        start = body.find('"paths"')
        if start < 0 or not re.search(r'"(?:openapi|swagger)"\s*:', body[:start]):
            return []
        server = urljoin(url, '/')
        found = []
        for match in _OPENAPI_PATH_KEY.finditer(body, start):
            found.append((server + match[1].lstrip('/'), 'UNKNOWN', 'openapi', []))
            if len(found) >= MAX_ENDPOINTS:
                break
        return found
    return []


def _script_asset(row):
    return any(source.get('kind') in SCRIPT_SOURCES for source in row.get('sources') or []) or \
        urlsplit(row.get('url', '')).path.lower().endswith(('.js', '.mjs'))


def crawl_diff(previous, current):
    """Compare two endpoint inventories; None previous means no baseline scan exists."""
    if previous is None:
        return {'baseline_scan_id': None, 'new_endpoints': [], 'removed_endpoints': [], 'new_parameters': [], 'new_script_assets': []}
    old = {(row.get('method'), row.get('url')): row for row in previous}
    new = {(row.get('method'), row.get('url')): row for row in current}
    parameters = []
    for key in sorted(set(old) & set(new), key=str):
        known = {(p.get('in'), p.get('name')) for p in old[key].get('parameters') or []}
        for param in new[key].get('parameters') or []:
            if (param.get('in'), param.get('name')) not in known:
                parameters.append({'method': key[0], 'url': key[1], 'in': param.get('in'), 'name': param.get('name')})
    old_scripts = {row.get('url') for row in previous if _script_asset(row)}
    return {
        'new_endpoints': [{'method': m, 'url': u} for m, u in sorted(set(new) - set(old), key=str)],
        'removed_endpoints': [{'method': m, 'url': u} for m, u in sorted(set(old) - set(new), key=str)],
        'new_parameters': parameters,
        'new_script_assets': sorted({row['url'] for row in current if _script_asset(row)} - old_scripts),
    }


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
    def __init__(self, audit, task_id, project_id, seed, max_urls, max_requests, max_depth, check_cors, cancel,
                 min_host_interval=0.0, max_consecutive_failures=5, retry_backoff=0.5, active_checks=False, run_nuclei=False):
        self.audit, self.app, self.store = audit, audit.app, audit.store
        self.id, self.pid, self.seed = task_id, project_id, seed
        self.max_urls, self.max_requests, self.max_depth = max_urls, max_requests, max_depth
        self.check_cors, self.cancel, self.active_checks, self.run_nuclei = check_cors, cancel, bool(active_checks), bool(run_nuclei)
        self.snapshot = scope_hash(self.app.policy.project(project_id))
        self.generation = self.store.setting('stop_generation', 0)
        self.deadline = time.monotonic() + 300
        self.entries, self.queue, self.seen_issues = {}, deque(), set()
        self.persisted = False
        self.min_host_interval, self.max_consecutive_failures = max(0.0, float(min_host_interval)), max(1, int(max_consecutive_failures))
        self.retry_backoff, self.last_host_request, self.consecutive_failures = max(0.0, float(retry_backoff)), {}, 0
        self.finding_paths = {}
        self.report = {'pages': [], 'observations': [], 'findings': [], 'endpoints': [], 'checks': [],
                       'requests_sent': 0, 'links_discovered': 0, 'skipped': 0, 'discovery_enabled': True,
                       'errors': 0, 'retries': 0, 'seed': seed,
                       'limits': {'max_urls': max_urls, 'max_requests': max_requests, 'max_depth': max_depth, 'max_seconds': 300}}

    def check(self):
        self.store.require_desktop_owner()
        if self.cancel.is_set() or self.store.setting('emergency_stop', False) or self.store.setting('stop_generation', 0) != self.generation:
            raise InterruptedError('Website scan stopped.')
        if scope_hash(self.app.policy.project(self.pid)) != self.snapshot:
            raise ValueError('Project scope or GET rules changed; start a new scan for the updated scope.')
        if time.monotonic() >= self.deadline:
            raise TimeoutError('Website scan reached its five-minute time limit.')

    def wait(self, seconds):
        if seconds > 0:
            self.cancel.wait(seconds)
        self.check()

    def add(self, raw, base, method='GET', source='seed', evidence=None, parameters=None, depth=0, source_url=None, document_base=None, partial=False):
        row = endpoint(raw, base, method, source, evidence or [], parameters or [])
        if row is None:
            return
        if partial:
            row['partial'] = True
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

    def previous_endpoints(self):
        for task in self.store.list('work_task', project_id=self.pid, status='completed'):
            result = task.get('result') or {}
            if task.get('kind') == 'website_audit' and task.get('id') != self.id and result.get('seed') == self.seed and isinstance(result.get('endpoints'), list):
                return task['id'], result['endpoints']
        return None, None

    def diff(self):
        baseline_id, previous = self.previous_endpoints()
        self.report['diff'] = {**crawl_diff(previous, list(self.entries.values())), 'baseline_scan_id': baseline_id}

    def read(self, url, headers=None):
        """GET with one retry on gateway failure or 429/503; raises GatewayFailure when both attempts fail."""
        retried = False
        while True:
            try:
                result = self.attempt(url, headers)
            except GatewayFailure:
                if retried or self.report['requests_sent'] >= self.max_requests:
                    raise
                retried = True
                self.report['retries'] += 1
                self.wait(self.retry_backoff)
                continue
            if result is None or retried or int(result['response'].get('status') or 0) not in RETRY_STATUSES \
                    or self.report['requests_sent'] >= self.max_requests:
                return result
            retried = True
            self.report['retries'] += 1
            delay = retry_after_seconds(result['response'].get('headers'), default=self.retry_backoff)
            self.audit._event(self.id, 'notice', f"HTTP {result['response']['status']}; waiting {delay:.1f}s before one retry.")
            self.wait(delay)

    def attempt(self, url, headers=None):
        self.check()
        if self.report['requests_sent'] >= self.max_requests:
            return None
        host = urlsplit(url).hostname or ''
        if self.min_host_interval and host in self.last_host_request:
            self.wait(self.last_host_request[host] + self.min_host_interval - time.monotonic())
        action = self.app.policy.queue(self.pid, {'method': 'GET', 'url': url, 'body': '',
            'headers': {'accept': 'text/html,application/json,application/javascript,application/xml,text/plain', **(headers or {})}},
            session_id='website-scan-' + self.id)
        if action['status'] != 'ready' or action.get('effect') != 'read_only':
            self.app.policy.cancel(action['id'])
            raise ReadOnlyMismatch('A discovered GET no longer matches the approved read-only paths.')
        try:
            self.check()
        except Exception:
            self.app.policy.cancel(action['id'])
            raise
        self.audit._event(self.id, 'tool_call', 'GET ' + urlsplit(url).path[:180])
        self.last_host_request[host] = time.monotonic()
        try:
            result = self.app.policy.execute(action['id'])
        except InterruptedError:
            raise
        except Exception as exc:  # noqa: BLE001 -- a transport failure affects only this endpoint
            self.report['requests_sent'] += 1
            raise GatewayFailure(f'Gateway request raised {type(exc).__name__}: {str(exc)[:160]}') from exc
        self.report['requests_sent'] += 1
        self.last_host_request[host] = time.monotonic()
        if not isinstance(result, dict) or result.get('status') != 'completed' or not result.get('evidence_ids') \
                or not isinstance(result.get('response'), dict):
            status = result.get('status') if isinstance(result, dict) else None
            raise GatewayFailure(f'Gateway request ended with status {status!r} and no trustworthy receipt.')
        self.check()
        return result

    def failed(self, reason):
        self.report['errors'] += 1
        self.consecutive_failures += 1
        self.audit._event(self.id, 'error', reason[:250])
        if self.consecutive_failures >= self.max_consecutive_failures:
            raise RuntimeError(f'Website scan stopped after {self.consecutive_failures} consecutive gateway failures. Last: {reason[:160]}')

    def issues(self, url, items, evidence):
        path = urlsplit(url).path or '/'
        template = path_template(path)
        for issue in items:
            if issue.get('verification'):  # the producer supplied its own recipe (e.g. nuclei)
                recipe = {'steps': issue['verification'], 'confirms_real': issue.get('confirms_real', ''), 'impact': issue.get('impact', '')}
            else:
                recipe = reproduction(issue['title'], url, issue.get('param'))
            issue = {**issue, 'path': path, 'path_template': template, 'evidence_ids': evidence, 'url': url,
                     'verification': recipe['steps'], 'confirms_real': recipe['confirms_real'], 'impact': recipe['impact']}
            self.report['observations'].append(issue)
            signature = (issue['kind'], issue['title'], template)
            if signature in self.seen_issues:
                finding_id = self.finding_paths.get(signature)
                existing = self.store.get('finding', finding_id) if finding_id else None
                if existing and path not in existing.get('affected_paths', []) and len(existing.get('affected_paths', [])) < 50:
                    self.app.reports.save({**existing, 'affected_paths': existing.get('affected_paths', []) + [path],
                        'evidence_ids': list(dict.fromkeys(existing.get('evidence_ids', []) + list(evidence)))[:50]}, agent=True)
                continue
            self.seen_issues.add(signature)
            finding = self.app.reports.save({'project_id': self.pid, 'title': 'REVIEW: ' + issue['title'],
                'status': 'hypothesis', 'summary': issue['detail'], 'impact': recipe['impact'],
                'steps': recipe['steps'] + ['Confirms real: ' + recipe['confirms_real']],
                'evidence_ids': evidence, 'reviewed': False, 'path_template': template, 'affected_paths': [path]}, agent=True)
            self.finding_paths[signature] = finding['id']
            self.report['findings'].append(finding['id'])

    def cors(self, row, baseline):
        try:
            result = self.read(row['url'], {'origin': CORS_ORIGIN})
        except GatewayFailure as exc:
            self.report['checks'].append({'name': 'cors_origin_comparison', 'url': row['url'], 'outcome': 'error',
                'evidence_ids': baseline['evidence_ids'], 'detail': str(exc)[:250]})
            self.failed(str(exc))
            return
        if result is None:
            return
        self.consecutive_failures = 0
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

    def active_probe(self, url, headers, name):
        """Send one crafted read-only probe. Returns (result, sent).

        A read-only mismatch records a skipped check and sends nothing; a gateway
        failure records an error and counts against the consecutive-failure limit,
        exactly like any endpoint. A None result means the request budget is spent.
        """
        try:
            result = self.read(url, headers)
        except ReadOnlyMismatch:
            self.report['checks'].append({'name': name, 'url': url, 'outcome': 'skipped', 'evidence_ids': [],
                'detail': 'The crafted request did not classify read-only, so it was not sent.'})
            return None, False
        except GatewayFailure as exc:
            self.report['checks'].append({'name': name, 'url': url, 'outcome': 'error', 'evidence_ids': [],
                'detail': str(exc)[:250]})
            self.failed(str(exc))
            return None, True
        if result is None:
            return None, False
        self.consecutive_failures = 0
        return result, True

    def open_redirect(self, row, param):
        url = with_single_query(row['url'], param, REDIRECT_PROBE)
        result, sent = self.active_probe(url, None, 'open_redirect')
        if result is None:
            return int(sent)
        hit, evidence = open_redirect_hit(result['response']), result['evidence_ids']
        self.report['checks'].append({'name': 'open_redirect', 'url': url, 'evidence_ids': evidence,
            'outcome': 'review' if hit else 'not_observed',
            'detail': f"Parameter '{param}' was set to a controlled off-site URL and the redirect target was examined."})
        if hit:
            self.issues(url, [{'kind': 'open_redirect', 'title': 'Open redirect: a parameter controls the Location header', 'param': param,
                'detail': f"Setting '{param}' to an unrelated absolute URL redirected the browser off-site ({hit['detail']}). Validate and allowlist redirect targets."}], evidence)
        return int(sent)

    def reflected(self, row, param):
        url = with_single_query(row['url'], param, REFLECTION_MARKER)
        result, sent = self.active_probe(url, None, 'reflected_input')
        if result is None:
            return int(sent)
        hit, evidence = reflection_hit(result['response']), result['evidence_ids']
        self.report['checks'].append({'name': 'reflected_input', 'url': url, 'evidence_ids': evidence,
            'outcome': 'review' if hit else 'not_observed',
            'detail': f"A unique marker was sent in '{param}' and the response body was searched for it. No script execution was attempted."})
        if hit:
            where = 'an HTML response' if hit['html'] else f"a {hit['content_type'] or 'non-HTML'} response"
            self.issues(url, [{'kind': 'reflection', 'title': 'Request parameter reflected in the response', 'param': param,
                'detail': f"The value of '{param}' was reflected unencoded in {where}. Treat this as a candidate XSS sink and verify output encoding for the response context."}], evidence)
        return int(sent)

    def forwarded_host(self, row):
        result, sent = self.active_probe(row['url'], {'x-forwarded-host': FORWARDED_HOST_PROBE,
                                                      'x-forwarded-server': FORWARDED_HOST_PROBE}, 'forwarded_host')
        if result is None:
            return int(sent)
        hit, evidence = forwarded_host_hit(result['response']), result['evidence_ids']
        self.report['checks'].append({'name': 'forwarded_host', 'url': row['url'], 'evidence_ids': evidence,
            'outcome': 'review' if hit else 'not_observed',
            'detail': 'A controlled X-Forwarded-Host value was sent; the Location header and body were searched for it.'})
        if hit:
            self.issues(row['url'], [{'kind': 'host_header', 'title': 'Controlled forwarded-host header reflected in the response',
                'detail': f"A controlled X-Forwarded-Host value appeared in the {hit['where']} ({hit['detail']}). This can enable cache poisoning or reset-link poisoning; confirm the sink and cache key."}], evidence)
        return int(sent)

    def active_pass(self):
        """Crafted read-only probes over discovered endpoints, bounded by budget and max_requests."""
        if not self.active_checks:
            return
        budget, rows = ACTIVE_PROBE_BUDGET, list(self.entries.values())
        for row in rows:
            if budget <= 0 or self.report['requests_sent'] >= self.max_requests:
                break
            if row.get('status') == 'observed' and 200 <= int(row.get('response_status') or 0) < 400:
                budget -= self.forwarded_host(row)
        for row in rows:
            if budget <= 0 or self.report['requests_sent'] >= self.max_requests:
                break
            if row['method'] != 'GET' or row['templated'] or row.get('skip_reason') in NO_ACTIVE_PROBE:
                continue
            for param in redirect_param_names(row['parameters']):
                if budget <= 0 or self.report['requests_sent'] >= self.max_requests:
                    break
                budget -= self.open_redirect(row, param)
            for param in query_param_names(row['parameters'])[:ACTIVE_PARAMS_PER_ENDPOINT]:
                if budget <= 0 or self.report['requests_sent'] >= self.max_requests:
                    break
                budget -= self.reflected(row, param)
        self.publish()

    def nuclei_targets(self):
        """Discovered, in-scope, non-templated GET URLs to hand to nuclei (capped by the adapter)."""
        seen, targets = set(), []
        for row in self.entries.values():
            if row['method'] != 'GET' or row['templated'] or row.get('skip_reason') == 'outside_scope_or_excluded':
                continue
            if row['url'] in seen:
                continue
            seen.add(row['url'])
            targets.append(row['url'])
            if len(targets) >= NUCLEI_MAX_TARGETS:
                break
        return targets

    def nuclei_pass(self):
        """Run nuclei's reviewed templates over the discovered endpoint set and fold matches into findings."""
        if not self.run_nuclei:
            return
        skip = None
        if not shutil.which('nuclei'):
            skip = 'Nuclei is not installed; the discovered endpoints were not template-scanned.'
        elif self.app.policy.project(self.pid).get('lab_project'):
            skip = 'Nuclei needs the live gateway transport and was not run for a lab project.'
        if skip:
            self.report['checks'].append({'name': 'nuclei', 'url': self.seed, 'outcome': 'skipped', 'evidence_ids': [], 'detail': skip})
            self.publish()
            return
        targets = self.nuclei_targets()
        if not targets:
            return
        try:
            result = self.app.tools.nuclei(self.pid, targets, run_id=self.id)
        except Exception as exc:  # noqa: BLE001 -- a nuclei failure must not fail the whole scan
            self.report['checks'].append({'name': 'nuclei', 'url': self.seed, 'outcome': 'error', 'evidence_ids': [], 'detail': str(exc)[:250]})
            self.publish()
            return
        observations = result.get('observations') or []
        technologies = tech_fingerprint(observations)
        if technologies:
            self.report['detected_technologies'] = technologies
        evidence = [row['id'] for row in self.store.list('traffic', project_id=self.pid, session_id='nuclei')][:50]
        found = nuclei_issues(observations)
        self.report['checks'].append({'name': 'nuclei', 'url': self.seed, 'evidence_ids': evidence,
            'outcome': 'review' if found else 'not_observed',
            'detail': f"Nuclei scanned {len(targets)} discovered endpoint(s): {len(observations)} template observation(s), "
                      f"{len(found)} at low or higher severity."})
        for issue in found:
            self.issues(issue.get('matched_at') or self.seed, [issue], evidence)
        self.publish()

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
                try:
                    result = self.read(row['url'])
                except GatewayFailure as exc:
                    row.update(status='error', error=str(exc)[:250])
                    self.failed(str(exc))
                    self.publish()
                    continue
                if result is None:
                    break
                self.consecutive_failures = 0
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
                truncated = bool(response.get('truncated'))
                if truncated:
                    row['truncated'] = True
                if 200 <= int(response['status']) < 300:
                    routes = truncated_routes(row['url'], response) if truncated else extract_routes(row['url'], response)
                    for raw, method, source, parameters in routes:
                        context = page.get('document_base') if 'html' in str(page.get('content_type')) else row.get('document_base') or row['url']
                        resolution_base = context if source == 'script' else row['url']
                        self.add(raw, resolution_base, method, source, evidence, parameters, row['depth'] + 1,
                                 source_url=row['url'], document_base=context if source in SCRIPT_SOURCES else None, partial=truncated)
                ctype = str(page.get('content_type') or '')
                if self.check_cors and 200 <= int(response['status']) < 300 and ('json' in ctype or any(s['kind'] in {'openapi', 'script'} for s in row['sources'])):
                    self.cors(row, result)
                self.publish()
            self.active_pass()
            self.nuclei_pass()
            for row in self.entries.values():
                if row['status'] == 'discovered':
                    row.update(status='skipped', skip_reason='scan_budget_reached')
                    self.report['skipped'] += 1
            self.report['limited'] = bool(self.queue)
            self.publish()
            self.persist()
            self.diff()
            self.publish()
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
