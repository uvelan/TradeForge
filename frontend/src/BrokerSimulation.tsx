import { useState, useRef } from 'react';
import { Card, Notice, SectionTitle } from './components';
import { useData } from './useResearchData';
import { api } from './api';
import { utc } from './PaperPortfolio';

const root = '/learning/broker-exercises';
const names: Record<string, string> = {
  FILL: 'Complete fill',
  SPLIT: 'Two fills',
  CANCEL: 'Cancel before fill',
  PARTIAL_CANCEL: 'Cancel after partial fill',
  REJECT: 'Simulated rejection',
  STALE: 'Stale quote',
  FUTURE: 'Future quote',
  WIDE: 'Wide spread',
  MOVED: 'Price moved',
  CLOSED: 'Closed market',
  DISCONNECTED: 'Disconnected account',
  DISABLED: 'Emergency disable',
  EXPOSURE: 'Exposure limit',
  LOSS: 'Daily loss limit',
  BUSY: 'Existing orders',
  UNKNOWN: 'Unknown account mode',
  CURRENCY: 'Currency mismatch',
};
type Args = { symbol: string; side: string; scenario: string; units: number; request_id: string };
type Catalog = {
  scenarios: string[];
  items: { id: string; scenario: string; symbol: string; created: string; cursor: number }[];
};
type Simulation = {
  request: Args;
  digest: string;
  status: string;
  filled_units: number;
  unfilled_units: number;
  snapshot: {
    currency: string;
    mode: string;
    exposure: string;
    active_orders: number;
    realized_daily_loss: string;
    connected: boolean;
  };
  intent: { reference_price: string };
  spec: { quantity_step: string; maximum_quantity: string };
  evidence: {
    ask: string;
    bid: string;
    quote_ms: number;
    now_ms: number;
    market_open: boolean;
    disabled: boolean;
    prospective_exposure: string;
  };
  limits: {
    max_age_ms: number;
    max_spread: string;
    max_deviation: string;
    max_exposure: string;
    max_daily_loss: string;
    max_active_orders: number;
  };
  decision: { passed_checks: boolean; reasons: string[] };
  events: {
    id: string;
    sequence: number;
    status: string;
    fill: null | { quantity: string; price: string; observed_at_ms: number };
  }[];
};
function Result({ value: s }: { value: Simulation }) {
  const { request: r, evidence: e, limits: l, snapshot: a } = s;
  return (
    <section aria-label="Simulation receipt">
      <h3>
        {names[r.scenario]} · {r.side} {r.symbol} · {r.units.toLocaleString()} units
      </h3>
      <div className="pf-metrics">
        {Object.entries({
          'Risk checks': s.decision.passed_checks ? 'Passed' : 'Blocked',
          'Final status': s.status,
          'Filled units': s.filled_units.toLocaleString(),
          'Unfilled units': s.unfilled_units.toLocaleString(),
        }).map(([title, value]) => (
          <div key={title}>
            <span>{title}</span>
            <strong>{value}</strong>
          </div>
        ))}
      </div>
      {s.decision.reasons.length > 0 && (
        <Notice>Blocked before acknowledgement · {s.decision.reasons.join(' · ')}</Notice>
      )}
      {s.status === 'REJECTED' && (
        <Notice>The risk checks passed. The simulated venue rejected the request without a fill.</Notice>
      )}
      {s.status === 'CANCELED' && s.filled_units > 0 && (
        <Notice>Only the outstanding quantity was canceled. Earlier fills remain recorded.</Notice>
      )}
      <details className="pf-box">
        <summary>Risk evidence and limits</summary>
        <p>
          Fixture · {a.mode} · {a.currency} · {a.connected ? 'Connected' : 'Disconnected'} · market{' '}
          {e.market_open ? 'open' : 'closed'} · emergency disable {e.disabled ? 'on' : 'off'}
        </p>
        <p>
          Bid {e.bid} · ask {e.ask} · reference {s.intent.reference_price} · quote age {e.now_ms - e.quote_ms}{' '}
          ms · maximum age {l.max_age_ms} ms
        </p>
        <p>
          Maximum spread {l.max_spread} · maximum deviation {l.max_deviation} · step {s.spec.quantity_step}{' '}
          units · maximum {s.spec.maximum_quantity} units
        </p>
        <p>
          USD notional {a.exposure} + {e.prospective_exposure} · cap {l.max_exposure}. Daily loss{' '}
          {a.realized_daily_loss} / {l.max_daily_loss}. Active orders {a.active_orders} /{' '}
          {l.max_active_orders}.
        </p>
      </details>
      <h3>Simulated events · {s.events.length}</h3>
      {s.events.map((event) => (
        <div key={event.id} className="pf-entry">
          <strong>
            {event.sequence} · {event.status}
          </strong>
          {event.fill && (
            <>
              <span>{utc(event.fill.observed_at_ms)}</span>
              <span>{event.fill.quantity} units</span>
              <span>{event.fill.price}</span>
            </>
          )}
        </div>
      ))}
      <p>
        Exercise {r.request_id} · SHA-256 {s.digest}
      </p>
    </section>
  );
}

export function BrokerSimulation() {
  const [before, page] = useState(0),
    [rev, refresh] = useState(0);
  const catalog = useData<Catalog>(root + (before ? '?before=' + before : ''), rev);
  const [scenario, select] = useState('SPLIT'),
    [symbol, pick] = useState('EURUSD'),
    [side, direction] = useState('BUY'),
    [units, size] = useState('3000');
  const [error, fail] = useState(''),
    [busy, lock] = useState(false);
  const [result, show] = useState<Simulation>();
  const pending = useRef({ body: '', request_id: '' });
  function reset() {
    show(undefined);
    fail('');
  }
  async function run(key?: string) {
    if (busy) return;
    lock(true);
    reset();
    try {
      if (key) {
        const s = await api.get<Simulation>(root + '/' + encodeURIComponent(key));
        select(s.request.scenario);
        pick(s.request.symbol);
        direction(s.request.side);
        size(String(s.request.units));
        show(s);
      } else {
        const request = { scenario, side, symbol, units: Number(units) };
        const body = JSON.stringify(request);
        if (pending.current.body !== body) pending.current = { body, request_id: crypto.randomUUID() };
        const s = await api.post<Simulation>(root, { ...request, request_id: pending.current.request_id });
        pending.current.body = '';
        show(s);
        page(0);
        refresh((n) => n + 1);
      }
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <div className="paper-desk fw-desk broker-exercise">
      <Card>
        <SectionTitle eyebrow="Learn · Offline only" title="Broker simulation" />
        <Notice tone="blue">
          Synthetic USD account and fixed prices. No terminal connection, credentials, broker orders or
          changes to paper balances.
        </Notice>
        <p>
          Choose a scenario and predict which checks will pass. Each run starts from an independent snapshot.
          The event times belong to the fixture.
        </p>
        <fieldset disabled={busy}>
          <div className="pf-grid">
            <label>
              Scenario
              <select
                value={scenario}
                onChange={(e) => {
                  reset();
                  select(e.target.value);
                }}
              >
                {(catalog?.data?.scenarios ?? Object.keys(names)).map((v) => (
                  <option key={v} value={v}>
                    {names[v] ?? v}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Practice instrument
              <select
                value={symbol}
                onChange={(e) => {
                  reset();
                  pick(e.target.value);
                }}
              >
                <option>EURUSD</option>
                <option>GBPUSD</option>
              </select>
            </label>
            <label>
              Practice side
              <select
                value={side}
                onChange={(e) => {
                  reset();
                  direction(e.target.value);
                }}
              >
                <option>BUY</option>
                <option>SELL</option>
              </select>
            </label>
            <label>
              Requested units
              <input
                inputMode="numeric"
                value={units}
                maxLength={7}
                onChange={(e) => {
                  reset();
                  size(e.target.value);
                }}
              />
            </label>
          </div>
          <p>
            Use 1,000-unit increments up to 100,000. Split fills need at least 2,000 units. Try an off-grid
            size to see a rejection.
          </p>
          <button
            className="small-tool"
            disabled={!/^[1-9][0-9]{0,6}$/.test(units) || Number(units) > 1000000}
            onClick={() => void run()}
          >
            Run offline simulation
          </button>
          {error && <Notice tone="red">{error}</Notice>}
          {result && <Result value={result} />}
          <h3>Replay a saved exercise</h3>
          {catalog?.error && <Notice tone="red">{catalog.error}</Notice>}
          {catalog?.data?.items.length === 0 && <p>No saved exercises on this page.</p>}
          {catalog?.data?.items.map((item) => (
            <div className="pf-bar" key={item.id}>
              <button className="small-tool" onClick={() => void run(item.id)}>
                Replay {item.id.slice(0, 8)}
              </button>
              <span>
                {names[item.scenario]} · {item.symbol} · {item.created}
              </span>
            </div>
          ))}
          <div className="pf-bar">
            {before > 0 && (
              <button className="small-tool" onClick={() => page(0)}>
                Latest exercises
              </button>
            )}
            {catalog?.data?.items.length === 30 && (
              <button className="small-tool" onClick={() => page(catalog.data!.items[29].cursor)}>
                Older exercises
              </button>
            )}
          </div>
        </fieldset>
      </Card>
    </div>
  );
}
