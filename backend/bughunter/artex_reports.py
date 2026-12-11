"""Durable delivery of native and ARTEX reports to their originating conversations."""
from __future__ import annotations

import hashlib
import json
import threading
import time

from .security import redact_text
from .store import now

TERMINAL = {'done', 'failed'}
INLINE_REPORT_CHARS = 60000
POLL_SECONDS = 5


class ArtexReportDelivery:
    def __init__(self, app):
        self.app, self.store = app, app.store
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._poll_lock = threading.Lock()
        self._thread = None

    def track(self, link_id, *, chat_id=None, run_id=None):
        if bool(chat_id) == bool(run_id):
            raise ValueError('Choose one originating chat or run for report delivery.')
        link = self.app.artex._link(link_id)
        if chat_id:
            chat = self.store.get('chat', chat_id)
            if not chat or chat.get('project_id') not in (None, link['project_id']):
                raise ValueError('This assessment belongs to another conversation project.')
        else:
            run = self.store.get('run', run_id)
            if not run or run.get('project_id') != link['project_id']:
                raise ValueError('This assessment belongs to another run project.')
        key = json.dumps([chat_id, run_id, link_id])
        row = self.store.put('artex_report_delivery', {
            'project_id': link['project_id'], 'origin': link['origin'], 'link_id': link_id,
            'chat_id': chat_id, 'run_id': run_id, 'status': 'pending',
            'attempts': 0, 'next_attempt_at': 0, 'last_error': '',
        }, id='artex_delivery_' + hashlib.sha256(key.encode()).hexdigest()[:40], create_only=True)
        self._wake.set()
        return row

    def track_native(self, flow_id, *, chat_id=None, run_id=None):
        flow = self.app.pentest._flow(flow_id)
        if not flow.get('run_id'):
            return None
        if bool(chat_id) == bool(run_id):
            raise ValueError('Choose one originating chat or run for report delivery.')
        if chat_id:
            chat = self.store.get('chat', chat_id)
            if not chat or chat.get('project_id') not in (None, flow['project_id']):
                raise ValueError('This native assessment belongs to another conversation project.')
        elif run_id != flow['run_id'] or not self.store.get(flow.get('run_kind', 'run'), run_id):
            raise ValueError('This native assessment belongs to another run.')
        key = json.dumps(['native', chat_id, run_id, flow_id, flow['run_id'], flow.get('attempt', 1)])
        row = self.store.put('artex_report_delivery', {
            'engine': 'native', 'project_id': flow['project_id'], 'origin': 'native', 'link_id': flow_id,
            'execution_id': flow['run_id'], 'attempt': flow.get('attempt', 1),
            'chat_id': chat_id, 'run_id': run_id, 'status': 'pending',
            'attempts': 0, 'next_attempt_at': 0, 'last_error': '',
        }, id='artex_delivery_' + hashlib.sha256(key.encode()).hexdigest()[:40], create_only=True)
        self._wake.set()
        return row

    def register_chat(self, chat):
        native = {message['pentest_flow']['id'] for message in chat.get('messages', [])
                  if isinstance(message.get('pentest_flow'), dict) and message['pentest_flow'].get('id')}
        for flow_id in native:
            try:
                self.track_native(flow_id, chat_id=chat['id'])
            except ValueError:
                continue
        links = {message['artex_task']['id'] for message in chat.get('messages', [])
                 if isinstance(message.get('artex_task'), dict) and message['artex_task'].get('id')}
        for link_id in links:
            # An old/offline instance stays linked, but is never queried through
            # the credentials for the currently configured instance.
            link = self.store.get('artex_task', link_id)
            if link and chat.get('project_id') in (None, link.get('project_id')):
                try:
                    self.track(link_id, chat_id=chat['id'])
                except ValueError:
                    continue

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name='artex-report-delivery', daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=1)

    def _loop(self):
        # Reconstruct links from older conversations, then resume only report
        # retrieval. Assessment execution is never resumed or submitted here.
        for chat in self.store.list('chat'):
            if self._stop.is_set():
                return
            self.register_chat(chat)
        while not self._stop.is_set():
            self._wake.clear()
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001 - retry the worker after transient local failures.
                self.store.event('artex.report_delivery_error', {'error': redact_text(str(exc))[:300]})
            self._wake.wait(POLL_SECONDS)

    def _update(self, row_id, **changes):
        with self.store.connection(immediate=True) as db:
            record = db.execute("SELECT data FROM entities WHERE kind='artex_report_delivery' AND id=?", (row_id,)).fetchone()
            if not record:
                return
            row = json.loads(record[0])
            if row['status'] != 'pending':
                return
            row.update(changes, updated_at=now())
            db.execute('UPDATE entities SET data=?,updated_at=? WHERE id=?', (json.dumps(row), row['updated_at'], row_id))

    def _resolve_run(self, row):
        chats = [chat for chat in self.store.list('chat') if chat.get('project_id') == row['project_id']
                 and (chat.get('run_id') == row['run_id'] or any(
                     message.get('run_id') == row['run_id'] for message in chat.get('messages', [])))]
        if len(chats) == 1:
            tracker = self.track_native if row.get('engine') == 'native' else self.track
            tracker(row['link_id'], chat_id=chats[0]['id'])
            self._update(row['id'], status='linked')

    def tick(self, *, force=False):
        if self._stop.is_set() or not self._poll_lock.acquire(blocking=False):
            return
        try:
            pending = [row for row in self.store.list('artex_report_delivery') if row['status'] == 'pending'
                       and (force or row.get('next_attempt_at', 0) <= time.time())]
            for row in sorted(pending, key=lambda item: item.get('next_attempt_at', 0))[:8]:
                if self._stop.is_set():
                    return
                try:
                    if not row.get('chat_id'):
                        self._resolve_run(row)
                        continue
                    if not self.store.get('chat', row['chat_id']):
                        self._update(row['id'], status='orphaned')
                        continue
                    if row.get('engine') == 'native':
                        flow = self.app.pentest._flow(row['link_id'])
                        if flow.get('run_id') != row['execution_id'] or flow.get('attempt', 1) != row['attempt']:
                            self._update(row['id'], status='superseded')
                            continue
                        snapshot = self.app.pentest.status(flow['id'])
                        if snapshot['status'] not in {'completed', 'failed', 'cancelled', 'limited', 'incomplete', 'interrupted'}:
                            self._update(row['id'], next_attempt_at=time.time() + POLL_SECONDS)
                            continue
                        link = {**flow, 'task_id': flow['id'], 'status': snapshot['status'], 'origin': 'native'}
                        if not self._stop.is_set():
                            self._deliver(row, link, self.app.pentest.export(flow['id']))
                        continue
                    snapshot = self.app.artex.task(row['link_id'], row['project_id'])
                    if snapshot['link']['origin'] != row['origin']:
                        raise ValueError('The original ARTEX instance is required to retrieve this report.')
                    if snapshot['link']['status'] not in TERMINAL:
                        self._update(row['id'], next_attempt_at=time.time() + POLL_SECONDS, last_error='', attempts=0)
                        continue
                    report = self.app.artex.export(row['link_id'])
                    if not isinstance(report.get('content'), str) or not report['content'].strip():
                        raise ValueError('ARTEX has not returned a finished report yet.')
                    # The task may have been resumed while the report was fetched.
                    final = self.app.artex.task(row['link_id'], row['project_id'])['link']
                    if final['status'] not in TERMINAL:
                        self._update(row['id'], next_attempt_at=time.time() + POLL_SECONDS)
                        continue
                    if not self._stop.is_set():
                        self._deliver(row, final, report)
                except (ValueError, OSError) as exc:
                    attempts = row.get('attempts', 0) + 1
                    self._update(row['id'], attempts=attempts,
                                 next_attempt_at=time.time() + min(300, POLL_SECONDS * 2 ** min(attempts - 1, 6)),
                                 last_error=redact_text(str(exc))[:400])
        finally:
            self._poll_lock.release()

    def _deliver(self, row, link, report):
        stamp = now()
        report = {'filename': report['filename'], 'content': redact_text(report['content'])}
        native = row.get('engine') == 'native'
        key = [row['chat_id'], row['link_id']]
        if native: key += [row['execution_id'], row['attempt']]
        message_id = 'artex_report_' + hashlib.sha256(json.dumps(key).encode()).hexdigest()[:40]
        truncated = len(report['content']) > INLINE_REPORT_CHARS
        heading = ('completed' if link['status'] in {'done', 'completed'} else link['status'] + ' — partial report')
        label = 'Native assessment ' if native else 'Assessment #'
        content = f"## {label}{link['task_id']} {heading}\n\n" + report['content'][:INLINE_REPORT_CHARS]
        if truncated:
            content += '\n\n_Chat preview shortened. Download the full saved report below._'
        message = {'id': message_id, 'role': 'assistant', 'source': 'pentest_report' if native else 'artex_report', 'content': content,
                   'artex_report': {'delivery_id': row['id'], 'link_id': row['link_id'],
                                    'task_id': link['task_id'], 'status': link['status'],
                                    'delivered_at': stamp, 'truncated': truncated}}
        # Append the message and its receipt in one transaction. Re-read both
        # records after network I/O so deletion/concurrent replies cannot be lost.
        with self.store.connection(immediate=True) as db:
            receipt = db.execute("SELECT data FROM entities WHERE kind='artex_report_delivery' AND id=?", (row['id'],)).fetchone()
            record = db.execute("SELECT data FROM entities WHERE kind='chat' AND id=?", (row['chat_id'],)).fetchone()
            current_link = db.execute('SELECT data FROM entities WHERE kind=? AND id=?',
                                      ('pentest_flow' if native else 'artex_task', row['link_id'])).fetchone()
            if not receipt or json.loads(receipt[0])['status'] != 'pending' or not record or not current_link:
                return
            chat, saved_link = json.loads(record[0]), json.loads(current_link[0])
            binding_changed = ((saved_link.get('run_id') != row['execution_id'] or saved_link.get('attempt', 1) != row['attempt'])
                               if native else saved_link['origin'] != row['origin'])
            allowed = {'completed', 'failed', 'cancelled', 'limited', 'incomplete', 'interrupted'} if native else TERMINAL
            if (chat.get('project_id') not in (None, row['project_id']) or binding_changed
                    or saved_link['project_id'] != row['project_id'] or saved_link.get('status') not in allowed
                    or db.execute('SELECT 1 FROM settings WHERE key=?', ('deleted_project:' + row['project_id'],)).fetchone()):
                return
            if not any(entry.get('id') == message_id for entry in chat.get('messages', [])):
                chat['messages'] = [*chat.get('messages', []), message]
                chat['updated_at'] = stamp
                db.execute('UPDATE entities SET data=?,updated_at=? WHERE id=?', (json.dumps(chat), stamp, row['chat_id']))
            delivered = {**json.loads(receipt[0]), 'status': 'delivered', 'report': report,
                         'delivered_at': stamp, 'updated_at': stamp, 'last_error': ''}
            db.execute('UPDATE entities SET data=?,updated_at=? WHERE id=?', (json.dumps(delivered), stamp, row['id']))

    def refresh(self, chat_id):
        chat = self.store.get('chat', chat_id)
        if not chat:
            raise ValueError('Chat not found.')
        self.register_chat(chat)
        deliveries = self.store.list('artex_report_delivery', chat_id=chat_id)
        return {'messages': [message for message in chat.get('messages', []) if message.get('source') in {'artex_report', 'pentest_report'}],
                'pending': any(row['status'] == 'pending' for row in deliveries),
                'errors': [row['last_error'] for row in deliveries if row['status'] == 'pending' and row.get('last_error')]}

    def export(self, chat_id, delivery_id):
        row = self.store.get('artex_report_delivery', delivery_id)
        chat = self.store.get('chat', chat_id)
        if (not chat or not row or row.get('chat_id') != chat_id or row['status'] != 'delivered'
                or chat.get('project_id') not in (None, row['project_id'])):
            raise ValueError('This saved report is unavailable in the conversation.')
        return row['report']
