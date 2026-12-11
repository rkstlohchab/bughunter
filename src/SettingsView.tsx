import MediaAI from './MediaAI';
import HarnessSettings from './HarnessSettings';
import ReaSettings from './ReaSettings';
import VoiceSettings from './VoiceSettings';
import MemorySettings from './MemorySettings';
import GuidedToolInstall from './GuidedToolInstall';
import PluginsSettings from './PluginsSettings';
import type {ModelOption} from './ModelEffort';
import { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, CircleAlert, CircleDot, Monitor, Moon, ShieldCheck, Sun, Wrench } from 'lucide-react';
import { rpc } from './api';
import { invoke } from '@tauri-apps/api/core';
import type { RecordData as Row } from './api';
import { Button, Field } from './components';
import { AI_CATEGORIES, AI_PROVIDERS as PROVIDERS, categoryFor, isSubscription } from './aiProviders';
import type { Category } from './aiProviders';
import type { KeyboardEvent } from 'react';

const SETTINGS_SECTIONS=[['ai','AI connections'],['computer','Computer & apps'],['personal','Voice & memory'],['plugins','Plugins'],['learning','Video & learning'],['general','General']] as const;
export type SettingsSection=typeof SETTINGS_SECTIONS[number][0];

type Execute = (label: string, fn: () => Promise<any>, success?: string) => Promise<any>;
const needsKey = (id: string) => !['codex', 'claude_code','gemini_cli', 'ollama', 'crucible'].includes(id);
const defaultModel: Record<string, string> = {claude_code: 'sonnet'};
const connectionLabels: Record<Category, string> = {
  subscription: 'Subscription', api: 'Paid APIs', selfhosted: 'Custom LLMs',
};

function AutoSetup({platform}:{platform?:string}) {
  const isMac=!platform||platform==='Darwin';
  const [data, setData] = useState<Row | null>(null);
  const [busy, setBusy] = useState('');
  const [permissions, setPermissions] = useState<Row | null>(null);
  const [permissionError, setPermissionError] = useState('');
  const checking = useRef(false);
  const mounted = useRef(true);
  const refreshPermissions = useCallback(async () => {
    if(!isMac)return;
    if (checking.current) return;
    if (!(window as any).__TAURI_INTERNALS__) {
      setPermissionError('Open the desktop app to check macOS permissions. Browser previews cannot check them.');
      return;
    }
    checking.current = true;
    try {
      const value = await invoke<Row>('mac_permission_status');
      if (mounted.current) { setPermissions(value); setPermissionError(''); }
    } catch (e) { if (mounted.current) setPermissionError(String(e)); }
    finally { checking.current = false; }
  }, [isMac]);
  async function run(install: boolean) {
    setBusy(install ? 'Setting up everything…' : 'Checking…');
    try { setData(await rpc<Row>('system.autosetup', { install_missing: install })); }
    catch (e) { setData({ error: String(e instanceof Error ? e.message : e), steps: [] }); }
    finally { setBusy(''); void refreshPermissions(); }
  }
  useEffect(() => {
    mounted.current = true;
    void run(false); void refreshPermissions();
    const focus = () => { void refreshPermissions(); };
    const visible = () => { if (document.visibilityState === 'visible') focus(); };
    window.addEventListener('focus', focus); document.addEventListener('visibilitychange', visible);
    const timer = setInterval(() => { if (document.visibilityState === 'visible') focus(); }, 5000);
    return () => { mounted.current = false; clearInterval(timer); window.removeEventListener('focus', focus); document.removeEventListener('visibilitychange', visible); };
  }, [refreshPermissions]);
  const open = async (pane: string) => { try { if ((window as any).__TAURI_INTERNALS__) await invoke('mac_permission_action', {kind:pane === 'screen_recording' ? 'screen_settings' : pane}); else await rpc('system.open_privacy', {pane}); } catch(e) { setPermissionError(String(e)); } };
  const mark = (s: string) => s === 'done' ? <CheckCircle2 size={17} className="ok" /> : s === 'needs_you' ? <CircleAlert size={17} className="warn" /> : s === 'error' ? <CircleAlert size={17} className="bad" /> : <CircleDot size={17} className="muted-icon" />;
  const steps: Row[] = data?.steps || [];
  return <section className="surface settings-card">
    <div className="section-title"><div><h2>Automatic setup</h2><p>Check what is ready. Optional tools are installed only when you choose Set up tools.</p></div><Wrench size={20} /></div>
    <div className="settings-card-body">
      <div className="button-group wrap"><Button variant="primary" disabled={!!busy} onClick={() => void run(true)}>{busy || 'Set up tools'}</Button><Button disabled={!!busy} onClick={() => void run(false)}>Recheck</Button></div>
      {data?.summary && <p className="autosetup-summary">{data.summary}</p>}
      {data?.error && <p role="alert" className="error-text">{String(data.error)}</p>}
      <div className="autosetup-list">{steps.map((s, i) => <div key={i} className={`autosetup-row ${s.status}`}>
        <span className="autosetup-mark">{mark(String(s.status))}</span>
        <div className="autosetup-body"><strong>{s.label}</strong><p>{s.detail}</p></div>
        {String(s.action || '').startsWith('open:') && <Button onClick={() => void open(String(s.action).split(':')[1])}>Open settings</Button>}
      </div>)}</div>
      {isMac&&<div className="permission-checks" aria-label="Mac permissions">
        <h3>Mac permissions</h3><p className="muted">Checked for this running desktop app. These are needed only for tasks that use them.</p>
        {permissionError && <p role="status">{permissionError}</p>}
        {([['full_disk','Full Disk Access','Reading protected files'],['screen_recording','Screen Recording','Capturing the screen'],['accessibility','Accessibility','Reading and controlling an app']] as const).map(([key,label,reason]) => {
          const value=permissions?.[key]; const status=value===true?'Granted':key==='full_disk'?'Check in macOS Settings':value===false?'Not granted to this app':'Unable to verify';
          return <div className={`autosetup-row ${value===true?'done':''}`} key={key}><span className="autosetup-mark">{mark(value===true?'done':value===false?'needs_you':'optional')}</span><div className="autosetup-body"><strong>{label}</strong><p>{reason}</p><span role="status">{status}</span></div>{value!==true&&<Button onClick={()=>void open(key)}>Open settings</Button>}</div>;
        })}
        {permissions && <p className="muted autosetup-note">Changes refresh when you return here. macOS does not provide a reliable Full Disk Access status check. If you already enabled it, you do not need to grant it again; relaunch the app if a file still cannot be opened.</p>}
      </div>}
    </div>
  </section>;
}

export default function SettingsView({ perform, busy, revision, system, onSystemChange, initialSection='ai', onOpenWorkspaces }: { onOpenWorkspaces?: () => void; perform: Execute; busy: string; revision: number; projectId: string; system: Row; onSystemChange: (value: Row) => void; initialSection?:SettingsSection }) {
  const [activeSection,setActiveSection]=useState<SettingsSection>(initialSection);
  const [visited,setVisited]=useState<SettingsSection[]>([initialSection]);
  function selectSection(id:SettingsSection){setActiveSection(id);setVisited(previous=>previous.includes(id)?previous:[...previous,id]);}
  useEffect(()=>{selectSection(initialSection);},[initialSection]);
  function sectionKeys(event:KeyboardEvent<HTMLButtonElement>,index:number){
    const count=SETTINGS_SECTIONS.length;
    const next=event.key==='Home'?0:event.key==='End'?count-1:event.key==='ArrowRight'?(index+1)%count:event.key==='ArrowLeft'?(index+count-1)%count:null;
    if(next===null)return;event.preventDefault();const id=SETTINGS_SECTIONS[next][0];selectSection(id);document.getElementById(`settings-tab-${id}`)?.focus();
  }
  const [settings, setSettings] = useState<Row>({ provider: 'claude_code', model: 'sonnet' });
  const [initialized, setInitialized] = useState(false);
  const [connections, setConnections] = useState<Record<string, Row>>({});
  const [modelOptions, setModelOptions] = useState<ModelOption[]>([]);
  const [modelDetail, setModelDetail] = useState('');
  const [loadingModels, setLoadingModels] = useState(false);
  const [customModel, setCustomModel] = useState(false);
  const modelRequest = useRef(0);
  const lastProviders = useRef<Partial<Record<Category, string>>>({});
  const [secret, setSecret] = useState('');
  const [editKey, setEditKey] = useState(false);
  const [stored, setStored] = useState<Record<string, boolean>>({});
  const [lastBackup, setLastBackup] = useState<string>('');
  const [appearance, setAppearance] = useState<'light' | 'dark'>(() => localStorage.getItem('bughunter.theme') === 'light' ? 'light' : 'dark');
  const setTheme = (mode: 'light' | 'dark') => { setAppearance(mode); localStorage.setItem('bughunter.theme', mode); document.documentElement.dataset.theme = mode; window.dispatchEvent(new CustomEvent('bughunter-theme-change', { detail: mode })); };
  const provider = settings.provider || 'claude_code';
  const hasKey = !!stored[provider];
  const category = categoryFor(provider);
  const isPaid = category === 'api';
  const canEstimate = !!settings.pricing_confirmed && !!(settings.input_price_per_million || settings.output_price_per_million);
  const showBudget = isPaid && (canEstimate || settings.api_daily_budget_usd != null);
  useEffect(() => {
    Promise.allSettled([rpc<Row>('settings.get'), rpc<Row>('settings.credentials'), rpc<Record<string, Row>>('settings.connections')]).then(results => {
      const value = results[0].status === 'fulfilled' ? results[0].value : null;
      const creds = results[1].status === 'fulfilled' ? results[1].value : {};
      if (value && !initialized) { setSettings(value); setInitialized(true); }
      setStored(creds || {});
      if (results[2].status === 'fulfilled') setConnections(results[2].value || {});
    }).catch(() => { });
  }, [revision, initialized]);
  async function loadModels(refresh = false) {
    const request = ++modelRequest.current;
    setLoadingModels(true); setModelDetail('Loading models…'); setModelOptions([]);
    try {
      const result = await rpc<Row>('models.discover', {provider, api_base_url: settings.api_base_url || '', refresh});
      if (request !== modelRequest.current) return;
      const options: ModelOption[] = result.models || [];
      setModelOptions(options); setModelDetail(result.detail || 'No model list was returned.');
      if (options.length) setSettings(prev => prev.provider !== provider || prev.model ? prev : {...prev, model: (options.find(m => m.default) || options[0]).id});
    } catch (error) {
      if (request === modelRequest.current) setModelDetail(error instanceof Error ? error.message : String(error));
    } finally { if (request === modelRequest.current) setLoadingModels(false); }
  }
  useEffect(() => {
    if (initialized) void loadModels(true);
    return () => { modelRequest.current++; };
  }, [provider, hasKey, initialized]);
  function selectProvider(id: string) {
    if (id === provider) return;
    if (categoryFor(id) !== category) lastProviders.current[category] = provider;
    modelRequest.current++; setModelOptions([]); setModelDetail(''); setCustomModel(false);
    setSettings(prev => ({...prev, provider: id, model: defaultModel[id] || '', reasoning_effort:'',api_base_url: '',
      local_only: id === 'ollama' || id === 'crucible', pricing_confirmed: false,
      api_daily_budget_usd: null, input_price_per_million: 0, output_price_per_million: 0, ...connections[id]}));
    setSecret(''); setEditKey(false);
  }
  function selectCategory(next: Category) {
    if (next === category) return;
    const options = PROVIDERS[next];
    selectProvider(lastProviders.current[next] || options.find(item => connections[item.id])?.id || options[0].id);
  }
  async function save() {
    await perform('Saving AI connection', async () => {
      const saved = await rpc<Row>('settings.save', { ...settings, api_spending_mode: isPaid ? 'daily' : 'legacy',
        api_daily_budget_usd: isPaid ? settings.api_daily_budget_usd ?? null : null });
      setConnections(old => ({...old, [provider]: saved}));
      return saved;
    }, 'AI connection saved.');
  }
  async function saveKey() {
    const saved = await perform('Saving credential', () => rpc('settings.secret', { provider, value: secret }), 'API key saved.');
    if (saved) {
      setSecret('');
      setEditKey(false);
      setStored(old => ({ ...old, [provider]: true }));
    }
  }
  return <div className="settings-clean">
    <div className="settings-categories" role="tablist" aria-label="Settings categories">{SETTINGS_SECTIONS.map(([id,label],index)=><button key={id} id={`settings-tab-${id}`} type="button" role="tab" aria-selected={activeSection===id} aria-controls={`settings-${id}`} tabIndex={activeSection===id?0:-1} onKeyDown={event=>sectionKeys(event,index)} onClick={()=>selectSection(id)}>{label}</button>)}</div>
    <section id="settings-ai" role="tabpanel" hidden={activeSection!=='ai'} className="settings-category" aria-labelledby="settings-tab-ai">
      <section className="surface settings-card ai-connection-card">
        <div className="section-title"><h2>Connect your AI</h2></div>
        <form className="settings-card-body ai-connection-form" onSubmit={event => { event.preventDefault(); void save(); }}>
          <div className="provider-categories" role="group" aria-label="AI connection type">
            {AI_CATEGORIES.map(group => <button key={group.id} type="button" aria-pressed={category === group.id}
              className={category === group.id ? 'active' : ''} onClick={() => selectCategory(group.id)}>{connectionLabels[group.id]}</button>)}
          </div>
          <Field label="Provider">
            <select value={provider} onChange={event => selectProvider(event.target.value)}>
              {PROVIDERS[category].map(item => <option value={item.id} key={item.id}>{item.name}</option>)}
            </select>
          </Field>
          {isSubscription(provider) && !modelOptions.length && modelDetail && !loadingModels && <p className="muted" role="status">{modelDetail}</p>}
          {needsKey(provider) && (hasKey && !editKey ? <div className="ai-connection-inline">
            <span className="muted"><CheckCircle2 size={16} aria-hidden="true"/> API key saved</span>
            <Button disabled={!!busy} onClick={() => setEditKey(true)}>Change key</Button>
          </div> : <div className="ai-credential-entry">
            <Field label={hasKey ? 'New API key' : 'API key'}><input type="password" autoComplete="off" value={secret} onChange={event => setSecret(event.target.value)}/></Field>
            <div className="button-group">
              <Button disabled={!secret.trim() || !!busy} onClick={() => void saveKey()}>Save key</Button>
              {editKey && <Button disabled={!!busy} onClick={() => { setEditKey(false); setSecret(''); }}>Cancel</Button>}
            </div>
          </div>)}
          {category === 'selfhosted' && <Field label="Server address"><input value={settings.api_base_url || ''} onChange={event => setSettings({ ...settings, api_base_url: event.target.value })} placeholder="Provider URL" /></Field>}
          <div>
            <Field label="Model">
              <select value={customModel ? '__custom__' : settings.model || ''} onChange={event => {
                if (event.target.value === '__custom__') { setCustomModel(true); return; }
                setCustomModel(false);
                setSettings({ ...settings, model: event.target.value, reasoning_effort: '', pricing_confirmed: false });
              }} required>
                <option value="" disabled>{loadingModels ? 'Loading models…' : 'Choose a model'}</option>
                {settings.model && !modelOptions.some(model => model.id === settings.model) && <option value={settings.model}>{settings.model} (saved)</option>}
                {modelOptions.map(model => <option key={model.id} value={model.id}>{model.label || model.id}</option>)}
                <option value="__custom__">Enter a custom model…</option>
              </select>
            </Field>
            {customModel && <Field label="Custom model identifier"><input value={settings.model || ''} onChange={event => setSettings({ ...settings, model: event.target.value, pricing_confirmed: false })} required/></Field>}
            {(hasKey || isSubscription(provider) || category === 'selfhosted') && <div className="ai-connection-inline ai-model-actions">
              {!isSubscription(provider) && !modelOptions.length && modelDetail && <span role="status" className="muted">{modelDetail}</span>}
              <Button disabled={loadingModels} onClick={() => void loadModels(true)}>{loadingModels ? 'Loading…' : 'Refresh models'}</Button>
            </div>}
          </div>
          {showBudget && <Field label="Daily Chat budget (USD)" hint={canEstimate ? 'Optional. Leave blank to use your provider’s limits.' : 'Clear the budget to use this model. Verified rates are unavailable.'}>
            <input type="number" min="0.01" step="0.01" max="100000" placeholder="Use provider limits" value={settings.api_daily_budget_usd ?? ''} onChange={event => setSettings({ ...settings, api_daily_budget_usd: event.target.value === '' ? null : Number(event.target.value) })}/>
          </Field>}
          <div className="ai-connection-footer">
            <Button type="submit" variant="primary" disabled={!!busy || !initialized || !settings.model || editKey || (needsKey(provider) && !hasKey)}>Save connection</Button>
            {provider === 'hinoki' && <a href="https://app.hinoki.security/" target="_blank" rel="noreferrer">Hinoki account</a>}
          </div>
        </form>
      </section>
    </section>
    <section id="settings-computer" role="tabpanel" hidden={activeSection!=='computer'} className="settings-category" aria-labelledby="settings-tab-computer"><h2>Computer & apps</h2><p className="muted">Device permissions, desktop control and app installation.</p>
    {visited.includes('computer')&&<><AutoSetup platform={system.platform}/><HarnessSettings stopped={!!system.emergency_stop}/><ReaSettings stopped={!!system.emergency_stop}/></>}
    </section>
    <section id="settings-personal" role="tabpanel" hidden={activeSection!=='personal'} className="settings-category" aria-labelledby="settings-tab-personal"><h2>Voice & memory</h2><p className="muted">How your assistant listens and learns about you.</p>
    {visited.includes('personal')&&<><VoiceSettings stopped={!!system.emergency_stop}/><MemorySettings/>
      <section className="surface settings-card" aria-label="AI instructions">
        <div className="section-title"><h2>AI instructions</h2></div>
        <div className="settings-card-body">
          <Field label="Your AI instructions"><textarea rows={3} maxLength={8000} value={settings.custom_system_prompt || ''} onChange={event => setSettings({ ...settings, custom_system_prompt: event.target.value })}/></Field>
          <Button disabled={!!busy || !initialized} onClick={() => void perform('Saving instructions', () => rpc('settings.save', {custom_system_prompt: settings.custom_system_prompt || ''}), 'AI instructions saved.')}>Save instructions</Button>
        </div>
      </section></>}
    </section>
    <section id="settings-plugins" role="tabpanel" hidden={activeSection!=='plugins'} className="settings-category" aria-labelledby="settings-tab-plugins"><h2>Plugins</h2><p className="muted">Connect the services your tasks use.</p>
    {visited.includes('plugins')&&<PluginsSettings stopped={!!system.emergency_stop}/>}
    </section>
    <section id="settings-learning" role="tabpanel" hidden={activeSection!=='learning'} className="settings-category" aria-labelledby="settings-tab-learning"><h2>Video & learning</h2><p className="muted">Analysis models and resource processing.</p>
    {visited.includes('learning')&&<MediaAI sources={[]} mode="settings" tasksStopped={!!system.emergency_stop}/>}
    </section>
    <section id="settings-general" role="tabpanel" hidden={activeSection!=='general'} className="settings-category" aria-labelledby="settings-tab-general"><h2>General</h2><p className="muted">Autonomy, workspaces, appearance and backups.</p>
    <section className="surface settings-card" aria-label="Website QA setup">
      <div className="section-title"><div><h2>Website QA setup</h2><p>Check the local gateway and set up browser checks.</p></div></div>
      <div className="settings-card-body">
        <Button disabled={!!busy} onClick={() => void perform('Verifying the local gateway', () => rpc('website.audit.verify_gateway'), 'Gateway verified over HTTP and HTTPS.')}>Verify gateway</Button>
        <label className="check-row"><input type="checkbox" checked={!!system.qa_auto_install_browser} disabled={!!busy} onChange={async event => {
          const result = await perform('Updating browser setup', () => rpc<Row>('settings.qa_browser', { enabled: event.target.checked }), 'Browser setup preference saved.');
          if (result) onSystemChange({ ...system, qa_auto_install_browser: result.enabled });
        }}/> Install the browser runtime automatically for QA</label>
        {activeSection === 'general' && <GuidedToolInstall packageId="browser-runtime"/>}
      </div>
    </section>
    {onOpenWorkspaces && <section className="surface settings-card" aria-label="Advanced workspaces"><div className="section-title"><div><h2>Advanced workspaces</h2><p>Web testing, approvals, Cheat Engine bridge, Mac control, training and other direct tool views.</p></div><Wrench size={20} /></div><div className="settings-card-body"><Button onClick={onOpenWorkspaces}>Open advanced workspaces</Button></div></section>}
    <section className="surface settings-card" aria-label="Request approvals"><div className="section-title"><div><h2>Autonomous requests</h2><p>When on, the agent sends state-changing website requests (forms, carts, deletes) inside your project scope without waiting for you. When off, each one waits in Approvals until you send it.</p></div><ShieldCheck size={20} /></div>
      <div className="settings-card-body"><div className="appearance-options" role="group" aria-label="Autonomous requests">
        <button className={system.autonomy_mode !== false ? 'active' : ''} aria-pressed={system.autonomy_mode !== false} disabled={!!busy} onClick={async () => { const r = await perform('Updating autonomy', () => rpc<Row>('system.autonomy', {enabled: true}), 'Autonomous requests on.'); if (r) onSystemChange({...system, autonomy_mode: r.enabled}); }}>On — fully unattended</button>
        <button className={system.autonomy_mode === false ? 'active' : ''} aria-pressed={system.autonomy_mode === false} disabled={!!busy} onClick={async () => { const r = await perform('Updating autonomy', () => rpc<Row>('system.autonomy', {enabled: false}), 'State-changing requests now wait for approval.'); if (r) onSystemChange({...system, autonomy_mode: r.enabled}); }}>Off — approve each change</button>
      </div><p className="muted">Scope, rate limits and Stop all apply either way. Read-only crawls never follow destructive links.</p></div></section>
    <section className="surface settings-card appearance-card" aria-label="Appearance settings"><div className="section-title"><div><h2>Appearance</h2><p>Choose the theme you prefer. Remembered on this device.</p></div><Monitor size={20} /></div><div className="appearance-options" role="group" aria-label="Appearance"><button className={appearance === 'dark' ? 'active' : ''} aria-pressed={appearance === 'dark'} onClick={() => setTheme('dark')}><Moon size={18} /> Dark mode</button><button className={appearance === 'light' ? 'active' : ''} aria-pressed={appearance === 'light'} onClick={() => setTheme('light')}><Sun size={18} /> Light mode</button></div></section>

    <section className="surface settings-card"><div className="section-title"><div><h2>Back up your work</h2><p>Save your projects, conversations and history before changing versions.</p></div><ShieldCheck size={20} /></div><div className="settings-card-body"><p className="muted">Creates a private ZIP on this Mac. API keys in your keychain are not included.</p><Button disabled={!!busy} onClick={async () => { const result = await perform('Creating backup', () => rpc<Row>('system.backup.create'), 'Backup created.'); if (result?.path) setLastBackup(result.path); }}>Create backup</Button>{lastBackup && <p role="status" className="muted">Saved to: <code className="backup-path">{lastBackup}</code></p>}</div></section>
    </section>
  </div>;
}
