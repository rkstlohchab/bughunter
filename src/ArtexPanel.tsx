import { useCallback, useEffect, useRef, useState } from 'react';
import { Download, Link, Network, Pause, Play, RefreshCw } from 'lucide-react';
import { rpc, pretty } from './api';
import type { RecordData as Row } from './api';
import { Button, Code, Empty, Field, Modal, Status } from './components';
import ChatContent from './ChatContent';

const TABS = ['Activity', 'Findings', 'Exploration graph', 'Asset graph', 'Coverage', 'Approvals', 'Traffic', 'Report'] as const;
type Tab = typeof TABS[number];
const RESOURCES: Partial<Record<Tab, string>> = { Activity: 'activity', Findings: 'findings', 'Exploration graph': 'graph', 'Asset graph': 'assets', Coverage: 'coverage' };
const errorText = (error: unknown) => error instanceof Error ? error.message : String(error);
const list = (data: any, key = 'items'): Row[] => Array.isArray(data) ? data : Array.isArray(data?.[key]) ? data[key] : [];

export function downloadArtex(filename: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/markdown;charset=utf-8' }));
  const anchor = document.createElement('a'); anchor.href = url; anchor.download = filename;
  anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function ArtexGraph({ data }: { data: Row }) {
  const [selected, setSelected] = useState<Row | null>(null);
  useEffect(() => setSelected(null), [data]);
  const nodes: Row[] = list(data, 'nodes').map(node => ({ ...node, id: node.id ?? node.key }));
  const edges = list(data, 'edges');
  // A bounded overview keeps even a 2,000-node service graph responsive.
  const visible = nodes.slice(0, 80);
  const kinds = [...new Set(visible.map(node => String(node.type || node.kind || 'asset')))];
  const positions = new Map<string, { x: number; y: number }>();
  const counts = new Map<string, number>();
  for (const node of visible) {
    const kind = String(node.type || node.kind || 'asset');
    const index = counts.get(kind) || 0; counts.set(kind, index + 1);
    positions.set(String(node.id), { x: 100 + kinds.indexOf(kind) * 190, y: 65 + index * 70 });
  }
  const height = Math.max(200, ...[...counts.values()].map(count => count * 70 + 35));
  const width = Math.max(400, kinds.length * 190);
  return <section aria-label="advanced engine graph">
    <p className="muted">{nodes.length} nodes · {edges.length} edges. Select a node to inspect its evidence.{nodes.length > 80 && ' Showing the first 80 nodes; download the full snapshot below.'}</p>
    <div className="artex-graph-scroll">
      <svg className="artex-graph" viewBox={`0 0 ${width} ${height}`} style={{ minWidth: width }} role="group" aria-label="Graph nodes and relationships">
        {edges.map((edge, index) => {
          const from = positions.get(String(edge.src ?? edge.source ?? edge.from));
          const to = positions.get(String(edge.dst ?? edge.target ?? edge.to));
          return from && to ? <line key={index} x1={from.x} y1={from.y} x2={to.x} y2={to.y}><title>{String(edge.rel || edge.relation || 'related')}</title></line> : null;
        })}
        {kinds.map((kind, index) => <text key={kind} x={100 + index * 190} y={20} textAnchor="middle">{kind.replaceAll('_', ' ')}</text>)}
        {visible.map(node => {
          const point = positions.get(String(node.id))!;
          const label = String(node.label || node.summary || node.name || node.id);
          return <g key={String(node.id)} role="button" tabIndex={0} aria-label={`Inspect node ${node.id}: ${label}`} aria-pressed={selected?.id === node.id}
            onClick={() => setSelected(node)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); setSelected(node); } }}>
            <title>{label}</title><rect x={point.x - 80} y={point.y - 20} width={160} height={40} rx={8} className={selected?.id === node.id ? 'selected' : ''}/>
            <text x={point.x} y={point.y + 5} textAnchor="middle">{label.length > 20 ? label.slice(0, 19) + '…' : label}</text>
          </g>;
        })}
      </svg>
    </div>
    {selected && <Code label={`Node ${selected.id}`} value={selected}/>}
    {!nodes.length && <p>No graph nodes have been recorded yet.</p>}
    <Button icon={Download} onClick={() => downloadArtex('artex-graph.json', pretty(data))}>Download full graph snapshot</Button>
  </section>;
}

export function ArtexConnection({ onConnected }: { onConnected?: () => void }) {
  const [status, setStatus] = useState<Row | null>(null);
  const [origin, setOrigin] = useState('http://127.0.0.1:8787');
  const [credential, setCredential] = useState('');
  const [credentialType, setCredentialType] = useState('password');
  const [caBundle, setCaBundle] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [probe, setProbe] = useState<Row | null>(null);
  useEffect(() => {
    let alive = true;
    rpc<Row>('artex.status').then(value => {
      if (alive) { setStatus(value); setOrigin(value.origin); setCaBundle(value.ca_bundle || ''); }
    }).catch(error => { if (alive) setError(errorText(error)); });
    return () => { alive = false; };
  }, []);
  async function connect() {
    setBusy('Connecting…'); setError('');
    try {
      setStatus(await rpc<Row>('artex.connect', { origin, ca_bundle: caBundle, [credentialType]: credential }));
      setCredential(''); onConnected?.();
    } catch (error) { setError(errorText(error)); }
    finally { setBusy(''); }
  }
  async function check() {
    setBusy('Checking…'); setError('');
    try { setProbe(await rpc<Row>('artex.probe')); }
    catch (error) { setError(errorText(error)); }
    finally { setBusy(''); }
  }
  async function disconnect() {
    setBusy('Disconnecting…'); setError('');
    try { setStatus(await rpc<Row>('artex.disconnect')); setProbe(null); onConnected?.(); }
    catch (error) { setError(errorText(error)); }
    finally { setBusy(''); }
  }
  return <section className="surface settings-card" aria-label="Advanced engine connection">
    <div className="section-title"><div><h2>Advanced engine connection</h2><p>Connect your advanced engine instance. Its model profiles and tools run in that service.</p></div><Network size={20}/></div>
    <div className="settings-card-body">
      <Field label="advanced engine server URL"><input type="url" value={origin} onChange={event => setOrigin(event.target.value)}/></Field>
      <Field label="Sign in with"><select value={credentialType} onChange={event => { setCredentialType(event.target.value); setCredential(''); }}><option value="password">advanced engine password</option><option value="token">Session token</option></select></Field>
      <Field label={credentialType === 'password' ? 'advanced engine password' : 'advanced engine session token'} hint={status?.configured ? 'A session is saved. Leave blank to keep it.' : 'Complete first-time setup in the advanced engine console before connecting.'}>
        <input type="password" autoComplete="off" value={credential} onChange={event => setCredential(event.target.value)}/>
      </Field>
      <details><summary>Custom TLS certificate</summary><Field label="CA bundle path"><input value={caBundle} onChange={event => setCaBundle(event.target.value)} placeholder="Optional PEM file on the backend machine"/></Field></details>
      <div className="button-group wrap"><Button variant="primary" disabled={!!busy} onClick={() => void connect()}>Save connection</Button><Button disabled={!!busy} onClick={() => void check()}>Test saved connection</Button>{status?.configured && <Button disabled={!!busy} onClick={() => void disconnect()}>Disconnect</Button>}</div>
      <p role="status">{busy || (status?.configured ? 'advanced engine session saved in the backend credential store.' : 'advanced engine is not connected.')}</p>
      {error && <p role="alert" className="error-text">{error}</p>}
      {probe && <Code label="Service readiness" value={{ auth: probe.auth, ready: probe.ready }}/>}
      <details><summary>Install the bundled integration</summary><p>From the BugHunter source folder:</p><Code value={'npm run artex:setup\nnpm run artex:up\nnpm run artex:logs'}/><p>Open <a href={status?.origin || 'http://127.0.0.1:8787'} target="_blank" rel="noreferrer">advanced engine console</a>, complete setup with the startup token, and configure its LLM profiles. Then sign in here.</p></details>
    </div>
  </section>;
}

export default function ArtexPanel({ projectId, projects, stopped = false }: { projectId: string; projects: Row[]; stopped?: boolean }) {
  const [status, setStatus] = useState<Row | null>(null);
  const [tasks, setTasks] = useState<Row[]>([]);
  const [profiles, setProfiles] = useState<Row[]>([]);
  const [project, setProject] = useState(projectId);
  const [selected, setSelected] = useState('');
  const [detail, setDetail] = useState<Row | null>(null);
  const [goal, setGoal] = useState('Map the in-scope application, investigate evidence-backed issues and report findings with reproduction steps and coverage gaps.');
  const [profileIds, setProfileIds] = useState<number[]>([]);
  const [rotate, setRotate] = useState(false);
  const [timeout, setTimeout] = useState(1800);
  const [tab, setTab] = useState<Tab>('Activity');
  const [data, setData] = useState<any>(null);
  const [pending, setPending] = useState<Row[]>([]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [viewError, setViewError] = useState('');
  const [viewBusy, setViewBusy] = useState(false);
  const [finding, setFinding] = useState<Row | null>(null);
  const [page, setPage] = useState(0);
  const [host, setHost] = useState('');
  const [revision, setRevision] = useState(0);
  const launchRequest = useRef<{ key: string; id: string } | null>(null);
  const refreshVersion = useRef(0);
  const actionGuard = useRef(false);
  const selectedTask = tasks.find(task => String(task.id) === selected);
  const linkId = selectedTask?.link_id as string | undefined;
  const linkedProject = projects.find(item => item.id === selectedTask?.project_id);
  const hosts = [...new Set((linkedProject?.scope || []).flatMap((url: string) => { try { return [new URL(url).host]; } catch { return []; } }))] as string[];
  const trafficHost = hosts.includes(host) ? host : hosts[0] || '';

  const refresh = useCallback(async () => {
    const version = ++refreshVersion.current;
    try {
      const value = await rpc<Row>('artex.status');
      if (version !== refreshVersion.current) return;
      setStatus(value);
      if (!value.configured) { setTasks([]); setProfiles([]); return; }
      const [taskRows, profileRows] = await Promise.all([rpc<Row[]>('artex.tasks'), rpc<Row[]>('artex.profiles')]);
      if (version !== refreshVersion.current) return;
      setTasks(taskRows); setProfiles(profileRows); setError('');
    } catch (error) { if (version === refreshVersion.current) setError(errorText(error)); }
  }, []);
  useEffect(() => { void refresh(); return () => { refreshVersion.current++; }; }, [refresh]);
  useEffect(() => { setProject(projectId); }, [projectId]);
  useEffect(() => { setDetail(null); setData(null); setPending([]); setPage(0); setFinding(null); }, [selected, tab]);
  useEffect(() => {
    if (!linkId) return;
    let alive = true;
    let timer: ReturnType<typeof window.setTimeout>;
    const load = async () => {
      if (!alive) return;
      if (document.hidden) { timer = window.setTimeout(() => void load(), 4000); return; }
      setViewBusy(true);
      try {
        const [taskDetail, approvals, resource] = await Promise.all([
          rpc<Row>('artex.task', { link_id: linkId }), rpc<Row[]>('artex.pending', { link_id: linkId }),
          tab === 'Report' ? rpc<Row>('artex.export', { link_id: linkId }) :
          tab === 'Traffic' ? (trafficHost ? rpc<Row>('artex.traffic', { link_id: linkId, host: trafficHost, page }) : Promise.resolve({ exchanges: [] })) :
          rpc<any>('artex.resource', { link_id: linkId, resource: tab === 'Approvals' ? 'approvals' : RESOURCES[tab], page }),
        ]);
        if (!alive) return;
        setDetail(taskDetail.task); setPending(approvals); setData(resource); setViewError(taskDetail.link.last_error || '');
      } catch (error) { if (alive) setViewError(errorText(error)); }
      finally { if (alive) {
        setViewBusy(false);
        if (tab === 'Activity' || tab === 'Approvals') timer = window.setTimeout(() => void load(), 4000);
      } }
    };
    void load();
    return () => { alive = false; window.clearTimeout(timer); };
  }, [linkId, tab, page, trafficHost, revision]);

  async function action(label: string, work: () => Promise<void>) {
    if (actionGuard.current) return;
    actionGuard.current = true; setBusy(label); setError(''); setNotice('');
    try { await work(); setRevision(value => value + 1); await refresh(); }
    catch (error) { setError(errorText(error)); }
    finally { actionGuard.current = false; setBusy(''); }
  }
  async function launch() {
    const params = { project_id: project, goal, profile_ids: profileIds, rotate, timeout_seconds: timeout };
    const key = JSON.stringify(params);
    if (launchRequest.current?.key !== key) launchRequest.current = { key, id: crypto.randomUUID() };
    const link = await rpc<Row>('artex.launch', { ...params, request_id: launchRequest.current.id });
    launchRequest.current = null; setSelected(link.task_id); setTab('Activity');
  }
  const current = detail || selectedTask;
  const taskStatus = String(current?.status || 'unknown');
  return <div className="artex-workspace" aria-label="Website assessments">
    <section className="surface settings-card">
      <div className="section-title"><div><h2>Website assessments</h2><p>Plan, run and review an assessment with evidence, linked assets and worker activity.</p></div><Network size={22}/></div>
      <div className="settings-card-body">
        <div className="button-group wrap"><Button icon={RefreshCw} disabled={!!busy} onClick={() => void refresh()}>Refresh assessments</Button>{status?.origin && <a href={status.origin} target="_blank" rel="noreferrer">Advanced testing settings</a>}</div>
        <p className="muted">Assessments use the selected project scope. Review actions that need attention and inspect the evidence behind each finding. Stop all pauses active work.</p>
        {error && <p role="alert" className="error-text">{error}</p>}{notice && <p role="status">{notice}</p>}{busy && <p role="status">{busy}</p>}
      </div>
    </section>
    <details className="surface history-details" open={!status?.configured}><summary>Connection & setup</summary><ArtexConnection onConnected={() => void refresh()}/></details>
    {status?.configured && <>
      <section className="surface settings-card" aria-label="Launch Assessment task">
        <div className="section-title"><div><h2>New assessment</h2><p>The selected project supplies URL scope and exclusions. advanced engine target approval is enabled.</p></div></div>
        <div className="settings-card-body">
          <Field label="advanced engine project"><select value={project} onChange={event => setProject(event.target.value)}><option value="">Select a scoped project</option>{projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
          {project && <Code label="Recorded scope" value={projects.find(item => item.id === project)?.scope || []}/>}
          <Field label="Assessment goal"><textarea rows={3} value={goal} onChange={event => setGoal(event.target.value)}/></Field>
          <details><summary>Model profiles & limits</summary>
            <p className="muted">{status?.worker_inference?.provider === 'hinoki'
              ? `No profile selection uses your saved Hinoki connection (${status.worker_inference.model || 'select a model in AI connections'}) for the planner and workers. Selecting profiles below overrides Hinoki.`
              : 'No profile selection uses the advanced engine’s active profile. Select Hinoki in AI connections to use it for the planner and workers.'} Worker calls use the advanced engine’s token budgets. CLI subscription sign-ins are not exported.</p>
            {profiles.map(profile => <label className="artex-profile" key={profile.id}><input type="checkbox" checked={profileIds.includes(Number(profile.id))} onChange={event => setProfileIds(ids => event.target.checked ? [...ids, Number(profile.id)] : ids.filter(id => id !== Number(profile.id)))}/>{profile.name || profile.model} · {profile.provider} / {profile.model}</label>)}
            <label className="artex-profile"><input type="checkbox" checked={rotate} onChange={event => setRotate(event.target.checked)}/>Rotate workers across selected profiles</label>
            <Field label="Task timeout (seconds)"><input type="number" min={60} max={86400} value={timeout} onChange={event => setTimeout(Number(event.target.value))}/></Field>
          </details>
          <Button variant="primary" icon={Play} disabled={!project || !goal.trim() || !!busy || stopped} onClick={() => void action('Starting assessment…', launch)}>Start assessment</Button>
        </div>
      </section>
      <section className="surface settings-card" aria-label="Assessment tasks">
        <div className="section-title"><div><h2>Task history</h2><p>Tasks are read from the connected instance. Link an existing task to a project to review it here.</p></div></div>
        <div className="settings-card-body">
          <Field label="Assessment task"><select value={selected} onChange={event => setSelected(event.target.value)}><option value="">Select a task</option>{tasks.map(task => <option key={task.id} value={task.id}>#{task.id} · {task.name || task.description} · {task.status}{task.link_id ? ' · linked' : ''}</option>)}</select></Field>
          {!tasks.length && <Empty title="No assessments" description="Launch an assessment or refresh after creating a task in advanced engine."/>}
          {selectedTask && !linkId && <Button icon={Link} disabled={!project || !!busy} onClick={() => void action('Linking task…', async () => { await rpc('artex.attach', { project_id: project, task_id: selected }); })}>Link task to selected project</Button>}
          {linkId && <>
            <div className="button-group wrap"><Status value={taskStatus}/><Button icon={Pause} disabled={!!busy || ['done', 'failed', 'paused'].includes(taskStatus)} onClick={() => void action('Pausing assessment…', async () => { await rpc('artex.control', { link_id: linkId, action: 'pause' }); })}>Pause assessment</Button><Button icon={Play} disabled={!!busy || stopped || taskStatus !== 'paused'} onClick={() => void action('Resuming assessment…', async () => { await rpc('artex.control', { link_id: linkId, action: 'resume' }); })}>Resume assessment</Button></div>
            <p className="muted">Project: {linkedProject?.name || selectedTask?.project_id} · Goals: {current?.goals_met || 0}/{current?.goals_total || 0} · Workers: {current?.in_flight || 0} · Tokens: {(current?.tokens?.input_tokens || 0) + (current?.tokens?.output_tokens || 0)}</p>
            {!!pending.length && <p role="status">{pending.length} testing action{pending.length === 1 ? '' : 's'} awaiting review.</p>}
            <Button disabled={viewBusy} icon={RefreshCw} onClick={() => setRevision(value => value + 1)}>Refresh evidence</Button>
            <div className="secondary-tabs artex-tabs" role="navigation" aria-label="Assessment task sections">{TABS.map(item => <button key={item} type="button" aria-current={tab === item ? 'page' : undefined} className={tab === item ? 'active' : ''} onClick={() => setTab(item)}>{item}</button>)}</div>
            {viewError && <p role="alert" className="error-text">{viewError}</p>}
            {viewBusy && !data && <p role="status">Loading advanced engine evidence…</p>}
            {tab === 'Activity' && data && <div className="artex-records">{list(data).map(item => <details key={item.seq}><summary>{item.worker} · {item.tool || item.kind} · {item.summary}</summary><Code value={item}/></details>)}{!list(data).length && <p>No worker activity yet.</p>}<p className="muted">First 300 events. The full trace is available in the advanced engine console.</p></div>}
            {tab === 'Findings' && data && <div className="artex-records">{list(data).map(item => <article key={item.finding_id || item.id}><h3>{item.name || item.vulnclass}</h3><p>{item.severity} · {item.verification_status || 'not assessed'} · {item.summary}</p><Button disabled={!!busy} onClick={() => void action('Reading finding…', async () => setFinding(await rpc<Row>('artex.finding', { link_id: linkId, finding_id: item.finding_id || item.id })))}>Inspect finding</Button></article>)}{!list(data).length && <p>No findings recorded yet.</p>}</div>}
            {(tab === 'Exploration graph' || tab === 'Asset graph') && data && <ArtexGraph data={data}/>}
            {tab === 'Coverage' && data && <Code label="Asset coverage and ledger" value={data}/>}
            {tab === 'Approvals' && <>
              <h3>Pending actions</h3>{pending.map(item => <article className="artex-approval" key={item.id}><h4>{item.agent_name} · {item.tool_name}</h4><Code label="Proposed action (credentials redacted)" value={item.tool_input}/>{item.risk && <Code label="Action assessment" value={item.risk}/>}<div className="button-group wrap"><Button disabled={!!busy || stopped} onClick={() => void action('Allowing testing action…', async () => { await rpc('artex.decide', { link_id: linkId, approval_id: item.id, decision: 'allowed' }); })}>Allow this testing action</Button><Button disabled={!!busy} onClick={() => void action('Denying testing action…', async () => { await rpc('artex.decide', { link_id: linkId, approval_id: item.id, decision: 'denied' }); })}>Deny testing action</Button></div></article>)}{!pending.length && <p>No pending actions for this task.</p>}
              {data && <details><summary>Decision history</summary><Code value={data}/></details>}
            </>}
            {tab === 'Traffic' && <>
              <p className="muted">Shared advanced engine capture, filtered by project host. Exchanges may come from other tasks on that host.</p>
              <Field label="Traffic host"><select value={trafficHost} onChange={event => { setHost(event.target.value); setPage(0); }}>{hosts.map(value => <option key={value}>{value}</option>)}</select></Field>
              {data && <div className="artex-records">{list(data, 'exchanges').map(item => <details key={item.id}><summary>{item.method} {item.url || item.path} · {item.status || item.status_code}</summary><Code value={item}/><Button disabled={!!busy} onClick={() => void action('Reading exchange…', async () => { const value = await rpc('artex.exchange', { link_id: linkId, exchange_id: String(item.id) }); setFinding({ name: 'Captured exchange', exchange: value }); })}>Read request and response</Button></details>)}{!list(data, 'exchanges').length && <p>No traffic for this host.</p>}</div>}
            </>}
            {['Traffic', 'Approvals'].includes(tab) && <div className="button-group wrap"><Button disabled={page === 0 || viewBusy} onClick={() => setPage(value => value - 1)}>Previous page</Button><p>Page {page + 1}</p><Button disabled={viewBusy || !data || (page + 1) * 50 >= Number(data.total || 0)} onClick={() => setPage(value => value + 1)}>Next page</Button></div>}
            {tab === 'Report' && data && <><Button icon={Download} onClick={() => downloadArtex(data.filename, data.content)}>Download advanced engine report</Button><ChatContent content={data.content}/></>}
          </>}
        </div>
      </section>
    </>}
    {finding && <Modal title={finding.name || 'advanced engine finding'} wide onClose={() => setFinding(null)}><Code value={finding}/>{!finding.exchange && linkId && <Button disabled={!!busy} onClick={() => void action('Importing advanced engine finding…', async () => { await rpc('artex.import_finding', { link_id: linkId, finding_id: finding.finding_id || finding.id }); setNotice('Imported as a hypothesis in this project’s Reports, with advanced engine evidence attached.'); setFinding(null); })}>Import into BugHunter findings</Button>}</Modal>}
  </div>;
}
