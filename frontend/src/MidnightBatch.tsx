import { useState } from 'react';
import { api } from './api';
import { Notice } from './components';
type Batch = {
  sessions: {
    run_id: string;
    day: string;
    symbol: string;
    complete: boolean;
    quotes: number;
    cases: number;
    decisions: number;
  }[];
  digest: string;
  input_kind: string;
};
export function MidnightBatch({
  strategy,
  version,
  initial,
  open,
}: {
  strategy: string;
  version: number;
  initial: string;
  open: (id: string) => void;
}) {
  const [start, from] = useState(initial),
    [end, to] = useState(initial),
    [pair, pick] = useState('BOTH');
  const [busy, lock] = useState(false),
    [error, fail] = useState(''),
    [report, show] = useState<Batch>();
  function reset() {
    show(undefined);
    fail('');
  }
  async function run() {
    reset();
    lock(true);
    try {
      show(
        await api.post<Batch>('/strategies/v1/' + strategy + '/midnight-batch', {
          version,
          start,
          end,
          symbols: pair === 'BOTH' ? ['GBPUSD', 'AUDUSD'] : [pair],
        }),
      );
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <details className="tf-review">
      <summary>Scan past Midnight sessions</summary>
      <p>
        Run this saved version on scheduled dates across up to 31 past New York days. Repeating a scan reuses
        saved sessions. No live terminal is used.
      </p>
      <fieldset disabled={busy} className="tf-actions">
        <label>
          First day
          <input
            type="date"
            value={start}
            onChange={(e) => {
              reset();
              from(e.target.value);
            }}
          />
        </label>
        <label>
          Last day
          <input
            type="date"
            value={end}
            onChange={(e) => {
              reset();
              to(e.target.value);
            }}
          />
        </label>
        <label>
          Batch instruments
          <select
            value={pair}
            onChange={(e) => {
              reset();
              pick(e.target.value);
            }}
          >
            <option value="BOTH">Both pairs</option>
            <option>GBPUSD</option>
            <option>AUDUSD</option>
          </select>
        </label>
        <button className="small-tool" disabled={!start || !end} onClick={() => void run()}>
          {busy ? 'Scanning…' : 'Scan saved dates'}
        </button>
      </fieldset>
      {error && <Notice tone="red">{error}</Notice>}
      {report && (
        <>
          <p>
            {report.sessions.length} sessions · {report.input_kind} ·{' '}
            {report.sessions.filter((s) => !s.complete).length} incomplete
          </p>
          {report.sessions.map((s) => (
            <div key={s.run_id} className="tf-actions">
              <button className="small-tool" onClick={() => open(s.run_id)}>
                {s.symbol} · {s.day}
              </button>
              <span>
                {s.complete ? 'Complete' : 'Incomplete'} · {s.quotes} quotes · {s.cases} cases · {s.decisions}{' '}
                decisions
              </span>
            </div>
          ))}
          <small>{report.digest}</small>
        </>
      )}
    </details>
  );
}
