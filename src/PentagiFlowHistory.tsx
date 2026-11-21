import { useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { rpc } from './api';
import { Button } from './components';

export type PentagiFlow = { id: string; title: string; status: string };

export function PentagiFlowList({ flows }: { flows: PentagiFlow[] }) {
  return <ul aria-label="Recent PentAGI flows" className="rt-list">
    {flows.map((flow, index) => <li key={flow.id || index}>
      <strong>{flow.title || 'Untitled flow'}</strong> · {flow.status || 'Unknown status'}
    </li>)}
  </ul>;
}

export default function PentagiFlowHistory() {
  const [flows, setFlows] = useState<PentagiFlow[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function loadFlows() {
    setBusy(true);
    setError('');
    setFlows(null);
    try {
      setFlows(await rpc<PentagiFlow[]>('pentagi.flows'));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return <details className="advanced-options pentagi-history">
    <summary>PentAGI flow history</summary>
    <p className="muted">Read-only summaries from the configured PentAGI instance.</p>
    <Button icon={RefreshCw} disabled={busy} onClick={() => void loadFlows()}>
      {busy ? 'Reading PentAGI flows…' : 'Read PentAGI flows'}
    </Button>
    {error && <p role="alert" className="conversation-error">{error}</p>}
    {flows?.length === 0 && <p role="status">No PentAGI flows found.</p>}
    {!!flows?.length && <PentagiFlowList flows={flows}/>}
  </details>;
}
