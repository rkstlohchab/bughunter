"""Model-selected Chat tools and per-task selection of configured models."""
import base64
import json

import pytest
from bughunter.app import Application
from bughunter.hinoki import BASE_URL
from bughunter.model_selection import TaskModels


@pytest.fixture
def app(tmp_path, monkeypatch):
    instance = Application(tmp_path, primary=False)
    instance.settings.save({'provider': 'hinoki', 'model': 'coordinator', 'api_spending_mode': 'daily',
                            'api_daily_budget_usd': None, 'pricing_confirmed': False})
    monkeypatch.setattr('bughunter.providers.keyring.get_password', lambda *_: 'fixture-key')
    monkeypatch.setattr(instance.tools, 'ensure_gateway', lambda **_: {})
    monkeypatch.setattr(instance.runs, '_launch', lambda _: None)
    yield instance
    instance.shutdown()


def turn(name=None, arguments=None, content='Ready.'):
    calls = [{'id': 'call_fixture', 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(arguments or {})}}] if name else []
    return {'message': {'role': 'assistant', 'content': '' if calls else content, 'tool_calls': calls},
            'tool_calls': [{'id': 'call_fixture', 'name': name, 'input': arguments or {}}] if name else []}


def test_model_starts_native_assessment_from_plain_request_and_keeps_goal(app, monkeypatch):
    seen = []
    def choose(**kwargs):
        seen.append(kwargs)
        return turn('start_assessment', {'profile': 'api'})
    monkeypatch.setattr('bughunter.chat_automation.single_tool_turn', choose)
    attachment = app.dispatch('chat.attachments.add', {'filename': 'assessment-notes.txt',
        'content_base64': base64.b64encode(b'Fixture assessment note: compare the saved control response.').decode()})
    request = {'message': 'Find vulnerabilities in https://owned.example.test/api', 'agent_tools': True,
               'request_id': 'automatic_native_fixture', 'web_search_mode': 'off', 'attachment_ids': [attachment['id']]}
    saved = app.chat.send(request)
    flow = saved['messages'][-1]['pentest_flow']
    assert flow['profile'] == 'api' and flow['goal'] == request['message']
    assert flow['targets'] == ['https://owned.example.test/api']
    run = app.store.get('run', flow['run_id'])
    assert run['provider'] == 'hinoki' and run['model'] == 'coordinator'
    assert run['agent_settings']['permissions_configured']
    assert 'Fixture assessment note' in run['prompt']
    assert saved['attachment_ids'] == [attachment['id']]
    assert 'shell' not in run['agent_settings']['grants']
    assert 'model_candidates' in {spec['name'] for spec in seen[0]['tool_specs']}
    assert app.chat.send(request)['id'] == saved['id'] and len(app.store.list('run')) == 1


def test_plain_reply_starts_no_task_and_guidance_exposes_no_actions(app, monkeypatch):
    seen = []
    def reply(**kwargs):
        seen.append(kwargs)
        return turn(content='Hello.')
    monkeypatch.setattr('bughunter.chat_automation.single_tool_turn', reply)
    result = app.chat.send({'message': 'Hello', 'agent_tools': True, 'web_search_mode': 'off'})
    assert result['messages'][-1]['content'] == 'Hello.'
    assert not app.store.list('run') and not app.store.list('pentest_flow')
    monkeypatch.setattr('bughunter.chat.request_chat', lambda *_: 'Testing guidance.')
    result = app.chat.send({'message': 'Explain website testing', 'agent_tools': True,
                           'website_guidance': True, 'web_search_mode': 'off'})
    assert result['messages'][-1]['content'] == 'Testing guidance.' and len(seen) == 1


def test_plan_mode_does_not_offer_or_execute_a_handoff(app, monkeypatch):
    app.store.set_setting('harness_defaults', {'execution_mode': 'plan', 'grants': ['app']})
    def choose(**kwargs):
        assert {spec['name'] for spec in kwargs['tool_specs']} == {'model_candidates'}
        return turn('start_assessment')
    monkeypatch.setattr('bughunter.chat_automation.single_tool_turn', choose)
    with pytest.raises((PermissionError, ValueError)):
        app.chat.send({'message': 'Find vulnerabilities in https://owned.example.test/', 'agent_tools': True, 'web_search_mode': 'off'})
    assert not app.store.list('run')


def test_model_can_choose_saved_specialist_without_changing_global_settings(app, monkeypatch):
    app.store.set_setting('provider_model_catalogs', {'hinoki': {'api_base_url': app.settings.get()['api_base_url'] or BASE_URL,
        'models': [{'id': 'coordinator'}, {'id': 'code-review', 'label': 'Code review model'}]}})
    seen = []
    def choose(**kwargs):
        seen.append(kwargs)
        if not kwargs['tool_specs']:
            assert kwargs['provider_cfg']['model'] == 'code-review'
            return turn(content='The evidence supports a candidate, not established impact.')
        results = [json.loads(message['content']) for message in kwargs['transcript'] if message['role'] == 'tool']
        if not results:
            return turn('model_candidates')
        if 'items' in results[-1]:
            candidate = next(row for row in results[-1]['items'] if row['model'] == 'code-review')
            return turn('consult_model', {'candidate_id': candidate['id'], 'prompt': 'Review this bounded response comparison.',
                'reason': 'Use the configured review model for a second look at the evidence.'})
        return turn(content='Reviewed the evidence with the configured model; impact remains unverified.')
    monkeypatch.setattr('bughunter.chat_automation.single_tool_turn', choose)
    monkeypatch.setattr('bughunter.model_selection.single_tool_turn', choose)
    before = app.settings.get()
    saved = app.chat.send({'message': 'Review the evidence using whichever model fits.', 'agent_tools': True, 'web_search_mode': 'off'})
    receipts = app.store.list('model_consultation', chat_id=saved['id'])
    assert len(receipts) == 1 and receipts[0]['model'] == 'code-review'
    assert receipts[0]['status'] == 'completed' and receipts[0]['reason']
    assert saved['model_consultations'] == [receipts[0]['id']]
    assert app.settings.get() == before
    assert 'fixture-key' not in json.dumps(saved)


def test_unconfigured_models_rates_local_only_and_stop_are_enforced(app, monkeypatch):
    current = app.settings.get()
    app.store.set_setting('provider_connections', {**app.store.setting('provider_connections'),
        'openai': {'provider': 'openai', 'model': 'saved-model', 'pricing_confirmed': True,
                   'api_base_url': 'https://api.openai.com/v1'}})
    models = TaskModels(app, {**current, 'local_only': True, 'provider': 'ollama', 'model': 'local'}, 'owner')
    assert all(row['provider'] == 'ollama' for row in models.catalog()['items'])
    models = TaskModels(app, current, 'owner')
    monkeypatch.setattr('bughunter.model_selection.single_tool_turn', lambda **_: pytest.fail('Unexpected inference'))
    with pytest.raises(ValueError, match='available candidate'):
        models.consult('invented', 'Review this', 'Review task')
    app.store.set_setting('emergency_stop', True)
    with pytest.raises(InterruptedError):
        models.catalog()


def test_other_model_cannot_inherit_a_saved_models_verified_rates(app):
    app.settings.save({'api_spending_mode': 'daily', 'api_daily_budget_usd': 10,
                       'pricing_confirmed': True, 'input_price_per_million': 1, 'output_price_per_million': 2})
    config = app.settings.get()
    app.store.set_setting('provider_model_catalogs', {'hinoki': {'api_base_url': config['api_base_url'] or BASE_URL,
        'models': [{'id': 'coordinator'}, {'id': 'other-model'}]}})
    models = TaskModels(app, config, 'owner')
    other = next(row for row in models.catalog()['items'] if row['model'] == 'other-model')
    assert not other['available'] and 'own verified rates' in other['reason']


def test_both_agent_runtimes_expose_model_choice_tools(app, monkeypatch):
    from bughunter.model_tools import ModelTools
    from bughunter.operator_tools import OperatorTools
    run = app.store.put('run', {'status': 'running', 'project_id': None, 'settings_snapshot': app.settings.get()})
    models = ModelTools(app, run['id'])
    assert models.call('model_candidates', {})['items']
    monkeypatch.setattr(app.operator, '_loop', lambda *_: None)
    task = app.harness.start('Review this task', ['app'], web_search_mode='off')
    tools = OperatorTools(app, task['run_id'])
    assert {'model_candidates', 'consult_model'} <= {spec['name'] for spec in tools.specs()}
    assert tools.model_candidates()['items']


def test_failed_harness_is_not_reused_for_a_new_assessment(app, monkeypatch):
    old = app.store.put('chat', {'harness_id': 'failed_harness', 'project_id': None, 'messages': []})
    monkeypatch.setattr(app.harness, 'get', lambda _: {'status': 'provider_error'})
    monkeypatch.setattr(app.harness, 'send', lambda **_: pytest.fail('Do not resume a failed task implicitly'))
    monkeypatch.setattr('bughunter.chat_automation.single_tool_turn', lambda **_: turn('start_assessment'))
    saved = app.chat.send({'id': old['id'], 'message': 'Find vulnerabilities in https://owned.example.test/',
                          'agent_tools': True, 'web_search_mode': 'off', 'request_id': 'native_failed_retry'})
    assert saved['id'] != old['id'] and saved['messages'][-1]['pentest_flow']


def test_consultation_failure_is_returned_for_model_reselection(app, monkeypatch):
    models = TaskModels(app, app.settings.get(), 'owner')
    candidate = models.catalog()['items'][0]
    monkeypatch.setattr('bughunter.model_selection.single_tool_turn', lambda **_: (_ for _ in ()).throw(RuntimeError('provider HTTP 429')))
    with pytest.raises(ValueError, match='Choose another available model'):
        models.consult(candidate['id'], 'Review evidence', 'A review subtask')
    receipt = app.store.list('model_consultation', owner_id='owner')[0]
    assert receipt['status'] == 'failed'


def test_model_routing_preserves_private_library_sharing_preferences(app):
    config = {**app.settings.get(), 'provider': 'ollama', 'model': 'local', 'local_only': False}
    models = TaskModels(app, config, 'owner')
    assert any(row['provider'] == 'hinoki' for row in models.catalog()['items'])
    app.store.put('source', {'tor_research_page_id': 'private_page'})
    assert all(row['provider'] == 'ollama' for row in models.catalog()['items'])
    app.store.set_setting('tor_allow_remote_ai', True)
    assert any(row['provider'] == 'hinoki' for row in models.catalog()['items'])


def test_chat_deletion_removes_its_model_consultations(app):
    chat = app.store.put('chat', {'messages': [], 'project_id': None})
    receipt = app.store.put('model_consultation', {'chat_id': chat['id'], 'owner_id': 'model_turn'})
    app.dispatch('chat.delete', {'id': chat['id']})
    assert not app.store.get('model_consultation', receipt['id'])
