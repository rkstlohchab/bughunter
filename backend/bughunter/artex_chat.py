"""Explicit ARTEX commands, independent of model-driven chat routing."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .pentagi_bridge import _local_target
from .policy import canonical_url
from .store import new_id


def parse_request(message: str) -> tuple[str, str | None]:
    if isinstance(message, str) and len(message) <= 12000:
        message = message.strip()
        match = re.fullmatch(r'/artex\s+(history|status|pause|stop|resume)', message, re.IGNORECASE)
        if match:
            return ('pause' if match[1].lower() == 'stop' else match[1].lower()), None
        for pattern in (r'/artex\s+(?:scan\s+)?(?P<url>https?://\S+)',
                        r'(?:please\s+)?(?:scan|audit|test)\s+(?P<url>https?://\S+)\s+(?:with|using)\s+artex[.!]?'):
            match = re.fullmatch(pattern, message, re.IGNORECASE)
            if match:
                if urlsplit(match['url']).query or urlsplit(match['url']).fragment:
                    raise ValueError('Use an ARTEX target URL without query parameters or a fragment.')
                return 'scan', canonical_url(match['url'])
    raise ValueError('Enter /artex scan <URL>, /artex history, /artex status, /artex pause or /artex resume.')


class ArtexChat:
    def __init__(self, app):
        self.app, self.store = app, app.store

    def send(self, params: dict) -> dict:
        action, target = parse_request(params.get('message', ''))
        session_id = params.get('id')
        session = self.store.get('chat', session_id) if isinstance(session_id, str) else None
        if session_id and not session:
            raise ValueError('Chat not found.')
        project_id = params.get('project_id') or (session or {}).get('project_id')
        if session and project_id != session.get('project_id'):
            raise ValueError('This conversation belongs to another project.')
        if session and (session.get('mapping_id') or session.get('harness_id') or any(item.get('pending') for item in session.get('messages', []))):
            raise ValueError('Use a regular chat with no pending reply for ARTEX commands.')
        if project_id and not self.store.get('project', project_id):
            raise ValueError('Select an existing project.')
        bridge = self.app.artex
        message = params['message'].strip()
        answer = {'role': 'assistant', 'content': ''}
        if action == 'scan':
            self.store.require_desktop_owner()
            if self.store.setting('emergency_stop', False):
                raise ValueError('Tasks are stopped. Resume tasks before launching ARTEX.')
            request_id = params.get('request_id')
            if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', request_id):
                raise ValueError('A unique request_id is required for an ARTEX scan.')
            receipt = self.store.get('artex_chat_request', 'artex_chat_' + request_id)
            if receipt:
                if receipt['message'] != message or receipt.get('conversation_id') != session_id or receipt.get('project_id') != project_id:
                    raise ValueError('This ARTEX request_id belongs to another request.')
                saved = self.store.get('chat', receipt['chat_id'])
                if saved:
                    return saved
                raise ValueError('This ARTEX request was already submitted. Inspect ARTEX task history.')
            if not bridge.status()['configured']:
                raise ValueError('Connect ARTEX in the ARTEX workspace before launching a scan.')
            scan_project = self.store.get('project', project_id) if project_id else next((item for item in self.store.list('project') if item.get('scope') == [target] and item.get('authorization')), None)
            if not scan_project:
                scan_project = self.app.policy.save_project({'name': urlsplit(target).hostname + ' — ARTEX',
                    'scope': [target], 'authorization': 'ARTEX scan requested in Chat: ' + message,
                    'allow_private': _local_target(target)})
            link = bridge.launch(scan_project['id'],
                'Map the in-scope application and investigate evidence-backed issues. Report reproducible findings, control comparisons and coverage gaps.',
                request_id, target_url=target)
            inference = link.get('inference') or {}
            worker_model = ('Hinoki (' + inference['model'] + ') is bound to its planner and workers.'
                            if inference.get('provider') == 'hinoki' else 'It uses ARTEX’s configured model profiles.')
            answer.update(content=f"ARTEX accepted task #{link['task_id']} for {target}. {worker_model} Review activity, evidence and approvals in the ARTEX workspace.", artex_task=link)
        elif action == 'history':
            tasks = bridge.tasks(project_id=project_id)
            answer['content'] = ('ARTEX task history:\n\n' + '\n'.join(
                f"- #{item['id']} · {str(item.get('name') or item.get('description') or 'Unnamed task')[:160]} · {item.get('status')}" for item in tasks[:40])) if tasks else 'No ARTEX tasks found for this view.'
        else:
            snapshot = next((item['artex_task'] for item in reversed((session or {}).get('messages', [])) if item.get('artex_task')), None)
            if not snapshot:
                raise ValueError('This chat has no ARTEX task yet. Launch one with /artex scan <URL>.')
            link = bridge.task(snapshot['id'])['link'] if action == 'status' else bridge.control(snapshot['id'], action)
            answer.update(content=f"ARTEX task #{link['task_id']}: {link['status']}.", artex_task=link)
        saved = self.store.put('chat', {**(session or {}), 'project_id': project_id,
            'title': (session or {}).get('title') or message[:64],
            'messages': [*(session or {}).get('messages', []), {'role': 'user', 'content': message}, answer]}, id=session_id or new_id('chat'))
        if action == 'scan':
            self.store.put('artex_chat_request', {'id': 'artex_chat_' + params['request_id'],
                'message': message, 'conversation_id': session_id, 'project_id': project_id, 'chat_id': saved['id']})
        self.app.artex_reports.register_chat(saved)
        return saved
