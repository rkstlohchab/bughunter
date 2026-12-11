import { useId, useState } from 'react';
import { httpText, rpc } from './api';
import type { RecordData as Row } from './api';
import { Button } from './components';

function SavedResponse({ evidenceId }: { evidenceId: string }) {
  const [response, setResponse] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [visible, setVisible] = useState(false);
  const previewId = useId();

  async function toggle() {
    if (response) { setVisible(!visible); return; }
    setLoading(true);
    setError('');
    try {
      const receipt = await rpc('traffic.get', { id: evidenceId });
      const text = httpText(receipt.response);
      setResponse(text.length > 12000 ? `${text.slice(0, 12000)}\n\nPreview ends at 12,000 characters.` : text);
      setVisible(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'The saved response could not be loaded.');
    } finally {
      setLoading(false);
    }
  }

  return <div className="website-qa-response">
    <Button onClick={() => void toggle()} disabled={loading} aria-expanded={visible} aria-controls={previewId}>
      {loading ? 'Loading…' : visible ? 'Hide saved response' : 'View saved response'}
    </Button>
    <pre id={previewId} hidden={!visible}>{response}</pre>
    {error && <p role="alert">{error}</p>}
  </div>;
}

function WebsiteQaResults({ result, status }: { result: Row; status: string }) {
  const checks: Row[] = result.checks || [];
  const pages: Row[] = result.pages || [];
  const summary = result.qa_summary || {};
  const counts = summary.counts || {};
  const groups: Row[] = summary.check_groups || [];
  const issues: Row[] = summary.issues || [];
  const tools: string[] = summary.tools || [];
  const responses = Object.entries(summary.responses || {});
  const failed = checks.filter(check => check.outcome === 'failed');
  const working = ['queued', 'starting', 'running', 'cancelling'].includes(status);

  return <section className="website-qa-results" aria-label="Website QA results">
    <div className="website-qa-overview">
      <strong>{working ? 'Checks in progress' : '0 confirmed vulnerabilities'}</strong>
      <p>{counts.passed || 0} passed · {counts.failed || 0} failed · {counts.skipped || 0} skipped</p>
      <p>{result.requests_sent || 0} requests sent{responses.map(([code, count]) => ` · ${count} × HTTP ${code}`)}</p>
      {result.limited && <p>The crawl reached its page budget.</p>}
      {!!result.skipped && <p>{result.skipped} links or requests excluded by scope or crawl limits.</p>}
    </div>
    <div>
      <h3>Tools and checks</h3>
      {!!tools.length && <ul>{tools.map(tool => <li key={tool}>{tool}</li>)}</ul>}
      <p>App-generated report from built-in checks.</p>
      {result.browser_requested ? !result.public_render && <p>{result.render_error || 'Browser requested. No browser result saved yet.'}</p>
        : <p>Browser rendering was not requested.</p>}
    </div>
    <div>
      <h3>Observations</h3>
      {failed.slice(0, 5).map((check, index) => <p key={index}><strong>{check.url}</strong> · {check.detail}</p>)}
      {failed.length > 5 && <p>See Checks and evidence for all {failed.length} failures.</p>}
      {issues.map(issue => <details className="chat-task-details" key={`${issue.kind}-${issue.title}`}>
        <summary>{issue.title} · {issue.paths.length} page(s)</summary>
        <p>{issue.recommendation}</p><p>Affected paths: {issue.paths.join(', ')}</p>
        <small>Evidence: {issue.evidence_ids.join(', ')}</small>
      </details>)}
      {!failed.length && !issues.length && !working && <p>{summary.configuration_reviewed_pages == null
        ? 'This run did not save a configuration review.'
        : summary.configuration_reviewed_pages ? 'No issues were observed by the passive configuration checks.' : 'No successful responses were available for configuration review.'}</p>}
    </div>
    <div>
      <h3>Coverage gaps</h3>
      <ul>{(summary.coverage_limits || []).map((item: string) => <li key={item}>{item}</li>)}</ul>
    </div>
    {!!pages.length && <details className="chat-task-details"><summary>Saved responses ({pages.length})</summary>
      <div className="website-audit-pages">{pages.map((page, index) => <div className="website-audit-page" key={page.action_id || index}>
        <strong>HTTP {page.status}</strong><span>GET {page.path}</span><small>{page.content_type}</small>
        {!!page.evidence_ids?.length && <SavedResponse evidenceId={page.evidence_ids[0]}/>}
      </div>)}</div>
    </details>}
    {!!checks.length && <details className="chat-task-details"><summary>Checks and evidence ({checks.length})</summary>
      <div className="website-audit-pages">
        {groups.map(group => <p key={group.name}>{group.name} · {group.passed || 0} passed · {group.failed || 0} failed · {group.skipped || 0} skipped</p>)}
        {checks.map((check, index) => <div className="website-audit-page" key={index}>
          <strong>{check.name} · {check.outcome}</strong><span>{check.url}</span><small>{check.detail}</small>
          {!!check.evidence_ids?.length && <small>Evidence: {check.evidence_ids.join(', ')}</small>}
        </div>)}
      </div>
    </details>}
  </section>;
}

export default function WebsiteScanResults({ result, status = 'completed' }: { result: Row; status?: string }) {
  const [filter, setFilter] = useState('');
  const endpoints: Row[] = result.endpoints || [];
  if (result.routine_qa) return <WebsiteQaResults result={result} status={status}/>;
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
