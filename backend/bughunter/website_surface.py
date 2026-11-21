"""Bounded extraction of website routes from observed public responses."""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree

from .policy import canonical_url

MAX_DOCUMENT = 500_000
MAX_ENDPOINTS = 800
METHODS = {'GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'TRACE'}


class SurfaceHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.routes, self.scripts, self.inline = [], [], []
        self.form = None
        self.in_script = False
        self.inline_chars = 0
        self.base_href = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'base' and attrs.get('href') and self.base_href is None:
            self.base_href = attrs['href']
        if tag == 'a' and attrs.get('href'):
            self.routes.append((attrs['href'], 'GET', 'link', []))
        if tag == 'script':
            self.in_script = not attrs.get('src')
            if attrs.get('src'):
                self.scripts.append(attrs['src'])
        if tag == 'link' and attrs.get('href') and attrs.get('rel') in {'modulepreload', 'manifest'}:
            self.scripts.append(attrs['href'])
        if tag == 'form':
            self.form = [attrs.get('action') or '', str(attrs.get('method') or 'GET').upper(), 'form', []]
        if tag in {'input', 'select', 'textarea'} and self.form is not None and attrs.get('name') and len(self.form[3]) < 50:
            self.form[3].append({'name': str(attrs['name'])[:80], 'in': 'query' if self.form[1] == 'GET' else 'body'})

    def handle_endtag(self, tag):
        if tag == 'form' and self.form is not None:
            self.routes.append(tuple(self.form))
            self.form = None
        if tag == 'script':
            self.in_script = False

    def handle_data(self, data):
        if self.in_script and self.inline_chars < MAX_DOCUMENT:
            self.inline.append(data)
            self.inline_chars += len(data)


def script_routes(body):
    """Only literal request calls establish a method; dynamic expressions stay unresolved."""
    for match in re.finditer(r'\bfetch\s*\(\s*([\x27"`])(?P<url>[^\x27"`\n]{1,1500})\1', body):
        tail = body[match.end():match.end() + 700].lstrip()
        options = re.match(r',\s*\{([^{}]{0,600})\}', tail)
        method = 'GET' if tail.startswith(')') else 'UNKNOWN'
        if options and '...' not in options[1]:
            literal = re.search(r'\bmethod\s*:\s*[\x27"]([A-Za-z]+)[\x27"]', options[1])
            method = literal[1].upper() if literal else 'UNKNOWN' if 'method' in options[1] else 'GET'
        yield match['url'], method, 'script', []
    for match in re.finditer(r'\b(?:axios|api)\.(get|post|put|patch|delete|head|options)\s*\(\s*([\x27"`])([^\x27"`\n]{1,1500})\2', body):
        yield match[3], match[1].upper(), 'script', []
    for match in re.finditer(r'\.open\s*\(\s*[\x27"]([A-Za-z]+)[\x27"]\s*,\s*([\x27"])([^\x27"\n]{1,1500})\2', body):
        yield match[3], match[1].upper(), 'script', []
    for match in re.finditer(r'\b(?:import|export)\s+(?:[^;\n]{0,100}?\s+from\s+)?[\x27"]([^\x27"\n]{1,1000}\.js)[\x27"]', body):
        yield match[1], 'GET', 'script_import', []
    for match in re.finditer(r'\bimport\s*\(\s*[\x27"]([^\x27"\n]{1,1000}\.js)[\x27"]\s*\)', body):
        yield match[1], 'GET', 'script_import', []


def extract_routes(url, response):
    """Return bounded candidates. Source content never grants target scope."""
    body = str(response.get('body') or '')[:MAX_DOCUMENT]
    headers = {str(k).lower(): str(v) for k, v in (response.get('headers') or {}).items()}
    ctype, path = headers.get('content-type', '').lower(), urlsplit(url).path.lower()
    candidates = []
    if 'html' in ctype:
        parser = SurfaceHTML()
        parser.feed(body)
        document_base = urljoin(url, parser.base_href or '')
        candidates.extend((urljoin(document_base, raw), method, kind, parameters) for raw, method, kind, parameters in parser.routes)
        candidates.extend((urljoin(document_base, src), 'GET', 'script_asset', []) for src in parser.scripts)
        for script in parser.inline:
            candidates.extend((urljoin(document_base, raw), method, kind, parameters) for raw, method, kind, parameters in script_routes(script))
    if 'javascript' in ctype or path.endswith(('.js', '.mjs')):
        candidates.extend(script_routes(body))
    if path.endswith('/robots.txt'):
        for line in body.splitlines()[:3000]:
            key, _, value = line.partition(':')
            if key.lower().strip() in {'sitemap', 'allow', 'disallow'} and value.strip():
                candidates.append((value.split('#')[0].strip(), 'GET', 'robots_' + key.lower().strip(), []))
    if ('xml' in ctype or path.endswith('.xml')) and not re.search(r'<!DOCTYPE|<!ENTITY', body, re.IGNORECASE):
        try:
            root = ElementTree.fromstring(body)
            for element in root.iter():
                if element.tag.rsplit('}', 1)[-1] == 'loc' and element.text:
                    candidates.append((element.text.strip(), 'GET', 'sitemap', []))
                    if len(candidates) >= MAX_ENDPOINTS:
                        break
        except ElementTree.ParseError:
            pass
    if 'json' in ctype or path.endswith('.json'):
        try:
            doc = json.loads(body)
        except (ValueError, RecursionError):
            doc = None
        if isinstance(doc, dict) and ('openapi' in doc or 'swagger' in doc) and isinstance(doc.get('paths'), dict):
            server = urlunsplit((*urlsplit(url)[:2], '/', '', ''))
            servers = doc.get('servers')
            if isinstance(servers, list) and servers and isinstance(servers[0], dict) and isinstance(servers[0].get('url'), str):
                server = urljoin(url, servers[0]['url']).rstrip('/') + '/'
            elif isinstance(doc.get('basePath'), str):
                server = urljoin(server, doc['basePath']).rstrip('/') + '/'
            for route, operations in list(doc['paths'].items())[:MAX_ENDPOINTS]:
                if not isinstance(route, str) or not isinstance(operations, dict):
                    continue
                for method, details in operations.items():
                    if method.upper() not in METHODS or not isinstance(details, dict):
                        continue
                    params = []
                    for group in (operations.get('parameters', []), details.get('parameters', [])):
                        for param in group[:50] if isinstance(group, list) else []:
                            if isinstance(param, dict) and isinstance(param.get('name'), str):
                                params.append({'name': param['name'][:80], 'in': str(param.get('in') or '')[:20], 'required': bool(param.get('required'))})
                    candidates.append((server + route.lstrip('/'), method.upper(), 'openapi', params))
    return candidates[:MAX_ENDPOINTS]


def endpoint(raw, base, method, source, evidence_ids, parameters):
    """Never store credential/query values, and never invent template substitutions."""
    if not isinstance(raw, str) or len(raw) > 2048 or raw.startswith(('#', 'javascript:', 'data:', 'mailto:', 'tel:')):
        return None
    try:
        original = urljoin(base, raw)
        parsed = urlsplit(original)
        normalized = canonical_url(original)
        parts = urlsplit(normalized)
        query_names = [{'name': key[:80], 'in': 'query'} for key, _ in parse_qsl(parts.query, max_num_fields=50)]
        clean = urlunsplit((parts.scheme, parts.netloc, parts.path, '', ''))
    except (TypeError, ValueError):
        return None
    method = method if method in METHODS else 'UNKNOWN'
    return {'url': clean, 'path': parts.path, 'method': method, 'status': 'discovered',
            'parameters': (parameters + query_names)[:50], 'has_query': bool(parsed.query),
            'templated': bool(re.search(r'\{|\$\{|(?:^|/):[A-Za-z_]', raw)),
            'sources': [{'url': base, 'kind': source, 'evidence_ids': evidence_ids}], 'evidence_ids': []}


def response_checks(url, response):
    headers = {str(k).lower(): str(v) for k, v in (response.get('headers') or {}).items()}
    body = str(response.get('body') or '')[:MAX_DOCUMENT]
    issues = []
    if 500 <= int(response.get('status') or 0) < 600:
        issues.append({'kind': 'errors', 'title': 'Server error response observed', 'detail': 'The requested route returned a server error; inspect the saved response and server logs.'})
    if re.search(r'<title>\s*Index of\b', body, re.IGNORECASE) and re.search(r'Parent Directory|\?C=N;O=', body):
        issues.append({'kind': 'exposure', 'title': 'Directory index observed', 'detail': 'A directory listing is visible. Review whether the listed files are intended to be public.'})
    if re.search(r'Traceback \(most recent call last\)|(?:SQLSTATE\[|Fatal error: Uncaught|org\.springframework\..*Exception)', body):
        issues.append({'kind': 'exposure', 'title': 'Verbose error details observed', 'detail': 'The response includes stack trace or database error syntax. Sensitive details and impact require review.'})
    if headers.get('access-control-allow-origin') == '*' and headers.get('access-control-allow-credentials', '').lower() == 'true':
        issues.append({'kind': 'cors', 'title': 'Wildcard CORS with credentials advertised', 'detail': 'This header combination is rejected by browsers for credentialed reads; review the intended CORS configuration.'})
    return issues
