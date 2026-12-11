"""Contract-level ARTEX transport, lifecycle, evidence and harness checks.

Response shapes match server/dto.go, server/intercept.go and db/task_scope.go
at the pinned commit. The service and its LLM are not executed by these tests.
"""
import json
import time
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
                            profiles=[{'id': '7', 'name': 'Main', 'format': 'openai', 'model': 'fixture',
                                       'is_default': True, 'api_key_hint': 'do-not-return'}],
                            agents=[{'key': key, 'llm_profile_id': None}
                                    for key in ('goals', 'planner', 'worker', 'mainagent')],
                            profile_callback=None, profile_fail=None, report_callback=None, report_fail=None,
                            report='# Assessment report\n\nFixture evidence.',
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
            if request.method == 'POST':
                profile_id = str(7 + len(state.profiles))
                state.profiles.append({**{key: value for key, value in data.items() if key != 'api_key'},
                    'id': profile_id, 'proxy_set': False, 'api_key_hint': '…' + data['api_key'][-4:]})
                if state.profile_callback:
                    state.profile_callback()
                if state.profile_fail == 'timeout':
                    raise httpx.ReadTimeout('Profile saved but response lost', request=request)
                return httpx.Response(200, json={'id': int(profile_id)})
            return httpx.Response(200, json={'profiles': state.profiles})
        if path == '/api/agents':
            return httpx.Response(200, json={'agents': state.agents})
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
            if state.report_callback:
                state.report_callback()
            return httpx.Response(state.report_fail or 200, text=state.report, headers={'Content-Type': 'text/markdown'})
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
        assert {'testing.start', 'testing.delegate', 'testing.resource', 'testing.tools',
                'testing.profiles', 'testing.pending', 'testing.decide', 'testing.traffic',
                'testing.exchange', 'testing.attach', 'testing.import_finding'} <= methods
        with pytest.raises(ValueError, match='project'):
            app.harness.actions.call('testing.resource', {'link_id': link['id'], 'resource': 'activity'}, project_id='other')
        # The facade still reaches ARTEX for a cross-project-safe link.
        assert app.harness.actions.call('testing.task', {'link_id': link['id']}, project_id='p1')['link']['task_id'] == '42'
        run = store.put('run', {'id': 'run_fixture', 'kind': 'agent', 'project_id': 'p1', 'status': 'running'})
        model_tools = ModelTools(app, run['id'])
        assert model_tools.call('get_artex_evidence', {'link_id': link['id'], 'resource': 'activity'})['items'][0]['seq'] == 1
        # Full native read surface for the chat agent.
        assert model_tools.call('get_artex', {'action': 'status'})['execution_engine'] == 'artex'
        assert model_tools.call('get_artex', {'action': 'task', 'link_id': link['id']})['link']['task_id'] == '42'
        assert model_tools.call('get_artex', {'action': 'report', 'link_id': link['id']})['filename'] == 'artex-task-42.md'
        assert model_tools.call('get_artex', {'action': 'traffic', 'link_id': link['id'], 'host': 'shop.example.test'})['exchanges'][0]['id'] == 'exchange:1'
        state.pending = True
        assert [item['id'] for item in model_tools.call('get_artex', {'action': 'approvals', 'link_id': link['id']})] == [5]
        with pytest.raises(ValueError, match="needs 'finding_id'"):
            model_tools.call('get_artex', {'action': 'finding', 'link_id': link['id']})
        # Control surface: pausing is always allowed; allowing a held action is gated on autonomy.
        assert model_tools.call('artex_control', {'action': 'pause', 'link_id': link['id']})['status'] == 'paused'
        assert model_tools.call('artex_control', {'action': 'resume', 'link_id': link['id']})['status'] == 'running'
        store.set_setting('autonomy_mode', False)
        with pytest.raises(PermissionError, match='Autonomous requests'):
            model_tools.call('artex_control', {'action': 'decide', 'link_id': link['id'], 'approval_id': '5', 'decision': 'allowed'})
        assert model_tools.call('artex_control', {'action': 'decide', 'link_id': link['id'], 'approval_id': '5', 'decision': 'denied'})['ok'] is True
        store.set_setting('autonomy_mode', True)
        # Full engine passthrough: any read/write route, with two boundaries kept.
        assert 'testing.api' in methods
        assert any(a['key'] == 'worker' for a in model_tools.call('artex_api', {'method': 'GET', 'path': '/api/agents'})['agents'])
        assert model_tools.call('artex_api', {'method': 'PATCH', 'path': '/api/agents/worker', 'body': {'enabled': True}}) is not None
        with pytest.raises(ValueError, match='scoped scan'):
            model_tools.call('artex_api', {'method': 'POST', 'path': '/api/tasks', 'body': {'name': 'x'}})
        with pytest.raises(ValueError, match='credentials'):
            model_tools.call('artex_api', {'method': 'POST', 'path': '/api/auth/change-password', 'body': {}})
        with pytest.raises(ValueError, match='/api/'):
            model_tools.call('artex_api', {'method': 'GET', 'path': '/etc/passwd'})
        assert app.harness.actions.call('testing.api', {'method': 'GET', 'path': '/api/settings'}, project_id='p1') is not None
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
        store.set_setting('gateway', {'verified_at': time.time(), 'verified_protocols': ['http','https']})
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
        state.status = 'done'
        app.artex_reports.tick(force=True)
        assert len(delivered_messages(app, session)) == 1
        assert len([message for message in app.dispatch('chat.get', {'id': session['id']})['messages']
                    if message.get('source') == 'artex_report']) == 1
    finally:
        app.shutdown()


def test_assessment_status_keeps_finished_native_results_when_remote_is_unreachable():
    from bughunter.testing_service import AssessmentService

    fixture_store = SimpleNamespace(get=lambda kind, _: {
        'testing_request': {'project_id': 'site', 'native_task_id': 'native', 'advanced': {'id': 'link'}},
        'artex_task': {'id': 'link', 'project_id': 'site', 'status': 'running'},
    }.get(kind))

    def offline(*_):
        raise ValueError('Fixture service offline')

    service = AssessmentService(SimpleNamespace(store=fixture_store, artex=SimpleNamespace(task=offline),
        tasks=SimpleNamespace(dispatch=lambda *args: {'id': 'native', 'status': 'completed'})))
    result = service.status('site', 'request')
    assert result['native']['status'] == 'completed'
    assert result['advanced_stale'] is True
    assert result['advanced']['link']['status'] == 'running'
    assert result['advanced_error'] == 'Fixture service offline'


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


@pytest.fixture
def hinoki_engine(engine, monkeypatch):
    _, store, _ = engine
    store.set_setting('settings', {'provider': 'hinoki', 'model': 'account-model-id', 'local_only': False})
    monkeypatch.setattr('bughunter.artex_bridge.keyring.get_password', lambda *_: 'fixture-hinoki-key')
    return engine


def test_hinoki_profile_binds_workers_reuses_and_keeps_credentials_out_of_records(hinoki_engine):
    bridge, store, state = hinoki_engine
    assert bridge.status()['worker_inference'] == {
        'provider': 'hinoki', 'model': 'account-model-id', 'source': 'selected_ai'}
    assert not state.calls, 'Reading configuration must not provision a profile or call inference'
    first = bridge.launch('p1', 'Assess the website', 'hinoki_binding_001')
    second = bridge.launch('p1', 'Assess the website again', 'hinoki_binding_002')
    assert first['inference'] == {'provider': 'hinoki', 'model': 'account-model-id', 'profile_id': '8'}
    assert first['profile_ids'] == second['profile_ids'] == [8]
    posts = [call for call in state.calls if call[0] == 'POST']
    assert [call[1] for call in posts] == ['/api/llm/profiles', '/api/tasks', '/api/tasks']
    assert posts[0][3] == {
        'name': state.profiles[1]['name'], 'format': 'openai',
        'base_url': 'https://inference.hinoki.security/v1', 'model': 'account-model-id',
        'api_key': 'fixture-hinoki-key', 'pool_exclude': True, 'streaming': False, 'is_default': False}
    assert all(call[3]['llm_profile_ids'] == [8] and call[3]['target_gate'] for call in posts[1:])
    assert state.profiles[0]['is_default'] is True
    assert bridge.launch('p1', 'Assess the website', 'hinoki_binding_001')['id'] == first['id']
    assert len([call for call in state.calls if call[:2] == ('POST', '/api/tasks')]) == 2
    records = json.dumps(store.list('artex_task') + store.list('artex_request') + bridge.profiles() + [bridge.status()])
    assert 'fixture-hinoki-key' not in records and 'api_key_hint' not in records


@pytest.mark.parametrize('changed', ['model', 'key', 'base_url'])
def test_hinoki_rotation_creates_a_new_profile_without_editing_running_tasks(hinoki_engine, monkeypatch, changed):
    bridge, store, state = hinoki_engine
    original = bridge.launch('p1', 'Assess the website', 'hinoki_rotation_001')
    settings = store.setting('settings')
    if changed == 'key':
        monkeypatch.setattr('bughunter.artex_bridge.keyring.get_password', lambda *_: 'rotated-hinoki-key')
    else:
        settings['model' if changed == 'model' else 'api_base_url'] = (
            'another-account-model' if changed == 'model' else 'https://inference.example.test/v1')
        store.set_setting('settings', settings)
    fresh = bridge.launch('p1', 'Assess the website', 'hinoki_rotation_002')
    assert original['profile_ids'] == [8] and fresh['profile_ids'] == [9]
    assert store.get('artex_task', original['id'])['inference'] == original['inference']
    assert state.profiles[1]['model'] == 'account-model-id'
    assert len([call for call in state.calls if call[:2] == ('POST', '/api/llm/profiles')]) == 2


@pytest.mark.parametrize(('settings', 'key', 'error'), [
    ({'local_only': True}, 'fixture-key', 'Local-only'),
    ({'model': ''}, 'fixture-key', 'exact Hinoki model'),
    ({'model': 'bad\nmodel'}, 'fixture-key', 'exact Hinoki model'),
    ({}, '', 'valid Hinoki API key'),
    ({}, 'key with spaces', 'valid Hinoki API key'),
    ({'api_base_url': 'http://remote.example.test/v1'}, 'fixture-key', 'HTTPS API base URL'),
    ({'api_base_url': 'https://user:pass@example.test/v1'}, 'fixture-key', 'HTTPS API base URL'),
    ({'api_base_url': 'https://example.test/v1?token=secret'}, 'fixture-key', 'HTTPS API base URL'),
    ({'api_base_url': 'https://example.test/v1#fragment'}, 'fixture-key', 'HTTPS API base URL'),
])
def test_invalid_hinoki_connection_never_submits_or_falls_back(hinoki_engine, monkeypatch, settings, key, error):
    bridge, store, state = hinoki_engine
    store.set_setting('settings', {**store.setting('settings'), **settings})
    monkeypatch.setattr('bughunter.artex_bridge.keyring.get_password', lambda *_: key)
    with pytest.raises(ValueError, match=error):
        bridge.launch('p1', 'Assess the website', 'hinoki_invalid_001')
    assert not state.calls
    assert not store.list('artex_request') and not store.list('artex_task')


@pytest.mark.parametrize(('field', 'value'), [
    ('model', 'other-model'), ('base_url', 'https://other.example.test/v1'),
    ('pool_exclude', False), ('streaming', True), ('is_default', True),
    ('proxy_set', True), ('api_key_hint', '…xxxx'),
])
def test_modified_managed_hinoki_profile_requires_review(hinoki_engine, field, value):
    bridge, _, state = hinoki_engine
    bridge.launch('p1', 'Assess the website', 'hinoki_modified_001')
    state.profiles[1][field] = value
    with pytest.raises(ValueError, match='changed or duplicated'):
        bridge.launch('p1', 'Assess the website', 'hinoki_modified_002')
    assert len([call for call in state.calls if call[:2] == ('POST', '/api/tasks')]) == 1


def test_stop_during_hinoki_profile_provisioning_submits_no_task(hinoki_engine):
    bridge, store, state = hinoki_engine
    state.profile_callback = lambda: store.set_setting('stop_generation', 1)
    with pytest.raises(ValueError, match='stopped while preparing'):
        bridge.launch('p1', 'Assess the website', 'hinoki_stop_race_001')
    assert not store.list('artex_request') and not store.list('artex_task')
    assert not any(call[:2] == ('POST', '/api/tasks') for call in state.calls)


@pytest.mark.parametrize('role', ['goals', 'planner', 'worker', 'mainagent'])
def test_agent_model_override_cannot_silently_replace_hinoki(hinoki_engine, role):
    bridge, store, state = hinoki_engine
    next(agent for agent in state.agents if agent['key'] == role)['llm_profile_id'] = 7
    with pytest.raises(ValueError, match='overrides would bypass Hinoki for: ' + role):
        bridge.launch('p1', 'Assess the website', 'hinoki_agent_override_001')
    assert not store.list('artex_request') and not store.list('artex_task')
    assert not any(call[:2] == ('POST', '/api/tasks') for call in state.calls)


def test_agent_bound_to_the_managed_profile_is_compatible(hinoki_engine):
    bridge, _, state = hinoki_engine
    state.agents[2]['llm_profile_id'] = 8
    assert bridge.launch('p1', 'Assess the website', 'hinoki_agent_match_001')['profile_ids'] == [8]


def test_missing_agent_binding_metadata_blocks_hinoki_launch(hinoki_engine):
    bridge, _, state = hinoki_engine
    state.agents.pop()
    with pytest.raises(ValueError, match='expected agent model bindings'):
        bridge.launch('p1', 'Assess the website', 'hinoki_agent_missing_001')
    assert not any(call[:2] == ('POST', '/api/tasks') for call in state.calls)


def test_duplicate_managed_profiles_block_hinoki_launch(hinoki_engine):
    bridge, _, state = hinoki_engine
    bridge.launch('p1', 'Assess the website', 'hinoki_duplicate_001')
    state.profiles.append({**state.profiles[1], 'id': '9'})
    with pytest.raises(ValueError, match='changed or duplicated'):
        bridge.launch('p1', 'Assess the website', 'hinoki_duplicate_002')
    assert len([call for call in state.calls if call[:2] == ('POST', '/api/tasks')]) == 1


def test_hinoki_profile_creation_failure_can_retry_without_replaying_a_task(hinoki_engine):
    bridge, store, state = hinoki_engine
    state.profile_fail = 'timeout'
    with pytest.raises(ValueError, match='ARTEX request failed'):
        bridge.launch('p1', 'Assess the website', 'hinoki_retry_001')
    assert not store.list('artex_request')
    state.profile_fail = None
    assert bridge.launch('p1', 'Assess the website', 'hinoki_retry_001')['inference']['provider'] == 'hinoki'
    assert len([call for call in state.calls if call[:2] == ('POST', '/api/llm/profiles')]) == 1
    assert len([call for call in state.calls if call[:2] == ('POST', '/api/tasks')]) == 1


def test_explicit_artex_profiles_override_the_selected_hinoki_connection(hinoki_engine):
    bridge, _, state = hinoki_engine
    link = launch(bridge)
    assert link['inference'] is None and link['profile_ids'] == [7]
    assert not any(call[1] == '/api/llm/profiles' for call in state.calls)


@pytest.mark.parametrize('route', ['chat.artex', 'testing.start'])
def test_hinoki_launch_through_application_dispatch(hinoki_engine, monkeypatch, route):
    _, store, state = hinoki_engine
    app = Application(store.root, primary=False)
    try:
        monkeypatch.setattr(app.website_audit, 'start', lambda **params: store.put('work_task', {
            'project_id': params['project_id'], 'kind': 'website_audit', 'status': 'completed'}))
        params = {'project_id': 'p1', 'request_id': 'hinoki_dispatch_001'}
        if route == 'chat.artex':
            params['message'] = '/artex scan https://shop.example.test/shop'
            result = app.dispatch(route, params)
            link = result['messages'][-1]['artex_task']
            assert 'Hinoki (account-model-id)' in result['messages'][-1]['content']
        else:
            params['goal'] = 'Assess the website'
            result = app.dispatch(route, params)
            link = result['advanced']
            assert not result['advanced_error']
        assert link['inference']['provider'] == 'hinoki' and link['profile_ids'] == [8]
        assert app.dispatch(route, params)['id'] == result['id']
        assert app.dispatch('testing.capabilities')['advanced']['worker_inference']['provider'] == 'hinoki'
        assert len([call for call in state.calls if call[:2] == ('POST', '/api/tasks')]) == 1
        app.stop_all()
        assert state.status == 'paused'
    finally:
        app.shutdown()


def test_hinoki_failure_preserves_native_assessment_without_model_fallback(hinoki_engine, monkeypatch):
    _, store, state = hinoki_engine
    app = Application(store.root, primary=False)
    try:
        monkeypatch.setattr('bughunter.artex_bridge.keyring.get_password', lambda *_: '')
        monkeypatch.setattr(app.website_audit, 'start', lambda **params: store.put('work_task', {
            'project_id': params['project_id'], 'kind': 'website_audit', 'status': 'completed'}))
        request = {'project_id': 'p1', 'goal': 'Assess the website', 'request_id': 'hinoki_partial_001'}
        result = app.dispatch('testing.start', request)
        assert result['advanced'] is None and 'valid Hinoki API key' in result['advanced_error']
        assert app.dispatch('testing.status', {'project_id': 'p1', 'request_id': request['request_id']})['native']['status'] == 'completed'
        assert not state.calls, 'An invalid Hinoki connection must not use ARTEX’s default model'
    finally:
        app.shutdown()


@pytest.fixture
def chat_assessment(engine):
    _, store, state = engine
    app = Application(store.root, primary=False)
    chat = app.dispatch('chat.artex', {'project_id': 'p1',
        'message': '/artex scan https://shop.example.test/shop', 'request_id': 'delivery_fixture_001'})
    try:
        yield app, chat, state
    finally:
        app.shutdown()


def delivered_messages(app, chat):
    return [message for message in app.store.get('chat', chat['id'])['messages']
            if message.get('source') == 'artex_report']


def test_finished_report_is_saved_in_chat_once_and_can_be_exported_offline(chat_assessment):
    from bughunter.artex_reports import ArtexReportDelivery

    app, chat, state = chat_assessment
    state.status = 'done'
    app.artex_reports.tick(force=True)
    report = delivered_messages(app, chat)[0]
    assert 'Assessment #42 completed' in report['content'] and 'Fixture evidence.' in report['content']
    assert report['artex_report']['status'] == 'done'
    for _ in range(3):
        app.artex_reports.tick(force=True)
    restarted = ArtexReportDelivery(app)
    restarted.register_chat(app.dispatch('chat.get', {'id': chat['id']}))
    restarted.tick(force=True)
    assert len(delivered_messages(app, chat)) == 1
    assert len([call for call in state.calls if call[1] == '/api/report']) == 1
    assert app.dispatch('chat.artex_reports', {'id': chat['id']})['pending'] is False
    state.fail = 503
    exported = app.dispatch('chat.artex_report_export', {
        'id': chat['id'], 'delivery_id': report['artex_report']['delivery_id']})
    assert exported == {'filename': 'artex-task-42.md', 'content': state.report}
    assert 'Fixture evidence.' in app.dispatch('chat.export', {'id': chat['id']})['content']


@pytest.mark.parametrize('status', ['created', 'queued', 'running', 'paused'])
def test_active_or_paused_assessment_does_not_deliver_a_finished_report(chat_assessment, status):
    app, chat, state = chat_assessment
    state.status = status
    app.artex_reports.tick(force=True)
    assert not delivered_messages(app, chat)
    assert not any(call[1] == '/api/report' for call in state.calls)


def test_failed_assessment_delivers_an_explicit_partial_report(chat_assessment):
    app, chat, state = chat_assessment
    state.status = 'failed'
    app.artex_reports.tick(force=True)
    report = delivered_messages(app, chat)[0]
    assert 'failed — partial report' in report['content']
    assert report['artex_report']['status'] == 'failed'


@pytest.mark.parametrize('failure', ['status', 'report', 'empty'])
def test_report_delivery_retries_outages_and_empty_reports(chat_assessment, failure):
    app, chat, state = chat_assessment
    state.status = 'done'
    if failure == 'status': state.fail = 503
    if failure == 'report': state.report_fail = 503
    if failure == 'empty': state.report = '  '
    app.artex_reports.tick(force=True)
    response = app.dispatch('chat.artex_reports', {'id': chat['id']})
    assert response['pending'] and response['errors'] and not response['messages']
    receipt = app.store.list('artex_report_delivery', chat_id=chat['id'])[0]
    assert receipt['next_attempt_at'] > time.time()
    count = len(state.calls)
    app.artex_reports.tick()
    assert len(state.calls) == count, 'Retry backoff must not hammer an unavailable service'
    state.fail = state.report_fail = None
    state.report = '# Recovered report\n\nSaved evidence.'
    app.artex_reports.tick(force=True)
    assert len(delivered_messages(app, chat)) == 1
    assert app.dispatch('chat.artex_reports', {'id': chat['id']})['errors'] == []


def test_report_delivery_preserves_simultaneous_and_stale_chat_replies(chat_assessment):
    app, chat, state = chat_assessment
    state.status = 'done'
    def reply():
        latest = app.store.get('chat', chat['id'])
        app.store.put('chat', {**latest, 'messages': [*latest['messages'], {'role': 'user', 'content': 'What did it find?'}]})
    state.report_callback = reply
    app.artex_reports.tick(force=True)
    assert any(message['content'] == 'What did it find?' for message in app.store.get('chat', chat['id'])['messages'])
    stale = app.store.put('chat', {**chat, 'messages': [*chat['messages'], {'role': 'assistant', 'content': 'A simultaneous reply.'}]})
    assert stale['messages'][-1]['source'] == 'artex_report'
    assert len(delivered_messages(app, chat)) == 1


def test_deleted_chat_is_not_recreated_during_report_delivery(chat_assessment):
    app, chat, state = chat_assessment
    state.status = 'done'
    state.report_callback = lambda: app.store.delete('chat', chat['id'])
    app.artex_reports.tick(force=True)
    assert app.store.get('chat', chat['id']) is None
    app.artex_reports.tick(force=True)
    assert app.store.list('artex_report_delivery')[0]['status'] == 'orphaned'


def test_project_deleted_during_report_fetch_cannot_receive_delivery(chat_assessment):
    app, chat, state = chat_assessment
    state.status = 'done'
    state.report_callback = lambda: app.store.set_setting('deleted_project:p1', True)
    app.artex_reports.tick(force=True)
    assert not delivered_messages(app, chat)


def test_chat_delete_removes_saved_report_receipts(chat_assessment):
    app, chat, state = chat_assessment
    state.status = 'done'
    app.artex_reports.tick(force=True)
    assert app.dispatch('chat.delete', {'id': chat['id']})['deleted']
    assert not app.store.list('artex_report_delivery', chat_id=chat['id'])


def test_resumed_assessment_is_not_announced_as_finished(chat_assessment):
    app, chat, state = chat_assessment
    state.status = 'done'
    state.report_callback = lambda: setattr(state, 'status', 'running')
    app.artex_reports.tick(force=True)
    assert not delivered_messages(app, chat)


def test_large_report_has_a_bounded_preview_and_full_redacted_download(chat_assessment):
    from bughunter.artex_reports import INLINE_REPORT_CHARS

    app, chat, state = chat_assessment
    state.status = 'done'
    state.report = 'Authorization: Bearer fixture-secret\n\n' + 'Evidence.\n' * 10000
    app.artex_reports.tick(force=True)
    report = delivered_messages(app, chat)[0]
    assert len(report['content']) < INLINE_REPORT_CHARS + 300
    assert report['artex_report']['truncated'] and 'Download the full saved report' in report['content']
    saved = app.artex_reports.export(chat['id'], report['artex_report']['delivery_id'])
    assert len(saved['content']) > INLINE_REPORT_CHARS and 'fixture-secret' not in json.dumps(saved)
    other = app.store.put('chat', {'project_id': 'p1', 'messages': []})
    with pytest.raises(ValueError, match='unavailable in the conversation'):
        app.artex_reports.export(other['id'], report['artex_report']['delivery_id'])


def test_report_delivery_waits_for_the_original_artex_instance(chat_assessment, monkeypatch):
    app, chat, state = chat_assessment
    state.status = 'done'
    monkeypatch.setenv('ARTEX_API_URL', 'https://different.example.test')
    count = len(state.calls)
    app.artex_reports.tick(force=True)
    assert len(state.calls) == count and not delivered_messages(app, chat)
    monkeypatch.setenv('ARTEX_API_URL', 'http://127.0.0.1:8787')
    app.artex_reports.tick(force=True)
    assert len(delivered_messages(app, chat)) == 1


def test_two_delivery_workers_append_one_report(chat_assessment):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from bughunter.artex_reports import ArtexReportDelivery

    app, chat, state = chat_assessment
    state.status = 'done'
    barrier = threading.Barrier(2)
    state.report_callback = lambda: barrier.wait(timeout=5)
    other = ArtexReportDelivery(app)
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(worker.tick, force=True) for worker in (app.artex_reports, other)]
        for future in futures: future.result(timeout=10)
    assert len(delivered_messages(app, chat)) == 1


def test_background_report_worker_recovers_old_chat_links_without_opening_chat(chat_assessment):
    app, chat, state = chat_assessment
    for row in app.store.list('artex_report_delivery'):
        app.store.delete('artex_report_delivery', row['id'])
    state.status = 'done'
    app.artex_reports.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not delivered_messages(app, chat):
        time.sleep(.02)
    assert len(delivered_messages(app, chat)) == 1
    app.artex_reports.close()
    assert not app.artex_reports._thread.is_alive()


def test_main_agent_assessment_finds_its_chat_after_launch(engine, monkeypatch):
    _, store, state = engine
    app = Application(store.root, primary=False)
    try:
        monkeypatch.setattr(app.website_audit, 'start', lambda **params: store.put('work_task', {
            'project_id': params['project_id'], 'kind': 'website_audit', 'status': 'completed'}))
        run = store.put('run', {'project_id': 'p1', 'kind': 'agent', 'status': 'running'})
        ModelTools(app, run['id']).call('start_website_assessment', {'goal': 'Assess the website', 'request_id': 'report_model_fixture'})
        chat = store.put('chat', {'project_id': 'p1', 'messages': [{'role': 'assistant', 'run_id': run['id'], 'content': 'Assessment started.'}]})
        state.status = 'done'
        app.artex_reports.tick(force=True)
        app.artex_reports.tick(force=True)
        assert len(delivered_messages(app, chat)) == 1
    finally:
        app.shutdown()


def test_harness_started_assessment_report_survives_transcript_reconstruction(engine, monkeypatch):
    from bughunter.operator_tools import OperatorTools

    _, store, state = engine
    app = Application(store.root, primary=False)
    try:
        monkeypatch.setattr(app.operator, '_loop', lambda *_: None)
        monkeypatch.setattr(app.website_audit, 'start', lambda **params: store.put('work_task', {
            'project_id': params['project_id'], 'kind': 'website_audit', 'status': 'completed'}))
        harness = app.harness.start('Assess the website', ['app'], project_id='p1')
        OperatorTools(app, harness['run_id']).app_action('testing.start', {'goal': 'Assess the website', 'request_id': 'report_harness_fixture'})
        state.status = 'done'
        app.artex_reports.tick(force=True)
        result = app.harness.get(harness['id'])
        assert result['session']['messages'][-1]['source'] == 'artex_report'
        assert len(delivered_messages(app, result['session'])) == 1
    finally:
        app.shutdown()
