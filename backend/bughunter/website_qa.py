"""Routine website QA and its provider-independent capability descriptions."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from .policy import scope_hash, validate_scope
from .security import redact_text
from .store import now

CHECKS = {
    'page_response': 'HTTP status for the requested page and its observed links',
    'static_accessibility': 'Document language and image alt attributes in captured HTML',
    'json_response': 'Valid JSON syntax on responses declared as JSON',
    'public_browser': 'Render the requested page in a fresh Chromium session',
}


def runtime_snapshot(root):
    system = platform.system()
    available = None
    try:
        if system == 'Darwin':
            raw = subprocess.check_output(['/usr/bin/vm_stat'], text=True, timeout=1)
            page_size = int(re.search(r'page size of (\d+)', raw)[1])
            pages = re.findall(r'^Pages (?:free|inactive|speculative):\s+(\d+)', raw, re.MULTILINE)
            if pages:
                available = sum(map(int, pages)) * page_size
        elif system == 'Linux':
            data = Path('/proc/meminfo').read_text()
            available = int(re.search(r'^MemAvailable:\s+(\d+)', data, re.MULTILINE)[1]) * 1024
    except (OSError, TypeError, ValueError, subprocess.SubprocessError):
        pass
    return {'observed_at': now(), 'os': system, 'architecture': platform.machine(),
            'logical_cpus': os.cpu_count(), 'free_disk_bytes': shutil.disk_usage(root).free,
            'estimated_available_ram_bytes': available}


def response_results(page, response):
    status = page['status']
    yield ('page_response', 'passed' if 200 <= status < 300 else 'skipped' if 300 <= status < 400 else 'failed',
           f'HTTP {status}' + (' (redirect left for review)' if 300 <= status < 400 else ''))
    if not 200 <= status < 300:
        return
    content_type = page['content_type'].split(';', 1)[0]
    if content_type == 'text/html':
        notes = page.get('accessibility')
        if notes is None or page.get('truncated'):
            yield 'static_accessibility', 'skipped', 'The captured HTML is incomplete.'
        else:
            yield ('static_accessibility', 'failed' if notes else 'passed',
                   ', '.join(notes) if notes else 'Document language and image alt attributes present where checked.')
    if content_type == 'application/json' or content_type.endswith('+json'):
        if page.get('truncated'):
            yield 'json_response', 'skipped', 'The captured JSON is incomplete.'
        else:
            try:
                json.loads(response.get('body') or '')
            except (ValueError, TypeError, RecursionError):
                yield 'json_response', 'failed', 'Response declares JSON but could not be parsed.'
            else:
                yield 'json_response', 'passed', 'Response contains valid JSON.'


def start_chat_qa(chat, params, session, project_id, target, message, request_id, *, intent):
    store, app = chat.store, chat.tasks.app
    from .chat import _task_ids

    session_id = params.get('id')
    fingerprint = hashlib.sha256(json.dumps([session_id, project_id, target, message]).encode()).hexdigest()
    receipt_id = 'website_qa_request_' + request_id
    receipt = store.put('website_qa_request', {
        'project_id': project_id or 'project_qa_' + request_id, 'fingerprint': fingerprint,
        'chat_id': session_id or 'chat_qa_' + request_id,
        'task_id': 'work_task_qa_' + request_id,
        'scope_project_id': project_id or 'project_qa_' + request_id,
        'stop_generation': store.setting('stop_generation', 0),
    }, id=receipt_id, create_only=True)
    if receipt['fingerprint'] != fingerprint:
        raise ValueError('This website QA request ID belongs to another request.')
    task_id = receipt['task_id']
    saved = store.get('chat', receipt['chat_id'])
    if saved and task_id in _task_ids(saved):
        return saved
    task = store.get('work_task', task_id)
    if not task:
        if receipt['stop_generation'] != store.setting('stop_generation', 0):
            raise ValueError('This request was interrupted. Submit a new QA request to run it.')
        project = store.get('project', receipt['scope_project_id'])
        part = urlsplit(target)
        if not project:
            if project_id:
                raise ValueError('Project not found.')
            path = part.path.rstrip('/') or '/'
            project = app.policy.save_project({
                'id': receipt['scope_project_id'], 'name': part.hostname + ' — website QA',
                'scope': [target], 'authorization': 'Bounded website QA requested in Chat.',
                'allow_private': part.hostname in {'localhost', '127.0.0.1', '::1'},
                'read_only_paths': [part.path or '/', path.rstrip('/') + '/*'],
                'max_concurrency': 1, 'max_requests': 60,
            })
        validate_scope(project, target, resolve=False)
        browser = bool(re.search(r'\b(?:browser|render|screenshot)\b', intent, re.IGNORECASE))
        task = app.website_audit.start(project['id'], approved=True, seed_url=target, max_pages=30,
                                      render_public=browser, routine_qa=True, task_id=task_id,
                                      expected_scope=scope_hash(project))
    current = saved or session or {}
    return store.put('chat', {**current, 'title': current.get('title') or 'Website QA',
        'project_id': project_id, 'task_id': task_id, 'task_ids': _task_ids(current, task_id),
        'messages': [*current.get('messages', []), {'role': 'user', 'content': redact_text(message)},
                     {'role': 'assistant', 'task_id': task_id, 'source': 'website_qa',
                      'content': 'Website QA started. The app uses read-only GET requests to check the start URL and up to 29 linked public pages. Tools, results, and coverage appear below.'}],
    }, id=receipt['chat_id'])


def linked_to_chat(store, task, chat_id):
    prefix = 'work_task_qa_'
    if not task.get('routine_qa') or not chat_id or not task['id'].startswith(prefix):
        return False
    receipt = store.get('website_qa_request', 'website_qa_request_' + task['id'][len(prefix):])
    return bool(receipt and receipt['chat_id'] == chat_id and receipt['project_id'] == task.get('project_id'))
