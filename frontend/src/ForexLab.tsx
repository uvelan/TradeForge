import { useEffect, useState } from 'react';
import { api } from './api';
import { Card, Notice, SectionTitle } from './components';
import { useData } from './useResearchData';
import './forexLab.css';

const root = '/forex-lab',
  studies = root + '/studies';
const money = (cents: number) => (cents / 100).toLocaleString('en-US', { style: 'currency', currency: 'USD' });
const utc = (ms: number) => new Date(ms).toISOString().replace('T', ' ').replace('Z', ' UTC');
const number = (v: number | null) => (v == null ? '—' : v.toFixed(2));
const percentage = (v: number | null) => (v == null ? '—' : (v * 100).toFixed(1) + '%');
type Version = { version_id: string; name: string; version: number; status: string; schema_version: number };
type Tape = {
  id: string;
  name: string;
  start_ms: number;
  end_ms: number;
  risk: number;
  capital: number;
  symbols: string;
  cursor: number;
};
type Recipe = {
  name: string;
  versions: string[];
  risk_bps: number[];
  minimum: number;
  seed: number;
  iterations: number;
  extra_slippage: number;
  extra_fee: number;
  combinations: string;
  hours: string;
};
type Spec = Recipe & {
  train: number;
  policy: string;
  windows: (Tape & { bindings: Version[]; session: string })[];
  candidates: { key: string; versions: string[]; risk_bps: number; target_r: number | null }[];
};
type Metrics = {
  net: number;
  fees: number;
  trades: number;
  profit_factor: number | null;
  win_rate: number | null;
  average_r: number | null;
  expectancy: number | null;
  halts: number;
  rejected: number;
  window_drawdown: number;
  worst_intraday: number;
  curve: number[];
};
type Trade = {
  id: string;
  symbol: string;
  side: string;
  strategy: string;
  opened: number;
  closed: number;
  session: string;
  quantity: number;
  entry: number;
  exit: number;
  net: number;
  risk: number;
  mae: number;
  mfe: number;
  reason: string;
  stop_points: number;
  target_points: number;
  spread: number;
};
type Match = { ids: string[]; eligible: number; outcome: Metrics | null };
type Report = {
  selected: string | null;
  scope: string;
  metrics: Metrics;
  leaderboard: (Metrics & { key: string; score: number; eligible: boolean })[];
  folds: {
    index: number;
    trained_on: number;
    key: string | null;
    net: number;
    count: number;
    reason?: string;
  }[];
  segments: (Metrics & { field: string; label: string })[];
  trades: Trade[];
  neighbors: Match[];
  warnings: string[];
  bootstrap: {
    available: boolean;
    reason?: string;
    iterations: number;
    seed: number;
    net_p05: number;
    net_median: number;
    net_p95: number;
    loss_fraction: number;
    drawdown_p95: number;
  };
  trials: { index: number; key: string; net: number; trades: number; proof: string }[];
  review: {
    average_adverse_points: number | null;
    average_favorable_points: number | null;
    fee_reversal: boolean;
  };
  loss_reasons: Record<string, number>;
};
type Lesson = {
  subject: string;
  note: string;
  revision: number;
  tags: string[];
  journal_id: string;
  disposition: string;
};
type Study = {
  job: {
    study: string;
    status: string;
    revision: number;
    current_window?: number;
    candidate?: string;
    error?: string;
    finished: number;
  };
  spec: Spec;
  report: Report | null;
  digest: string;
  reviews: { items: Lesson[]; repeated: Record<string, number> };
};
type Message = {
  id: number;
  message: string;
  kind: string;
  reference: string;
  acknowledged?: string;
  created_at: string;
};
type Inbox = { items: Message[]; unread: number };
const pref = 'tf:lab-desktop';
const alertChange = 'tf:alert-change';

function desktopEnabled() {
  try {
    return localStorage.getItem(pref) === 'on';
  } catch {
    return false;
  }
}

export function DesktopAlerts() {
  useEffect(() => {
    let timer: number | undefined,
      serial = 0;
    function start() {
      const token = ++serial;
      window.clearTimeout(timer);
      if (!('Notification' in window) || Notification.permission !== 'granted' || !desktopEnabled()) return;
      async function poll() {
        try {
          const data = await api.get<Inbox>(root + '/notices?unread=true');
          if (token !== serial) return;
          const last = Number(localStorage.getItem(pref + ':last') ?? 0);
          const fresh = data.items.filter((x) => x.id > last);
          if (fresh.length) {
            const current = fresh[0];
            new Notification('TradeForge · ' + current.kind, {
              body: current.message + (fresh.length > 1 ? ' · ' + data.unread + ' unread' : ''),
              tag: 'tradeforge-' + current.id,
            });
            localStorage.setItem(pref + ':last', String(current.id));
          }
        } catch {
          /* Durable notices stay in the local inbox. */
        } finally {
          if (token === serial) timer = window.setTimeout(poll, 15000);
        }
      }
      void poll();
    }
    start();
    window.addEventListener(alertChange, start);
    const changed = (e: StorageEvent) => {
      if (e.key === pref) start();
    };
    window.addEventListener('storage', changed);
    return () => {
      serial++;
      window.clearTimeout(timer);
      window.removeEventListener(alertChange, start);
      window.removeEventListener('storage', changed);
    };
  }, []);
  return null;
}

function Operations({ open }: { open: (id: string) => void }) {
  const [rev, refresh] = useState(0);
  const [before, page] = useState(0);
  const [error, fail] = useState('');
  const [unread, filter] = useState(false);
  const [enabled, toggle] = useState(desktopEnabled);
  const [health, check] = useState<{
    studies: Record<string, number>;
    free_bytes: number;
    expired_leases: number;
    paper_errors: number;
    checks: string;
    foreign_key_error: boolean;
  }>();
  const inbox = useData<Inbox>(
    root + '/notices?unread=' + unread + (before ? '&before=' + before : ''),
    rev,
    true,
  );
  const rows = inbox?.data?.items ?? [];
  async function command(action: string, item?: Message) {
    fail('');
    try {
      if (item) {
        await api.post(root + '/notices/' + item.id + '/ack', {});
        refresh((n) => n + 1);
      } else if (action === 'health') check(await api.get(root + '/health'));
      else {
        if (!enabled) {
          if (!('Notification' in window) || (await Notification.requestPermission()) !== 'granted')
            throw Error('Desktop notifications unavailable. Use the local inbox.');
          const newest = await api.get<Inbox>(root + '/notices');
          localStorage.setItem(pref + ':last', String(newest.items[0]?.id ?? 0));
        }
        localStorage.setItem(pref, enabled ? 'off' : 'on');
        toggle(!enabled);
        window.dispatchEvent(new Event(alertChange));
      }
    } catch (e) {
      fail((e as Error).message);
    }
  }
  return (
    <>
      <div className="pf-bar">
        <strong>{inbox?.data?.unread ?? '…'} unread</strong>
        <button className="small-tool" onClick={() => void command('notify')}>
          {enabled ? 'Disable desktop alerts' : 'Enable desktop alerts'}
        </button>
        <button className="small-tool" onClick={() => void command('health')}>
          Check local health
        </button>
        <label>
          <input
            type="checkbox"
            checked={unread}
            onChange={(e) => {
              filter(e.target.checked);
              page(0);
            }}
          />{' '}
          Unread only
        </label>
      </div>
      <p>
        Desktop alerts use browser permission while TradeForge is open. Recording alerts and paper events are
        simulations. No email or messages are sent.
      </p>
      {health && (
        <div className="pf-box">
          SQLite {health.checks} · Foreign keys {health.foreign_key_error ? 'failed' : 'OK'} ·{' '}
          {(health.free_bytes / 1073741824).toFixed(1)} GiB free · {health.expired_leases} expired leases ·{' '}
          {health.paper_errors} interrupted accounts
          <p>
            {Object.entries(health.studies)
              .map(([k, v]) => k + ' ' + v)
              .join(' · ')}
          </p>
        </div>
      )}
      {(error || inbox?.error) && <Notice tone="red">{error || inbox?.error}</Notice>}
      {rows.map((x) => (
        <div className="pf-entry" key={x.id}>
          <span>
            {x.created_at} · {x.kind}
          </span>
          <strong>{x.message}</strong>
          {x.kind === 'STUDY' ? (
            <button className="small-tool" onClick={() => open(x.reference)}>
              Open report
            </button>
          ) : (
            <span>{x.reference}</span>
          )}
          {x.acknowledged ? (
            <span>Read</span>
          ) : (
            <button className="small-tool" onClick={() => void command('ack', x)}>
              Mark read
            </button>
          )}
        </div>
      ))}
      <div className="pf-bar">
        {before > 0 && (
          <button className="small-tool" onClick={() => page(0)}>
            Newest notices
          </button>
        )}
        {rows.length === 40 && (
          <button className="small-tool" onClick={() => page(rows[39].id)}>
            Older notices
          </button>
        )}
      </div>
    </>
  );
}

function Setup({ open, paper }: { open: (id: string) => void; paper: () => void }) {
  const [rev, refresh] = useState(0);
  const [offset, move] = useState(0);
  const [cursor, page] = useState(0);
  const [selected, set] = useState<Tape[]>([]);
  const [versions, pick] = useState<string[]>([]);
  const [name, rename] = useState('FX research');
  const [targets, setTargets] = useState('');
  const [daily, setDaily] = useState('');
  const [grid, sizes] = useState('25,50');
  const [mode, select] = useState('TOGETHER');
  const [hours, filter] = useState('ALL');
  const [settings, change] = useState<Record<string, string>>({
    train: '0',
    minimum: '3',
    seed: '42',
    iterations: '1000',
    extra_slippage: '0',
    extra_fee: '0',
  });
  const [busy, lock] = useState(false);
  const [error, fail] = useState('');
  const [message, say] = useState('');
  const library = useData<{ name: string; description: string }[]>(root + '/library', 0);
  const [index, example] = useState(0);
  const windows = useData<Tape[]>(root + '/windows' + (cursor ? '?before=' + cursor : ''), rev);
  const available = useData<Version[]>('/strategies/v1?limit=100&offset=' + offset, rev);
  const watch = useData<{ revision: number; config: Recipe | null; daily_utc?: string }>(root + '/watch', rev);
  const current = watch?.data;
  const rows = windows?.data ?? [];
  const issue = error || windows?.error || available?.error || library?.error || watch?.error;
  async function act(action: string) {
    lock(true);
    fail('');
    say('');
    try {
      if (action === 'example') {
        const saved = await api.post<Version>('/strategies/v1', library?.data?.[index]);
        pick([saved.version_id]);
        move(0);
        say('Saved and selected ' + saved.version_id);
        return;
      }
      const { train, ...params } = Object.fromEntries(Object.entries(settings).map(([k, v]) => [k, Number(v)]));
      const recipe = {
        name,
        versions,
        combinations: mode,
        hours,
        targets: targets.trim() ? targets.split(',').map((x) => Number(x.trim())) : [],
        risk_bps: grid.split(',').map((x) => Number(x.trim())),
        ...params,
      };
      if (action !== 'disable' && (Object.values(settings).some((v) => !v.trim()) || !versions.length))
        throw Error('Choose a strategy and complete all numeric fields.');
      if (action === 'run') {
        const item = await api.post<{ id: string }>(studies, {
          ...recipe,
          train,
          sessions: selected.map((w) => w.id),
        });
        open(item.id);
      } else {
        await api.post(root + '/watch', {
          revision: current?.revision,
          config: action === 'disable' ? null : recipe,
          daily_utc: daily || null,
        });
        say(
          action === 'disable'
            ? 'Future studies disabled.'
            : 'Future comparisons enabled for new completed paper sessions.',
        );
      }
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
      refresh((n) => n + 1);
    }
  }
  const labels: Record<string, string> = {
    train: 'Initial training windows',
    minimum: 'Minimum trades to qualify',
    seed: 'Resampling seed',
    iterations: 'Bootstrap iterations',
    extra_slippage: 'Extra slippage (points)',
    extra_fee: 'Extra cents per lot per side',
  };
  return (
    <fieldset disabled={busy}>
      <div className="pf-bar">
        <strong>1 · Select completed replay windows</strong>
        <button className="small-tool" onClick={paper}>
          Open paper trading
        </button>
        <button className="small-tool" onClick={() => refresh((n) => n + 1)}>
          Refresh sources
        </button>
      </div>
      <p>
        Each window starts at its original balance. Choose non-overlapping dates with identical account
        settings. Orders and results from the paper account stay separate.
      </p>
      <div className="pf-choices">
        {rows.map((w) => (
          <label key={w.id}>
            <input
              type="checkbox"
              checked={selected.some((s) => s.id === w.id)}
              onChange={(e) =>
                set(
                  e.target.checked
                    ? [...selected, w].sort((a, b) => a.start_ms - b.start_ms)
                    : selected.filter((s) => s.id !== w.id),
                )
              }
            />
            {w.name} · {utc(w.start_ms)} · {w.symbols} · {money(w.capital)} · {w.risk} bp cap ·{' '}
            {w.id.slice(3, 10)}
          </label>
        ))}
      </div>
      <div className="pf-bar">
        <span>{selected.length} selected in UTC order</span>
        {cursor > 0 && (
          <button className="small-tool" onClick={() => page(0)}>
            Latest windows
          </button>
        )}
        {rows.length === 100 && (
          <button className="small-tool" onClick={() => page(rows[99].cursor)}>
            Older windows
          </button>
        )}
        <button className="small-tool" onClick={() => set([])}>
          Clear selection
        </button>
      </div>
      <h3>2 · Strategy library</h3>
      <div className="pf-bar">
        <label>
          Example strategy
          <select value={index} onChange={(e) => example(+e.target.value)}>
            {library?.data?.map((v, i) => (
              <option key={i} value={i}>
                {v.name}
              </option>
            ))}
          </select>
        </label>
        <button className="small-tool" disabled={!library?.data} onClick={() => void act('example')}>
          Save and select example
        </button>
      </div>
      <p>{library?.data?.[index]?.description}</p>
      <div className="pf-choices">
        {available?.data
          ?.filter((v) => v.status === 'READY_FOR_EVALUATION' && v.schema_version === 2)
          .map((v) => (
            <label key={v.version_id}>
              <input
                type="checkbox"
                disabled={!versions.includes(v.version_id) && versions.length >= 4}
                checked={versions.includes(v.version_id)}
                onChange={(e) =>
                  pick(
                    e.target.checked ? [...versions, v.version_id] : versions.filter((k) => k !== v.version_id),
                  )
                }
              />
              {v.name} v{v.version} · {v.version_id.slice(3, 10)}
            </label>
          ))}
      </div>
      <div className="pf-bar">
        {offset > 0 && (
          <button className="small-tool" onClick={() => move(offset - 100)}>
            Newer versions
          </button>
        )}
        {available?.data?.length === 100 && (
          <button className="small-tool" onClick={() => move(offset + 100)}>
            Older versions
          </button>
        )}
      </div>
      <p>
        Choose up to four Dukascopy BID versions in priority order. The entry window filters submissions only.
        London uses 07:00–12:00 and New York uses 08:00–13:00 local time.
      </p>
      <h3>3 · Compare and validate</h3>
      <div className="pf-grid">
        <label>
          Study name
          <input value={name} onChange={(e) => rename(e.target.value)} maxLength={90} />
        </label>
        <label>
          Portfolio candidates
          <select value={mode} onChange={(e) => select(e.target.value)}>
            <option value="TOGETHER">Selected strategies together</option>
            <option value="SINGLES">Each strategy separately</option>
            <option value="SUBSETS">All non-empty subsets</option>
          </select>
        </label>
        <label>
          Entry window
          <select value={hours} onChange={(e) => filter(e.target.value)}>
            <option value="ALL">All hours</option>
            <option value="LONDON">London</option>
            <option value="NEW_YORK">New York</option>
          </select>
        </label>
        <label>
          Risk grid (basis points)
          <input value={grid} onChange={(e) => sizes(e.target.value)} />
        </label>
        <label>
          Target grid (R, optional)
          <input value={targets} onChange={(e) => setTargets(e.target.value)} placeholder="Use saved targets" />
        </label>
        <label>
          Future studies at UTC (optional)
          <input type="time" value={daily} onChange={(e) => setDaily(e.target.value)} />
        </label>
        {Object.entries(labels).map(([k, title]) => (
          <label key={k}>
            {title}
            <input
              type="number"
              step={1}
              min={0}
              value={settings[k]}
              onChange={(e) => change({ ...settings, [k]: e.target.value })}
            />
          </label>
        ))}
      </div>
      <p>
        Zero training windows gives an in-sample comparison. For walk-forward testing, leave at least one later
        window for validation. A risk of 50 basis points equals 0.50%.
      </p>
      <div className="pf-bar">
        <button
          className="btn btn-primary"
          disabled={!versions.length || !selected.length}
          onClick={() => void act('run')}
        >
          Run research
        </button>
        <button
          className="small-tool"
          disabled={!current || !versions.length}
          onClick={() => void act('watch')}
        >
          {current?.config ? 'Replace future comparison' : 'Compare future sessions'}
        </button>
        {current?.config ? (
          <button className="small-tool" onClick={() => void act('disable')}>
            Disable future studies
          </button>
        ) : (
          current && <span>Automation off</span>
        )}
      </div>
      <p>
        Future comparisons apply the selected strategies to each new completed paper session individually. They
        use no training windows. Leave the time blank to run on completion. Incompatible windows appear in the
        inbox.
      </p>
      {current?.config && (
        <details>
          <summary>
            Active comparison · {current.config.name} ·{' '}
            {current.daily_utc ? current.daily_utc + ' UTC' : 'On completion'}
          </summary>
          <pre>{JSON.stringify(current.config, null, 2)}</pre>
        </details>
      )}
      {issue && <Notice tone="red">{issue}</Notice>}
      {message && <p role="status">{message}</p>}
    </fieldset>
  );
}

function Equity({ points }: { points: number[] }) {
  const max = Math.max(1, ...points),
    min = Math.min(0, ...points);
  const x = (i: number) => 15 + (i * 570) / Math.max(1, points.length - 1);
  const y = (v: number) => 12 + (115 * (max - v)) / (max - min);
  return (
    <figure>
      <figcaption>Cumulative net P&L across independent windows · {money(points.at(-1) ?? 0)}</figcaption>
      <svg viewBox="0 0 600 145" role="img" aria-label="Window profit and loss curve">
        <line x1="15" x2="585" y1={y(0)} y2={y(0)} stroke="#587184" strokeDasharray="4 4" />
        <polyline
          points={points.map((v, i) => x(i) + ',' + y(v)).join(' ')}
          fill="none"
          stroke="#42dcb0"
          strokeWidth="2.5"
        />
        {points.map((v, i) => (
          <circle key={i} cx={x(i)} cy={y(v)} r="4" fill="#42dcb0">
            <title>
              Window {i} · {money(v)}
            </title>
          </circle>
        ))}
      </svg>
    </figure>
  );
}

function Review({ study, refresh }: { study: Study; refresh: () => void }) {
  const [subject, choose] = useState('STUDY');
  const [note, write] = useState('');
  const [tags, tag] = useState('');
  const [disposition, decide] = useState('KEEP_TESTING');
  const [busy, lock] = useState(false);
  const [message, say] = useState('');
  const [error, fail] = useState('');
  const result = study.report!;
  const history = study.reviews.items.filter((l) => l.subject === subject);
  const [base, revision] = useState(history[0]?.revision ?? 0);
  const i = result.trades.findIndex((t) => t.id === subject),
    trade = result.trades[i],
    match = result.neighbors[i];
  const [query, setQuery] = useState<Record<string, string>>({});
  const [probe, answer] = useState<Match>();
  function select(key: string) {
    choose(key);
    revision(study.reviews.items.find((l) => l.subject === key)?.revision ?? 0);
    write('');
    tag('');
    say('');
    fail('');
    answer(undefined);
    setQuery({});
  }
  async function run(lookup = false) {
    fail('');
    say('');
    lock(true);
    try {
      const url = studies + '/' + study.job.study;
      if (lookup) {
        const { side, symbol, strategy, opened, spread, target_points, stop_points } = trade;
        answer(
          await api.post<Match>(url + '/similar', {
            side,
            symbol,
            strategy,
            opened,
            spread,
            target_points,
            stop_points,
            ...Object.fromEntries(Object.entries(query).map(([k, v]) => [k, Number(v)])),
          }),
        );
      } else {
        const saved = await api.post<{ journal_id: string }>(url + '/lessons', {
          subject,
          note,
          tags: tags
            .split(',')
            .map((t) => t.trim())
            .filter(Boolean),
          revision: base,
          digest: study.digest,
          disposition,
        });
        say('Saved ' + saved.journal_id);
        revision(base + 1);
        write('');
        refresh();
      }
    } catch (e) {
      fail((e as Error).message);
    } finally {
      lock(false);
    }
  }
  return (
    <fieldset disabled={busy} className="pf-box">
      <h3>Local trade review and journal</h3>
      <p>
        Repeated tags ·{' '}
        {Object.entries(study.reviews.repeated)
          .map(([k, v]) => k + ' × ' + v)
          .join(' · ') || 'None yet'}
      </p>
      <label>
        Review subject
        <select value={subject} onChange={(e) => select(e.target.value)}>
          <option value="STUDY">Entire study</option>
          {result.trades.map((t, j) => (
            <option value={t.id} key={t.id}>
              #{j + 1} · {utc(t.opened)} · {t.side} {t.symbol} · {money(t.net)}
            </option>
          ))}
        </select>
      </label>
      {trade && (
        <>
          <p>
            {trade.quantity.toLocaleString()} units · {(trade.entry / 100000).toFixed(5)} →{' '}
            {(trade.exit / 100000).toFixed(5)} · {trade.reason} · Net {money(trade.net)} · Adverse {trade.mae}{' '}
            pt · Favorable {trade.mfe} pt
          </p>
          <p>
            Local nearest-neighbor review uses up to seven earlier closed trades with the same strategy,
            instrument and direction. Distance uses entry time, spread, stop and target. No future outcomes or
            external AI service.
          </p>
          <strong>
            {match.eligible} earlier comparable trades ·{' '}
            {match.outcome
              ? 'Mean net ' +
                money(match.outcome.expectancy ?? 0) +
                ' · Win rate ' +
                percentage(match.outcome.win_rate)
              : 'Need at least three matches'}
          </strong>
          {study.report?.scope === 'WALK_FORWARD' && (
            <>
              <div className="pf-grid">
                {(['spread', 'stop_points', 'target_points'] as const).map((k) => (
                  <label key={k}>
                    Compare {k.replaceAll('_', ' ')}
                    <input
                      type="number"
                      value={query[k] ?? trade[k]}
                      onChange={(e) => {
                        setQuery({ ...query, [k]: e.target.value });
                        answer(undefined);
                      }}
                    />
                  </label>
                ))}
              </div>
              <button className="small-tool" onClick={() => void run(true)}>
                Find earlier trades
              </button>
              {probe && (
                <p>
                  {probe.eligible} eligible ·{' '}
                  {probe.outcome ? money(probe.outcome.expectancy ?? 0) + ' mean net' : 'Insufficient evidence'}{' '}
                  · {probe.ids.join(', ')}
                </p>
              )}
            </>
          )}
        </>
      )}
      <div className="pf-grid">
        <label>
          Decision
          <select value={disposition} onChange={(e) => decide(e.target.value)}>
            <option value="KEEP_TESTING">Keep testing</option>
            <option value="REVISE">Revise</option>
            <option value="REJECT">Reject</option>
          </select>
        </label>
        <label>
          Tags (comma separated)
          <input value={tags} onChange={(e) => tag(e.target.value)} placeholder="spread, late-entry" />
        </label>
      </div>
      <label>
        Lesson
        <textarea value={note} maxLength={3000} onChange={(e) => write(e.target.value)} />
      </label>
      <div className="pf-bar">
        <button className="small-tool" disabled={note.trim().length < 5} onClick={() => void run()}>
          Save journal review
        </button>
        {message && <span role="status">{message}</span>}
      </div>
      {error && <Notice tone="red">{error}</Notice>}
      {history.map((h) => (
        <p key={h.journal_id}>
          {h.journal_id} · v{h.revision} · {h.disposition} · {h.note} · {h.tags.join(', ')}
        </p>
      ))}
    </fieldset>
  );
}

function ReportPanel({ study, refresh }: { study: Study; refresh: () => void }) {
  const r = study.report!,
    m = r.metrics,
    b = r.bootstrap,
    spec = study.spec;
  const names = new Map(
    spec.windows[0].bindings.map((v) => [
      v.version_id,
      v.name + ' v' + v.version + ' · ' + v.version_id.slice(3, 9),
    ]),
  );
  const metrics = [
    ['Net P&L', money(m.net)],
    ['Closed trades', m.trades],
    ['Win rate', percentage(m.win_rate)],
    ['Mean net', m.expectancy === null ? '—' : money(m.expectancy)],
    ['Profit factor', number(m.profit_factor)],
    ['Average R', number(m.average_r)],
    ['Fees', money(m.fees)],
    ['Worst intraday drawdown', money(m.worst_intraday)],
    ['Window drawdown', money(m.window_drawdown)],
    ['Halts / rejects', m.halts + ' / ' + m.rejected],
  ];
  return (
    <>
      <div className="pf-bar">
        <strong>{spec.train ? 'Out-of-sample windows' : 'In-sample · ' + r.selected}</strong>
        <a href={'/research/api' + studies + '/' + study.job.study} download={study.job.study + '.json'}>
          Download report and reviews
        </a>
      </div>
      {r.warnings.map((w) => (
        <Notice key={w}>{w}</Notice>
      ))}
      <div className="pf-metrics">
        {metrics.map(([k, v]) => (
          <div key={k}>
            <span>{k}</span>
            <strong>{v}</strong>
          </div>
        ))}
      </div>
      <div className="lab-split">
        <Equity points={m.curve} />
        <div className="pf-box">
          <strong>Monte Carlo · whole-window bootstrap</strong>
          {b.available ? (
            <>
              <p>
                {b.iterations} paths · Seed {b.seed} · Negative paths {percentage(b.loss_fraction)}
              </p>
              <p>Net 5th / median / 95th percentiles</p>
              <strong>
                {money(b.net_p05)} / {money(b.net_median)} / {money(b.net_p95)}
              </strong>
              <p>95th percentile window drawdown · {money(b.drawdown_p95)}</p>
            </>
          ) : (
            <p>{b.reason}</p>
          )}
          <p>Historical resampling assumes independent windows. These values are not forecasts.</p>
        </div>
      </div>
      <h3>Development ranking</h3>
      <p>
        Score subtracts the larger of window drawdown and worst intraday drawdown from net P&L. Candidates below{' '}
        {spec.minimum} trades cannot win a forward window.{' '}
        {spec.train > 0
          ? 'The final test window stays outside the ranking.'
          : 'The ranking uses all selected windows.'}
      </p>
      <div className="lab-table">
        <table>
          <thead>
            <tr>
              <th>Candidate</th>
              <th>Strategies</th>
              <th>Risk cap</th>
              <th>Trades</th>
              <th>Net</th>
              <th>Score</th>
              <th>Eligible</th>
            </tr>
          </thead>
          <tbody>
            {r.leaderboard.map((row) => {
              const c = spec.candidates.find((v) => v.key === row.key)!;
              return (
                <tr key={row.key}>
                  <td>{row.key}</td>
                  <td>{c.versions.map((v) => names.get(v)).join(' + ')}</td>
                  <td>
                    {c.risk_bps} bp · {c.target_r ? c.target_r + ' R' : 'saved target'}
                  </td>
                  <td>{row.trades}</td>
                  <td>{money(row.net)}</td>
                  <td>{money(row.score)}</td>
                  <td>{row.eligible ? 'Yes' : 'No'}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {r.folds.length > 0 && (
        <>
          <h3>Walk-forward validation</h3>
          {r.folds.map((f) => (
            <div key={f.index} className="pf-entry">
              <span>{utc(spec.windows[f.index].start_ms)}</span>
              <strong>{f.key ?? 'No eligible candidate'}</strong>
              <span>
                {f.trained_on} earlier windows · {f.count} trades
              </span>
              <span>{money(f.net)}</span>
            </div>
          ))}
        </>
      )}
      <details>
        <summary>Performance by instrument, direction, session, version and exit</summary>
        <div className="lab-table">
          <table>
            <thead>
              <tr>
                <th>Group</th>
                <th>Trades</th>
                <th>Net</th>
                <th>Win rate</th>
                <th>Mean R</th>
                <th>Profit factor</th>
              </tr>
            </thead>
            <tbody>
              {r.segments.map((t) => (
                <tr key={t.field + t.label}>
                  <td>
                    {t.field} · {names.get(t.label) ?? t.label}
                  </td>
                  <td>{t.trades}</td>
                  <td>{money(t.net)}</td>
                  <td>{percentage(t.win_rate)}</td>
                  <td>{number(t.average_r)}</td>
                  <td>{number(t.profit_factor)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <details>
        <summary>Window evidence · {r.trials.length} trials</summary>
        {r.trials.map((t) => (
          <div className="pf-bar" key={t.index + t.key}>
            <a
              href={'/research/api' + studies + '/' + study.job.study + '/trials/' + t.index + '/' + t.key}
              download={'window-' + (t.index + 1) + '-' + t.key + '.json'}
            >
              Window {t.index + 1} · {t.key}
            </a>
            <span>
              {t.trades} trades · {money(t.net)}
            </span>
            <code>{t.proof.slice(0, 16)}</code>
          </div>
        ))}
      </details>
      <p>
        Mean adverse excursion {number(r.review.average_adverse_points)} points · Mean favorable excursion{' '}
        {number(r.review.average_favorable_points)} points
      </p>
      <p>
        Loss exits ·{' '}
        {Object.entries(r.loss_reasons)
          .map(([k, v]) => k + ' × ' + v)
          .join(' · ') || 'None'}{' '}
        {r.review.fee_reversal && ' · Fees reversed a gross profit.'}
      </p>
      <Review study={study} refresh={refresh} />
    </>
  );
}

function Result({ id }: { id: string }) {
  const [rev, refresh] = useState(0);
  const [poll, loop] = useState(true);
  const [verified, confirm] = useState('');
  const data = useData<Study>(studies + '/' + id, rev, poll);
  const study = data?.data;
  const [error, fail] = useState('');
  const [busy, lock] = useState(false);
  useEffect(() => {
    if (study) loop(study.job.status === 'RUNNING');
  }, [study]);
  if (!study) return <p>{data?.error || 'Reading study…'}</p>;
  const { job, spec } = study;
  async function command(action: string) {
    fail('');
    lock(true);
    try {
      confirm('');
      if (action === 'VERIFY') {
        const proof = await api.post<{ digest: string }>(studies + '/' + id + '/verify', {});
        confirm(proof.digest);
      } else await api.post(studies + '/' + id + '/control', { action, revision: job.revision });
    } catch (e) {
      fail((e as Error).message);
    } finally {
      refresh((n) => n + 1);
      lock(false);
    }
  }
  const buttons: Record<string, string[]> = {
    RUNNING: ['PAUSE', 'CANCEL'],
    FAILED: ['RETRY', 'CANCEL'],
    PAUSED: ['RESUME', 'CANCEL'],
  };
  return (
    <section aria-label="Research report">
      <div className="pf-bar">
        <strong>
          {spec.name} · {job.status}
        </strong>
        <span>
          {job.finished} trials published · {spec.windows.length} windows · {spec.candidates.length} candidates
        </span>
        {job.current_window != null && (
          <span>
            Window {job.current_window + 1} · {job.candidate}
          </span>
        )}
        {buttons[job.status]?.map((action) => (
          <button key={action} className="small-tool" disabled={busy} onClick={() => void command(action)}>
            {action}
          </button>
        ))}
        <button className="small-tool" onClick={() => refresh((n) => n + 1)}>
          Refresh report
        </button>
        {study.report && (
          <button className="small-tool" disabled={busy} onClick={() => void command('VERIFY')}>
            Reproduce from BI5
          </button>
        )}
        {verified && verified === study.digest && (
          <span role="status">All source and trial hashes matched</span>
        )}
      </div>
      {(error || job.error) && <Notice tone="red">{error || job.error}</Notice>}
      {study.report && <ReportPanel study={study} refresh={() => refresh((n) => n + 1)} />}
      <details>
        <summary>Frozen settings and evidence</summary>
        <pre>{JSON.stringify(spec, null, 2)}</pre>
      </details>
    </section>
  );
}

function History({ selected, pick }: { selected: string; pick: (v: string) => void }) {
  const [cursor, page] = useState(0);
  const result = useData<{ id: string; name: string; cursor: number; created_at: string }[]>(
    studies + (cursor ? '?before=' + cursor : ''),
    0,
  );
  const list = result?.data ?? [];
  const key = selected || list[0]?.id;
  return (
    <>
      <div className="pf-bar">
        <label>
          Research history
          <select value={key ?? ''} onChange={(e) => pick(e.target.value)}>
            {selected && !list.some((s) => s.id === selected) && <option value={selected}>{selected}</option>}
            {list.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} · {s.created_at}
              </option>
            ))}
          </select>
        </label>
        {cursor > 0 && (
          <button
            className="small-tool"
            onClick={() => {
              page(0);
              pick('');
            }}
          >
            Latest studies
          </button>
        )}
        {list.length === 50 && (
          <button
            className="small-tool"
            onClick={() => {
              page(list[49].cursor);
              pick('');
            }}
          >
            Earlier studies
          </button>
        )}
      </div>
      {key ? <Result key={key} id={key} /> : <p>{result?.error || 'No saved studies on this page.'}</p>}
    </>
  );
}

export function ForexLab({ paper }: { paper: () => void }) {
  const [tab, show] = useState('New study');
  const [selected, pick] = useState('');
  function open(key: string) {
    pick(key);
    show('Reports');
  }
  return (
    <div className="paper-desk forex-lab">
      <Card>
        <SectionTitle eyebrow="Verified BI5 replay · Offline only" title="Forex Lab" action={
        <div className="pf-bar">
          {['New study', 'Reports', 'Inbox and health'].map((name) => (
            <button key={name} className="small-tool" aria-pressed={tab === name} onClick={() => show(name)}>
              {name}
            </button>
          ))}
        </div>}/>
        {tab === 'New study' ? (
          <Setup open={open} paper={paper} />
        ) : tab === 'Reports' ? (
          <History selected={selected} pick={pick} />
        ) : (
          <Operations open={open} />
        )}
      </Card>
    </div>
  );
}
