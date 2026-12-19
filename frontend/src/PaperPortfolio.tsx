import { useData } from './useResearchData';
import { useRef, useState } from 'react';
import { api } from './api';
import { Card, Notice, SectionTitle } from './components';
import './paperPortfolio.css';

const root = '/paper/portfolios';
export const usd = (v: number) => (v / 100).toLocaleString('en-US', { style: 'currency', currency: 'USD' });
export const price = (p: number) => (p / 100000).toFixed(5);
const stamp = (t: number) => new Date(t).toISOString().slice(0, -1);
export const utc = (t: number) => stamp(t).replace('T', ' ') + ' UTC';
const id = () => crypto.randomUUID();
type Source = { symbol: string; first_ms: number; last_ms: number };
export type Version = {
  name: string;
  version_id: string;
  version: number;
  status: string;
  schema_version: number;
};
type Session = { cursor: number; id: string; name: string; status: string; created_at: string };
type Quote = { ms: number; bid: number; ask: number };
type Sizing = {
  entry: number;
  stop: number;
  target: number;
  quantity: number;
  risk: number;
  pip_value_cents: number;
  margin: number;
};
type Position = Sizing & {
  protection?: { stop: number; target: number };
  symbol: string;
  order_id: string;
  sign: number;
  net: number;
  exit: number | null;
};
type Pending = {
  symbol: string;
  order_id: string;
  order: { kind: string; side: string; price?: number };
  expires: number;
  preview: Sizing;
};
export type Snapshot = {
  revision: number;
  chain: string;
  error?: string;
  versions: Version[];
  name: string;
  state: {
    cursor: number;
    status: string;
    halt?: string;
    quotes: Record<string, Quote>;
    orders: Record<string, Pending>;
    positions: Record<string, Position>;
    start_ms: number;
    end_ms: number;
    last_ms: number;
    cash: number;
    max_drawdown: number;
    fees: number;
    realized: number;
    closed: number;
    limits: Record<string, number>;
    last_signals: Record<string, { ms: number; state: string; reason: string }>;
  };
  book: {
    equity: number;
    floating: number;
    free: number;
    margin: number;
    risk: number;
    daily_loss: number;
    drawdown: number;
    notional: number;
  };
};
export type Event = {
  seq: number;
  ms: number;
  kind: string;
  symbol?: string;
  reason?: string;
  state?: string;
  price?: number;
  side?: string;
  quantity?: number;
  order_id?: string;
  net?: number;
  journal_id?: string;
};
export type Audit = { chain: string; revision: number; fills: number; events: number; cash: number };

export const riskLabels = {
  capital_cents: 'Starting USD',
  trade_bps: 'Per trade %',
  portfolio_bps: 'Portfolio %',
  daily_bps: 'Daily loss %',
  drawdown_bps: 'Peak drawdown %',
  leverage: 'Leverage ×',
  spread_points: 'Spread cap (points)',
  slippage_points: 'Slippage (points)',
  fee_cents_per_lot: 'USD fee / lot / side',
};
export const defaults = {
  capital_cents: '10000',
  trade_bps: '0.5',
  portfolio_bps: '1.5',
  daily_bps: '2',
  drawdown_bps: '5',
  leverage: '30',
  spread_points: '30',
  slippage_points: '0',
  fee_cents_per_lot: '0',
};
export function units(raw: string, multiplier = 1) {
  const n = Number(raw) * multiplier;
  if (!raw.trim() || !Number.isSafeInteger(Math.round(n)) || Math.abs(n - Math.round(n)) > 0.000001)
    throw Error('Enter all values at the supported precision.');
  return Math.round(n);
}
export function fields(
  labels: Record<string, string>,
  values: Record<string, string>,
  change: (name: string, value: string) => void,
) {
  return Object.entries(labels).map(([k, title]) => (
    <label key={k}>
      {title}
      <input type="number" min="0" step="any" value={values[k]} onChange={(e) => change(k, e.target.value)} />
    </label>
  ));
}

export function encodeLimits(risk: Record<string, string>) {
  return Object.fromEntries(
    Object.entries(risk).map(([k, v]) => [k, units(v, k === 'leverage' || k.endsWith('_points') ? 1 : 100)]),
  );
}

function Create({ open }: { open: (key: string) => void }) {
  const [rev, refresh] = useState(0);
  const sources = useData<Source[]>(root + '/sources', rev);
  const versions = useData<Version[]>('/strategies/v1?limit=100', rev);
  const [chosen, choose] = useState<string[]>([]);
  const [risk, setRisk] = useState<Record<string, string>>(defaults);
  const [pair, setPair] = useState('EURUSD');
  const [start, from] = useState('');
  const [end, to] = useState('');
  const [name, rename] = useState('FX practice');
  const [busy, setBusy] = useState(false);
  const [error, fail] = useState('');
  const request = useRef({ body: '', key: '' });
  function select(i: number) {
    const row = sources?.data?.[i];
    if (!row) return;
    setPair(row.symbol);
    from(stamp(row.first_ms));
    to(stamp(Math.min(row.last_ms, row.first_ms + 28800000)));
  }
  async function submit(example = false) {
    setBusy(true);
    fail('');
    try {
      if (example) {
        const v = await api.post<Version>('/strategies/v1', await api.get(root + '/template'));
        choose([v.version_id]);
        refresh((n) => n + 1);
        return;
      }
      const limits = encodeLimits(risk);
      const body = {
        name,
        symbols: pair.split(','),
        start_ms: Date.parse(start + 'Z'),
        end_ms: Date.parse(end + 'Z'),
        limits,
        versions: chosen,
      };
      const encoded = JSON.stringify(body);
      if (request.current.body !== encoded) request.current = { body: encoded, key: id() };
      const result = await api.post<{ id: string }>(root, { ...body, command_id: request.current.key });
      open(result.id);
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <fieldset disabled={busy}>
      <legend>New isolated USD account</legend>
      <p>
        Select verified Dukascopy BI5 ticks from Data Library. Choose a continuous window up to eight hours.
        Each symbol needs quotes bracketing both bounds and gaps no longer than 60 seconds.
      </p>
      <div className="pf-grid pf-import-window">
        <label>
          Session name
          <input maxLength={80} value={name} onChange={(e) => rename(e.target.value)} />
        </label>
        <label>
          Use imported window
          <select value="" onChange={(e) => select(Number(e.target.value))}>
            <option value="" disabled>
              Select a BI5 import
            </option>
            {sources?.data?.map((s, i) => (
              <option value={i} key={i}>
                {s.symbol} · {utc(s.first_ms)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Symbols
          <select value={pair} onChange={(e) => setPair(e.target.value)}>
            <option>EURUSD</option>
            <option>GBPUSD</option>
            <option value="EURUSD,GBPUSD">EURUSD + GBPUSD</option>
          </select>
        </label>
        <label>
          Start UTC
          <input type="datetime-local" step="0.001" value={start} onChange={(e) => from(e.target.value)} />
        </label>
        <label>
          Liquidate from UTC
          <input type="datetime-local" step="0.001" value={end} onChange={(e) => to(e.target.value)} />
        </label>
        <div className="pf-bar">
          <button className="small-tool" onClick={() => refresh((n) => n + 1)}>
            Refresh imports
          </button>
          {sources?.data?.length === 0 && <span>No BI5 imports yet.</span>}
        </div>
      </div>
      <h3>Risk and costs</h3>
      <p>
        Illustrative settings. One point is 0.00001 USD per base unit. Ten points equal one pip. Prices
        include the observed spread.
      </p>
      <div className="pf-grid">{fields(riskLabels, risk, (k, v) => setRisk({ ...risk, [k]: v }))}</div>
      <h3>Automatic entries · optional</h3>
      <p>
        Choose up to four ready Dukascopy BID strategies. The first selected strategy has priority at the same
        close. Leave empty for manual practice.
      </p>
      <div className="pf-choices">
        {versions?.data
          ?.filter((v) => v.status === 'READY_FOR_EVALUATION' && v.schema_version === 2)
          .map((v) => (
            <label key={v.version_id}>
              <input
                type="checkbox"
                checked={chosen.includes(v.version_id)}
                disabled={chosen.length >= 4 && !chosen.includes(v.version_id)}
                onChange={(e) =>
                  choose(
                    e.target.checked ? [...chosen, v.version_id] : chosen.filter((k) => k !== v.version_id),
                  )
                }
              />
              {v.name} v{v.version} · {v.version_id.slice(3, 10)}
            </label>
          ))}
      </div>
      <div className="pf-bar">
        <button className="small-tool" onClick={() => void submit(true)}>
          Save and select BI5 example
        </button>
        <button
          className="btn btn-primary"
          disabled={!start || !end || !name.trim()}
          onClick={() => void submit()}
        >
          Create paper session
        </button>
      </div>
      {(error || sources?.error || versions?.error) && (
        <Notice tone="red">{error || sources?.error || versions?.error}</Notice>
      )}
    </fieldset>
  );
}

type Action = (action: string, extra?: Record<string, unknown>) => Promise<void>;
const orderLabels = {
  stop_points: 'Stop distance (points)',
  target_points: 'Target distance (points)',
  expiry_seconds: 'Entry expiry (s)',
  break_even_points: 'Break-even at (points)',
  trailing_points: 'Trail distance (points)',
  partial_points: 'Partial at (points)',
  partial_bps: 'Reduce by %',
  time_seconds: 'Time exit (s)',
};
export function Ticket({
  url,
  snap,
  act,
}: {
  url: string;
  snap: { revision: number; state: Pick<Snapshot['state'], 'quotes'> };
  act: Action;
}) {
  const symbols = Object.keys(snap.state.quotes);
  const [symbol, pick] = useState(symbols[0]);
  const [side, direction] = useState('BUY');
  const [kind, type] = useState('MARKET');
  const [level, threshold] = useState('');
  const [values, change] = useState<Record<string, string>>({
    stop_points: '100',
    target_points: '200',
    expiry_seconds: '120',
    break_even_points: '0',
    trailing_points: '0',
    partial_points: '0',
    partial_bps: '0',
    time_seconds: '0',
  });
  const [error, fail] = useState('');
  const [preview, setPreview] = useState<{ key: string; order: Record<string, unknown>; size: Sizing }>();
  const key = JSON.stringify([symbol, side, kind, level, values, snap.revision]);
  const valid = preview?.key === key ? preview : undefined;
  const [loading, wait] = useState(false);
  async function calculate() {
    fail('');
    wait(true);
    setPreview(undefined);
    try {
      const order = {
        symbol,
        side,
        kind,
        price: kind === 'MARKET' ? null : units(level, 100000),
        ...Object.fromEntries(
          Object.entries(values).map(([k, v]) => [k, units(v, k === 'partial_bps' ? 100 : 1)]),
        ),
      };
      const size = await api.post<Sizing>(url + '/preview?revision=' + snap.revision, order);
      setPreview({ key, order, size });
    } catch (e) {
      fail((e as Error).message);
    } finally {
      wait(false);
    }
  }
  return (
    <details className="pf-box">
      <summary>New paper order</summary>
      <p>
        One order or position per symbol. Zero disables optional exits. Orders can fill only on a later quote.
        The risk check runs again at the first touch.
      </p>
      <div className="pf-grid">
        <label>
          Instrument
          <select value={symbol} onChange={(e) => pick(e.target.value)}>
            {symbols.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </label>
        <label>
          Direction
          <select value={side} onChange={(e) => direction(e.target.value)}>
            <option>BUY</option>
            <option>SELL</option>
          </select>
        </label>
        <label>
          Order type
          <select value={kind} onChange={(e) => type(e.target.value)}>
            <option>MARKET</option>
            <option>LIMIT</option>
            <option>STOP</option>
          </select>
        </label>
        {kind !== 'MARKET' && (
          <label>
            Trigger price
            <input type="number" step="0.00001" value={level} onChange={(e) => threshold(e.target.value)} />
          </label>
        )}
        {fields(orderLabels, values, (k, v) => change({ ...values, [k]: v }))}
      </div>
      <div className="pf-bar">
        <button className="small-tool" disabled={loading} onClick={() => void calculate()}>
          Preview risk
        </button>
        {valid && (
          <>
            <strong>
              {valid.size.quantity.toLocaleString()} units · {usd(valid.size.risk)} planned risk
            </strong>
            <span>
              Entry {price(valid.size.entry)} · Stop {price(valid.size.stop)} · Target{' '}
              {price(valid.size.target)} · Margin {usd(valid.size.margin)} · {usd(valid.size.pip_value_cents)}
              /pip
            </span>
            <button className="btn btn-primary" onClick={() => void act('ORDER', { order: valid.order })}>
              Submit paper order
            </button>
          </>
        )}
      </div>
      {error && <Notice tone="red">{error}</Notice>}
    </details>
  );
}

function Ledger({ url, revision }: { url: string; revision: number }) {
  const [category, choose] = useState('');
  const [before, page] = useState(0);
  const path = url + '/events?category=' + category + (before ? '&before=' + before : '');
  const result = useData<Event[]>(path, revision);
  const items = result?.data ?? [];
  return (
    <section aria-label="Paper event ledger">
      <div className="pf-bar">
        <strong>Activity</strong>
        <label>
          Event filter
          <select
            value={category}
            onChange={(e) => {
              choose(e.target.value);
              page(0);
            }}
          >
            <option value="">All events</option>
            <option value="orders">Orders</option>
            <option value="fills">Fills</option>
            <option value="signals">Strategy decisions</option>
            <option value="risk">Risk and stops</option>
          </select>
        </label>
        {before > 0 && (
          <button className="small-tool" onClick={() => page(0)}>
            Latest events
          </button>
        )}
        {items.length === 50 && (
          <button className="small-tool" onClick={() => page(items[49].seq)}>
            Earlier events
          </button>
        )}
      </div>
      {result?.error && <Notice tone="red">{result.error}</Notice>}
      {!items.length && <p>No events in this view.</p>}
      {items.map((e) => (
        <div className="pf-entry" key={e.seq}>
          <span>
            #{e.seq} · {utc(e.ms)}
          </span>
          <strong>
            {e.kind} {e.symbol} {e.side} {e.quantity} {e.price && ' @ ' + price(e.price)}
          </strong>
          <span>
            {e.state} {e.reason} {e.net != null && 'Net ' + usd(e.net)} {e.journal_id}
          </span>
          <a download={'event-' + e.seq + '.json'} href={'/research/api' + url + '/events/' + e.seq}>
            Evidence #{e.seq}
          </a>
        </div>
      ))}
    </section>
  );
}

function ProtectionEditor({ p, act }: { p: Position; act: Action }) {
  const [stop, setStop] = useState(price(p.stop)),
    [target, setTarget] = useState(price(p.target));
  const [error, fail] = useState('');
  function submit() {
    try {
      const protection = { stop: units(stop, 100000), target: units(target, 100000) };
      fail('');
      void act('TIGHTEN', { order_id: p.order_id, protection });
    } catch (e) {
      fail((e as Error).message);
    }
  }
  if (p.protection)
    return (
      <p>
        Pending protection · stop {price(p.protection.stop)} · target {price(p.protection.target)}
      </p>
    );
  return (
    <details>
      <summary>Tighten protection</summary>
      <p>
        Move the stop or target closer without crossing the current exit price. Changes apply on the next
        eligible quote.
      </p>
      <div className="pf-grid">
        <label>
          New stop price
          <input value={stop} inputMode="decimal" onChange={(e) => setStop(e.target.value)} />
        </label>
        <label>
          New target price
          <input value={target} inputMode="decimal" onChange={(e) => setTarget(e.target.value)} />
        </label>
      </div>
      <button type="button" className="small-tool" onClick={submit}>
        Request tighter levels
      </button>
      {error && <Notice tone="red">{error}</Notice>}
    </details>
  );
}

export function Holding({ p, act, paused }: { p: Position; act: Action; paused: boolean }) {
  const [qty, set] = useState('1000');
  return (
    <div className="pf-box">
      <strong>
        {p.symbol} · {p.sign === 1 ? 'LONG' : 'SHORT'} · {p.quantity} units
      </strong>
      <p>
        Entry {price(p.entry)} · Stop {price(p.stop)} · Target {price(p.target)} · Net booked {usd(p.net)}
      </p>
      {paused && !p.exit && <ProtectionEditor key={p.stop + ':' + p.target} p={p} act={act} />}
      {p.exit ? (
        <span>Exit requested · {p.exit} units</span>
      ) : (
        paused && (
          <div className="pf-bar">
            <label>
              Reduction units
              <input type="number" step="1000" value={qty} onChange={(e) => set(e.target.value)} />
            </label>
            <button
              className="small-tool"
              disabled={!Number(qty) || Number(qty) >= p.quantity}
              onClick={() => void act('EXIT', { order_id: p.order_id, quantity: Number(qty) })}
            >
              Reduce position
            </button>
            <button className="small-tool" onClick={() => void act('EXIT', { order_id: p.order_id })}>
              Close position
            </button>
          </div>
        )
      )}
    </div>
  );
}

function Account({ session, changed }: { session: string; changed: () => void }) {
  const url = root + '/' + session;
  const [rev, refresh] = useState(0);
  const result = useData<Snapshot>(url, rev, true);
  const snap = result?.data;
  const [busy, lock] = useState(false);
  const [error, fail] = useState('');
  const [audit, report] = useState<Audit>();
  if (!snap) return <p>{result?.error || 'Loading account…'}</p>;
  const { state: s, book: b, revision } = snap;
  const paused = s.status === 'PAUSED' && !snap.error;
  const running = s.status === 'RUNNING' && !snap.error;
  const act: Action = async (action, extra = {}) => {
    lock(true);
    fail('');
    try {
      if (action === 'AUDIT') report(await api.post<Audit>(url + '/audit', {}));
      else await api.post(url + '/commands', { action, revision, command_id: id(), ...extra });
    } catch (e) {
      fail((e as Error).message);
    } finally {
      refresh((n) => n + 1);
      changed();
      lock(false);
    }
  };
  const metrics: [string, number][] = [
    ['Equity', b.equity],
    ['Cash', s.cash],
    ['Floating P&L', b.floating],
    ['Gross realized', s.realized],
    ['Fees', s.fees],
    ['Risk to stops', b.risk],
    ['Margin used', b.margin],
    ['Free margin', b.free],
    ['Gross exposure', b.notional],
    ['Daily loss', b.daily_loss],
    ['Drawdown', b.drawdown],
    ['Max drawdown', s.max_drawdown],
  ];
  return (
    <section aria-label="Paper account">
      <div className="pf-bar">
        <strong>
          {snap.name} · {s.status}
        </strong>
        <span>
          Revision {revision} · {s.closed} closed
        </span>
      </div>
      <p>
        {utc(s.cursor)} · Liquidation from {utc(s.end_ms)}
      </p>
      <progress aria-label="Replay progress" max={s.last_ms - s.start_ms} value={s.cursor - s.start_ms} />
      <div className="pf-metrics">
        {metrics.map(([k, v]) => (
          <div key={k}>
            <span>{k}</span>
            <strong>{usd(v)}</strong>
          </div>
        ))}
      </div>
      <details>
        <summary>Frozen limits and strategy versions</summary>
        <p>
          {Object.entries(riskLabels)
            .map(([k, v]) => v + ' ' + s.limits[k] / (k === 'leverage' || k.endsWith('_points') ? 1 : 100))
            .join(' · ')}
        </p>
        {snap.versions.map((v) => (
          <p key={v.version_id}>
            {v.name} v{v.version} · {v.version_id}
          </p>
        ))}
      </details>
      <div className="pf-bar">
        {Object.entries(s.quotes).map(([symbol, q]) => (
          <div className="pf-box" key={symbol}>
            <strong>
              {symbol} · {price(q.bid)} / {price(q.ask)}
            </strong>
            <br />
            Spread {q.ask - q.bid} pt · {utc(q.ms)}
          </div>
        ))}
      </div>
      {snap.versions.map((v) => (
        <p key={v.version_id}>
          {v.name} · {s.last_signals[v.version_id]?.state ?? 'Warming up'}{' '}
          {s.last_signals[v.version_id]?.reason}
        </p>
      ))}
      {(error || snap.error || s.halt) && <Notice tone="red">{error || snap.error || s.halt}</Notice>}
      <fieldset disabled={busy}>
        <div className="pf-bar">
          {paused && (
            <>
              {[1, 10, 60].map((seconds) => (
                <button className="small-tool" key={seconds} onClick={() => void act('ADVANCE', { seconds })}>
                  +{seconds}s
                </button>
              ))}
              <button className="btn btn-primary" onClick={() => void act('RUN')}>
                Run to end
              </button>
            </>
          )}
          {running && (
            <button className="btn btn-primary" onClick={() => void act('PAUSE')}>
              Pause replay
            </button>
          )}
          {snap.error && (
            <button className="small-tool" onClick={() => void act('RETRY')}>
              Retry checkpoint
            </button>
          )}
          {(paused || running || (!!snap.error && !s.halt)) && (
            <button className="small-tool pf-stop" onClick={() => void act('HALT')}>
              Halt and flatten
            </button>
          )}
          <button className="small-tool" onClick={() => void act('AUDIT')}>
            Reconcile ledger
          </button>
        </div>
        {audit?.chain === snap.chain && (
          <p role="status">
            Reconciled · {audit.fills} fills · {audit.events} events · Cash {usd(audit.cash)}
          </p>
        )}
        {paused && <Ticket url={url} snap={snap} act={act} />}
        {Object.values(s.orders).map((o) => (
          <div className="pf-bar" key={o.order_id}>
            <strong>
              Pending {o.symbol} {o.order.side} {o.order.kind} {o.order.price && price(o.order.price)}
            </strong>
            <span>
              Up to {o.preview.quantity} units · Expires {utc(o.expires)}
            </span>
            {paused && (
              <button className="small-tool" onClick={() => void act('CANCEL', { order_id: o.order_id })}>
                Cancel order
              </button>
            )}
          </div>
        ))}
        {Object.values(s.positions).map((p) => (
          <Holding key={p.order_id} p={p} act={act} paused={paused} />
        ))}
      </fieldset>
      <Ledger url={url} revision={revision} />
    </section>
  );
}

export function PaperPortfolio() {
  const [selected, select] = useState('');
  const [creating, create] = useState(false);
  const [before, page] = useState(0);
  const [rev, refresh] = useState(0);
  const sessions = useData<Session[]>(root + (before ? '?before=' + before : ''), rev);
  const items = sessions?.data ?? [];
  const active = selected || items[0]?.id;
  return (
    <div className="paper-desk">
      <Card>
        <SectionTitle
          eyebrow="Historical simulation · No broker routing"
          title="Paper trading"
          action={
            <button className="small-tool" onClick={() => create(!creating)}>
              {creating ? 'Back to sessions' : 'New session'}
            </button>
          }
        />
        <p>
          Paper only · Verified BI5 replay · USD · EURUSD and GBPUSD. Gaps and costs can increase losses
          beyond the planned stop.
        </p>
        {sessions?.error && <Notice tone="red">{sessions.error}</Notice>}
        {creating || (!active && sessions?.data && !before) ? (
          <Create
            open={(key) => {
              page(0);
              select(key);
              create(false);
              refresh((n) => n + 1);
            }}
          />
        ) : (
          <>
            <div className="pf-bar">
              <label>
                Paper session
                <select value={active ?? ''} onChange={(e) => select(e.target.value)}>
                  {items.map((x) => (
                    <option value={x.id} key={x.id}>
                      {x.name} · {x.created_at} · {x.id.slice(3, 10)}
                    </option>
                  ))}
                </select>
              </label>
              {before > 0 && (
                <button
                  className="small-tool"
                  onClick={() => {
                    page(0);
                    select('');
                  }}
                >
                  Latest sessions
                </button>
              )}
              {items.length === 50 && (
                <button
                  className="small-tool"
                  onClick={() => {
                    page(items[49].cursor);
                    select('');
                  }}
                >
                  Older sessions
                </button>
              )}
            </div>
            {active && <Account key={active} session={active} changed={() => refresh((n) => n + 1)} />}
          </>
        )}
      </Card>
    </div>
  );
}
