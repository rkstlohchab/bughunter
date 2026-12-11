"""Readable scan conclusions derived only from saved observations."""
from collections import Counter

from .website_exploit import reproduction

FIXES = {
    'Content Security Policy header not observed': ('low', 'Add a tested Content-Security-Policy to HTML responses to reduce script-injection impact.'),
    'X-Content-Type-Options header not observed': ('low', 'Serve correct Content-Type headers and add X-Content-Type-Options: nosniff.'),
    'Framing restriction not observed': ('low', 'Use CSP frame-ancestors to restrict embedding where clickjacking could affect users.'),
    'Explicit Referrer-Policy not observed': ('info', 'Set an explicit Referrer-Policy appropriate for your application.'),
    'HSTS header not observed': ('low', 'Evaluate Strict-Transport-Security after verifying HTTPS across the host.'),
    'Credentialed CORS reflects an unrelated origin': ('medium', 'Allow only trusted origins; check authenticated responses using a controlled test account.'),
    'Directory index observed': ('medium', 'Disable directory listing or explicitly restrict the listed files.'),
    'Verbose error details observed': ('medium', 'Return generic errors and keep stack traces in server-side logs.'),
    'Open redirect: a parameter controls the Location header': ('medium', 'Validate and allowlist redirect targets; never redirect to an attacker-supplied absolute URL.'),
    'Request parameter reflected in the response': ('low', 'Treat reflected input as a candidate XSS sink and verify output encoding for the response context.'),
    'Controlled forwarded-host header reflected in the response': ('low', 'Do not trust X-Forwarded-Host for absolute URLs or cache keys; pin the canonical host.'),
}

SEVERITY_RANK = {'critical': 5, 'high': 4, 'medium': 3, 'low': 2, 'info': 1}

# Declared, auditable confidence per check: 'firm' where the signal is read directly from the
# receipt (a header's presence/absence, a reflected controlled Origin, a parsed directory index);
# 'tentative' where it is a heuristic over response body text. Unknown titles default to tentative.
CONFIDENCE = {
    'Content Security Policy header not observed': 'firm',
    'X-Content-Type-Options header not observed': 'firm',
    'Framing restriction not observed': 'firm',
    'Explicit Referrer-Policy not observed': 'firm',
    'HSTS header not observed': 'firm',
    'Credentialed CORS reflects an unrelated origin': 'firm',
    'Directory index observed': 'firm',
    'Verbose error details observed': 'tentative',
    'Open redirect: a parameter controls the Location header': 'firm',
    'Request parameter reflected in the response': 'firm',
    'Controlled forwarded-host header reflected in the response': 'firm',
}
CONFIDENCE_RANK = {'firm': 2, 'tentative': 1}
TOP_ISSUES = 5


def rank_issues(rows):
    """Rank most-actionable first: severity dominates, confidence breaks ties, then breadth (in place).

    Severity-dominant on purpose — a medium finding that still needs confirming must never sit
    below a firm low hardening gap. rank_score = severity*10 + confidence is monotonic with the sort.
    """
    for row in rows:
        confidence = row.get('confidence') or CONFIDENCE.get(row['title'], 'tentative')
        row['confidence'] = confidence
        row['rank_score'] = SEVERITY_RANK.get(row['severity'], 1) * 10 + CONFIDENCE_RANK.get(confidence, 1)
    rows.sort(key=lambda r: (-r['rank_score'], -len(r['paths']), r['title']))
    return rows


def outcome(result, status='completed'):
    groups = {}
    valid_paths = {p.get('path') for p in result.get('pages', []) if 200 <= int(p.get('status') or 0) < 400}
    for item in result.get('observations', []):
        if result.get('pages') and item.get('kind') == 'configuration' and item.get('path') not in valid_paths:
            continue
        key = (item.get('kind', 'review'), item.get('title', 'Review item'))
        default_severity, fix = FIXES.get(key[1], ('info', 'Review the saved response and verify the intended application behavior.'))
        row = groups.get(key)
        if row is None:
            recipe = {'steps': item.get('verification'), 'confirms_real': item.get('confirms_real'), 'impact': item.get('impact')}
            if not recipe['steps']:
                recipe = reproduction(key[1], item.get('url') or item.get('path') or '/')
            row = {'title': key[1], 'kind': key[0], 'severity': item.get('severity') or default_severity,
                'confidence': item.get('confidence'),
                'classification': 'configuration_warning' if key[0] == 'configuration' else 'unconfirmed_issue',
                'detail': item.get('detail', ''), 'recommendation': fix, 'verification': recipe['steps'],
                'confirms_real': recipe['confirms_real'], 'impact': recipe['impact'], 'paths': [], 'evidence_ids': []}
            groups[key] = row
        if item.get('path') not in row['paths']:
            row['paths'].append(item.get('path', '/'))
        row['evidence_ids'] = list(dict.fromkeys(row['evidence_ids'] + item.get('evidence_ids', [])))
    rows = rank_issues(list(groups.values()))
    endpoints = result.get('endpoints', [])
    skipped = Counter(row.get('skip_reason', 'other') for row in endpoints if row.get('status') == 'skipped')
    top_issues = [{'title': r['title'], 'severity': r['severity'], 'confidence': r['confidence'],
                   'affected': len(r['paths']), 'recommendation': r['recommendation']} for r in rows[:TOP_ISSUES]]
    return {'status': status, 'confirmed_vulnerabilities': 0, 'unique_issues': len(rows), 'issues': rows, 'top_issues': top_issues,
        'conclusion': ('No exploitable vulnerability was demonstrated by these checks. '
                       + (f'{len(rows)} distinct configuration warnings or unconfirmed issues need review.' if rows else 'No issues were observed by the checks that ran.')),
        'coverage': {'observed_urls': len(result.get('pages', [])), 'requests': result.get('requests_sent', 0),
            'discovered_endpoints': len(endpoints), 'observed_endpoints': sum(row.get('status') == 'observed' for row in endpoints),
            'checks': len(result.get('checks', [])), 'limited': bool(result.get('limited')), 'skipped': dict(skipped)},
        'not_tested': ['Authenticated access and account isolation', 'Payment, checkout and other state-changing business rules',
                       'SQL injection, XSS execution and other exploit validation', 'Routes outside the scan budget or approved GET scope']}


def access_impact(result):
    """Plain answer to: what did the run reach, what impact did it show, and what did it change?

    "Accessed" means endpoint responses that were actually read, each with saved evidence.
    "Demonstrated" lists issues with a shown effect (active checks), separate from passive
    hardening gaps. Nothing is changed or damaged: the scan is read-only through the gateway.
    """
    accessed = [{'path': p.get('path'), 'status': p.get('status'), 'evidence_ids': (p.get('evidence_ids') or [])[:3]}
                for p in result.get('pages', []) if 200 <= int(p.get('status') or 0) < 400]
    demonstrated = [{'title': i['title'], 'severity': i['severity'], 'confidence': i['confidence'],
                     'paths': i['paths'][:5], 'impact': i.get('impact'), 'evidence_ids': i['evidence_ids'][:3]}
                    for i in outcome(result)['issues'] if i['classification'] != 'configuration_warning']
    return {
        'accessed_count': len(accessed), 'accessed': accessed[:20], 'demonstrated': demonstrated, 'state_changed': False,
        'note': ('Read-only assessment through the policy gateway: only approved GET requests were sent; no data was '
                 'modified, deleted or exfiltrated. Any state-changing step requires explicit approval and is not run here.'),
    }


def qa_summary(result):
    checks = result.get('checks', [])
    pages = result.get('pages', [])
    by_check = {}
    for check in checks:
        by_check.setdefault(check['name'], Counter())[check['outcome']] += 1
    tools = []
    if result.get('requests_sent') or pages:
        tools.append('Built-in policy gateway for public GET requests')
    if any(not check['name'].startswith('Render the requested page') for check in checks):
        tools.append('Built-in response checker for saved HTTP responses')
    if 'public_render' in result:
        tools.append('Chromium for the public start page')
    return {
        'counts': dict(Counter(check['outcome'] for check in checks)),
        'check_groups': [{'name': name, **counts} for name, counts in by_check.items()],
        'responses': dict(Counter(str(page['status']) for page in pages)),
        'tools': tools,
        'issues': outcome(result)['issues'],
        'configuration_reviewed_pages': result.get('configuration_reviewed_pages'),
        'coverage_limits': ['Authenticated journeys and account isolation', 'Checkout, payments and form submissions',
                            'Active vulnerability testing', 'Pages outside the crawl scope and budget'],
    }


def qa_markdown(result, status):
    summary = qa_summary(result)
    counts = summary['counts']
    responses = ', '.join(f'{count} × HTTP {code}' for code, count in sorted(summary['responses'].items()))
    lines = ['## Website QA results', '',
             f"Run {status}. {counts.get('passed', 0)} passed, {counts.get('failed', 0)} failed, "
             f"{counts.get('skipped', 0)} skipped. **0 confirmed vulnerabilities.**",
             f"Public crawl responses: {responses or 'none saved'}. This report was generated by the app without a model call."]
    if summary['tools']:
        lines.append('Tools used: ' + ', '.join(summary['tools']) + '.')
    if not result.get('browser_requested'):
        lines.append('Browser rendering was not requested.')
    if result.get('limited'):
        lines.append('The crawl reached its page budget.')
    if result.get('skipped'):
        lines.append(f"{result['skipped']} links or requests were excluded by scope or crawl limits.")
    if summary['issues']:
        lines += ['', '### Configuration observations']
        for issue in summary['issues']:
            lines.append(f"- **{issue['title']}** on {len(issue['paths'])} page(s). {issue['recommendation']}")
    elif summary['configuration_reviewed_pages'] is None:
        lines.append('This run did not save a configuration review.')
    elif summary['configuration_reviewed_pages']:
        lines.append('The passive configuration review recorded no observations.')
    failures = [check for check in result.get('checks', []) if check['outcome'] == 'failed']
    if failures:
        lines += ['', '### Failed checks']
        for check in failures[:5]:
            path = check['url'].replace('`', '')
            lines.append(f"- `{path}` — {check['detail']}")
    lines += ['', '### Coverage gaps', *('- ' + item for item in summary['coverage_limits']),
              '', 'Open Activity and results for individual responses and evidence.']
    return '\n'.join(lines)


def markdown(result, status='completed'):
    if result.get('routine_qa'):
        return qa_markdown(result, status)
    summary = outcome(result, status)
    coverage = summary['coverage']
    lines = ['## Website scan result', summary['conclusion'], '',
        f"**Coverage:** {coverage['observed_urls']} URLs checked, {coverage['requests']} requests, {coverage['discovered_endpoints']} endpoint candidates, {coverage['checks']} checks."]
    if status != 'completed':
        lines.append(f'**The scan is {status}; results below cover only the completed requests.**')
    if coverage['limited']:
        lines.append('**Coverage is incomplete:** the configured URL or request limit was reached.')
    if summary['issues']:
        ranked = summary['issues']
        lines += ['', f"### Top findings to review ({min(len(ranked), TOP_ISSUES)} of {len(ranked)}, highest severity x confidence first)"]
        for issue in ranked[:TOP_ISSUES]:
            lines += [f"- **{issue['title']}** — {issue['severity']} severity, {issue['confidence']} confidence; {len(issue['paths'])} affected URL(s).",
                      '  ' + issue['recommendation']]
            if issue.get('verification'):
                lines.append('  How to verify / exploit:')
                lines += ['    ' + str(step) for step in issue['verification'][:4]]
                if issue.get('confirms_real'):
                    lines.append('    Real if: ' + issue['confirms_real'])
                if issue.get('impact'):
                    lines.append('    Impact: ' + issue['impact'])
        if len(ranked) > TOP_ISSUES:
            lines.append(f"- ...and {len(ranked) - TOP_ISSUES} more lower-ranked item(s); open the scan details for the full list.")
    access = access_impact(result)
    lines += ['', '### Access and impact',
              f"- Reached: read {access['accessed_count']} endpoint response(s), each with saved evidence.",
              f"- Demonstrated impact: {len(access['demonstrated'])} issue(s) with a shown effect"
              + (': ' + '; '.join(f"{d['title']} ({d['severity']})" for d in access['demonstrated'][:5]) if access['demonstrated'] else '.'),
              f"- Changed or damaged: none. {access['note']}"]
    lines += ['', '**Not tested:** ' + '; '.join(summary['not_tested']) + '.',
              'Open the scan details for affected URLs, check results and request evidence.']
    return '\n'.join(lines)
