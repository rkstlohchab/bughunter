import { useState } from 'react';
import type { RecordData as Row } from './api';

export default function WebsiteScanResults({ result }: { result: Row }) {
  const [filter, setFilter] = useState('');
  const endpoints: Row[] = result.endpoints || [];
  if (!result.discovery_enabled) return null;
  const visible = endpoints.filter(row => `${row.method} ${row.url} ${row.skip_reason || ''}`.toLowerCase().includes(filter.toLowerCase()));
  return <section aria-label="Website endpoint inventory">
    {result.outcome ? <section aria-label="Scan conclusion">
      <h3>{['starting','running'].includes(result.outcome.status)?'Scan in progress':'Scan result'}</h3><p>{result.outcome.conclusion}</p>
      <p>{result.outcome.coverage.observed_urls} URLs checked · {result.outcome.coverage.discovered_endpoints} endpoint candidates · {result.outcome.unique_issues} distinct review items</p>
      <div className="website-audit-pages">{result.outcome.issues.map((issue: Row) => <div className="website-audit-page" key={`${issue.kind}-${issue.title}`}>
        <strong>{issue.title} · {issue.severity}</strong><span>{issue.recommendation}</span><small>{issue.paths.length} affected URLs · {issue.classification.replaceAll('_',' ')}</small>
        <details><summary>Affected URLs and evidence</summary><p>{issue.paths.join(', ')}</p><small>{issue.evidence_ids.join(', ')}</small></details>
      </div>)}</div>
      <details><summary>What was not tested</summary><ul>{result.outcome.not_tested.map((item: string) => <li key={item}>{item}</li>)}</ul></details>
    </section> : <p>{result.summary}</p>}
    {result.limited && <p role="status">The scan reached its URL or request budget. Remaining endpoints are listed as skipped.</p>}
    <label className="field"><span>Filter endpoints</span><input value={filter} onChange={event => setFilter(event.target.value)} placeholder="Path, method or skip reason" /></label>
    <details className="advanced-options"><summary>Routes and endpoints ({endpoints.length})</summary>
      <div className="website-audit-pages">{visible.map(row => <div className="website-audit-page" key={`${row.method}-${row.url}`}>
        <strong>{row.method} · {row.response_status || row.status}</strong><span>{row.url}</span>
        <small>{row.skip_reason || 'Observed through the gateway'} · Sources: {(row.sources || []).map((source: Row) => source.kind).join(', ')}</small>
        {!!row.parameters?.length && <small>Parameters: {row.parameters.map((param: Row) => `${param.in}: ${param.name}`).join(', ')}</small>}
        <small>Evidence: {[...new Set([...(row.evidence_ids || []), ...(row.sources || []).flatMap((source: Row) => source.evidence_ids || [])])].join(', ') || 'Not fetched'}</small>
      </div>)}</div>
    </details>
    <details className="advanced-options"><summary>Executed checks ({result.checks?.length || 0})</summary>
      <div className="website-audit-pages">{(result.checks || []).map((check: Row, index: number) => <div className="website-audit-page" key={index}>
        <strong>{check.name} · {check.outcome}</strong><span>{check.url}</span><small>{check.detail} Evidence: {(check.evidence_ids || []).join(', ')}</small>
      </div>)}</div>
    </details>
  </section>;
}
