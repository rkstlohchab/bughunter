"""Fold nuclei template observations into the scanner's finding pipeline.

Pure functions over the adapter's parsed JSONL output. The adapter (ToolService.nuclei)
owns execution through the policy gateway; here we only classify what it returned:
low+ severity matches become review findings, info/metadata becomes a tech fingerprint.
nuclei matches can false-positive, so every finding stays a hypothesis with a re-run recipe.
"""
from __future__ import annotations

FINDING_SEVERITIES = {'low', 'medium', 'high', 'critical'}


def tech_fingerprint(observations):
    """Server / X-Powered-By style values extracted by the curated metadata template."""
    tech = []
    for obs in observations or []:
        for value in (obs.get('extracted-results') or []):
            value = str(value)[:120]
            if value and value not in tech:
                tech.append(value)
    return tech[:40]


def nuclei_issues(observations):
    """Map low+ severity nuclei matches to scanner issue items (kind 'nuclei').

    Each item carries its own severity, confidence, and verification recipe so it ranks
    and reports exactly like a native finding. info-severity metadata is not a finding.
    """
    issues = []
    for obs in observations or []:
        info = obs.get('info') or {}
        severity = str(info.get('severity') or 'info').lower()
        if severity not in FINDING_SEVERITIES:
            continue
        template_id = str(obs.get('template-id') or obs.get('templateID') or '')[:120]
        name = str(info.get('name') or template_id or 'template match')[:140]
        matched = str(obs.get('matched-at') or obs.get('matched_at') or obs.get('host') or '')[:300]
        extracted = ', '.join(str(x)[:80] for x in (obs.get('extracted-results') or [])[:5])
        detail = (f"Nuclei template '{template_id}' matched at {matched}."
                  + (f" Extracted: {extracted}." if extracted else ''))
        issues.append({
            'kind': 'nuclei', 'title': f"Nuclei: {name}", 'severity': severity, 'confidence': 'tentative',
            'detail': detail, 'matched_at': matched, 'template_id': template_id,
            'verification': ['Re-run only this template and read the match:',
                             f"  nuclei -id {template_id} -u {matched} -proxy <your gateway> -jsonl"],
            'confirms_real': ("Real if the matched condition is a genuine issue in this application's context. "
                              "Nuclei can false-positive, so confirm the saved response against the template's logic before acting."),
            'impact': f"As described by nuclei template '{template_id}' (reported severity: {severity}); confirm exploitability in context.",
        })
    return issues
