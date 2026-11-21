"""Direct chat commands for the configured external PentAGI engine."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .pentagi_bridge import ACTIVE_STATUSES, _local_target
from .policy import canonical_url
from .store import new_id

_URL = r'(?P<url>https?://[^\s<>"`]+)'
_SCAN_PATTERNS = [
    _URL,
    r'/pentagi\s+(?:(?:scan|retry)\s+)?' + _URL,
    r'(?:please\s+)?(?:scan|audit|test)\s+(?:my\s+)?(?:website\s+(?:at\s+)?)?' + _URL + r'\s+(?:with|using)\s+(?:external\s+)?pentagi[.!]?',
    r'(?:please\s+)?(?:run|launch|start)\s+(?:an?\s+)?(?:external\s+)?pentagi\s+scan\s+(?:on\s+)?' + _URL,
    r'(?:please\s+)?use\s+(?:external\s+)?pentagi\s+to\s+(?:scan|audit|test)\s+' + _URL,
]


def parse_request(message: str) -> tuple[str, str | None]:
    if not isinstance(message, str) or not message.strip() or len(message) > 12000:
        raise ValueError('Enter a PentAGI scan request with one HTTP(S) URL.')
    message = message.strip()
    if re.fullmatch(r'(?:/pentagi\s+status|(?:show\s+)?pentagi\s+scan\s+status)[.!]?', message, re.IGNORECASE):
        return 'status', None
    if re.fullmatch(r'(?:/pentagi\s+stop|stop\s+(?:the\s+)?pentagi\s+scan)[.!]?', message, re.IGNORECASE):
        return 'stop', None
    for pattern in _SCAN_PATTERNS:
        match = re.fullmatch(pattern, message, re.IGNORECASE)
        if match:
            raw = match['url']
            if urlsplit(raw).query or urlsplit(raw).fragment:
                raise ValueError('Use a scan URL without query parameters or a fragment.')
            target = canonical_url(raw)
            return ('retry' if re.match(r'/pentagi\s+retry\s+', message, re.IGNORECASE) else 'scan'), target
    raise ValueError('Send an HTTP(S) URL, /pentagi scan <URL>, /pentagi status or /pentagi stop.')


class PentagiChat:
    def __init__(self, app):
        self.app, self.store = app, app.store

    def _session(self, params, *, control=False):
        session_id = params.get('id')
        session = self.store.get('chat', session_id) if isinstance(session_id, str) else None
        if session_id and not session:
            raise ValueError('Chat not found.')
        project_id = params.get('project_id') or (session or {}).get('project_id')
        if session and project_id != session.get('project_id'):
            raise ValueError('This conversation belongs to another project.')
        if project_id and not self.store.get('project', project_id):
            raise ValueError('Select an existing project.')
        if not control and session and (session.get('mapping_id') or session.get('harness_id') or any(m.get('pending') for m in session.get('messages', []))):
            raise ValueError('Open a regular chat with no pending reply to launch PentAGI.')
        return session, project_id

    def _save_turn(self, session, project_id, message, content, launch=None):
        answer = {'role': 'assistant', 'content': content}
        if launch:
            answer['pentagi_launch'] = launch
        return self.store.put('chat', {
            **(session or {}), 'project_id': project_id,
            'title': (session or {}).get('title') or message[:64],
            'messages': [*(session or {}).get('messages', []), {'role': 'user', 'content': message}, answer],
        }, id=(session or {}).get('id') or new_id('chat'))

    def send(self, params):
        message = params.get('message', '')
        action, target = parse_request(message)
        session, project_id = self._session(params, control=action not in {'scan', 'retry'})
        bridge = self.app.pentagi
        if action not in {'scan', 'retry'}:
            launch = next((m['pentagi_launch'] for m in reversed((session or {}).get('messages', [])) if m.get('pentagi_launch')), None)
            if not launch:
                raise ValueError('This chat has no PentAGI scan yet.')
            result = self.update({'id': session['id'], 'launch_id': launch['id']}, stop=action == 'stop')
            session = self.store.get('chat', session['id'])
            return self._save_turn(session, project_id, message, f"PentAGI flow {result['flow_id']}: {result['status']}.", result)
        self.store.require_desktop_owner()
        if self.store.setting('emergency_stop', False):
            raise ValueError('Tasks are stopped. Resume tasks before launching a PentAGI scan.')
        request_id = params.get('request_id')
        if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', request_id):
            raise ValueError('A unique request_id is required for a PentAGI chat scan.')
        receipt_id = 'pentagi_request_' + request_id
        receipt = self.store.get('pentagi_chat_request', receipt_id)
        if receipt:
            if receipt['message'] != message or receipt['conversation_id'] != params.get('id') or receipt['project_id'] != project_id:
                raise ValueError('This PentAGI request_id belongs to another request.')
            saved = self.store.get('chat', receipt.get('chat_id', ''))
            if saved:
                return saved
            raise ValueError('This PentAGI submission was interrupted. Check PentAGI flow history before trying another launch.')
        # Validate configuration before creating a project or a launch receipt.
        bridge._connection()
        if project_id:
            scan_project = self.store.get('project', project_id)
        else:
            scan_project = next((p for p in self.store.list('project') if p.get('scope') == [target] and p.get('authorization')), None)
            if scan_project is None:
                scan_project = self.app.policy.save_project({
                    'name': urlsplit(target).hostname + ' — PentAGI scan', 'scope': [target],
                    'authorization': 'Scan requested directly in Chat: ' + message,
                    'allow_private': _local_target(target),
                })
        scan_project_id = scan_project['id']
        bridge.launch_preflight(scan_project_id, target)
        uncertain = [row for row in self.store.list('pentagi_chat_request')
                     if row.get('scan_project_id') == scan_project_id and row.get('target') == target and row.get('status') in {'submitting', 'unconfirmed'}]
        if uncertain and action != 'retry':
            raise ValueError('A previous submission for this URL is unconfirmed. Check PentAGI flow history, then use /pentagi retry <URL> if no flow was created.')
        for row in uncertain:
            self.store.put('pentagi_chat_request', {**row, 'status': 'operator_retry'}, id=row['id'])
        # A repeated request for the same active target returns its existing flow.
        launch = next((row for row in bridge.launches(scan_project_id)
                       if row.get('status') in ACTIVE_STATUSES and row.get('targets') == [target]), None)
        receipt = self.store.put('pentagi_chat_request', {
            'id': receipt_id, 'project_id': project_id, 'scan_project_id': scan_project_id,
            'conversation_id': params.get('id'), 'message': message, 'target': target, 'status': 'submitting',
        })
        try:
            launch = launch or bridge.launch(scan_project_id, approved=True, target_url=target)
        except ValueError as exc:
            saved = self._save_turn(session, project_id, message, str(exc) + ' Check PentAGI flow history before submitting another scan.')
            self.store.put('pentagi_chat_request', {**receipt, 'chat_id': saved['id'], 'status': 'unconfirmed'}, id=receipt_id)
            return saved
        saved = self._save_turn(session, project_id, message,
            f"PentAGI accepted flow {launch['flow_id']} for {target}. Status: {launch['status']}. Results and reports are available in your PentAGI instance.", launch)
        self.store.put('pentagi_chat_request', {**receipt, 'chat_id': saved['id'], 'status': 'accepted', 'launch_id': launch['id']}, id=receipt_id)
        return saved

    def update(self, params, *, stop=False):
        session, _ = self._session(params, control=True)
        launch_id = params.get('launch_id')
        snapshot = next((m['pentagi_launch'] for m in (session or {}).get('messages', [])
                         if m.get('pentagi_launch', {}).get('id') == launch_id), None)
        if snapshot is None:
            raise ValueError('This PentAGI scan does not belong to the conversation.')
        operation = self.app.pentagi.launch_stop if stop else self.app.pentagi.launch_status
        launch = operation(snapshot['project_id'], launch_id)
        self.store.put('chat', {**session, 'messages': [
            {**m, 'pentagi_launch': launch} if m.get('pentagi_launch', {}).get('id') == launch_id else m
            for m in session['messages']
        ]}, id=session['id'])
        return launch
