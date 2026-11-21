"""Contract-level ARTEX transport, lifecycle, evidence and harness checks.

Response shapes match server/dto.go, server/intercept.go and db/task_scope.go
at the pinned commit. The service and its LLM are not executed by these tests.
"""
import json
from types import SimpleNamespace

import httpx
import pytest
from bughunter.app import Application
from bughunter.artex_bridge import ArtexBridge
from bughunter.model_tools import ModelTools
from bughunter.store import Store


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv('ARTEX_API_URL', 'http://127.0.0.1:8787')
    monkeypatch.setenv('ARTEX_API_TOKEN', 'engine-fixture-token')
    monkeypatch.delenv('ARTEX_CA_BUNDLE', raising=False)
    state = SimpleNamespace(calls=[], status='running', fail=None, callback=None, pending=True,
                            exchange='GET /shop/item HTTP/1.1\r\nHost: shop.example.test\r\n\r\n')

    def handler(request):
        data = json.loads(request.content) if request.content else None
        path = request.url.path
        state.calls.append((request.method, path, dict(request.url.params), data, dict(request.headers)))
        if state.fail:
            if state.fail == 'timeout':
                raise httpx.ReadTimeout('fixture timeout', request=request)
            if state.fail == 'malformed':
                return httpx.Response(200, content=b'not json')
            return httpx.Response(state.fail, json={'error': 'fixture'})
        task = {'id': '42', 'name': 'Assessment', 'description': 'Target test', 'status': state.status,
                'tokens': {'input_tokens': 10, 'output_tokens': 5}, 'goals_total': 2, 'goals_met': 0}
        if path == '/api/auth/status':
            return httpx.Response(200, json={'initialized': True})
        if path == '/api/ready':
            return httpx.Response(200, json={'ready': True})
        if path == '/api/auth/login':
            assert data['username'] == 'ARTEX'
            return httpx.Response(200, json={'token': 'saved-session-token'})
        assert request.headers['authorization'] in {'Bearer engine-fixture-token', 'Bearer saved-session-token'}
        if path == '/api/tasks' and request.method == 'POST':
            if len(data['goal']) < 80 or 'https://' not in data['goal']:
                return httpx.Response(400, json={'error': 'goal must include a concrete target and testable objective'})
            if state.callback:
                state.callback()
            return httpx.Response(201, json=task)
        if path == '/api/tasks':
            return httpx.Response(200, json={'tasks': [task], 'active': '42'})
        if path == '/api/tasks/42':
            return httpx.Response(200, json=task)
        if path == '/api/tasks/42/control':
            state.status = 'paused' if data['action'] == 'pause' else 'running'
            return httpx.Response(200, json={'ok': True, 'paused': state.status == 'paused'})
        if path == '/api/llm/profiles':
            return httpx.Response(200, json={'profiles': [{'id': '7', 'name': 'Main', 'format': 'openai', 'model': 'fixture', 'is_default': True, 'api_key_hint': 'do-not-return'}]})
        if path == '/api/tools':
            return httpx.Response(200, json={'tools': [
                {'key': 'Bash', 'description': 'Run commands', 'schema': {'type': 'object', 'properties': {'command': {'type': 'string'}}}, 'agents': ['worker'], 'enabled': True, 'kind': 'builtin'},
                {'key': 'DisabledTool', 'description': 'Disabled', 'schema': {}, 'agents': [], 'enabled': False}]})
        if path == '/api/chat':
            return httpx.Response(200, json={'ok': True})
        if path == '/api/exploration/findings':
            return httpx.Response(200, json=[{'id': '13', 'finding_id': '99', 'name': 'Header issue', 'verification_status': 'verified'}])
        if path == '/api/exploration/findings/99':
            return httpx.Response(200, json={'id': '99', 'finding_id': '99', 'name': 'Header issue', 'task_id': '42', 'severity': 'low', 'summary': 'Observed response', 'evidence': 'HTTP fixture', 'verification_status': 'verified', 'report': 'Detailed report'})
        if path == '/api/intercept/pending':
            return httpx.Response(200, json={'pending': ([{'id': 5, 'task_id': '42', 'tool_name': 'Bash', 'tool_input': {'command': 'echo fixture'}}, {'id': 6, 'task_id': '43', 'tool_name': 'Bash'}] if state.pending else [])})
        if path == '/api/intercept/pending/5/decide':
            state.pending = False
            return httpx.Response(200, json={'ok': True})
        if path == '/api/report':
            return httpx.Response(200, text='# Assessment report\n\nFixture evidence.', headers={'Content-Type': 'text/markdown'})
        if path == '/api/traffic':
            return httpx.Response(200, json={'exchanges': [{'id': 'exchange:1', 'url': 'https://shop.example.test/shop/item'}], 'page': 0, 'total': 1})
        if path == '/api/traffic/exchange':
            return httpx.Response(200, json={'req': state.exchange, 'resp': 'HTTP/1.1 200 OK\r\n\r\nfixture'})
        if path == '/api/exploration/activity':
            return httpx.Response(200, json={'items': [{'seq': 1, 'kind': 'tool_result', 'summary': 'Observed fixture'}], 'cursor': 1})
        return httpx.Response(200, json={'nodes': [], 'edges': []})

    real_client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: real_client(**kwargs, transport=httpx.MockTransport(handler)))
    store = Store(tmp_path)
    store.put('project', {'id': 'p1', 'name': 'Shop', 'scope': ['https://shop.example.test/shop'],
              'authorization': 'Fixture permission', 'read_only_paths': ['/shop/*'], 'exclusions': ['https://shop.example.test/shop/admin']})
    bridge = ArtexBridge(SimpleNamespace(store=store))
    return bridge, store, state


def launch(bridge, request='fixture_request_001'):
    return bridge.launch('p1', 'Test the website and retain evidence', request, profile_ids=[7])


def test_launch_contract_and_idempotency(engine):
    bridge, store, state = engine
    first = launch(bridge)
    assert launch(bridge)['id'] == first['id']
    posts = [call for call in state.calls if call[:2] == ('POST', '/api/tasks')]
    assert len(posts) == 1
    body = posts[0][3]
    assert body['target_gate'] is True and body['seed_first_intent'] is False
    assert body['llm_profile_ids'] == [7]
    assert len(body['goal']) >= 80 and 'https://shop.example.test/shop' in body['goal']
    assert body['intercept_rules'][0]['pattern'].endswith('/admin')
    assert '/shop' in body['description']
    assert 'engine-fixture-token' not in json.dumps(store.list('artex_task') + store.list('artex_request'))
    assert bridge.tasks('p1')[0]['link_id'] == first['id']
    with pytest.raises(ValueError, match='another request'):
        bridge.launch('p1', 'A different goal', 'fixture_request_001')


@pytest.mark.parametrize('failure', ['timeout', 'malformed', 503])
def test_uncertain_submission_is_never_replayed(engine, failure):
    bridge, store, state = engine
    state.fail = failure
    with pytest.raises(ValueError, match='unconfirmed'):
        launch(bridge)
    state.fail = None
    with pytest.raises(ValueError, match='unconfirmed'):
        launch(bridge)
    assert len([call for call in state.calls if call[0] == 'POST']) == 1
    assert store.list('artex_request')[0]['status'] == 'unconfirmed'


def test_stop_during_launch_pauses_new_remote_task(engine):
    bridge, store, state = engine
    state.callback = lambda: store.set_setting('emergency_stop', True)
    assert launch(bridge)['status'] == 'paused'
    assert state.calls[-1][1] == '/api/tasks/42/control'
    with pytest.raises(ValueError, match='stopped'):
        bridge.control(store.list('artex_task')[0]['id'], 'resume')


def test_stop_refreshes_console_side_resume_instead_of_trusting_cached_pause(engine):
    bridge, _, state = engine
    link = launch(bridge)
    bridge.control(link['id'], 'pause')
    state.status = 'running'
    assert bridge.pause_all() == []
    assert state.status == 'paused'


def test_task_origin_and_project_binding(engine, monkeypatch):
    bridge, _, _ = engine
    link = launch(bridge)
    with pytest.raises(ValueError, match='project'):
        bridge.task(link['id'], 'other')
    monkeypatch.setenv('ARTEX_API_URL', 'https://other.example.test')
    with pytest.raises(ValueError, match='instance changed'):
        bridge.task(link['id'])


def test_approval_is_task_bound_and_single_use(engine):
    bridge, store, state = engine
    link = launch(bridge)
    assert [item['id'] for item in bridge.pending(link['id'])] == [5]
    with pytest.raises(ValueError, match='no longer pending'):
        bridge.decide(link['id'], 6, 'allowed')
    store.set_setting('emergency_stop', True)
    with pytest.raises(ValueError, match='stopped'):
        bridge.decide(link['id'], 5, 'allowed')
    assert bridge.decide(link['id'], 5, 'denied') == {'ok': True}
    assert state.pending is False


def test_finding_import_retains_external_provenance(engine):
    bridge, store, state = engine
    link = launch(bridge)
    result = bridge.import_finding(link['id'], 99)
    assert result['status'] == 'hypothesis'
    assert result['external_source']['verification_status'] == 'verified'
    observation = store.get('observation', result['evidence_ids'][0])
    assert observation['provenance'] == 'imported' and not observation['trusted']
    assert observation['record']['report'] == 'Detailed report'
    assert bridge.import_finding(link['id'], 99)['id'] == result['id']
    assert len(store.list('finding')) == 1
    assert any(call[2].get('context_task') == '42' for call in state.calls)
    assert bridge.export(link['id'])['content'].startswith('# Assessment')


def test_traffic_raw_http_and_scope(engine):
    bridge, _, state = engine
    link = launch(bridge)
    assert bridge.traffic(link['id'], 'shop.example.test')['total'] == 1
    assert bridge.exchange(link['id'], 'exchange:1')['resp'].startswith('HTTP/')
    with pytest.raises(ValueError, match='host'):
        bridge.traffic(link['id'], 'other.example.test')
    state.exchange = 'GET /shop/admin HTTP/1.1\r\nHost: shop.example.test\r\n\r\n'
    with pytest.raises(ValueError, match='excluded'):
        bridge.exchange(link['id'], 'exchange:1')


def test_profiles_map_actual_dto_and_do_not_expose_hints(engine):
    bridge, _, _ = engine
    assert bridge.profiles() == [{'id': '7', 'name': 'Main', 'provider': 'openai', 'model': 'fixture', 'active': True}]
    assert bridge.probe()['ready'] == {'ready': True}


def test_connection_keeps_credentials_out_of_sqlite(engine, monkeypatch):
    bridge, store, _ = engine
    monkeypatch.delenv('ARTEX_API_URL')
    monkeypatch.delenv('ARTEX_API_TOKEN')
    credentials = {}
    monkeypatch.setattr('bughunter.artex_bridge.keyring.set_password', lambda service, account, value: credentials.update({account: value}))
    monkeypatch.setattr('bughunter.artex_bridge.keyring.get_password', lambda service, account: credentials.get(account))
    monkeypatch.setattr('bughunter.artex_bridge.keyring.delete_password', lambda service, account: credentials.pop(account))
    assert bridge.connect('http://127.0.0.1:8787', password='not-persisted')['configured']
    assert 'saved-session-token' not in store.path.read_bytes().decode(errors='ignore')
    assert bridge.disconnect()['configured'] is False


@pytest.mark.parametrize('value', ['0', '../42', True, '42?x=1', -4])
def test_invalid_task_ids_never_reach_service(engine, value):
    bridge, _, state = engine
    with pytest.raises(ValueError):
        bridge.attach('p1', value)
    assert state.calls == []


def test_harness_and_model_access_and_catalog_caching(engine):
    _, store, state = engine
    app = Application(store.root, primary=False)
    try:
        link = app.artex.launch('p1', 'Assess the site', 'harness_fixture_001')
        tools = app.assessments.tools('Bash')
        assert tools['items'][0]['schema']['properties']['command']['type'] == 'string'
        assert app.assessments.tools()['total'] == 1
        assert len([call for call in state.calls if call[1] == '/api/tools']) == 1
        assert app.assessments.delegate(link['id'], 'Bash', {'command': 'echo fixture'})['executed'] is False
        assert state.calls[-1][1:3] == ('/api/chat', {'task': '42'})
        methods = {item['method'] for item in app.harness.actions.catalog('testing', limit=50)['items']}
        assert {'testing.start', 'testing.delegate', 'testing.resource', 'testing.tools'} <= methods
        with pytest.raises(ValueError, match='project'):
            app.harness.actions.call('testing.resource', {'link_id': link['id'], 'resource': 'activity'}, project_id='other')
        run = store.put('run', {'id': 'run_fixture', 'kind': 'agent', 'project_id': 'p1', 'status': 'running'})
        model_tools = ModelTools(app, run['id'])
        assert model_tools.call('get_artex_evidence', {'link_id': link['id'], 'resource': 'activity'})['items'][0]['seq'] == 1
        app.stop_all()
        assert state.status == 'paused'
    finally:
        app.shutdown()


@pytest.mark.parametrize('message', ['Test the website https://shop.example.test/shop',
    'Can you scan this website https://shop.example.test/shop', 'Audit the website'])
def test_plain_language_combines_native_and_advanced_and_deduplicates(engine, monkeypatch, message):
    _, store, state = engine
    app = Application(store.root, primary=False)
    started = []
    try:
        store.set_setting('gateway', {'verified_at': 10**12})
        def native(**params):
            started.append(params)
            return store.put('work_task', {'kind': 'website_audit', 'status': 'completed',
                'project_id': 'p1', 'result': {'pages': [], 'findings': []}})
        monkeypatch.setattr(app.website_audit, 'start', native)
        params = {'project_id': 'p1', 'message': message, 'request_id': 'natural_fixture_001'}
        session = app.dispatch('chat.website_scan', params)
        assert len(started) == 1 and started[0]['discover_endpoints'] is True
        assert session['messages'][-1]['artex_task']['task_id'] == '42'
        assert app.dispatch('chat.website_scan', params)['id'] == session['id']
        result = app.dispatch('testing.status', {'request_id': params['request_id'], 'project_id': 'p1'})
        assert result['native']['status'] == 'completed' and result['advanced']['task']['id'] == '42'
        assert len([call for call in state.calls if call[:2] == ('POST', '/api/tasks')]) == 1
        assert app.dispatch('testing.guide', {'limit': 5})['next_offset'] == 5
        assert 'Hinoki' in app.dispatch('testing.guide', {'limit': 5})['text']
    finally:
        app.shutdown()


def test_artex_chat_commands_survive_reload_and_pause_on_delete(engine):
    _, store, state = engine
    app = Application(store.root, primary=False)
    try:
        request = {'project_id': 'p1', 'message': '/artex scan https://shop.example.test/shop', 'request_id': 'artex_chat_fixture_001'}
        session = app.dispatch('chat.artex', request)
        assert app.dispatch('chat.artex', request)['id'] == session['id']
        updated = app.dispatch('chat.artex', {'id': session['id'], 'project_id': 'p1', 'message': '/artex status'})
        assert 'running' in updated['messages'][-1]['content']
        assert app.dispatch('chat.get', {'id': session['id']})['messages'][-1]['artex_task']['task_id'] == '42'
        app.dispatch('chat.delete', {'id': session['id']})
        assert state.status == 'paused'
    finally:
        app.shutdown()
