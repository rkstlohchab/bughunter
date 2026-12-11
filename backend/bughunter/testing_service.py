"""One discoverable website-testing surface for all app models and task harnesses."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

from .artex_bridge import identifier, rows
from .security import redact, redact_text
from .store import now
from .website_qa import CHECKS, runtime_snapshot


class AssessmentService:
    def __init__(self, app):
        self.app, self.store = app, app.store
        self._lock = threading.RLock()
        self._catalog = None

    def capabilities(self):
        status = self.app.artex.status()
        return {'schema_version': 1, 'guide': 'testing.guide',
                'native_assessment': {'available': True, 'execution': 'current BugHunter AI and tools',
                    'model_tool': 'pentest_flow', 'start_method': 'pentest.create', 'report_method': 'pentest.export',
                    'automatic_chat_report': True, 'external_service_required': False,
                    'readiness_checked': False},
                'routine_qa': {'checks': CHECKS, 'evidence': 'gateway receipts', 'execution': 'native website QA',
                               'browser_dependency': 'browser-runtime',
                               'automatic_browser_setup': self.store.setting('qa_auto_install_browser', False),
                               'runtime': runtime_snapshot(self.store.root)},
                'native': {'available': True, 'features': ['route discovery', 'response checks', 'CORS', 'captured evidence']},
                'advanced': {'available': status['configured'], 'execution': 'independent Go service',
                    'configured': status['configured'], 'reachability_checked': False, 'readiness_method': 'artex.probe',
                    'worker_inference': status['worker_inference'],
                    'report_delivery': {'automatic': True, 'destination': 'originating_chat',
                                        'terminal_states': ['done', 'failed'], 'local_download': True},
                    'features': ['planner and workers', 'scanner and custom tools', 'MCP', 'skills', 'asset graph',
                                 'exploration graph', 'traffic evidence', 'findings', 'retests', 'coverage', 'reports'],
                    'tool_access': 'Discover exact schemas with testing.tools; request tools through testing.delegate. Inspect activity for execution receipts.'}}

    def guide(self, offset=0, limit=100):
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 150:
            raise ValueError('Use a nonnegative guide offset and limit from 1 to 150.')
        lines = (Path(__file__).parent / 'resources' / 'artex-hinoki.md').read_text().splitlines()
        end = offset + limit
        return {'text': '\n'.join(lines[offset:end]), 'total_lines': len(lines),
                'next_offset': end if end < len(lines) else None}

    def tools(self, query='', offset=0, limit=20):
        if not isinstance(query, str) or len(query) > 200 or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError('Use a short tool query, nonnegative offset and a limit from 1 to 50.')
        origin = self.app.artex.config()['origin']
        with self._lock:
            if not self._catalog or self._catalog[0] != origin or time.monotonic() - self._catalog[1] > 60:
                catalog = rows(self.app.artex._request('GET', '/api/tools'), 'tools')
                self._catalog = (origin, time.monotonic(), [
                    {k: item.get(k) for k in ('key', 'description', 'schema', 'agents', 'enabled', 'kind', 'deferred')}
                    for item in catalog if item.get('enabled')])
            catalog = self._catalog[2]
        matches = [item for item in catalog if query.lower() in (str(item['key']) + ' ' + str(item['description'])).lower()]
        return redact({'items': matches[offset:offset + limit], 'total': len(matches),
                       'next_offset': offset + limit if offset + limit < len(matches) else None})

    def extend(self, project_id, task_id, goal, request_id, target_url=None):
        """Attach advanced execution once; local results survive a service outage."""
        receipt_id = 'testing_request_' + str(request_id)
        fingerprint = hashlib.sha256(json.dumps([project_id, task_id, goal, target_url]).encode()).hexdigest()
        with self._lock:
            existing = self.store.get('testing_request', receipt_id)
            if existing:
                if existing['fingerprint'] != fingerprint:
                    raise ValueError('This assessment request ID belongs to another task.')
                return existing
            receipt = self.store.put('testing_request', {'id': receipt_id, 'project_id': project_id,
                'native_task_id': task_id, 'fingerprint': fingerprint, 'advanced': None, 'advanced_error': ''})
            if self.app.artex.status()['configured']:
                try:
                    link = self.app.artex.launch(project_id, goal=goal,
                        request_id='combined_' + hashlib.sha256(request_id.encode()).hexdigest()[:40], target_url=target_url)
                    receipt['advanced'] = link
                except ValueError as exc:
                    receipt['advanced_error'] = str(exc)
            return self.store.put('testing_request', receipt, id=receipt_id)

    def start(self, project_id, goal, request_id, url=None):
        if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,64}', request_id):
            raise ValueError('Use a unique assessment request ID (8–64 letters, digits, _ or -).')
        project = self.app.artex._project(project_id)
        with self._lock:
            prior = self.store.get('testing_start', 'testing_start_' + request_id)
            request = {'project_id': project_id, 'goal': goal, 'url': url}
            if prior:
                if prior['request'] != request:
                    raise ValueError('This assessment request ID belongs to another request.')
                return prior['result']
            if self.store.setting('emergency_stop', False):
                raise ValueError('Tasks are stopped. Resume tasks before testing.')
            if not isinstance(goal, str) or not goal.strip() or len(goal) > 12000:
                raise ValueError('Describe the website assessment goal.')
            from .policy import validate_scope
            if not url and len(project['scope']) != 1:
                raise ValueError('Include one website URL when the project has multiple scope URLs.')
            target = url or project['scope'][0]
            validate_scope(project, target, resolve=False)
            native = self.app.website_audit.start(project_id=project_id, approved=True,
                seed_url=target, discover_endpoints=True, check_cors=True, max_pages=60, max_requests=120, max_depth=4)
            result = self.extend(project_id, native['id'], goal, request_id, target_url=target)
            self.store.put('testing_start', {'id': 'testing_start_' + request_id, 'project_id': project_id,
                                            'request': request, 'result': result})
            return result

    def delegate(self, link_id, tool, arguments=None):
        self.store.require_desktop_owner()
        link = self.app.artex._link(link_id)
        if self.store.setting('emergency_stop', False):
            raise ValueError('Tasks are stopped. Resume tasks before requesting testing tools.')
        if not isinstance(arguments or {}, dict):
            raise TypeError('Tool arguments must be a JSON object.')
        catalog = self.tools(query=tool, limit=50)
        entry = next((item for item in catalog['items'] if item['key'] == tool), None)
        if not entry:
            raise ValueError('Choose an enabled tool key from the live testing tool catalog.')
        message = ('Use the requested tool for the current task only, within its scope, bindings and approvals. '
                   'Validate arguments against the tool schema. Record the actual tool receipt and evidence.\n' +
                   json.dumps({'tool': tool, 'arguments': arguments or {}}, ensure_ascii=False))
        if len(message) > 16000:
            raise ValueError('Testing tool request is too large.')
        self.app.artex._request('POST', '/api/chat', params={'task': identifier(link['task_id'])}, data={'message': message})
        return {'accepted': True, 'executed': False, 'link_id': link_id, 'task_id': link['task_id'],
                'detail': 'Tool request sent to the assessment agent. Read activity for its execution result.'}

    def status(self, project_id, request_id):
        receipt = self.store.get('testing_request', 'testing_request_' + str(request_id))
        if not receipt or receipt['project_id'] != project_id:
            raise ValueError('Unknown assessment for this project.')
        native = self.app.tasks.dispatch('tasks.get', {'id': receipt['native_task_id']})
        advanced = None
        error = receipt.get('advanced_error', '')
        stale = False
        if receipt.get('advanced'):
            link_id = receipt['advanced']['id']
            try:
                advanced = self.app.artex.task(link_id, project_id)
            except ValueError as exc:
                cached = self.store.get('artex_task', link_id)
                if cached and cached.get('project_id') == project_id:
                    advanced = {'link': cached, 'task': None}
                stale = True
                error = redact_text(str(exc))
        return {'native': native, 'advanced': advanced, 'advanced_error': error,
                'advanced_stale': stale, 'checked_at': now()}

    def dispatch(self, method, params):
        commands = {'testing.capabilities': self.capabilities, 'testing.tools': self.tools,
                    'testing.start': self.start, 'testing.status': self.status,
                    'testing.delegate': self.delegate, 'testing.guide': self.guide}
        aliases = {'testing.tasks': 'artex.tasks', 'testing.task': 'artex.task',
                   'testing.control': 'artex.control', 'testing.resource': 'artex.resource',
                   'testing.finding': 'artex.finding', 'testing.import_finding': 'artex.import_finding',
                   'testing.export': 'artex.export', 'testing.profiles': 'artex.profiles',
                   'testing.attach': 'artex.attach', 'testing.pending': 'artex.pending',
                   'testing.decide': 'artex.decide', 'testing.traffic': 'artex.traffic',
                   'testing.exchange': 'artex.exchange', 'testing.api': 'artex.api'}
        if method in aliases:
            return self.app.artex.dispatch(aliases[method], params)
        if method not in commands:
            raise ValueError('Unknown website testing action.')
        return commands[method](**params)
