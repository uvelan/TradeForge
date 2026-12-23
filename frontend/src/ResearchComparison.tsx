export type Cohort = {
  id: string;
  feed: string;
  horizon: number;
  tariff: string | null;
  universe: string;
  start: string;
  end: string;
  n: number;
  missing: number;
  priced?: number;
  net: number | null;
  slippage: number;
  uncertainty: number | null;
  rejections: Record<string, number>;
  stale: boolean;
};

const fmt = (v: number): string => {
  const s = v < 0 ? '-' : '';
  const a = Math.abs(Math.trunc(v));
  return `${s}${Math.floor(a / 100)}.${String(a % 100).padStart(2, '0')}`;
};

const KEYS = ['feed', 'horizon', 'tariff', 'universe', 'start', 'end'] as const;

function CohortPanel({ side, c }: { side: string; c: Cohort }) {
  const rej = Object.entries(c.rejections).sort(([a], [b]) => a.localeCompare(b));
  const missPct = c.n > 0 ? `${Math.round((c.missing / c.n) * 100)}%` : 'n/a';
  return (
    <section aria-label={`${side} cohort ${c.id}`}>
      <h3>{side} · {c.id}</h3>
      <dl>
        <dt>Window</dt><dd>{c.start} to {c.end}</dd>
        <dt>Inputs</dt><dd>{c.feed} | h={c.horizon} | {c.universe} | tariff={c.tariff ?? 'unavailable'}</dd>
        <dt>Sample / Missing</dt><dd>n={c.n}, missing={c.missing} ({missPct}) · {c.priced ?? c.n-c.missing} priced</dd>
        <dt>Net</dt><dd>{c.net === null ? 'unavailable' : fmt(c.net)}</dd>
        <dt>Slippage</dt><dd>{fmt(c.slippage)}</dd>
        <dt>Uncertainty</dt><dd>{c.uncertainty === null ? 'unavailable' : `±${fmt(c.uncertainty)}`}</dd>
        <dt>Status</dt><dd>{c.stale ? 'stale' : 'current'}</dd>
      </dl>
      <details open>
        <summary>Rejection mix ({rej.length} codes)</summary>
        {rej.length === 0 ? <p>None</p> : (
          <ul>{rej.map(([k, v]) => <li key={k}>{k} · {v}</li>)}</ul>
        )}
      </details>
    </section>
  );
}

export function ResearchComparison({ left, right }: { left: Cohort; right: Cohort }) {
  const incompatible = KEYS.filter((k) => left[k] !== right[k]);
  const unavailable: string[] = [];
  if (!left.tariff?.trim() || !right.tariff?.trim()) unavailable.push('tariff');
  if (left.net === null || right.net === null) unavailable.push('net');
  if (left.uncertainty === null || right.uncertainty === null) unavailable.push('uncertainty');
  if ((left.priced ?? left.n - left.missing) < 20) unavailable.push(`${left.id} (observed<20)`);
  if ((right.priced ?? right.n - right.missing) < 20) unavailable.push(`${right.id} (observed<20)`);
  if (left.stale) unavailable.push(`${left.id} (stale)`);
  if (right.stale) unavailable.push(`${right.id} (stale)`);

  const comparable = incompatible.length === 0 && unavailable.length === 0;
  const delta = comparable ? right.net! - left.net! : null;

  return (
    <article aria-label="Offline research cohort comparison">
      <h2>Research cohort comparison</h2>
      <div role="status" aria-live="polite">
        {comparable && delta !== null ? (
          <p>Baseline delta ({right.id} - {left.id}) · {delta > 0 ? `+${fmt(delta)}` : fmt(delta)}</p>
        ) : (
          <p>
            Delta withheld.
            {incompatible.length > 0 && ` Incompatible fields · ${incompatible.join(', ')}.`}
            {unavailable.length > 0 && ` Unavailable evidence · ${unavailable.join(', ')}.`}
          </p>
        )}
      </div>
      <CohortPanel side="Left" c={left} />
      <CohortPanel side="Right" c={right} />
      <p><small>No pooling or promotion performed.</small></p>
    </article>
  );
}
