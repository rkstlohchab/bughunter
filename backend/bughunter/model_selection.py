"""Task-scoped model discovery and bounded consultations of saved connections."""
from __future__ import annotations

import hashlib
import json

from keyring.errors import KeyringError

from .provider_api import single_tool_turn
from .security import redact, redact_text
from .store import new_id

MODEL_SPECS = [
    {'name': 'model_candidates', 'description': 'Discover models on saved AI connections for this task. Use refresh=true to refresh account catalogs; query/offset/next_offset page large lists. Choose a candidate based on observed metadata; unavailable connections cannot be used.',
     'parameters': {'type': 'object', 'properties': {'refresh': {'type': 'boolean'}, 'query': {'type': 'string'},
                    'offset': {'type': 'integer', 'minimum': 0}, 'limit': {'type': 'integer', 'minimum': 1, 'maximum': 50}}, 'required': []}},
    {'name': 'consult_model', 'description': 'Choose a candidate from model_candidates for a bounded reasoning, coding or evidence-review subtask. Returns its answer and records the model and reason. Uses that connection’s budget and credentials. Does not change global AI selection or grant tools to the consulted model.',
     'parameters': {'type': 'object', 'properties': {'candidate_id': {'type': 'string'}, 'prompt': {'type': 'string'}, 'reason': {'type': 'string'}},
                    'required': ['candidate_id', 'prompt', 'reason']}},
]


class TaskModels:
    def __init__(self, app, settings, owner_id, *, project_id=None, check=None, generation=None):
        self.app, self.store = app, app.store
        self.settings, self.owner_id, self.project_id = settings, owner_id, project_id
        self.check_parent = check
        self.generation = self.store.setting('stop_generation', 0) if generation is None else generation

    def check(self):
        self.store.require_desktop_owner()
        if self.store.setting('emergency_stop', False) or self.generation != self.store.setting('stop_generation', 0):
            raise InterruptedError('Model consultation stopped with the task.')
        if self.check_parent:
            self.check_parent()

    def _candidates(self, refresh=False):
        from .provider_models import DEFAULT_URLS
        from .providers import (
            DEFAULT_SETTINGS,
            LOCAL_PROVIDERS,
            SELF_HOSTED_PROVIDERS,
            SUBSCRIPTION_PROVIDERS,
        )
        self.check()
        if type(refresh) is not bool:
            raise TypeError('Choose whether to refresh configured model catalogs.')
        connections = {**self.store.setting('provider_connections', {}), self.settings['provider']: self.settings}
        catalogs = self.store.setting('provider_model_catalogs', {})
        candidates = {}
        private_library = (self.settings['provider'] in LOCAL_PROVIDERS and not self.store.setting('tor_allow_remote_ai', False)
                           and any(source.get('tor_research_page_id') and source.get('project_id') in (None, self.project_id)
                                   for source in self.store.list('source')))
        for provider, profile in connections.items():
            if (self.settings.get('local_only') or private_library) and provider not in LOCAL_PROVIDERS:
                continue
            base = str(profile.get('api_base_url') or DEFAULT_URLS.get(provider, '')).rstrip('/')
            catalog = catalogs.get(provider, {})
            if refresh:
                catalog = self.app.provider_models.discover(provider, api_base_url=base, refresh=True)
                self.check()
            models = {str(profile['model']): {}} if profile.get('model') else {}
            if (refresh or catalog.get('api_base_url') == base) and not catalog.get('stale'):
                models.update({row['id']: row for row in catalog.get('models', []) if row.get('id')})
            unavailable = ''
            try:
                self.app.runs._preflight({**DEFAULT_SETTINGS, **profile, 'provider': provider, 'api_base_url': base,
                                          'local_only': bool(self.settings.get('local_only'))})
            except (ValueError, OSError, KeyringError, RuntimeError) as exc:
                unavailable = redact_text(str(exc))
            for model, metadata in models.items():
                config = {**DEFAULT_SETTINGS, **profile, 'provider': provider, 'model': model, 'api_base_url': base,
                          'local_only': bool(self.settings.get('local_only'))}
                reason = unavailable
                if model != profile.get('model') and provider not in SELF_HOSTED_PROVIDERS | SUBSCRIPTION_PROVIDERS:
                    # Per-model rates never follow a different model identifier.
                    config.update(pricing_confirmed=False, reasoning_effort='')
                    if config.get('api_spending_mode') != 'daily' or config.get('api_daily_budget_usd') is not None:
                        reason = 'This model needs its own verified rates for the configured budget.'
                key = hashlib.sha256(json.dumps([provider, model, base]).encode()).hexdigest()[:24]
                candidates['model_' + key] = (config, {'id': 'model_' + key, 'provider': provider, 'model': model,
                    'selected': (provider, model) == (self.settings['provider'], self.settings.get('model')),
                    'available': not reason, 'reason': reason, 'label': metadata.get('label', model),
                    'metadata': {k: metadata[k] for k in ('detail', 'effort', 'context_window') if k in metadata},
                    'inference_checked': False})
        return candidates

    def catalog(self, refresh=False, query='', offset=0, limit=30):
        if not isinstance(query, str) or len(query) > 200 or type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError('Use a short model query, nonnegative offset and limit from 1 to 50.')
        rows = [row for _, row in self._candidates(refresh).values()
                if query.lower() in (row['provider'] + ' ' + row['model'] + ' ' + row['label']).lower()]
        return {'items': rows[offset:offset + limit], 'total': len(rows),
                'next_offset': offset + limit if offset + limit < len(rows) else None,
                'note': 'Choose a model for the subtask from configured connections. Catalog metadata is not a measured quality ranking. '
                        'The current model remains the coordinator; consultations have no action tools.'}

    def consult(self, candidate_id, prompt, reason):
        self.check()
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 12000:
            raise ValueError('Provide a model subtask under 12,000 characters.')
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 1000:
            raise ValueError('Explain why this model fits the subtask in under 1,000 characters.')
        candidate = self._candidates().get(candidate_id)
        if not candidate or not candidate[1]['available']:
            raise ValueError('Choose an available candidate from model_candidates.')
        previous = self.store.list('model_consultation', owner_id=self.owner_id)
        if len(previous) >= 6:
            raise ValueError('This task has reached its six model consultations. Use the saved answers.')
        config, selected = candidate
        receipt = self.store.put('model_consultation', {'owner_id': self.owner_id, 'project_id': self.project_id,
            'provider': selected['provider'], 'model': selected['model'], 'reason': redact_text(reason),
            'prompt': redact_text(prompt), 'status': 'running'})
        try:
            result = single_tool_turn(provider_cfg={**config, '_usage_store': self.store},
                transcript=[{'role': 'system', 'content': 'Review the bounded subtask using the supplied context. No action tools are available. '
                    'Distinguish evidence from assumptions; do not claim to have run tools or scans.'},
                            {'role': 'user', 'content': redact_text(prompt)}], tool_specs=[], max_tokens=2048, check=self.check)
            self.check()
            answer = (result.get('message') or {}).get('content')
            if result.get('tool_calls') or not isinstance(answer, str) or not answer.strip():
                raise ValueError('The consulted model returned no readable answer.')
        except Exception as exc:
            self.store.put('model_consultation', {**receipt, 'status': 'cancelled' if isinstance(exc, InterruptedError) else 'failed',
                                                'error': redact_text(str(exc))}, id=receipt['id'])
            if isinstance(exc, (InterruptedError, ValueError, PermissionError)):
                raise
            raise ValueError(f"Model consultation {receipt['id']} failed ({type(exc).__name__}). Choose another available model or inspect this connection.") from exc
        return redact(self.store.put('model_consultation', {**receipt, 'status': 'completed', 'answer': redact_text(answer)[:20000]}, id=receipt['id']))


def model_tools(app, run, *, owner_id=None, project_id=None, check=None):
    return TaskModels(app, run.get('settings_snapshot') or app.settings.get(), owner_id or run.get('id') or new_id('model_task'),
                      project_id=project_id if project_id is not None else run.get('project_id'), check=check,
                      generation=run.get('stop_generation'))
