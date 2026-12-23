import React, { useState } from 'react';

export type Prompt = { id: string; bars: number[][]; context: string; cutoff: number; missing: string[] };
export type Answer = { side: 'BUY' | 'SELL' | 'ABSTAIN'; trigger: string; invalidation: string; risk: number; cost: number };
export type Reveal = { answer: Answer; bars: number[][]; net: number | null; score: number; feedback: string[]; next: string;
  revision?:string; cutoff?:number; start?:number };

const fmt = (c: number | null) => (c === null ? 'N/A' : `₹${(c / 100).toFixed(2)}`);

function CloseChart({ bars, label }: { bars: number[][]; label: string }) {
  const w = 320, h = 96, p = 8;
  const closes = bars.map((b) => b[4]);
  const lo = closes.length ? Math.min(...closes) : 0;
  const hi = closes.length ? Math.max(...closes) : 1;
  const span = Math.max(1, hi - lo);
  const pts = closes
    .map((c, i) => {
      const x = p + (closes.length > 1 ? (i / (closes.length - 1)) * (w - p * 2) : (w - p * 2) / 2);
      const y = h - p - ((c - lo) / span) * (h - p * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${w} ${h}`} width="100%" style={{maxWidth:520}}>
      <polyline fill="none" stroke="currentColor" strokeWidth="2" points={pts} />
      <text x={p} y={p + 9} fontSize="10">{fmt(hi)}</text>
      <text x={p} y={h - 2} fontSize="10">{fmt(lo)}</text>
    </svg>
  );
}

export function ResearchPractice({
  prompt,
  reveal,
  onAnswer,
  busy,
}: {
  prompt: Prompt;
  reveal?: Reveal;
  onAnswer: (a: Answer) => void;
  busy: boolean;
}) {
  const [side, setSide] = useState<Answer['side']>('ABSTAIN');
  const [trigger, setTrigger] = useState('');
  const [invalidation, setInvalidation] = useState('');
  const [risk, setRisk] = useState(0);
  const [cost, setCost] = useState(0);

  const visible = reveal ? reveal.bars : prompt.bars.filter((b) => b[0] + 60000 <= prompt.cutoff);
  const state = reveal ? 'revealed' : 'blind';

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!busy && !reveal) onAnswer({ side, trigger: trigger.trim(), invalidation: invalidation.trim(), risk, cost });
  };

  return (
    <section data-state={state} data-prompt-id={prompt.id} aria-busy={busy}>
      <h2>Cash exercise · {state}</h2>
      <p>{prompt.context}</p>
      {prompt.missing.length > 0 && <p role="note">Missing · {prompt.missing.join(', ')}</p>}
      <CloseChart bars={visible} label={`${state} close chart (${visible.length} bars)`} />

      {!reveal ? (
        <form onSubmit={submit}>
          <fieldset className="ag-tools" disabled={busy}>
            <legend>Your Decision</legend>
            <label htmlFor={`${prompt.id}-side`}>Side</label>
            <select id={`${prompt.id}-side`} value={side} onChange={(e) => setSide(e.target.value as Answer['side'])}>
              <option value="ABSTAIN">ABSTAIN</option>
              <option value="BUY">BUY</option>
              <option value="SELL">SELL</option>
            </select>
            <label htmlFor={`${prompt.id}-trigger`}>Trigger</label>
            <select required id={`${prompt.id}-trigger`} value={trigger} onChange={e=>setTrigger(e.target.value)}>
              <option value="">Choose trigger</option><option value="range break">Range break</option>
              <option value="insufficient evidence">Insufficient evidence</option></select>
            <label htmlFor={`${prompt.id}-inval`}>Invalidation</label>
            <select required id={`${prompt.id}-inval`} value={invalidation} onChange={e=>setInvalidation(e.target.value)}>
              <option value="">Choose rule</option><option value="range re-entry">Range re-entry</option>
              <option value="wait for confirmation">Wait for confirmation</option></select>
            <label htmlFor={`${prompt.id}-risk`}>Risk (paise)</label>
            <input id={`${prompt.id}-risk`} type="number" min={0} value={risk} onChange={(e) => setRisk(Number(e.target.value))} />
            <label htmlFor={`${prompt.id}-cost`}>Cost (paise)</label>
            <input id={`${prompt.id}-cost`} type="number" min={0} value={cost} onChange={(e) => setCost(Number(e.target.value))} />
            <button type="submit">{busy ? 'Checking...' : 'Submit'}</button>
          </fieldset>
        </form>
      ) : (
        <div role="region" aria-label="Drill outcome">
          <p>Submitted · {reveal.answer.side} | Risk · {fmt(reveal.answer.risk)} | Cost · {fmt(reveal.answer.cost)}</p>
          <p>Outcome · {fmt(reveal.net)} | Score · {reveal.score}</p>
          <ul>
            {reveal.feedback.map((f, i) => <li key={i}>{f}</li>)}
          </ul>
          <p>Next · {reveal.next}</p>
        </div>
      )}
    </section>
  );
}
