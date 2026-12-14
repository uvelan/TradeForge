import { useState } from 'react';
import { api } from './api';
import { Notice } from './components';
import { useData } from './useResearchData';
import { price, usd, utc } from './PaperPortfolio';

const root = '/paper/execution-studies';
const labels = {
  capacity: 'Exit units per tick',
  latency_ms: 'Exit delay · ms',
  impact_points: 'Impact at full capacity · points',
  widen_points: 'Adverse quote shift · points',
  extra_slippage: 'Additional exit slippage · points',
  extra_fee: 'Extra exit fee · cents per lot',
  rollover_minute: 'UTC rollover minute · 0 to 1439',
  financing: 'Rollover cents per lot · negative for credit',
  break_even: 'Break-even after points · 0 off',
  trailing: 'Trail distance · points · 0 off',
};
type Key = keyof typeof labels;
const keys = Object.keys(labels) as Key[];
type Data = {
  digest: string;
  scenario: Record<Key, number> & { run: string; chain: string; seq: number };
  report: {
    remaining: number;
    net: number | null;
    original_net: number;
    delta: number | null;
    mae_points: number;
    mfe_points: number;
    fees: number;
    financing: number;
    status: string;
    observations: number;
    fills: {
      sequence: number;
      ms: number;
      price: number;
      reason: string;
      quantity: number;
      remaining: number;
    }[];
  };
};
export function ExecutionStudy({ run, chain, seq }: { run: string; chain: string; seq: number }) {
  const [open, toggle] = useState(false),
    [busy, lock] = useState(false),
    [error, fail] = useState('');
  const [config, set] = useState({
    capacity: '10000000',
    latency_ms: '0',
    impact_points: '0',
    widen_points: '0',
    extra_slippage: '0',
    extra_fee: '0',
    rollover_minute: '1320',
    financing: '0',
    break_even: '0',
    trailing: '0',
  });
  const [data, show] = useState<Data>(),
    [version, refresh] = useState(0);
  const result = data?.report;
  const saved = useData<{ digest: string; created: string }[]>(root + '?run=' + run + '&seq=' + seq, version);
  async function calculate(digest?: string) {
    lock(true);
    fail('');
    show(undefined);
    try {
      const outcome = digest
        ? await api.get<Data>(root + '/' + digest)
        : await api.post<Data>(root, {
            run,
            chain,
            seq,
            ...Object.fromEntries(keys.map((k) => [k, Number(config[k])])),
          });
      if (outcome.scenario.run !== run || outcome.scenario.chain !== chain || outcome.scenario.seq !== seq)
        throw Error('Study belongs to another trade');
      set(Object.fromEntries(keys.map((k) => [k, String(outcome.scenario[k] ?? 0)])) as typeof config);
      show(outcome);
      refresh((n) => n + 1);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <details className="tf-review" onToggle={(e) => toggle(e.currentTarget.open)}>
      <summary>Stress test this exit</summary>
      {open && (
        <fieldset disabled={busy}>
          <p>
            Replay the original entry and exit requests against observed quotes through the original close.
            Delay uses market time. Impact grows with units filled per tick. The quote shift also affects triggers. No later price is used to clear leftover units.
          </p>
          <div className="pf-grid">
            {keys.map((k) => (
              <label key={k}>
                {labels[k]}
                <input
                  type="number"
                  step={k === 'capacity' ? 1000 : 1}
                  value={config[k]}
                  onChange={(e) => {
                    show(undefined);
                    fail('');
                    set({ ...config, [k]: e.target.value });
                  }}
                />
              </label>
            ))}
          </div>
          <div className="tf-actions">
            <button
              className="small-tool"
              disabled={keys.some((k) => !/^-?\d+$/.test(config[k]))}
              onClick={() => void calculate()}
            >
              Run exit study
            </button>
            {saved?.data?.length ? (
              <label>
                Reproduce saved study
                <select
                  value=""
                  onChange={(e) => {
                    if (e.target.value) void calculate(e.target.value);
                  }}
                >
                  <option value="">Select result</option>
                  {saved.data.map((r) => (
                    <option key={r.digest} value={r.digest}>
                      {r.created} · {r.digest.slice(0, 8)}
                    </option>
                  ))}
                </select>
              </label>
            ) : null}
          </div>
          {(error || saved?.error) && <Notice tone="red">{error || saved?.error}</Notice>}
          {result && (
            <>
              <strong>
                {result.status} · {result.remaining} units remaining
              </strong>
              <p>
                Original {usd(result.original_net)} · modeled{' '}
                {result.net === null ? 'unavailable' : usd(result.net)} · difference{' '}
                {result.delta === null ? 'unavailable' : usd(result.delta)}
              </p>
              <p>
                Fees {usd(result.fees)} · financing {usd(result.financing)} · adverse / favorable excursion{' '}
                {result.mae_points} / {result.mfe_points} points · {result.observations} quotes
              </p>
              <details>
                <summary>{result.fills.length} modeled exits</summary>
                {result.fills.slice(0, 100).map((f, i) => (
                  <p key={f.sequence + '-' + i}>
                    {utc(f.ms)} · {f.quantity} at {price(f.price)} · {f.reason} · {f.remaining} remaining
                  </p>
                ))}
                {result.fills.length > 100 && <p>Showing first 100 fills.</p>}
              </details>
              <small>Evidence · {data?.digest}</small>
            </>
          )}
        </fieldset>
      )}
    </details>
  );
}
