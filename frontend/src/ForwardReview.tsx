import { ExecutionStudy } from './ExecutionStudy';
import { Curve } from './ForwardCurve';
import { useState } from 'react';
import { api } from './api';
import { Card, Notice, SectionTitle } from './components';
import { price, usd, utc } from './PaperPortfolio';
import { useData } from './useResearchData';

const root = '/paper/forward/review';
const storage = 'tradeforge.forward.review.runs';
type Account = {
  id: string;
  name: string;
  start: number;
  status: string;
  feed: string;
  managed: number;
  trades: number;
  cursor: number;
};
type Metrics = {
  closed: number;
  wins: number;
  losses: number;
  flat: number;
  net: number;
  fees: number;
  closed_drawdown: number;
  longest_loss_streak: number;
  expectancy: number | null;
  profit_factor: number | null;
  mean_r: number | null;
};
type Session = Pick<Account, 'name' | 'start' | 'status'> & {
  run: string;
  through: number;
  halt: string | null;
  late: number;
  summary: Metrics;
  receipt: { chain: string; cash: number; revision: number };
  benchmark: null | { status: string; delta: number | null };
};
type Fill = { kind: string; ms: number; price: number; quantity: number; fee: number; fill_id: string };
type Trade = {
  run: string;
  seq: number;
  order: string;
  opened: number;
  closed: number;
  symbol: string;
  side: string;
  reason: string;
  strategy: string;
  net: number;
  gross: number;
  fees: number;
  r: number;
  risk: number;
  fills: Fill[];
};
type Lesson = Pick<Trade, 'run' | 'seq'> & {
  journal_id: string;
  revision: number;
  note: string;
  verdict: string;
  tags: string[];
};
const dimensions = {
  symbol: 'Instrument',
  side: 'Direction',
  strategy: 'Strategy version',
  reason: 'Exit reason',
  day: 'Close date · UTC',
};
type Dimension = keyof typeof dimensions;
type Report = {
  digest: string;
  execution: {
    fills: number; midpoint_half_cents: number; spread_half_cents: number;
    slippage_cents: number; fee_cents: number; p95_receipt_ms: number | null;
    max_receipt_ms: number | null; digest: string;
    cohorts: (Metrics & { sessions: number; late: number; start: number; through: number })[];
  };
  sessions: Session[];
  summary: Metrics;
  trades: Trade[];
  groups: Record<Dimension, (Metrics & { group: string })[]>;
  lessons: Lesson[];
  reviewed: number;
  tags: Record<string, number>;
  profile: { feed: string; managed: boolean; symbols: string[] };
};
const amount = (n: number | null) => (n === null ? '—' : usd(n));
const errorText = (e: unknown) => (e instanceof Error ? e.message : 'Review failed');
const id = (t: Pick<Trade, 'run' | 'seq'>) => t.run + '-' + t.seq;

function download(report: Report) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'forward-review-' + report.digest.slice(0, 12) + '.json';
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Scorecard({ report }: { report: Report }) {
  const [dimension, group] = useState<Dimension>('symbol');
  const m = report.summary;
  const x = report.execution;
  const halfCents = (n: number) => '$' + (n / 200).toFixed(3);
  const points = [0];
  for (const t of report.trades) points.push(points[points.length - 1] + t.net);
  const stats = {
    'Net after fees': usd(m.net),
    'Wins / losses / flat': [m.wins, m.losses, m.flat].join(' / '),
    'Mean per trade': amount(m.expectancy),
    'Mean R': m.mean_r ?? '—',
    'Profit factor': m.profit_factor ?? '—',
    Fees: usd(m.fees),
    'Closed drawdown': usd(m.closed_drawdown),
    'Longest loss streak': m.longest_loss_streak,
  };
  return (
    <>
      <div className="pf-bar">
        <strong>
          {report.profile.feed} · {report.profile.symbols.join(' + ')} ·{' '}
          {report.profile.managed ? 'Operator managed' : 'Automated'}
        </strong>
        <button className="small-tool" onClick={() => download(report)}>
          Download review JSON
        </button>
      </div>
      <div className="pf-metrics">
        {Object.entries(stats).map(([title, value]) => (
          <div key={title}>
            <span>{title}</span>
            <strong>{value}</strong>
          </div>
        ))}
      </div>
      <p>
        Independent USD simulations. Drawdown uses cumulative net at each close. Partial exits count toward
        the original trade. Export includes personal notes.
      </p>
      {m.closed < 30 && (
        <Notice>
          {m.closed
            ? 'Small sample. Fewer than 30 closed trades.'
            : 'No closed trades. Ratios are unavailable.'}{' '}
          Results are descriptive only.
        </Notice>
      )}
      <Curve points={points} closed={m.closed} />
      <details>
        <summary>Execution costs and session comparison</summary>
        {x.fills ? <>
          <p>Midpoint P&amp;L {halfCents(x.midpoint_half_cents)} · spread cost {halfCents(x.spread_half_cents)}
            {' '}· modeled slippage {usd(x.slippage_cents)} · fees {usd(x.fee_cents)} · reconciled net {usd(m.net)}</p>
          <p>Quote receipt delay across {x.fills} fills · 95th percentile {x.p95_receipt_ms} ms · maximum {x.max_receipt_ms} ms.
            This includes polling and clock differences. Multiple fills can use the same quote.</p>
        </> : <p>No fills to attribute.</p>}
        {!x.cohorts.length && <p>Select at least two compatible sessions to compare periods.</p>}
        {x.cohorts.map((c, i) => (
          <p key={c.start}>
            <strong>{i ? 'Recent' : 'Earlier'} · {c.sessions} sessions</strong> · {utc(c.start)} to {utc(c.through)}
            {' '}· {c.closed} closed · net {usd(c.net)} · per trade {amount(c.expectancy)}
            {' '}· closed drawdown {usd(c.closed_drawdown)} · {c.late} late ticks excluded
          </p>
        ))}
        <p>Descriptive paper results only. Periods are split by session count and can contain different numbers of trades.</p>
        <small>Cost attribution SHA-256 · {x.digest}</small>
      </details>
      <details className="pf-box">
        <summary>Verified sessions · {report.sessions.length}</summary>
        {report.sessions.map((s) => (
          <div key={s.run} className="fr-session">
            <strong>
              {s.name} · {s.run.slice(3, 10)} · {s.status} {s.halt}
            </strong>
            <div>
              {utc(s.start)} ·{' '}
              {s.through < s.start ? 'No observation window processed' : 'through ' + utc(s.through)}
            </div>
            <div>
              {s.summary.closed} closed · {usd(s.summary.net)} net · {usd(s.receipt.cash)} closing cash ·{' '}
              {s.late} late ticks excluded
            </div>
            {s.benchmark && (
              <div>
                Frozen backtest · {s.benchmark.status} · mean difference {amount(s.benchmark.delta)}
              </div>
            )}
            <small>
              Revision {s.receipt.revision} · {s.receipt.chain}
            </small>
          </div>
        ))}
        <small>Evidence SHA-256 · {report.digest}</small>
      </details>
      {m.closed > 0 && (
        <>
          <div className="pf-bar">
            <h3>Breakdown</h3>
            <select
              aria-label="Group results by"
              value={dimension}
              onChange={(e) => group(e.target.value as Dimension)}
            >
              {Object.entries(dimensions).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          {report.groups[dimension].map((row) => (
            <div key={row.group} className="pf-entry">
              <strong>{row.group}</strong>
              <span>
                {row.closed} closed · {row.wins} won
              </span>
              <span>{usd(row.net)} net</span>
              <span>{row.mean_r} R avg</span>
            </div>
          ))}
        </>
      )}
    </>
  );
}

type Actions = { busy: boolean; save: (payload: object) => Promise<void> };
function TradeDetail({
  trade: t,
  session,
  history,
  save,
  busy,
}: Actions & { trade: Trade; session: Session; history: Lesson[] }) {
  const last = history.at(-1);
  const [verdict, setVerdict] = useState(last?.verdict ?? 'UNCERTAIN');
  const [note, setNote] = useState(last?.note ?? '');
  const [tags, setTags] = useState(last?.tags.join(', ') ?? '');
  const labels = tags
    .split(',')
    .map((v) => v.trim())
    .filter(Boolean);
  const valid = labels.length <= 8 && labels.every((v) => /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,23}$/.test(v));
  return (
    <section className="pf-box fr-detail" aria-label="Trade evidence">
      <strong>
        {session.name} · {session.run.slice(3, 10)} · {t.side} {t.symbol} · {t.strategy}
      </strong>
      <p>
        {t.reason} · {usd(t.gross)} gross · {usd(t.fees)} fees · {usd(t.net)} net · {usd(t.risk)} initial risk
        · {t.r} R
      </p>
      {t.fills.map((f) => (
        <div key={f.fill_id} className="pf-entry">
          <span>
            {f.kind} · #{f.fill_id.split('-').at(-1)}
          </span>
          <span>{utc(f.ms)}</span>
          <span>
            {f.quantity.toLocaleString()} at {price(f.price)}
          </span>
          <span>{usd(f.fee)} fee</span>
        </div>
      ))}
      <ExecutionStudy run={t.run} seq={t.seq} chain={session.receipt.chain} />
      {history.length > 0 && (
        <details>
          <summary>Review history · {history.length}</summary>
          {history.map((h) => (
            <p key={h.journal_id}>
              {h.journal_id} · {h.verdict} · {h.note} · {h.tags.join(', ')}
            </p>
          ))}
        </details>
      )}
      <div className="pf-grid">
        <label>
          Process review
          <select value={verdict} onChange={(e) => setVerdict(e.target.value)}>
            <option value="UNCERTAIN">Uncertain</option>
            <option value="FOLLOWED_PLAN">Followed plan</option>
            <option value="DEVIATION">Deviation</option>
          </select>
        </label>
        <label>
          Tags · comma separated
          <input value={tags} placeholder="timing, early-exit" onChange={(e) => setTags(e.target.value)} />
        </label>
      </div>
      {!valid && (
        <Notice>
          Use up to eight tags. Start each with a letter or digit and use up to 24 letters, digits,
          underscores or hyphens.
        </Notice>
      )}
      <label>
        Lesson for the next session
        <textarea rows={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <div className="pf-bar">
        <button
          className="small-tool"
          disabled={busy || !valid || note.trim().length < 5}
          onClick={() =>
            void save({
              run: t.run,
              chain: session.receipt.chain,
              seq: t.seq,
              revision: last?.revision ?? 0,
              verdict,
              note,
              tags: labels,
            })
          }
        >
          {last ? 'Append correction' : 'Save to journal'}
        </button>
        {last && <span>Saved · {last.journal_id}</span>}
      </div>
    </section>
  );
}

function Trades({ report, save, busy }: Actions & { report: Report }) {
  const [selected, select] = useState('');
  const [filter, filterBy] = useState('all');
  const [page, go] = useState(0);
  const histories = new Map<string, Lesson[]>();
  for (const h of report.lessons) {
    const key = id(h);
    if (!histories.has(key)) histories.set(key, []);
    histories.get(key)!.push(h);
  }
  const matches = report.trades
    .filter((t) => filter === 'all' || (filter === 'losses' ? t.net < 0 : !histories.has(id(t))))
    .reverse();
  const start = Math.min(page, Math.max(0, Math.floor((matches.length - 1) / 20) * 20));
  return (
    <>
      <div className="pf-bar">
        <h3>
          Trade reviews · {report.reviewed}/{report.summary.closed}
        </h3>
        <select
          aria-label="Filter trades"
          value={filter}
          onChange={(e) => {
            filterBy(e.target.value);
            go(0);
            select('');
          }}
        >
          <option value="all">All trades</option>
          <option value="losses">Losses</option>
          <option value="open">Unreviewed</option>
        </select>
      </div>
      {Object.keys(report.tags).length > 0 && (
        <p>
          Latest tags ·{' '}
          {Object.entries(report.tags)
            .map(([key, n]) => key + ' × ' + n)
            .join(' · ')}
        </p>
      )}
      {!matches.length && <p>No matching trades.</p>}
      {matches.slice(start, start + 20).map((t) => {
        const key = id(t),
          history = histories.get(key) ?? [];
        return (
          <div key={key}>
            <button
              className="pf-entry fr-row"
              aria-expanded={selected === key}
              onClick={() => select(selected === key ? '' : key)}
            >
              <span>
                {t.side} {t.symbol} · {history.at(-1)?.journal_id ?? 'Review'}
              </span>
              <span>{utc(t.closed)}</span>
              <span>{t.reason}</span>
              <strong className={t.net < 0 ? 'fr-loss' : ''}>{usd(t.net)}</strong>
            </button>
            {selected === key && (
              <TradeDetail
                key={history.length}
                trade={t}
                session={report.sessions.find((s) => s.run === t.run)!}
                history={history}
                save={save}
                busy={busy}
              />
            )}
          </div>
        );
      })}
      <div className="pf-bar">
        {start > 0 && (
          <button className="small-tool" onClick={() => go(start - 20)}>
            Newer trades
          </button>
        )}
        {start + 20 < matches.length && (
          <button className="small-tool" onClick={() => go(start + 20)}>
            Older trades
          </button>
        )}
      </div>
    </>
  );
}

function restored(): string[] {
  try {
    const ids: unknown = JSON.parse(sessionStorage.getItem(storage) ?? '[]');
    if (
      Array.isArray(ids) &&
      ids.length <= 12 &&
      ids.every((v) => typeof v === 'string' && /^FW-[0-9a-f]{32}$/.test(v))
    )
      return ids;
  } catch {
    /* An invalid saved selection can be discarded. */
  }
  return [];
}

export function ForwardReview() {
  const [runs, setRuns] = useState(restored);
  const [before, page] = useState(0);
  const [version, reload] = useState(0);
  const accounts = useData<Account[]>(root + '/accounts' + (before ? '?before=' + before : ''), version);
  const [report, show] = useState<Report>();
  const [error, fail] = useState('');
  const [busy, lock] = useState(false);
  function choose(keys: string[]) {
    sessionStorage.setItem(storage, JSON.stringify(keys));
    setRuns(keys);
    show(undefined);
    fail('');
  }
  async function run(payload?: object) {
    lock(true);
    fail('');
    let saved = '';
    try {
      if (payload) saved = (await api.post<{ journal_id: string }>(root + '/lessons', payload)).journal_id;
      show(await api.post<Report>(root, { runs }));
    } catch (e) {
      if (!payload) show(undefined);
      fail((saved ? 'Saved ' + saved + '. Refresh failed. ' : '') + errorText(e));
    } finally {
      lock(false);
    }
  }
  return (
    <div className="paper-desk fw-desk fr-review">
      <Card>
        <SectionTitle eyebrow="Paper trading · USD" title="Forward review" />
        <p>
          Select up to 12 finished accounts with no open positions and up to 2,000 closed trades in total.
          Periods must be separate. Match feed, symbols, strategy versions, limits and operator involvement.
        </p>
        <fieldset disabled={busy}>
          <div className="pf-choices">
            {accounts?.data?.map((a) => (
              <label key={a.id}>
                <input
                  type="checkbox"
                  checked={runs.includes(a.id)}
                  disabled={!runs.includes(a.id) && runs.length === 12}
                  onChange={(e) =>
                    choose(e.target.checked ? [...runs, a.id] : runs.filter((k) => k !== a.id))
                  }
                />
                {a.name} · {a.id.slice(3, 10)} · {utc(a.start)} · {a.feed} ·{' '}
                {a.managed ? 'Managed' : 'Automated'} · {a.status} · {a.trades} closed
              </label>
            ))}
          </div>
          {accounts?.error && <Notice tone="red">{accounts.error}</Notice>}
          {accounts?.data?.length === 0 && (
            <p>No finished accounts on this page. Open Forward testing to inspect account status.</p>
          )}
          <div className="pf-bar">
            <button className="small-tool" disabled={!runs.length} onClick={() => void run()}>
              Verify selection ({runs.length})
            </button>
            <button
              className="small-tool"
              onClick={() => {
                page(0);
                reload((n) => n + 1);
              }}
            >
              Refresh accounts
            </button>
            {runs.length > 0 && (
              <button className="small-tool" onClick={() => choose([])}>
                Clear selection
              </button>
            )}
            {accounts?.data?.length === 50 && (
              <button className="small-tool" onClick={() => page(accounts.data![49].cursor)}>
                Older sessions
              </button>
            )}
          </div>
          {report && (
            <fieldset disabled={!!error}>
              <Scorecard report={report} />
              <Trades key={report.digest} report={report} save={run} busy={busy} />
            </fieldset>
          )}
        </fieldset>
        {busy && <p role="status">Reconciling recorder windows and ledger entries…</p>}
        {error && <Notice tone="red">{error} Verify the selection again to refresh the report.</Notice>}
      </Card>
    </div>
  );
}
