"""Start a native GET scan from an explicit user command with visible defaults."""
import re
from urllib.parse import urlsplit

from .policy import canonical_url, scope_hash, validate_scope
from .security import redact_text

_BARE_HOST = re.compile(
    r"""(?:^|[\s(<])((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}(?::\d{1,5})?"""
    r"""(?:[/?#][^\s<>]*)?)(?=$|[\s?.!,:;)>"'])""", re.IGNORECASE,
)


def start_chat_scan(chat, params):
    store = chat.store
    store.require_desktop_owner()
    if store.setting('emergency_stop', False):
        raise ValueError('Tasks are stopped. Resume tasks before scanning.')
    message = params.get('message', '')
    if not isinstance(message, str) or len(message) > 12000:
        raise ValueError('Enter /scan followed by one website URL.')
    message = redact_text(message)
    routine_qa = params.get('routine_qa') is True
    urls = re.findall(r'https?://[^\s<>]+', message, re.IGNORECASE)
    intent = re.sub(r'https?://[^\s<>]+', '', message, flags=re.IGNORECASE)
    if routine_qa:
        urls.extend('https://' + host for host in _BARE_HOST.findall(intent))
        intent = _BARE_HOST.sub('', intent)
    if params.get('model_selected') is not True and not re.match(r'^(?:/scan\s+|(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?(?:crawl|scan|discover|test|audit|check|inspect|review)\b)', message, re.IGNORECASE):
        raise ValueError('Describe the website test and include its URL.')
    if not urls:
        selected = store.get('project', params.get('project_id') or '')
        urls = (selected or {}).get('scope', [])
    if len(urls) != 1:
        raise ValueError('Include one website URL, or select a project with one URL in scope.')
    target = canonical_url(urls[0].rstrip('.,;!)'))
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
    if routine_qa and session and session.get('harness_id'):
        previous = store.get('harness_session', session['harness_id']) or {}
        worker = store.get('operator_run', previous.get('run_id', '')) or {}
        if worker.get('status') not in {'running', 'awaiting_approval', 'starting', 'awaiting_user'}:
            # Keep the old harness history and place the website report in a regular chat.
            params = {**params, 'id': None}
            session = None
    if session and (session.get('harness_id') or session.get('mapping_id') or any(m.get('pending') for m in session.get('messages', []))):
        raise ValueError('Start this scan in a regular chat without another pending task.')
    if routine_qa:
        from .website_qa import start_chat_qa
        return start_chat_qa(chat, params, session, project_id, target, message, request_id, intent=intent)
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
        saved = chat.task_start({**params, 'message': message, 'project_id': project['id'], 'id': session_id,
            'approved': True, 'expected_scope': scope_hash(project), 'seed_url': target,
            'discover_endpoints': True, 'check_cors': True, 'active_checks': True, 'run_nuclei': True,
            'max_pages': 60, 'max_requests': 120, 'max_depth': 4, 'render_public': False})
    finally:
        if session_id and not project_id:
            latest = store.get('chat', session_id)
            if latest:
                store.put('chat', {**latest, 'project_id': None}, id=session_id)
    if not project_id:
        saved = store.put('chat', {**saved, 'project_id': None}, id=saved['id'])
    # Share one assessment in Chat. Failure of the advanced service does not
    # discard the native scan or silently switch to a different paid provider.
    assessments = getattr(app, 'assessments', None)
    combined = assessments.extend(project['id'], saved['task_id'], message, request_id, target_url=target) if assessments else {}
    if combined.get('advanced') or combined.get('advanced_error'):
        messages = list(saved.get('messages', []))
        answer = {**messages[-1]}
        if combined.get('advanced'):
            answer['artex_task'] = combined['advanced']
            answer['content'] += '\nThe advanced assessment is also running. Its evidence and progress appear here.'
        else:
            answer['content'] += '\nAdvanced testing could not start: ' + combined['advanced_error'] + ' Native discovery continues.'
        saved = store.put('chat', {**saved, 'messages': [*messages[:-1], answer]}, id=saved['id'])
    store.put('website_scan_request', {'id': receipt_id, 'message': message, 'project_id': project_id,
        'conversation_id': session_id, 'scan_project_id': project['id'], 'chat_id': saved['id'], 'task_id': saved['task_id']}, id=receipt_id)
    if getattr(app, 'artex_reports', None):
        app.artex_reports.register_chat(saved)
    return saved
