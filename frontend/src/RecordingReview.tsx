import { useState } from 'react';
import { api } from './api';
import { Notice } from './components';
import { PriceChart, type Slot } from './RecordedCandles';
import { useData } from './useResearchData';
import './forexTools.css';

const root = '/market/engine/sessions';
type Quality = {
  state: string;
  feed: string;
  windows: number;
  failed: number;
  recovered: number;
  duplicates: number;
  remaining_ms: number;
  digest: string;
  symbols: {
    symbol: string;
    ticks: number;
    late: number;
    longest_gap_ms: number | null;
    leading_ms: number | null;
    trailing_ms: number | null;
    clock_errors: number;
    worst_delay_ms: number | null;
    gaps_over_30s: number;
    flagged: boolean;
  }[];
};
const ms = (n: number | null) => (n === null ? '—' : n.toLocaleString() + ' ms');
export function RecordingQuality({ session }: { session: string }) {
  const [rev, refresh] = useState(0);
  const data = useData<Quality>(root + '/' + session + '/quality', rev);
  const r = data?.data;
  return (
    <section aria-label="Recording diagnostics" className="tf-review">
      <div className="tf-actions">
        <strong>Observed tick quality</strong>
        <button className="small-tool" onClick={() => refresh((n) => n + 1)}>
          Recheck recording
        </button>
      </div>
      {data?.error && <Notice tone="red">{data.error}</Notice>}
      {r && (
        <>
          <p>
            {r.state} · {r.feed} · {r.windows} polls · {r.failed} failed · {r.recovered} recovered ·{' '}
            {r.duplicates} overlaps excluded · {ms(r.remaining_ms)} until planned end
          </p>
          <div className="tf-cards">
            {r.symbols.map((l) => (
              <article key={l.symbol}>
                <strong>
                  {l.symbol} · {l.flagged ? 'Inspect gaps or timing' : 'No timing flags'}
                </strong>
                <p>
                  {l.ticks.toLocaleString()} ticks · {l.late} late · {l.clock_errors} negative delays
                </p>
                <p>
                  Longest gap {ms(l.longest_gap_ms)} · {l.gaps_over_30s} over 30 seconds
                </p>
                <p>
                  Leading / trailing silence {ms(l.leading_ms)} / {ms(l.trailing_ms)}
                </p>
                <p>Largest receipt delay {ms(l.worst_delay_ms)}</p>
              </article>
            ))}
          </div>
          <p>
            Silence can reflect market inactivity. Polling delay includes batching. These observations cannot
            establish broker completeness or strict cross-symbol arrival order.
          </p>
          <small>Diagnostic SHA-256 · {r.digest}</small>
        </>
      )}
    </section>
  );
}

type Source = {
  id: string;
  state: string;
  symbols: string[];
  from_ms: number;
  cursor_ms: number;
  feed_id: string;
};
type Prompt = {
  digest: string;
  symbol: string;
  offset: number;
  end: number;
  slots: Slot[];
  result: null | {
    journal_id: string;
    choice: string;
    answer: string;
    high: number;
    low: number;
    close: number;
    reasoning: string;
    following: Slot | null;
  };
};
type Journal = { openJournal: (id: string) => Promise<void>; saved: () => void };
function Question({
  url,
  symbol,
  offset,
  saved,
  openJournal,
}: Journal & { url: string; symbol: string; offset: number }) {
  const [revision, reload] = useState(0),
    [choice, choose] = useState(''),
    [reason, write] = useState(''),
    [busy, lock] = useState(false),
    [error, fail] = useState('');
  const current = useData<Prompt>(
    url + '?' + new URLSearchParams({ symbol, offset: String(offset) }),
    revision,
  );
  const [receipt, show] = useState<Prompt>();
  const q = receipt ?? current?.data;
  if (!q) return <p role="status">{current?.error ?? 'Loading the recording…'}</p>;
  const r = q.result;
  async function submit(digest: string) {
    lock(true);
    fail('');
    try {
      show(await api.post<Prompt>(url, { symbol, offset, digest, choice, reasoning: reason }));
      saved();
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <>
      <p>
        {q.symbol} · M1 BID · six candles through {new Date(q.end).toISOString()} exclusive
      </p>
      <PriceChart side="bid" slots={r?.following ? [...q.slots, r.following] : q.slots} />
      <details>
        <summary>Inspect the six candles</summary>
        {q.slots.map((b) => (
          <p key={b.open_ms}>
            {new Date(b.open_ms).toISOString().slice(11, 16)} UTC · H {b.bid!.high} · L {b.bid!.low} · C{' '}
            {b.bid!.close}
          </p>
        ))}
      </details>
      {r ? (
        <div className="coach-receipt">
          <strong>
            {r.choice === r.answer ? 'Correct' : 'Revisit the range'} · {r.answer}
          </strong>
          <p>
            The prior five bars ranged from {r.low} to {r.high}. The sixth closed at {r.close}. Your choice
            was {r.choice}.
          </p>
          <p>{r.reasoning}</p>
          <p>
            {r.following?.bid
              ? 'Next minute close ' + r.following.bid.close
              : 'No confirmed next price available'}
          </p>
          <button
            className="text-button"
            onClick={() => void openJournal(r.journal_id).catch((e) => fail(e.message))}
          >
            Open {r.journal_id}
          </button>
        </div>
      ) : (
        <fieldset disabled={busy}>
          <legend>Where did the sixth close finish relative to the previous five candles?</legend>
          <p>Equal prices count as inside. The next minute stays hidden until submission.</p>
          {['ABOVE', 'INSIDE', 'BELOW'].map((v) => (
            <label className="coach-choice" key={v}>
              <input type="radio" name="range-answer" checked={choice === v} onChange={() => choose(v)} />
              {v}
            </label>
          ))}
          <label>
            Chart reasoning
            <textarea rows={3} value={reason} maxLength={1000} onChange={(e) => write(e.target.value)} />
          </label>
          <button
            className="small-tool"
            disabled={!choice || reason.trim().length < 10}
            onClick={() => void submit(q.digest)}
          >
            Save chart answer
          </button>
        </fieldset>
      )}
      {error && (
        <>
          <Notice tone="red">{error}</Notice>
          <button
            className="small-tool"
            onClick={() => {
              show(undefined);
              fail('');
              reload((n) => n + 1);
            }}
          >
            Refresh exercise
          </button>
        </>
      )}
    </>
  );
}

export function ChartPractice(props: Journal) {
  const [before, page] = useState(0),
    [archived, archive] = useState(false),
    [selected, pick] = useState(''),
    [symbol, change] = useState(''),
    [offset, move] = useState(0);
  const sources = useData<{ items: Source[]; next_cursor: number | null }>(
    root + '?archived=' + archived + (before ? '&before=' + before : ''),
    0,
  );
  const options =
    sources?.data?.items.filter(
      (s) => s.state !== 'RUNNING' && s.feed_id && s.cursor_ms - s.from_ms >= 422000,
    ) ?? [];
  const item = options.find((x) => x.id === selected);
  function reset() {
    pick('');
    change('');
    move(0);
  }
  return (
    <div className="tf-review">
      <p>
        Use a finished local tick recording with seven observed minutes and a confirming poll. The drill
        grades range classification only.
      </p>
      <div className="tf-actions">
        <button
          className="small-tool"
          onClick={() => {
            reset();
            archive(!archived);
            page(0);
          }}
        >
          {archived ? 'Current sessions' : 'Archived sessions'}
        </button>
        {before > 0 && (
          <button
            className="small-tool"
            onClick={() => {
              reset();
              page(0);
            }}
          >
            Newest recordings
          </button>
        )}
        {sources?.data?.next_cursor && (
          <button
            className="small-tool"
            onClick={() => {
              reset();
              page(sources.data!.next_cursor!);
            }}
          >
            Older recordings
          </button>
        )}
      </div>
      {sources?.error && <Notice tone="red">{sources.error}</Notice>}
      <label>
        Practice recording
        <select
          value={selected}
          onChange={(e) => {
            pick(e.target.value);
            change('');
            move(0);
          }}
        >
          <option value="">Choose a recording</option>
          {options.map((o) => (
            <option key={o.id} value={o.id}>
              {o.symbols.join(' + ')} · {new Date(o.from_ms).toISOString()} · {o.id.slice(0, 8)}
            </option>
          ))}
        </select>
      </label>
      {item && (
        <>
          <label>
            Chart instrument
            <select value={symbol} onChange={(e) => change(e.target.value)}>
              <option value="">Choose symbol</option>
              {item.symbols.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
          <label>
            Skip complete UTC minutes
            <select value={offset} onChange={(e) => move(Number(e.target.value))}>
              {Array.from(
                {
                  length: Math.max(
                    1,
                    Math.floor((item.cursor_ms - 2000) / 60000) - Math.ceil(item.from_ms / 60000) - 6,
                  ),
                },
                (_, i) => (
                  <option key={i}>{i}</option>
                ),
              )}
            </select>
          </label>
          {symbol && (
            <Question
              key={selected + ':' + symbol + ':' + offset}
              url={root + '/' + selected + '/drill'}
              symbol={symbol}
              offset={offset}
              {...props}
            />
          )}
        </>
      )}
    </div>
  );
}
