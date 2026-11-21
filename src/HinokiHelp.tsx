import { useEffect, useState } from 'react';
import { rpc } from './api';
import type { RecordData as Row } from './api';
import { Code } from './components';

export default function HinokiHelp() {
  const [info, setInfo] = useState<Row | null>(null);
  useEffect(() => { let alive = true; rpc<Row>('settings.hinoki').then(value => { if (alive) setInfo(value); }).catch(() => {}); return () => { alive = false; }; }, []);
  return <section className="settings-mode-note" aria-label="Hinoki setup guide">
    <h3>Use Hinoki as your main AI</h3>
    <ol>
      <li>Open the <a href="https://app.hinoki.security/" target="_blank" rel="noreferrer">Hinoki console</a>, create an account and obtain an API key.</li>
      <li>Save that key below, refresh the model list and select the exact model ID available to your account.</li>
      <li>Confirm your API pricing and budget, then save this connection. Hinoki becomes the selected AI for Chat and new tasks.</li>
      <li>Ask to test a website in Chat. Hinoki uses the same Library, dataset retrieval, app tools and connected testing capabilities as other models. No slash command is required.</li>
    </ol>
    <p>Hosted inference needs no local GPU. Local weights are not available in the official release material reviewed. See the <a href="https://hinoki.security/" target="_blank" rel="noreferrer">official release</a> for current access.</p>
    <details><summary>API and advanced testing setup</summary><Code value={info?.api_base_url || 'https://inference.hinoki.security/v1'}/>
      <p>The app discovers models with GET /models and sends inference to POST /chat/completions. Model tool requests use the existing task access settings. If native tool calling is rejected, the app uses its existing prompt tool protocol.</p>
      <p>To also use Hinoki for advanced assessment workers, add an OpenAI-format model profile with this base URL, your key and your account’s model ID in the advanced engine settings. Its worker profile is independent of the main app connection.</p>
      {info && <p>{info.endpoint_check}</p>}
    </details>
  </section>;
}
