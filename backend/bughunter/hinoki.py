"""Hinoki hosted connection metadata. Model IDs come from the account catalog."""
BASE_URL = 'https://inference.hinoki.security/v1'
WEBSITE = 'https://hinoki.security/'
CONSOLE = 'https://app.hinoki.security/'
VERIFIED_DATE = '2026-11-21'


def info():
    return {'provider': 'hinoki', 'name': 'Hinoki Offensive One', 'api_base_url': BASE_URL,
            'website': WEBSITE, 'console': CONSOLE, 'checked_at': VERIFIED_DATE,
            'delivery': 'hosted_api', 'local_weights': 'No official downloadable weights or local runtime were found in the public release material reviewed.',
            'protocol': 'OpenAI-compatible Chat Completions; verify inference and native tools with your account.',
            'model_selection': 'Refresh models using your API key and select the exact returned model ID. Account documentation can also supply an exact custom model ID.',
            'hardware': 'No local GPU or model download is needed for hosted inference.',
            'endpoint_check': 'The official inference /v1/models endpoint returned HTTP 401 without credentials on 2026-11-21. Authenticated inference is not verified by that check.'}
