"""Daily estimated spend for ordinary hosted Chat requests."""
import json
import math
from contextlib import contextmanager
from datetime import datetime


def daily_mode(settings):
    return settings.get('api_spending_mode') == 'daily'


def tracked_session(settings):
    return daily_mode(settings) and settings.get('_usage_store') is not None


def reserve_request(settings, payload, output_tokens):
    return reserve_chat(settings.get('_usage_store'), settings if tracked_session(settings) else {}, payload, output_tokens)


def has_rates(settings):
    return (settings.get('pricing_confirmed') is True
            and any(float(settings.get(key, 0)) > 0 for key in
                    ('input_price_per_million', 'output_price_per_million')))


def daily_limit(value):
    if value is None or value == '':
        return None
    if isinstance(value, bool):
        raise TypeError('Enter a positive daily budget or leave it blank.')
    try:
        amount = float(value)
    except (TypeError, ValueError):
        raise ValueError('Enter a positive daily budget or leave it blank.') from None
    if not math.isfinite(amount) or not 0 < amount <= 100000 or round(amount, 2) != amount:
        raise ValueError('Enter a daily budget from $0.01 to $100,000.')
    return amount


@contextmanager
def reserve_chat(store, settings, payload, output_tokens):
    limit = settings.get('api_daily_budget_usd')
    if not daily_mode(settings) or limit is None:
        yield lambda usage: None
        return
    if not has_rates(settings):
        raise ValueError('This model has no verified rates. Clear the daily budget to use the provider’s limits.')

    # Reserve before sending to account for concurrent replies and uncertain
    # transport failures. A successful response replaces the estimate with usage.
    dollar_in = settings['input_price_per_million'] / 1_000_000
    dollar_out = settings['output_price_per_million'] / 1_000_000
    input_bound = len(json.dumps(payload, ensure_ascii=False).encode('utf-8')) + 512
    reserved = input_bound * dollar_in + output_tokens * dollar_out
    provider = settings['provider']
    key = f"api_daily_spend:{provider}:{datetime.now().date().isoformat()}"

    def change(delta, *, enforce=False):
        with store.connection(immediate=True) as db:
            row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
            balance = max(0., (float(json.loads(row[0])) if row else 0.) + delta)
            if enforce and balance > limit:
                raise ValueError('This reply would exceed your daily API budget. Update the limit in AI settings or try tomorrow.')
            db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)', (key, json.dumps(balance)))

    change(reserved, enforce=True)

    def settle(usage):
        if not isinstance(usage, dict):
            return
        input_tokens = usage.get('input_tokens', usage.get('prompt_tokens'))
        generated = usage.get('output_tokens', usage.get('completion_tokens'))
        if type(input_tokens) is int and input_tokens >= 0 and type(generated) is int and generated >= 0:
            change(input_tokens * dollar_in + generated * dollar_out - reserved)

    yield settle
