"""Deterministic loopback model/target for the real ARTEX smoke check.

This stands in for the Hinoki wire protocol, never for its reasoning quality.
Only a fixed public GET against this server can be requested by the fixture.
"""
from __future__ import annotations

import hashlib
import json
import re
import shlex
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

MODEL = 'bughunter-hinoki-protocol-fixture'
KEY = 'fixture-only-not-a-hinoki-credential'
MARKER = 'BUGHUNTER_ARTEX_WORKER_RECEIPT_2026'


@contextmanager
def inference_fixture():
    state = SimpleNamespace(requests=[], target_reads=0, intent_sent=False, errors=[], lock=threading.Lock(),
                            goal_id=None, fact_id=None,
                            digest=hashlib.sha256(json.dumps({'marker': MARKER}).encode()).hexdigest())

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, body):
            content = json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            if self.path != '/fixture':
                return self.reply(404, {'error': 'Unknown fixture URL'})
            with state.lock:
                state.target_reads += 1
            self.reply(200, {'marker': MARKER})

        def do_POST(self):
            if self.path != '/v1/chat/completions':
                return self.reply(404, {'error': 'Unknown fixture API'})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                if self.headers.get('Authorization') != 'Bearer ' + KEY or body.get('model') != MODEL:
                    raise ValueError('ARTEX did not use the bound Hinoki credential and model')
                if body.get('stream'):
                    raise ValueError('The managed profile must use non-streaming completions')
                tools = {item['function']['name'] for item in body.get('tools', [])}
                messages = body.get('messages', [])
                called = {call['function']['name'] for item in messages
                          for call in item.get('tool_calls', [])}
                receipts = json.dumps([item.get('content') for item in messages if item.get('role') == 'tool'])
                tool, args, role = None, None, 'other'
                with state.lock:
                    goal = re.search(r'goal added: (\d+)', receipts)
                    fact = re.search(r'fact recorded: (\d+)', receipts)
                    if goal: state.goal_id = int(goal[1])
                    if fact: state.fact_id = int(fact[1])
                    if 'set_goals' in tools and 'add_intent' not in tools:
                        role = 'goals'
                        if 'set_goals' not in called:
                            tool, args = 'set_goals', {'text': 'Record the SHA256 digest calculated locally for the public loopback fixture response.'}
                    elif 'add_intent' in tools:
                        role = 'planner'
                        if not state.intent_sent:
                            tool, args = 'add_intent', {'summary': 'GET ' + state.target + ' once, calculate its SHA256 digest locally and record the tool output as evidence.'}
                            state.intent_sent = True
                        elif state.goal_id and state.fact_id and 'prove_goal' not in called:
                            tool, args = 'prove_goal', {'goal_id': state.goal_id, 'evidence_id': state.fact_id,
                                'reason': 'The worker calculated the requested digest and its recorded activity supports the observed fact.'}
                    elif 'record_fact' in tools:
                        role = 'worker'
                        if 'Bash' not in called and 'Bash' in tools:
                            calculate = shlex.join([sys.executable, '-c', 'import hashlib,sys;print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())'])
                            tool, args = 'Bash', {'command': 'curl --fail --silent --show-error --max-time 5 ' + state.target + ' | ' + calculate}
                        elif 'record_fact' not in called and state.digest in receipts:
                            tool, args = 'record_fact', {'summary': 'Observed the SHA256 digest calculated by the local worker.',
                                'evidence': state.digest, 'detail': 'Locally calculated digest for public GET ' + state.target,
                                'confidence': 'observed', 'source': 'tool_output'}
                    state.requests.append({'role': role, 'tool': tool, 'model': body['model']})
                    call_id = 'fixture_' + str(len(state.requests))
                message = {'role': 'assistant', 'content': 'Fixture step complete.'}
                if tool:
                    message = {'role': 'assistant', 'content': None, 'tool_calls': [{
                        'id': call_id, 'type': 'function',
                        'function': {'name': tool, 'arguments': json.dumps(args)}}]}
                self.reply(200, {'id': call_id, 'object': 'chat.completion', 'model': MODEL,
                    'choices': [{'index': 0, 'message': message, 'finish_reason': 'tool_calls' if tool else 'stop'}],
                    'usage': {'prompt_tokens': 20, 'completion_tokens': 10, 'total_tokens': 30}})
            except (ValueError, KeyError, TypeError) as exc:
                with state.lock:
                    state.errors.append(str(exc))
                self.reply(400, {'error': {'message': str(exc)}})

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    state.origin = 'http://127.0.0.1:' + str(server.server_port)
    state.target = state.origin + '/fixture'
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
