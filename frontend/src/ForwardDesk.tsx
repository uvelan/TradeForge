import { useEffect, useRef, useState } from 'react';
import { api } from './api';
import { Card, Notice, SectionTitle } from './components';
import { useData } from './useResearchData';
import {
  PaperPortfolio,
  Ticket,
  Holding,
  usd,
  price,
  utc,
  defaults,
  fields,
  riskLabels,
  encodeLimits,
  type Snapshot,
  type Version,
  type Event,
  type Audit,
} from './PaperPortfolio';
import './forwardDesk.css';

const root = '/paper/forward';
type Mode = 'FORWARD' | 'BACKTEST';
type Account = { id: string; name: string; mode: Mode; status: string; recording: string; cursor: number };
type Source = {
  id: string;
  feed_id: string;
  state: string;
  started_ms: number;
  symbols: string;
  attached: number;
};
type Metrics = {
  net: number;
  closed: number;
  wins: number;
  expectancy: number | null;
  win_rate: number | null;
  drawdown: number;
};
type Detail = Pick<Snapshot, 'book' | 'error' | 'revision' | 'chain' | 'name'> & {
  mode: Mode;
  source: string;
  feed: string;
  source_status: string;
  source_attempt: number;
  current: boolean;
  entries: boolean;
  strategies: (Pick<Version, 'version_id' | 'name' | 'version'> & { first: number })[];
  state: Snapshot['state'] & {
    curve: number[];
    sequence: number;
    operator: number;
    attempt: number;
    ignored_late: number;
    processed: number;
    manual: boolean;
  };
  metrics: Metrics;
  benchmark: null | { id: string; metrics: Metrics; status: string; delta: number | null };
};
const message = (e: unknown) => (e instanceof Error ? e.message : 'Request failed');
const amount = (n: number | null) => (n === null ? '—' : usd(n));

function Setup({ accounts, open }: { accounts: Account[]; open: (key: string) => void }) {
  const [rev, reload] = useState(0);
  const sources = useData<Source[]>(root + '/sources', rev, true);
  const versions = useData<Version[]>('/strategies/v1?limit=100', rev);
  const [name, rename] = useState('FX forward study');
  const [mode, setMode] = useState<Mode>('FORWARD');
  const [recording, pick] = useState('');
  const [benchmark, select] = useState('');
  const [risk, edit] = useState<Record<string, string>>(defaults);
  const [chosen, choose] = useState<string[]>([]);
  const [error, fail] = useState('');
  const [busy, lock] = useState(false);
  const request = useRef({ body: '', command_id: '' });
  const forward = mode === 'FORWARD';
  const options =
    sources?.data?.filter((s) => (forward ? s.state === 'RUNNING' && !s.attached : s.state === 'COMPLETE')) ??
    [];
  const eligible = options.some((s) => s.id === recording);
  async function run(example = false) {
    lock(true);
    fail('');
    try {
      if (example) {
        const v = await api.post<Version>('/strategies/v1', await api.get(root + '/template'));
        choose([v.version_id]);
        reload((n) => n + 1);
        return;
      }
      const data = {
        mode,
        recording,
        name,
        limits: encodeLimits(risk),
        versions: chosen,
        benchmark: forward && benchmark ? benchmark : null,
      };
      const body = JSON.stringify(data);
      if (body !== request.current.body) request.current = { body, command_id: crypto.randomUUID() };
      const a = await api.post<Account>(root, { ...data, command_id: request.current.command_id });
      open(a.id);
    } catch (e) {
      fail(message(e));
    } finally {
      lock(false);
    }
  }
  return (
    <fieldset disabled={busy}>
      <div className="pf-grid">
        <label>
          Experiment
          <select
            value={mode}
            onChange={(e) => {
              setMode(e.target.value as Mode);
              pick('');
            }}
          >
            <option value="FORWARD">Forward · active recording</option>
            <option value="BACKTEST">Backtest · completed recording</option>
          </select>
        </label>
        <label>
          Account name
          <input value={name} maxLength={80} onChange={(e) => rename(e.target.value)} />
        </label>
        <label>
          Tick history
          <select value={eligible ? recording : ''} onChange={(e) => pick(e.target.value)}>
            <option value="">Choose a recording</option>
            {options.map((s) => (
              <option key={s.id} value={s.id}>
                {JSON.parse(s.symbols).join(' + ')} · {utc(s.started_ms)} · {s.id.slice(0, 8)}
              </option>
            ))}
          </select>
        </label>
        {forward && (
          <label>
            Backtest reference
            <select value={benchmark} onChange={(e) => select(e.target.value)}>
              <option value="">No comparison</option>
              {accounts
                .filter((a) => a.mode === 'BACKTEST' && a.status === 'COMPLETE')
                .map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name} · {a.id.slice(3, 10)}
                  </option>
                ))}
            </select>
          </label>
        )}
      </div>
      {!options.length && (
        <p role="status">
          No eligible {forward ? 'active' : 'completed'} tick history. Use Data Library → Tick history with
          EURUSD or GBPUSD. Each active recording supports one forward account. This desk never starts a feed.
        </p>
      )}
      <h3>Paper account limits</h3>
      <div className="pf-grid">{fields(riskLabels, risk, (k, v) => edit({ ...risk, [k]: v }))}</div>
      <h3>Automated entries · {chosen.length} selected</h3>
      <p>
        Choose up to four ready MT5 saved BID strategies in priority order.{' '}
        {forward ? 'Leave empty for manual trading.' : 'Backtests require a strategy.'} Comparisons require
        identical versions, feed, instruments and limits.
      </p>
      <div className="pf-choices">
        {versions?.data
          ?.filter((v) => v.schema_version === 2 && v.status === 'READY_FOR_EVALUATION')
          .map((v) => (
            <label key={v.version_id}>
              <input
                type="checkbox"
                checked={chosen.includes(v.version_id)}
                disabled={!chosen.includes(v.version_id) && chosen.length >= 4}
                onChange={(e) =>
                  choose(
                    e.target.checked ? [...chosen, v.version_id] : chosen.filter((x) => x !== v.version_id),
                  )
                }
              />
              {v.name} v{v.version} · {v.version_id.slice(3, 10)}
            </label>
          ))}
      </div>
      <div className="pf-bar">
        <button className="small-tool" onClick={() => void run(true)}>
          Save and select MT5 example
        </button>
        <button
          className="btn btn-primary"
          disabled={!eligible || !name.trim() || (!forward && !chosen.length)}
          onClick={() => void run()}
        >
          {forward
            ? chosen.length
              ? 'Start automated paper account'
              : 'Start manual paper account'
            : 'Run tick backtest'}
        </button>
      </div>
      {(error || sources?.error || versions?.error) && (
        <Notice tone="red">{error || sources?.error || versions?.error}</Notice>
      )}
    </fieldset>
  );
}

function Ledger({ url, sequence }: { url: string; sequence: number }) {
  const [before, page] = useState(0);
  const result = useData<Event[]>(url + '/events' + (before ? '?before=' + before : ''), before || sequence);
  const rows = result?.data ?? [];
  return (
    <>
      <h3>Activity · {sequence} events</h3>
      {result?.error && <Notice tone="red">{result.error}</Notice>}
      {rows.map((x) => (
        <div key={x.seq} className="pf-entry">
          <span>
            #{x.seq} · {utc(x.ms)}
          </span>
          <strong>
            {x.kind} {x.symbol} {x.state}
          </strong>
          <span>
            {x.reason} {x.quantity && x.quantity.toLocaleString()} {x.price && ' @ ' + price(x.price)}
          </span>
          <strong>{x.net != null ? usd(x.net) : ''}</strong>
        </div>
      ))}
      <div className="pf-bar">
        {before > 0 && (
          <button className="small-tool" onClick={() => page(0)}>
            Latest events
          </button>
        )}
        {rows.length > 0 && rows[rows.length - 1].seq > 1 && (
          <button className="small-tool" onClick={() => page(rows[rows.length - 1].seq)}>
            Earlier events
          </button>
        )}
      </div>
    </>
  );
}

function Curve({ points, closed }: { points: number[]; closed: number }) {
  if (points.length < 2) return null;
  const low = Math.min(...points, 0),
    high = Math.max(...points, 0);
  const y = (v: number) => (high === low ? 50 : 94 - ((v - low) * 88) / (high - low));
  const path = points.map((p, i) => [(i * 600) / (points.length - 1), y(p)].join(',')).join(' ');
  return (
    <div className="pf-box">
      <strong>
        Cumulative net · last {points.length - 1} of {closed} closed trades
      </strong>
      <svg
        className="fw-curve"
        viewBox="0 0 600 100"
        preserveAspectRatio="none"
        role="img"
        aria-label="Cumulative closed trade net in USD"
      >
        <line x1="0" x2="600" y1={y(0)} y2={y(0)} stroke="#74818e" strokeDasharray="5 4" />
        <polyline
          points={path}
          vectorEffect="non-scaling-stroke"
          fill="none"
          stroke={points[points.length - 1] >= 0 ? '#4ed8b5' : '#ff9292'}
          strokeWidth="2"
        />
      </svg>
      <div>
        Start {usd(points[0])} · End {usd(points[points.length - 1])} · Range {usd(Math.min(...points))} to{' '}
        {usd(Math.max(...points))}
      </div>
    </div>
  );
}

function Monitor({ account }: { account: string }) {
  const url = root + '/' + account;
  const [rev, refresh] = useState(0);
  const result = useData<Detail>(url, rev, true);
  const [busy, lock] = useState(false);
  const [error, fail] = useState('');
  const [proof, verify] = useState<Audit>();
  const snap = result?.data;
  const emergency = async () => {
    try {
      await api.post(url + '/commands', { action: 'HALT', revision: 0, command_id: crypto.randomUUID() });
      refresh((n) => n + 1);
    } catch (e) {
      fail(message(e));
    }
  };
  if (!snap)
    return (
      <>
        {result?.error ? <Notice tone="red">{result.error}</Notice> : 'Loading account…'}
        {error && <Notice tone="red">{error}</Notice>}
        {result?.error && (
          <button className="small-tool fw-stop" onClick={() => void emergency()}>
            Emergency stop
          </button>
        )}
      </>
    );
  const { state: s, book: b, metrics: m, benchmark: ref } = snap;
  const live = snap.mode === 'FORWARD',
    operable = live && ['RUNNING', 'PAUSED'].includes(s.status);
  const paused = s.status === 'PAUSED';
  async function act(action: string, extra: Record<string, unknown> = {}) {
    lock(true);
    fail('');
    try {
      if (action === 'AUDIT') verify(await api.post<Audit>(url + '/audit', {}));
      else
        await api.post(url + '/commands', {
          action,
          revision: s.operator,
          command_id: crypto.randomUUID(),
          ...extra,
        });
    } catch (e) {
      fail(message(e));
    } finally {
      refresh((n) => n + 1);
      lock(false);
    }
  }
  const tiles: [string, string][] = [
    ['Marked equity', usd(b.equity)],
    ['Cash', usd(s.cash)],
    ['Open P&L', usd(b.floating)],
    ['Open risk', usd(b.risk)],
    ['Notional exposure', usd(b.notional)],
    ['Margin used', usd(b.margin)],
    ['Free margin', usd(b.free)],
    ['Daily loss', usd(b.daily_loss)],
    ['Drawdown', usd(b.drawdown)],
    ['Fees', usd(s.fees)],
    ['Closed net', usd(m.net)],
    ['Wins / closed', m.wins + ' / ' + m.closed],
    ['Win rate', m.win_rate === null ? '—' : (100 * m.win_rate).toFixed(1) + '%'],
    ['Mean net / trade', amount(m.expectancy)],
    ['Peak drawdown', usd(m.drawdown)],
  ];
  return (
    <section aria-label="Forward account">
      <div className="pf-bar">
        <h3>{snap.name}</h3>
        <strong>
          {snap.mode} · {s.status}
        </strong>
        {operable && (
          <button className="small-tool fw-stop" onClick={() => void emergency()}>
            Emergency stop
          </button>
        )}
      </div>
      <p>
        {live ? (snap.current ? 'Recent feed' : 'Feed inactive or stale') : 'Recorded prices'} · {snap.feed} ·{' '}
        {snap.source_status} · {s.attempt}/{snap.source_attempt} windows · {s.processed.toLocaleString()}{' '}
        ticks · {s.ignored_late} late excluded
      </p>
      <p>
        Checkpoint {utc(s.cursor)} · Exit window starts {utc(s.end_ms)}
      </p>
      {s.halt && <Notice tone="red">Entries stopped · {s.halt}</Notice>}
      {s.status === 'UNPRICED' && (
        <Notice tone="red">
          The source ended with open exposure. Last marks are stale. There is no closing fill.
        </Notice>
      )}
      {s.status === 'LIQUIDATING' && <p role="status">Awaiting fresh quotes to close remaining positions.</p>}
      {(error || snap.error) && <Notice tone="red">{error || snap.error}</Notice>}
      <div className="pf-grid">
        {Object.entries(s.quotes).map(([symbol, q]) => (
          <div key={symbol} className="pf-box">
            <strong>
              {symbol} · {price(q.bid)} / {price(q.ask)}
            </strong>
            <br />
            {q.ask - q.bid} pts · {utc(q.ms)}
          </div>
        ))}
      </div>
      <div className="pf-metrics">
        {tiles.map(([name, value]) => (
          <div key={name}>
            <span>{name}</span>
            <strong>{value}</strong>
          </div>
        ))}
      </div>
      <Curve points={s.curve} closed={m.closed} />
      {ref && (
        <div className="pf-box">
          <strong>Backtest comparison · {ref.status.replaceAll('_', ' ')}</strong>
          <p>
            {ref.id} · {ref.metrics.closed} trades · Mean {amount(ref.metrics.expectancy)} · Forward
            difference {amount(ref.delta)} per closed trade
          </p>
          <p>
            Descriptive only. Drift alerts require 30 closed trades in each account and no manual
            intervention.
          </p>
        </div>
      )}
      {snap.strategies.map((v) => (
        <p key={v.version_id}>
          {v.name} v{v.version} · {s.last_signals[v.version_id]?.state ?? 'Warm-up until ' + utc(v.first)}{' '}
          {s.last_signals[v.version_id]?.reason}
        </p>
      ))}
      <details>
        <summary>Recording and risk settings</summary>
        <p>{snap.source}</p>
        {Object.entries(s.limits).map(([k, v]) => (
          <div key={k}>
            {riskLabels[k as keyof typeof riskLabels]} ·{' '}
            {k.endsWith('_points') || k === 'leverage' ? v : v / 100}
          </div>
        ))}
      </details>
      <fieldset disabled={busy}>
        <div className="pf-bar">
          {operable && (
            <button className="small-tool" onClick={() => void act(paused ? 'RUN' : 'PAUSE')}>
              {paused ? 'Resume entries' : 'Pause entries'}
            </button>
          )}
          <button className="small-tool" onClick={() => void act('AUDIT')}>
            Reconcile ledger
          </button>
        </div>
        {proof && (
          <p role="status">
            Verified checkpoint {proof.revision} · {proof.events} events · {usd(proof.cash)} · {proof.chain}
          </p>
        )}
        {operable && (
          <p>
            Pausing cancels pending orders. Protective exits continue. Emergency stop is permanent and closes
            exposure on subsequent quotes. Order previews are estimates. The server sizes again at submission
            and fill.
          </p>
        )}
        {operable && !paused && (
          <fieldset disabled={!snap.entries}>
            <Ticket url={url} snap={{ revision: s.operator, state: s }} act={act} />
          </fieldset>
        )}
        {Object.values(s.orders).map((x) => (
          <div key={x.order_id} className="pf-bar">
            {x.symbol} {x.order.side} {x.order.kind} · {x.preview.quantity} units · expires {utc(x.expires)}
            {operable && (
              <button className="small-tool" onClick={() => void act('CANCEL', { order_id: x.order_id })}>
                Cancel order
              </button>
            )}
          </div>
        ))}
        {Object.values(s.positions).map((p) => (
          <Holding key={p.order_id} p={p} act={act} paused={operable} />
        ))}
      </fieldset>
      <Ledger url={url} sequence={s.sequence} />
    </section>
  );
}

function Desk() {
  const [rev, refresh] = useState(0);
  const [selected, select] = useState('');
  const [creating, create] = useState(false);
  const [before, page] = useState(0);
  const result = useData<Account[]>(root + (before ? '?before=' + before : ''), rev, true);
  const list = result?.data ?? [],
    key =
      selected ||
      list.find((x) => x.mode === 'FORWARD' && ['RUNNING', 'PAUSED', 'LIQUIDATING'].includes(x.status))?.id ||
      list[0]?.id;
  useEffect(() => {
    if (!selected && key) select(key);
  }, [key, selected]);
  function change(n: number) {
    page(n);
    select('');
  }
  return (
    <div className="paper-desk fw-desk">
      <Card>
        <SectionTitle
          eyebrow="Tick history · USD simulation only"
          title="Forward testing"
          action={
            <button className="small-tool" onClick={() => create(!creating)}>
              {creating ? 'Show accounts' : 'New account'}
            </button>
          }
        />
        <p>
          Paper orders only. Uses committed tick windows. Late additions cannot change earlier decisions. No
          broker routing.
        </p>
        {result?.error && <Notice tone="red">{result.error}</Notice>}
        {creating || (!key && result?.data && !before) ? (
          <Setup
            accounts={list}
            open={(k) => {
              page(0);
              select(k);
              create(false);
              refresh((n) => n + 1);
            }}
          />
        ) : (
          <>
            <div className="pf-bar">
              <label>
                Forward account
                <select value={key ?? ''} onChange={(e) => select(e.target.value)}>
                  {list.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name} · {x.mode} · {x.status} · {x.id.slice(3, 10)}
                    </option>
                  ))}
                </select>
              </label>
              {before > 0 && (
                <button className="small-tool" onClick={() => change(0)}>
                  Newest accounts
                </button>
              )}
              {list.length === 100 && (
                <button className="small-tool" onClick={() => change(list[list.length - 1].cursor)}>
                  Older accounts
                </button>
              )}
            </div>
            {key && <Monitor account={key} key={key} />}
          </>
        )}
      </Card>
    </div>
  );
}

export function PaperWorkspace() {
  const [forward, set] = useState(() => sessionStorage.getItem('tradeforge.paper.view') === 'forward');
  function change(value: boolean) {
    set(value);
    sessionStorage.setItem('tradeforge.paper.view', value ? 'forward' : 'historical');
  }
  return (
    <>
      <div className="pf-bar fw-switch">
        <button className="small-tool" aria-pressed={!forward} onClick={() => change(false)}>
          Historical accounts
        </button>
        <button className="small-tool" aria-pressed={forward} onClick={() => change(true)}>
          Forward testing
        </button>
      </div>
      {forward ? <Desk /> : <PaperPortfolio />}
    </>
  );
}
