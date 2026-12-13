import { useEffect, useState, type ReactNode } from 'react';
import { api } from './api';
import { Badge, Notice } from './components';
import { Input, SelectControl, Textarea } from './FormControls';
import type { Side } from './RecordedCandles';
import './recordingWatch.css';

const root = '/market/engine/watch';
const kinds = {
  BREAKOUT: 'Range breakout',
  SMA_CROSS: 'SMA 5 / 10 cross',
  FVG: 'Three-bar fair value gap',
  LEVEL_CROSS: 'Price level cross',
};
const stamp = (ms: number) => new Date(ms).toISOString().slice(0, 23).replace('T', ' ');
type Rule = {
  name: string; kind: keyof typeof kinds; symbol: string; frame: string; side: Side;
  direction: 'BOTH' | 'UP' | 'DOWN'; lookback: number | null; level: number | null;
};
type Watch = { revision: number; enabled: boolean; rules: Rule[] };
type Status = 'NEW' | 'REVIEWED' | 'DISMISSED';
export type RecordingAlert = {
  id: number; recording_id: string; rule: Rule; origin: 'CAPTURE' | 'SCAN'; feed_id: string;
  direction: 'UP' | 'DOWN'; symbol: string; position: number; attempt: number; revision: number;
  closed_ms: number; committed_ms: number; detected_ms: number; end_ms: number;
  status: Status; review_revision: number; note: string;
  evidence: { close: number; first_open_ms: number } & Record<string, number | string>;
};
type Run = {
  id: number; recording_id: string; revision: number; state: string; origin: string;
  processed_ms: number; evaluated: number; skipped: number; matches: number; recording_state: string; symbols: string[];
};
type Inbox = { items: RecordingAlert[]; runs: Run[]; next_cursor: number | null };

function Rules({ settings, change, busy, save }: {
  settings: Watch; change: (value: Watch) => void; busy: boolean; save: () => void;
}) {
  const { rules } = settings;
  const update = (i: number, patch: Partial<Rule>) =>
    change({ ...settings, rules: rules.map((r, index) => index === i ? { ...r, ...patch } : r) });
  function add() {
    const name = Array.from({ length: 13 }, (_, i) => 'Watch ' + (i + 1))
      .find(label => !rules.some(r => r.name.toLowerCase() === label.toLowerCase()))!;
    change({ ...settings, rules: [...rules, {
      name, kind: 'BREAKOUT', frame: 'M1', symbol: '*', direction: 'BOTH', side: 'bid', lookback: 5, level: null,
    }] });
  }
  return (
    <form onSubmit={e => { e.preventDefault(); save(); }}>
      <fieldset disabled={busy}>
        <label className="watch-enable">
          <input type="checkbox" checked={settings.enabled}
            onChange={e => change({ ...settings, enabled: e.target.checked })} />
          Monitor new tick recordings automatically
        </label>
        <p>Applies to future manual and scheduled sessions. Active sessions keep their original rules.
          Use * for all symbols or enter the exact broker symbol.</p>
        {rules.map((rule, i) => (
          <div className="watch-rule" key={i}>
            <label className="field">Rule name<Input required maxLength={48} value={rule.name}
              onChange={e => update(i, { name: e.target.value })} /></label>
            <label className="field">Condition<SelectControl value={rule.kind} onChange={e => {
              const kind = e.target.value as Rule['kind'];
              update(i, { kind, lookback: kind === 'BREAKOUT' ? 5 : null, level: null });
            }}>
              {Object.entries(kinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </SelectControl></label>
            <label className="field">Symbol<Input required maxLength={32} value={rule.symbol}
              onChange={e => update(i, { symbol: e.target.value })} /></label>
            <label className="field">Interval<SelectControl value={rule.frame}
              onChange={e => update(i, { frame: e.target.value })}>
              {['M1', 'M5', 'M15', 'M30', 'H1'].map(f => <option key={f}>{f}</option>)}
            </SelectControl></label>
            <label className="field">Side<SelectControl value={rule.side}
              onChange={e => update(i, { side: e.target.value as Side })}>
              <option value="bid">BID</option><option value="ask">ASK</option>
            </SelectControl></label>
            <label className="field">Direction<SelectControl value={rule.direction}
              onChange={e => update(i, { direction: e.target.value as Rule['direction'] })}>
              <option value="BOTH">Both</option><option value="UP">Up</option><option value="DOWN">Down</option>
            </SelectControl></label>
            {rule.kind === 'BREAKOUT' && <label className="field">Prior bars
              <Input type="number" required min={2} max={50} step={1} value={rule.lookback ?? ''}
                onChange={e => update(i, { lookback: e.target.value ? Number(e.target.value) : null })} />
            </label>}
            {rule.kind === 'LEVEL_CROSS' && <label className="field">Price level
              <Input type="number" required min={0} step="any" value={rule.level ?? ''}
                onChange={e => update(i, { level: e.target.value ? Number(e.target.value) : null })} />
            </label>}
            <button className="small-tool" type="button" aria-label={'Remove rule ' + (i + 1)}
              onClick={() => change({ ...settings, rules: rules.filter((_, index) => i !== index) })}>Remove</button>
          </div>
        ))}
        <div className="engine-tools">
          <button className="btn btn-secondary" type="button" disabled={rules.length >= 12} onClick={add}>Add rule</button>
          <button className="btn btn-primary" disabled={settings.enabled && !rules.length} type="submit">Save rules</button>
        </div>
      </fieldset>
    </form>
  );
}

function AlertRow({ item, replay, refresh }: {
  item: RecordingAlert; replay: (item: RecordingAlert) => void; refresh: () => void;
}) {
  const [note, setNote] = useState(item.note);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const url = root + '/alerts/' + item.id;
  async function review(status: Status) {
    setSaving(true);
    setError('');
    try {
      await api.post(url + '/review', { revision: item.review_revision, status, note });
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }
  return (
    <article className="watch-alert" aria-label={item.symbol + ' alert ' + item.id}>
      <div className="watch-heading">
        <Badge tone={item.direction === 'UP' ? 'green' : 'red'}>{item.direction}</Badge>
        <strong>{item.symbol} · {item.rule.frame} {item.rule.side.toUpperCase()}</strong>
        <span>{item.rule.name}</span>
        <span className="mono">{item.evidence.close}</span>
        <Badge tone={item.origin === 'CAPTURE' ? 'blue' : 'amber'}>{item.origin === 'CAPTURE' ? 'Capture' : 'Historical scan'}</Badge>
        <span>{item.status}</span>
      </div>
      <div className="engine-line">
        <span>Closed {stamp(item.closed_ms)} UTC · {kinds[item.rule.kind]} · v{item.revision}</span>
        <button className="small-tool" onClick={() => replay(item)}>Replay at alert</button>
      </div>
      <details>
        <summary>Evidence &amp; review{item.note ? ' · Note saved' : ''}</summary>
        <p>Session {item.recording_id} · {item.feed_id} · Window {item.attempt} · Tick {item.position}</p>
        <p>First bar {stamp(item.evidence.first_open_ms)} UTC · Confirmed through {stamp(item.end_ms)} UTC (exclusive)</p>
        <p>Committed {stamp(item.committed_ms)} UTC · Detected {stamp(item.detected_ms)} UTC</p>
        <div className="watch-heading">
          {Object.entries(item.evidence).filter(([key]) => key !== 'first_open_ms')
            .map(([key, value]) => <span key={key}>{key.replaceAll('_', ' ')} <b>{value}</b></span>)}
          <a download href={'/research/api' + url}>Download evidence JSON</a>
        </div>
        <label className="field">Review note
          <Textarea rows={2} maxLength={1000} value={note} disabled={saving} onChange={e => setNote(e.target.value)} />
        </label>
        {error && <Notice tone="red">{error}</Notice>}
        <div className="engine-tools">
          <button className="btn btn-primary" disabled={saving} onClick={() => void review('REVIEWED')}>Save review</button>
          <button className="small-tool" disabled={saving} onClick={() => void review('DISMISSED')}>Dismiss</button>
          {item.status !== 'NEW' && <button className="small-tool" disabled={saving} onClick={() => void review('NEW')}>Reopen</button>}
        </div>
      </details>
    </article>
  );
}

export function RecordingWatch({ session, running, replay, snapshot }: {
  session?: string; running: boolean; snapshot?: ReactNode; replay: (item: RecordingAlert) => void;
}) {
  const [watch, setWatch] = useState<Watch>();
  const [dirty, setDirty] = useState(false);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [offline, setOffline] = useState(false);
  const [inbox, setInbox] = useState<Inbox>();
  const [filter, setFilter] = useState({ status: '', origin: '', symbol: '', scoped: false, before: 0 });
  const [generation, reload] = useState(0);
  const paused = Boolean(snapshot);
  const refresh = () => reload(n => n + 1);
  const reset = (patch: Partial<typeof filter>) => {
    setInbox(undefined);
    setFilter(f => ({ ...f, before: 0, ...patch }));
  };
  useEffect(() => {
    let active = true;
    api.get<Watch>(root + '/settings').then(settings => {
      if (active) { setWatch(settings); setEditing(!settings.rules.length); }
    }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (paused) return;
    let active = true;
    let timer: number;
    const query = new URLSearchParams();
    if (filter.status) query.set('status', filter.status);
    if (filter.origin) query.set('origin', filter.origin);
    if (filter.symbol.trim()) query.set('symbol', filter.symbol.trim());
    if (filter.scoped && session) query.set('recording', session);
    if (filter.before) query.set('before', String(filter.before));
    async function read() {
      try {
        const result = await api.get<Inbox>(root + '/inbox?' + query);
        if (!active) return;
        setInbox(result);
        setOffline(false);
      } catch {
        if (active) setOffline(true);
      } finally {
        if (active) timer = window.setTimeout(read, 3000);
      }
    }
    void read();
    return () => { active = false; window.clearTimeout(timer); };
  }, [session, filter, generation, paused]);

  async function submit(action: 'save' | 'scan' | 'reload' | 'retry', run?: number) {
    if (busy) return;
    setBusy(true);
    setMessage('');
    setError('');
    try {
      if (action === 'save' || action === 'reload') {
        const result = action === 'save' ? await api.post<Watch>(root + '/settings', watch)
          : await api.get<Watch>(root + '/settings');
        setWatch(result);
        setDirty(false);
        setEditing(false);
        setMessage('Loaded rules v' + result.revision);
      } else if (action === 'scan' && watch && session) {
        const result = await api.post<Run>(root + '/scan/' + session, { revision: watch.revision });
        reset({ status: '', symbol: '', scoped: true, origin: '' });
        setMessage('Opened run #' + result.id);
      } else if (action === 'retry') {
        await api.post(root + '/runs/' + run + '/retry', {});
      }
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (snapshot) return snapshot;
  return (
    <section className="watch-panel" aria-label="Recording signal monitor">
      <div className="engine-line">
        <strong>Signal monitor</strong>
        {watch && <span>Rules v{watch.revision} · {dirty ? 'Unsaved changes' : watch.enabled ? 'Auto on' : 'Auto off'}</span>}
        <button className="small-tool" aria-expanded={editing} onClick={() => setEditing(!editing)}>Configure rules</button>
        <button className="small-tool" disabled={busy} onClick={() => void submit('reload')}>Reload saved rules</button>
      </div>
      <p>Closed candles only, after the two-second overlap. Missing minutes reset each rule. Counts start after warm-up and exclude the unconfirmed tail.
        Research alerts only. Broker coverage is unverified.</p>
      {editing && watch && <Rules settings={watch} change={s => { setDirty(true); setMessage(''); setWatch(s); }}
        busy={busy} save={() => void submit('save')} />}
      {error && <Notice tone="red">{error}</Notice>}
      {message && <p role="status">{message}</p>}
      <div className="engine-tools">
        <button className="btn btn-secondary" disabled={busy || dirty || !watch?.rules.length || !session || running}
          onClick={() => void submit('scan')}>Scan selected recording</button>
        <span>{running ? 'Stop to scan this recording.' : 'Repeating a scan reopens the same saved run.'}</span>
      </div>
      {offline && <Notice tone="red">Inbox offline. Displayed results may be stale. Reconnecting…</Notice>}
      {inbox?.runs.length ? <details className="watch-runs" open>
        <summary>Recent runs · {inbox.runs.length}</summary>
        {inbox.runs.map(run => <div className="engine-line" key={run.id}>
          <strong>#{run.id} · {run.origin === 'SCAN' ? 'Historical scan' : 'Capture'} · v{run.revision}</strong>
          <span>{run.recording_id.slice(0, 8)} · {run.symbols.join(', ')}</span>
          <span>{run.recording_state === 'RUNNING' && run.state === 'PENDING' ? 'MONITORING' : run.state}</span>
          <span>{run.evaluated} evaluated · {run.skipped} incomplete</span>
          <span>{run.matches} {run.matches === 1 ? 'match' : 'matches'} · Through {stamp(run.processed_ms)} UTC</span>
          {run.state === 'ERROR' && <button className="small-tool" disabled={busy}
            onClick={() => void submit('retry', run.id)}>Retry run</button>}
        </div>)}
      </details> : null}
      <div className="engine-tools">
        <label className="field">Review status<SelectControl value={filter.status} onChange={e => reset({ status: e.target.value })}>
          <option value="">All statuses</option><option value="NEW">New</option>
          <option value="REVIEWED">Reviewed</option><option value="DISMISSED">Dismissed</option>
        </SelectControl></label>
        <label className="field">Alert source<SelectControl value={filter.origin} onChange={e => reset({ origin: e.target.value })}>
          <option value="">All sources</option><option value="CAPTURE">Capture</option><option value="SCAN">Historical scan</option>
        </SelectControl></label>
        <label className="field">Filter symbol<Input placeholder="All symbols" maxLength={32} value={filter.symbol}
          onChange={e => reset({ symbol: e.target.value })} /></label>
        {session && <label><input type="checkbox" checked={filter.scoped}
          onChange={e => reset({ scoped: e.target.checked })} /> Selected session only</label>}
        {filter.before > 0 && <button className="small-tool" onClick={() => reset({})}>Newest alerts</button>}
      </div>
      <h3>Alert inbox</h3>
      {!inbox && !offline && <p role="status">Loading alerts…</p>}
      {inbox && !inbox.items.length && <p>No alerts for these filters.</p>}
      {inbox?.items.map(item => <AlertRow key={item.id + '/' + item.review_revision} item={item} replay={replay} refresh={refresh} />)}
      {inbox?.next_cursor && <button className="small-tool" onClick={() => reset({ before: inbox.next_cursor! })}>Older alerts</button>}
    </section>
  );
}
