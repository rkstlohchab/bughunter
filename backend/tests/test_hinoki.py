import json

import httpx
import pytest
from bughunter.hinoki import BASE_URL
from bughunter.provider_api import single_tool_turn
from bughunter.provider_models import ProviderModels
from bughunter.providers import (
    AGENT_PROMPT,
    DEFAULT_SETTINGS,
    ProviderSettings,
    prompt_text,
)
from bughunter.store import Store


def test_hinoki_settings_discovery_and_credentials(tmp_path, monkeypatch):
    store = Store(tmp_path)
    settings = ProviderSettings(store)
    credentials = {}
    monkeypatch.setattr('bughunter.providers.keyring.set_password', lambda service, account, value: credentials.update({account: value}))
    monkeypatch.setattr('bughunter.providers.keyring.get_password', lambda service, account: credentials.get(account))
    settings.secret('hinoki', 'fixture-hinoki-key')
    assert settings.credentials()['hinoki'] is True
    captured = []
    real_client = httpx.Client

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json={'data': [{'id': 'account-model-id'}]})
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: real_client(**kwargs, transport=httpx.MockTransport(handler)))
    result = ProviderModels(store).discover('hinoki')
    assert result['models'][0]['id'] == 'account-model-id'
    assert str(captured[0].url) == BASE_URL + '/models'
    assert captured[0].headers['authorization'] == 'Bearer fixture-hinoki-key'
    saved = settings.save({'provider': 'hinoki', 'model': 'account-model-id', 'pricing_confirmed': True})
    assert saved['provider'] == 'hinoki'
    assert 'fixture-hinoki-key' not in json.dumps(store.setting('provider_connections'))


def test_hinoki_uses_same_tool_protocol_as_main_brain(monkeypatch):
    seen = []
    def request(url, payload, settings, **kwargs):
        seen.append((url, payload))
        return {'choices': [{'message': {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': 'call_one', 'type': 'function', 'function': {'name': 'app_features', 'arguments': '{"query":"testing"}'}}]}}]}
    monkeypatch.setattr('bughunter.provider_api._request_json', request)
    result = single_tool_turn(provider_cfg={**DEFAULT_SETTINGS, 'provider': 'hinoki', 'model': 'account-model-id',
        'pricing_confirmed': True, 'api_budget_usd': 10, 'local_only': False},
        transcript=[{'role': 'system', 'content': 'Use supplied tools.'}, {'role': 'user', 'content': 'Test the website'}],
        tool_specs=[{'name': 'app_features', 'description': 'Find app functions', 'parameters': {'type': 'object', 'properties': {'query': {'type': 'string'}}}}])
    assert seen[0][0] == BASE_URL + '/chat/completions'
    assert seen[0][1]['model'] == 'account-model-id'
    assert seen[0][1]['tools'][0]['function']['name'] == 'app_features'
    assert result['tool_calls'][0]['name'] == 'app_features'


def test_hinoki_respects_local_only_before_any_request(monkeypatch):
    monkeypatch.setattr('bughunter.provider_api._request_json', lambda *args, **kwargs: pytest.fail('Unexpected remote inference'))
    with pytest.raises(ValueError, match='Local-only'):
        single_tool_turn(provider_cfg={**DEFAULT_SETTINGS, 'provider': 'hinoki', 'local_only': True}, transcript=[], tool_specs=[])


def test_hinoki_can_chat_without_a_local_cap_or_manual_pricing(tmp_path, monkeypatch):
    from bughunter.chat import ChatService

    store = Store(tmp_path)
    settings = ProviderSettings(store)
    settings.save({'provider': 'hinoki', 'model': 'account-model-id', 'api_spending_mode': 'daily'})
    monkeypatch.setattr('bughunter.providers.keyring.get_password', lambda *_: 'fixture-key')
    seen = []
    client = httpx.Client

    def handle(request):
        seen.append(request)
        return httpx.Response(200, json={'choices': [{'message': {'content': 'Ready.'}}]})

    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: client(**kwargs, transport=httpx.MockTransport(handle)))
    reply = ChatService(store, settings).send({'message': 'Say ready.'})
    assert reply['messages'][-1]['content'] == 'Ready.'
    assert str(seen[0].url) == BASE_URL + '/chat/completions'


def test_daily_cap_settles_usage_and_blocks_the_next_reservation(tmp_path):
    from bughunter.api_spending import reserve_chat

    store = Store(tmp_path)
    settings = ProviderSettings(store)
    config = {'provider': 'hinoki', 'api_spending_mode': 'daily', 'api_daily_budget_usd': 0.08}
    with pytest.raises(ValueError, match='verified rates'):
        settings.save(config)
    config = settings.save({**config, 'pricing_confirmed': True,
                            'input_price_per_million': 100, 'output_price_per_million': 100})
    with reserve_chat(store, config, {'messages': []}, 100) as settle:
        settle({'prompt_tokens': 130, 'completion_tokens': 20})
    with reserve_chat(store, config, {'messages': []}, 100) as settle:
        settle({'prompt_tokens': 130, 'completion_tokens': 20})
    with pytest.raises(ValueError, match='exceed your daily API budget'), reserve_chat(store, config, {'messages': []}, 100):
        pytest.fail('Inference must not start while over the daily budget')


def test_all_provider_prompts_receive_the_shared_testing_guide():
    from bughunter.desktop_capabilities import add_desktop_capabilities
    from bughunter.testing_capabilities import add_testing_context
    for result in [AGENT_PROMPT, prompt_text(), add_desktop_capabilities('Chat prompt')]:
        assert 'list_assessment_tools' in result and 'no slash command' in result
        assert add_testing_context(result).count('Website testing is an integrated') == 1


def test_guidance_uses_current_ai_without_starting_tools(tmp_path, monkeypatch):
    from bughunter.app import Application
    app = Application(tmp_path, primary=False)
    seen = []
    try:
        app.settings.save({'provider': 'ollama', 'model': 'fixture', 'local_only': True})
        def reply(candidate, messages, system, *args):
            seen.append(system)
            return 'Choose the website you want to test first.'
        monkeypatch.setattr('bughunter.chat.request_chat', reply)
        message = 'Test this website https://shop.example.test/'
        session = app.dispatch('chat.send', {'message': message, 'website_guidance': True, 'web_search_mode': 'off'})
        assert session['messages'][0]['content'] == message
        assert 'Website guidance mode' in seen[0]
        assert not app.store.list('work_task') and not app.store.list('artex_task')
    finally:
        app.shutdown()
