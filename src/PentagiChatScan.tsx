import { useEffect, useState } from 'react';
import { RefreshCw, Square } from 'lucide-react';
import { rpc } from './api';
import { Button } from './components';

export type PentagiLaunch = { id: string; project_id: string; flow_id: string; title: string; status: string; targets: string[]; updated_at?: string; last_error?: string };
const active = (status: string) => ['created', 'running', 'waiting'].includes(status);

export default function PentagiChatScan({ sessionId, initial, stopped }: { sessionId: string; initial: PentagiLaunch; stopped: boolean }) {
  const [launch, setLaunch] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!stopped) return;
    let live = true;
    void rpc<PentagiLaunch>('chat.pentagi_status', { id: sessionId, launch_id: initial.id })
      .then(value => { if (live) setLaunch(value); })
      .catch(err => { if (live) setError(err instanceof Error ? err.message : String(err)); });
    return () => { live = false; };
  }, [sessionId, initial.id, stopped]);

  useEffect(() => {
    if (!active(launch.status) || busy || stopped) return;
    let live = true;
    const timer = setTimeout(() => {
      void rpc<PentagiLaunch>('chat.pentagi_status', { id: sessionId, launch_id: launch.id })
        .then(value => { if (live) { setLaunch(value); setError(''); } })
        .catch(err => { if (live) setError(err instanceof Error ? err.message : String(err)); });
    }, 1500);
    return () => { live = false; clearTimeout(timer); };
  }, [sessionId, launch, busy, stopped]);

  async function update(stop: boolean) {
    if (busy) return;
    setBusy(true); setError('');
    try {
      setLaunch(await rpc<PentagiLaunch>(stop ? 'chat.pentagi_stop' : 'chat.pentagi_status', { id: sessionId, launch_id: launch.id }));
    } catch (err) { setError(err instanceof Error ? err.message : String(err)); }
    finally { setBusy(false); }
  }

  return <section className="rt-card" aria-label="PentAGI chat scan">
    <p role="status">PentAGI flow {launch.flow_id} · {launch.status}</p>
    <p>{launch.title}</p>
    <p>{(launch.targets || []).join(', ')}</p>
    <div className="button-group wrap">
      <Button icon={RefreshCw} disabled={busy} onClick={() => void update(false)}>Refresh PentAGI status</Button>
      {active(launch.status) && <Button icon={Square} disabled={busy} onClick={() => void update(true)}>Stop PentAGI scan</Button>}
    </div>
    {(error || launch.last_error) && <p role="alert">{error || launch.last_error}</p>}
  </section>;
}
