"""Readable scan conclusions derived only from saved observations."""
from collections import Counter

FIXES = {
    'Content Security Policy header not observed': ('low', 'Add a tested Content-Security-Policy to HTML responses to reduce script-injection impact.'),
    'X-Content-Type-Options header not observed': ('low', 'Serve correct Content-Type headers and add X-Content-Type-Options: nosniff.'),
    'Framing restriction not observed': ('low', 'Use CSP frame-ancestors to restrict embedding where clickjacking could affect users.'),
    'Explicit Referrer-Policy not observed': ('info', 'Set an explicit Referrer-Policy appropriate for your application.'),
    'HSTS header not observed': ('low', 'Evaluate Strict-Transport-Security after verifying HTTPS across the host.'),
    'Credentialed CORS reflects an unrelated origin': ('medium', 'Allow only trusted origins; check authenticated responses using a controlled test account.'),
    'Directory index observed': ('medium', 'Disable directory listing or explicitly restrict the listed files.'),
    'Verbose error details observed': ('medium', 'Return generic errors and keep stack traces in server-side logs.'),
}


def outcome(result, status='completed'):
    groups = {}
    valid_paths = {p.get('path') for p in result.get('pages', []) if 200 <= int(p.get('status') or 0) < 400}
    for item in result.get('observations', []):
        if result.get('pages') and item.get('kind') == 'configuration' and item.get('path') not in valid_paths:
            continue
        key = (item.get('kind', 'review'), item.get('title', 'Review item'))
        severity, fix = FIXES.get(key[1], ('info', 'Review the saved response and verify the intended application behavior.'))
        row = groups.setdefault(key, {'title': key[1], 'kind': key[0], 'severity': severity,
            'classification': 'configuration_warning' if key[0] == 'configuration' else 'unconfirmed_issue',
            'detail': item.get('detail', ''), 'recommendation': fix, 'paths': [], 'evidence_ids': []})
        if item.get('path') not in row['paths']:
            row['paths'].append(item.get('path', '/'))
        row['evidence_ids'] = list(dict.fromkeys(row['evidence_ids'] + item.get('evidence_ids', [])))
    rows = list(groups.values())
    endpoints = result.get('endpoints', [])
    skipped = Counter(row.get('skip_reason', 'other') for row in endpoints if row.get('status') == 'skipped')
    return {'status': status, 'confirmed_vulnerabilities': 0, 'unique_issues': len(rows), 'issues': rows,
        'conclusion': ('No exploitable vulnerability was demonstrated by these checks. '
                       + (f'{len(rows)} distinct configuration warnings or unconfirmed issues need review.' if rows else 'No issues were observed by the checks that ran.')),
        'coverage': {'observed_urls': len(result.get('pages', [])), 'requests': result.get('requests_sent', 0),
            'discovered_endpoints': len(endpoints), 'observed_endpoints': sum(row.get('status') == 'observed' for row in endpoints),
            'checks': len(result.get('checks', [])), 'limited': bool(result.get('limited')), 'skipped': dict(skipped)},
        'not_tested': ['Authenticated access and account isolation', 'Payment, checkout and other state-changing business rules',
                       'SQL injection, XSS execution and other exploit validation', 'Routes outside the scan budget or approved GET scope']}


def markdown(result, status='completed'):
    summary = outcome(result, status)
    coverage = summary['coverage']
    lines = ['## Website scan result', summary['conclusion'], '',
        f"**Coverage:** {coverage['observed_urls']} URLs checked, {coverage['requests']} requests, {coverage['discovered_endpoints']} endpoint candidates, {coverage['checks']} checks."]
    if status != 'completed':
        lines.append(f'**The scan is {status}; results below cover only the completed requests.**')
    if coverage['limited']:
        lines.append('**Coverage is incomplete:** the configured URL or request limit was reached.')
    if summary['issues']:
        lines += ['', '### Findings to review']
        for issue in summary['issues']:
            lines += [f"- **{issue['title']}** — {issue['severity']}; {len(issue['paths'])} affected URL(s).",
                      '  ' + issue['recommendation']]
    lines += ['', '**Not tested:** ' + '; '.join(summary['not_tested']) + '.',
              'Open the scan details for affected URLs, check results and request evidence.']
    return '\n'.join(lines)
