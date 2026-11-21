import { useEffect, useState } from 'react';
import { Play, RefreshCw, Square } from 'lucide-react';
import { rpc } from './api';
import { Button } from './components';

type Connection = { launch_available: boolean; provider: string; detail: string };
type Launch = { id: string; project_id: string; flow_id: string; status: string; title: string };
const active = (status: string) => ['created', 'running', 'waiting'].includes(status);

export default function PentagiScanLauncher({ projectId, scope = [] }: { projectId: string; scope?: string[] }) {
  const [connection, setConnection] = useState<Connection | null>(null);
  const [launch, setLaunch] = useState<Launch | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let live = true;
    setLaunch(null); setConfirmed(false); setError('');
    void rpc<Connection>('pentagi.status').then(value => { if (live) setConnection(value); })
      .catch(err => { if (live) setError(String(err)); });
    if (projectId) void rpc<Launch[]>('pentagi.launches', { project_id: projectId })
      .then(rows => { if (live) setLaunch(rows[0] || null); })
      .catch(err => { if (live) setError(String(err)); });
    return () => { live = false; };
  }, [projectId]);

  useEffect(() => {
    if (!launch || !active(launch.status) || busy) return;
    let live = true;
    const timer = setTimeout(() => {
      void rpc<Launch>('pentagi.launch_status', { project_id: projectId, launch_id: launch.id })
        .then(value => { if (live) setLaunch(value); })
        .catch(err => { if (live) setError(String(err)); });
    }, 2000);
    return () => { live = false; clearTimeout(timer); };
  }, [projectId, launch, busy]);

  async function start() {
    if (!projectId || !confirmed || busy) return;
    setBusy(true); setError('');
    try { setLaunch(await rpc<Launch>('pentagi.launch', { project_id: projectId, approved: true })); }
    catch (err) { setError(String(err)); }
    finally { setBusy(false); }
  }

  async function stop() {
    if (!launch || busy) return;
    setBusy(true); setError('');
    try { setLaunch(await rpc<Launch>('pentagi.launch_stop', { project_id: projectId, launch_id: launch.id })); }
    catch (err) { setError(String(err)); }
    finally { setBusy(false); }
  }

  async function refresh() {
    if (!launch || busy) return;
    setBusy(true); setError('');
    try { setLaunch(await rpc<Launch>('pentagi.launch_status', { project_id: projectId, launch_id: launch.id })); }
    catch (err) { setError(String(err)); }
    finally { setBusy(false); }
  }

  return <details className="advanced-options pentagi-launcher">
    <summary>PentAGI automatic scan launcher</summary>
    <p className="muted">Launches a flow on your separate PentAGI instance for the recorded project URLs, including deployed websites. Its requests run outside BugHunter's policy gateway.</p>
    {connection?.launch_available
      ? <p className="muted">PentAGI provider: {connection.provider}</p>
      : <p className="muted">Set PENTAGI_API_URL, PENTAGI_API_TOKEN and PENTAGI_MODEL_PROVIDER to enable launching.</p>}
    {!!scope.length && <p className="muted">Project scope: {scope.join(', ')}</p>}
    <label className="website-audit-consent"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
      <span>Run an automatic PentAGI scan of this project scope.</span></label>
    <div className="button-group wrap">
      <Button icon={Play} disabled={!projectId || !connection?.launch_available || !confirmed || busy || !!launch && active(launch.status)} onClick={() => void start()}>Start PentAGI scan</Button>
      {launch && <Button icon={RefreshCw} disabled={busy} onClick={() => void refresh()}>Refresh status</Button>}
      {launch && active(launch.status) && <Button icon={Square} disabled={busy} onClick={() => void stop()}>Stop PentAGI scan</Button>}
    </div>
    {error && <p role="alert" className="conversation-error">{error}</p>}
    {launch && <p role="status">PentAGI flow {launch.flow_id}: {launch.status} · {launch.title}</p>}
  </details>;
}
