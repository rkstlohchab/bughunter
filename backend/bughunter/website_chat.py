"""Start a native GET scan from an explicit user command with visible defaults."""
import re
from urllib.parse import urlsplit

from .policy import canonical_url, scope_hash, validate_scope


def start_chat_scan(chat, params):
    store = chat.store
    store.require_desktop_owner()
    if store.setting('emergency_stop', False):
        raise ValueError('Tasks are stopped. Resume tasks before scanning.')
    message = params.get('message', '')
    if not isinstance(message, str) or len(message) > 12000:
        raise ValueError('Enter /scan followed by one website URL.')
    urls = re.findall(r'https?://[^\s<>]+', message)
    if len(urls) != 1 or not re.match(r'^(?:/scan\s+|(?:please\s+)?(?:crawl|scan|discover)\b)', message, re.IGNORECASE):
        raise ValueError('Enter /scan followed by one website URL.')
    target = canonical_url(urls[0])
    if urlsplit(target).query or urlsplit(urls[0]).fragment:
        raise ValueError('Use a website URL without a query or fragment.')
    request_id = params.get('request_id')
    if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,80}', request_id):
        raise ValueError('A unique scan request ID is required.')
    session_id = params.get('id')
    session = store.get('chat', session_id) if session_id else None
    if session_id and not session:
        raise ValueError('Chat not found.')
    project_id = params.get('project_id') or (session or {}).get('project_id')
    if session and project_id != session.get('project_id'):
        raise ValueError('This conversation belongs to another project.')
    if session and (session.get('harness_id') or session.get('mapping_id') or any(m.get('pending') for m in session.get('messages', []))):
        raise ValueError('Start this scan in a regular chat without another pending task.')
    receipt_id = 'website_request_' + request_id
    receipt = store.get('website_scan_request', receipt_id)
    if receipt:
        if receipt.get('message') != message or receipt.get('conversation_id') != session_id or receipt.get('project_id') != project_id:
            raise ValueError('This scan request ID belongs to another request.')
        saved = store.get('chat', receipt.get('chat_id', ''))
        if saved:
            return saved
        raise ValueError('Check Tasks for this scan before submitting it again.')
    app = chat.tasks.app
    project = app.policy.project(project_id) if project_id else next((p for p in store.list('project') if p.get('scope') == [target] and p.get('authorization')), None)
    if project:
        validate_scope(project, target, resolve=False)
        if any(task.get('project_id') == project['id'] and task.get('kind') == 'website_audit'
               and task.get('status') in {'starting', 'running', 'cancelling'} for task in store.list('work_task')):
            raise ValueError('A website scan is already running in this project. Follow it in Tasks or stop it before starting another.')
    else:
        project = app.policy.save_project({'name': urlsplit(target).hostname + ' — website scan', 'scope': [target],
            'authorization': 'Bounded GET scan requested directly in Chat: ' + message,
            'allow_private': urlsplit(target).hostname in {'localhost', '127.0.0.1', '::1', 'host.docker.internal'}})
    path = urlsplit(target).path.rstrip('/') or '/'
    rules = list(project.get('read_only_paths') or [])
    for rule in (path, path.rstrip('/') + '/*'):
        if rule not in rules:
            rules.append(rule)
    if rules != project.get('read_only_paths'):
        project = app.policy.save_project({**project, 'read_only_paths': rules})
    store.event('website.scan_requested', {'project_id': project['id'], 'source': 'direct_chat', 'url': target,
        'max_urls': 60, 'max_requests': 120, 'methods': ['GET']})
    # Preserve the conversation's library/project location while the task uses its scan project.
    if session and not project_id:
        store.put('chat', {**session, 'project_id': project['id']}, id=session_id)
    try:
        saved = chat.task_start({**params, 'project_id': project['id'], 'id': session_id,
            'approved': True, 'expected_scope': scope_hash(project), 'seed_url': target,
            'discover_endpoints': True, 'check_cors': True, 'max_pages': 60, 'max_requests': 120, 'max_depth': 4, 'render_public': False})
    finally:
        if session_id and not project_id:
            latest = store.get('chat', session_id)
            if latest:
                store.put('chat', {**latest, 'project_id': None}, id=session_id)
    if not project_id:
        saved = store.put('chat', {**saved, 'project_id': None}, id=saved['id'])
    store.put('website_scan_request', {'id': receipt_id, 'message': message, 'project_id': project_id,
        'conversation_id': session_id, 'scan_project_id': project['id'], 'chat_id': saved['id'], 'task_id': saved['task_id']}, id=receipt_id)
    return saved
