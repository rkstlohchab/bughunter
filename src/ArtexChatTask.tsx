import { useEffect, useState } from 'react';
import { rpc } from './api';
import type { RecordData as Row } from './api';
import { Button, Status } from './components';

export default function ArtexChatTask({ initial, onOpen, stopped }: { initial: Row; onOpen: () => void; stopped: boolean }) {
  const [link, setLink] = useState(initial);
  const [error, setError] = useState('');
  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      if (!alive) return;
      if (document.hidden) { timer = setTimeout(() => void load(), 5000); return; }
      try {
        const result = await rpc<Row>('artex.task', { link_id: initial.id });
        if (alive) { setLink(result.link); setError(result.link.last_error || ''); }
        if (['done', 'failed'].includes(result.link.status)) return;
      } catch (error) { if (alive) setError(error instanceof Error ? error.message : String(error)); }
      if (alive) timer = setTimeout(() => void load(), 5000);
    };
    void load();
    return () => { alive = false; clearTimeout(timer); };
  }, [initial.id, stopped]);
  return <section className="surface settings-card" aria-label="Website assessment progress"><div className="settings-card-body">
    <p>Advanced assessment #{link.task_id}</p><Status value={link.status}/>
    <p className="muted">{(link.targets || []).join(', ')}</p>
    {error && <p role="alert" className="error-text">{error}</p>}
    <Button onClick={onOpen}>Open assessment details</Button>
    <p className="muted">The finished report is delivered here automatically. Review activity, findings and pending actions in assessment details. Stop all pauses this work.</p>
  </div></section>;
}
