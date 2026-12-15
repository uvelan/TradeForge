import { JournalLink } from './JournalLink';
import { useState } from 'react';
import { api } from '../api';
import { useData } from '../useResearchData';
import { price, root, stamp, useAction } from './model';
import type { Day } from './model';

const fields = {
  capital: 'Capital · quote currency', risk_bps: 'Risk · bps', stop_bps: 'Stop distance · bps',
  reward_bps: 'Reward multiple · 10000 = 1R', cost_bps: 'Cost per fill · bps',
  friction: 'Adverse price units per fill', fixed_cost: 'Fixed price units per fill', max_quantity: 'Maximum units',
};
type Key = keyof typeof fields;
const keys = Object.keys(fields) as Key[];
type Study = {
  id: string; journal: string;
  request: Record<Key, number> & { mode: string; side: string; note: string };
  result: {
    decision: number | null; quantity: number; net: number | null; status: string; reason?: string;
    entry?: number; stop?: number; target?: number; exit?: number; costs?: number; gross?: number;
    budget?: number; planned_loss?: number; entry_ms?: number; exit_ms?: number;
  };
};
function Receipt({ study, day, jump }: { study: Study; day: Day; jump: (n: number) => void }) {
  const r = study.result;
  const money = (value?: number | null) => price(value ?? null, day.scale);
  return <article>
    <strong>{study.request.mode} · {study.request.side} · {r.status} {r.reason}</strong>
    <p>{study.request.note}</p>
    <p>{r.quantity} units · budget {money(r.budget)} · planned loss {money(r.planned_loss)} · {day.currency}</p>
    {r.entry_ms && <p>Entry {money(r.entry)} at {stamp(day.venue, r.entry_ms)} · stop {money(r.stop)}
      {' '}· target {money(r.target)} · exit {money(r.exit)} {r.exit_ms && stamp(day.venue, r.exit_ms)}</p>}
    <p>Gross {money(r.gross)} · costs {money(r.costs)} · net {money(r.net)} {day.currency}</p>
    <div className="md-inline">
      {r.decision !== null && <button onClick={() => jump(r.decision!)}>Go to decision</button>}
      <JournalLink id={study.journal}/>
    </div>
    <small>Study digest · {study.id}</small>
  </article>;
}

export function Studies({ day, index, pause, jump }: {
  day: Day; index: number; pause: () => void; jump: (n: number) => void;
}) {
  const [mode, setMode] = useState('MANUAL');
  const [side, direction] = useState('BUY');
  const [note, explain] = useState('');
  const [settings, change] = useState({
    capital: '', risk_bps: '', stop_bps: '', reward_bps: '20000', cost_bps: '',
    friction: '', fixed_cost: '', max_quantity: '',
  });
  const [revision, refresh] = useState(0);
  const [saved, show] = useState<Study>();
  const { busy, error, run } = useAction();
  const history = useData<Study[]>(root + '/studies/' + day.id, revision);
  return <details>
    <summary>Paper trade and strategy review</summary>
    <p>Model a single trade using the next M1 open and whole units without leverage.
      A touched stop takes precedence when both levels are hit within a bar. Results reveal later prices.
      Enter your own estimated costs. One price unit = {price(1,day.scale)} {day.currency}. 100 bps = 1%.</p>
    <fieldset disabled={busy}>
      <div className="md-grid">
        <label>Decision
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="MANUAL">Current close · {stamp(day.venue,day.bars[index][0])}</option>
            {day.venue !== 'FX' && day.basis === 'TRADE' && <option value="OPENING_RANGE">15-minute opening range</option>}
          </select>
        </label>
        <label>Direction<select value={side} onChange={(e) => direction(e.target.value)}>
          <option value="BUY">Long</option><option value="SELL">Short</option>
        </select></label>
        {keys.map((key) => <label key={key}>{fields[key]}
          <input type="number" step={1} min={0} value={settings[key]} onChange={(e) => change({ ...settings, [key]: e.target.value })}/>
        </label>)}
      </div>
      {mode === 'OPENING_RANGE' && <p>Scans the entire session for the first close outside the first 15 minutes
        in your direction, on the same side of prior VWAP, with at least 1.5× the preceding mean minute volume.</p>}
      <label>Reason and invalidation<textarea value={note} maxLength={800} onChange={(e) => explain(e.target.value)} /></label>
      <button className="md-primary" disabled={note.trim().length < 5 || keys.some((k) => !/^\d+$/.test(settings[k]))}
        onClick={() => run(async () => {
          pause(); show(undefined);
          const result = await api.post<Study>(root + '/studies', {
            source: day.id, mode, side, note, index: mode === 'MANUAL' ? index : 0,
            ...Object.fromEntries(keys.map((key) => [key, Number(settings[key])])),
          });
          show(result); refresh((n) => n + 1);
        })}>Run paper study and save to journal</button>
    </fieldset>
    {(error || history?.error) && <p role="alert">{error || history?.error}</p>}
    {saved && <Receipt study={saved} day={day} jump={jump} />}
    <details>
      <summary>Saved outcomes · latest 50</summary>
      {history?.data?.map((study) => <Receipt key={study.id} study={study} day={day} jump={jump} />)}
    </details>
  </details>;
}
