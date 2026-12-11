"""Pure detectors for active, read-only website checks.

Every function here takes already-observed data (a gateway response, a parameter
list) and returns a plain verdict. No network, no state: the scanner owns the
request/evidence machinery and the policy gateway owns transport. Values injected
by these checks are deliberately benign sentinels on reserved `.invalid` hosts and
contain no state-changing keyword, so a crafted GET stays classified read-only.
"""
from __future__ import annotations

from urllib.parse import urlencode, urlsplit, urlunsplit

MAX_BODY = 500_000

# Reserved-TLD sentinels. If one of these shows up in a Location header or body it
# can only have come from the value/header this check supplied.
REDIRECT_PROBE = 'https://bughunter-redirect-probe.invalid/x'
REDIRECT_PROBE_HOST = 'bughunter-redirect-probe.invalid'
FORWARDED_HOST_PROBE = 'bughunter-host-probe.invalid'
REFLECTION_MARKER = 'bhq7reflect9z'

# Query parameter names that commonly carry a redirect destination.
REDIRECT_PARAMS = {
    'next', 'url', 'redirect', 'redirect_uri', 'redirect_url', 'redirecturl', 'return', 'return_to',
    'returnurl', 'returnto', 'dest', 'destination', 'continue', 'callback', 'redir', 'goto', 'go',
    'target', 'out', 'link', 'forward', 'to', 'u', 'r', 'rurl', 'checkout_url', 'image_url', 'view',
}


def query_param_names(parameters):
    """Observed query-position parameter names, de-duplicated in order."""
    names = []
    for param in parameters or []:
        if not isinstance(param, dict):
            continue
        name, where = str(param.get('name') or ''), str(param.get('in') or 'query').lower()
        if name and where in {'query', ''} and name not in names:
            names.append(name)
    return names


def redirect_param_names(parameters):
    """Observed query parameters whose name suggests they carry a redirect target."""
    return [name for name in query_param_names(parameters) if name.lower() in REDIRECT_PARAMS]


def with_single_query(url, name, value):
    """`url` (already query-free) with exactly one parameter set, for a deterministic probe."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode({name: value}), ''))


def _headers(response):
    return {str(k).lower(): str(v) for k, v in (response.get('headers') or {}).items()}


def _redirect_host(location):
    """Host a Location value points to, handling scheme-relative `//host/...` targets."""
    loc = str(location or '').strip()
    if loc.startswith('//'):
        loc = 'http:' + loc
    try:
        return (urlsplit(loc).hostname or '').lower()
    except ValueError:
        return ''


def open_redirect_hit(response, probe_host=REDIRECT_PROBE_HOST):
    """True when a 3xx Location sends the browser to the attacker-controlled probe host."""
    status = int(response.get('status') or 0)
    if not 300 <= status < 400:
        return None
    location = _headers(response).get('location', '')
    if location and _redirect_host(location) == probe_host.lower():
        return {'where': 'location', 'detail': location[:200]}
    return None


def reflection_hit(response, marker=REFLECTION_MARKER):
    """The injected marker reflected unencoded in the body (a candidate reflection sink)."""
    body = str(response.get('body') or '')[:MAX_BODY]
    if marker not in body:
        return None
    ctype = _headers(response).get('content-type', '').lower()
    index = body.find(marker)
    context = body[max(0, index - 40):index + len(marker) + 40]
    return {'content_type': ctype, 'html': 'html' in ctype, 'context': context}


def forwarded_host_hit(response, probe_host=FORWARDED_HOST_PROBE):
    """The controlled X-Forwarded-Host value reflected into a Location or the body."""
    headers = _headers(response)
    location = headers.get('location', '')
    if probe_host.lower() in location.lower():
        return {'where': 'location', 'detail': location[:200]}
    body = str(response.get('body') or '')[:MAX_BODY].lower()
    if probe_host.lower() in body:
        index = body.find(probe_host.lower())
        return {'where': 'body', 'detail': body[max(0, index - 40):index + len(probe_host) + 40]}
    return None
