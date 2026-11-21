"""Exercise chat -> project -> HTTP flow API using a local contract server."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from bughunter.app import Application


@pytest.fixture
def lab(tmp_path, monkeypatch):
    state = SimpleNamespace(calls=[], status='created', malformed=False, fail_stop=False, callback=None)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, method):
            payload = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}')
            state.calls.append((method, self.path, payload, self.headers.get('Authorization')))
            if method == 'POST' and state.callback:
                state.callback()
            failed = method == 'PUT' and state.fail_stop
            if method == 'PUT' and not failed:
                state.status = 'finished'
            body = {'data': {'id': 42, 'title': 'Local contract flow', 'status': state.status}}
            if state.malformed:
                body = {'data': {'error': 'invalid contract fixture'}}
            encoded = json.dumps(body).encode()
            self.send_response(500 if failed else 201 if method == 'POST' else 200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_POST(self):
            self.respond('POST')

        def do_GET(self):
            self.respond('GET')

        def do_PUT(self):
            self.respond('PUT')

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv('PENTAGI_API_URL', f'http://127.0.0.1:{server.server_port}')
    monkeypatch.setenv('PENTAGI_API_TOKEN', 'local-contract-token')
    monkeypatch.setenv('PENTAGI_MODEL_PROVIDER', 'local-contract-provider')
    app = Application(tmp_path, primary=False)
    yield app, state
    app.shutdown()
    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def scan(app, message='http://host.docker.internal:9000/shop', request_id='scan_request_001', **params):
    return app.dispatch('chat.pentagi_scan', {'message': message, 'request_id': request_id, **params})


def test_url_sets_up_project_launches_once_and_persists_controls(lab):
    app, api = lab
    session = scan(app)
    project = app.store.list('project')[0]
    launch = session['messages'][-1]['pentagi_launch']
    assert session['project_id'] is None  # Keep the conversation in its existing scope.
    assert project['scope'] == ['http://host.docker.internal:9000/shop']
    assert project['allow_private'] is True
    assert launch['project_id'] == project['id'] and launch['flow_id'] == '42'
    assert api.calls[0][0:2] == ('POST', '/api/v1/flows/')
    assert api.calls[0][2]['provider'] == 'local-contract-provider'
    assert 'http://host.docker.internal:9000/shop' in api.calls[0][2]['input']
    assert api.calls[0][3] == 'Bearer local-contract-token'
    assert not app.store.list('run')
    assert scan(app)['id'] == session['id']
    assert len(api.calls) == 1
    repeated = scan(app, request_id='scan_request_002', id=session['id'])
    assert repeated['messages'][-1]['pentagi_launch']['id'] == launch['id']
    assert len(api.calls) == 1
    api.status = 'running'
    status = scan(app, message='/pentagi status', id=session['id'])
    assert status['messages'][-1]['pentagi_launch']['status'] == 'running'
    stopped = scan(app, message='/pentagi stop', id=session['id'])
    assert stopped['messages'][-1]['pentagi_launch']['status'] == 'finished'
    assert api.calls[-1][0:3] == ('PUT', '/api/v1/flows/42', {'action': 'stop'})
    restored = app.dispatch('chat.get', {'id': session['id']})
    assert all(m['pentagi_launch']['status'] == 'finished' for m in restored['messages'] if m.get('pentagi_launch'))


@pytest.mark.parametrize('target', ['https://preview.example.test/shop', 'http://192.168.1.2/'])
def test_deployed_url_creates_project_and_is_forwarded_to_local_contract_engine(lab, target):
    app, api = lab
    session = scan(app, message=f'Scan {target} with PentAGI')
    launch = session['messages'][-1]['pentagi_launch']
    project = app.store.get('project', launch['project_id'])
    assert project['scope'] == [target]
    assert project['allow_private'] is False
    assert launch['targets'] == [target]
    assert api.calls[0][0:2] == ('POST', '/api/v1/flows/')
    assert target in api.calls[0][2]['input']
    assert 'LOCAL TARGETS' not in api.calls[0][2]['input']
    # Only the local contract API receives HTTP traffic; no target is contacted.
    assert len(api.calls) == 1


@pytest.mark.parametrize('message', [
    'http://localhost:99999/', 'ftp://preview.example.test/',
    'http://user:password@localhost/', 'http://localhost/?token=secret',
    'Scan http://localhost/ and http://127.0.0.1/ with PentAGI',
    'Explain how PentAGI scans http://localhost/',
])
def test_invalid_request_does_not_create_project_or_call_engine(lab, message):
    app, api = lab
    with pytest.raises(ValueError):
        scan(app, message)
    assert not app.store.list('project')
    assert not app.store.list('chat')
    assert api.calls == []


def test_missing_configuration_and_stop_latch_prevent_setup(lab, monkeypatch):
    app, api = lab
    monkeypatch.delenv('PENTAGI_MODEL_PROVIDER')
    with pytest.raises(ValueError, match='PENTAGI_MODEL_PROVIDER'):
        scan(app)
    app.store.set_setting('emergency_stop', True)
    with pytest.raises(ValueError, match='Tasks are stopped'):
        scan(app)
    assert not app.store.list('project') and not api.calls


@pytest.mark.parametrize('origin', ['http://localhost:9000', 'https://preview.example.test'])
def test_selected_project_keeps_scope_and_exclusions_and_narrows_scan(lab, origin):
    app, api = lab
    project = app.policy.save_project({'name': 'fixture', 'scope': [origin + '/app'],
        'authorization': 'contract test', 'exclusions': [origin + '/app/admin']})
    for target in [origin + '/other', origin + '/app/admin']:
        with pytest.raises(ValueError, match='scope|excluded'):
            scan(app, target, project_id=project['id'])
    session = scan(app, f'Scan {origin}/app/shop with PentAGI', project_id=project['id'])
    assert session['project_id'] == project['id']
    assert session['messages'][-1]['pentagi_launch']['targets'] == [origin + '/app/shop']
    assert app.store.get('project', project['id'])['scope'] == project['scope']
    assert len(api.calls) == 1


def test_unconfirmed_response_is_saved_and_never_retried_automatically(lab):
    app, api = lab
    api.malformed = True
    session = scan(app)
    assert 'invalid flow' in session['messages'][-1]['content']
    assert not session['messages'][-1].get('pentagi_launch')
    assert scan(app)['id'] == session['id']
    with pytest.raises(ValueError, match='unconfirmed'):
        scan(app, request_id='scan_request_other')
    assert len(api.calls) == 1
    api.malformed = False
    retried = scan(app, message='/pentagi retry http://host.docker.internal:9000/shop', request_id='explicit_retry_001', id=session['id'])
    assert retried['messages'][-1]['pentagi_launch']['flow_id'] == '42'
    assert len(api.calls) == 2


def test_stop_all_cancels_accepted_flow(lab):
    app, api = lab
    session = scan(app)
    result = app.dispatch('system.stop', {})
    assert result['stopped'] is True
    launch = session['messages'][-1]['pentagi_launch']
    assert app.pentagi.launches(launch['project_id'])[0]['status'] == 'finished'
    assert api.calls[-1][0] == 'PUT'


def test_stop_during_submission_cancels_flow_when_response_arrives(lab):
    app, api = lab
    api.callback = app.stop_all
    session = scan(app)
    assert session['messages'][-1]['pentagi_launch']['status'] == 'finished'
    assert [call[0] for call in api.calls] == ['POST', 'PUT']


def test_failed_cancellation_preserves_the_accepted_flow_controls(lab):
    app, api = lab
    api.callback, api.fail_stop = app.stop_all, True
    session = scan(app)
    launch = session['messages'][-1]['pentagi_launch']
    assert launch['flow_id'] == '42' and launch['status'] == 'created'
    assert 'stop failed' in launch['last_error']
    api.fail_stop = False
    stopped = app.dispatch('chat.pentagi_stop', {'id': session['id'], 'launch_id': launch['id']})
    assert stopped['status'] == 'finished' and stopped['last_error'] is None


def test_controls_cannot_select_another_conversations_flow(lab):
    app, api = lab
    session = scan(app)
    other = app.store.put('chat', {'messages': [], 'project_id': None}, id='chat_other')
    launch_id = session['messages'][-1]['pentagi_launch']['id']
    with pytest.raises(ValueError, match='does not belong'):
        app.dispatch('chat.pentagi_stop', {'id': other['id'], 'launch_id': launch_id})
    assert len(api.calls) == 1


def test_deleting_chat_stops_its_external_flow(lab):
    app, api = lab
    session = scan(app)
    assert app.dispatch('chat.delete', {'id': session['id']})['deleted'] is True
    assert api.calls[-1][0] == 'PUT'
    assert app.store.list('pentagi_launch')[0]['status'] == 'finished'
