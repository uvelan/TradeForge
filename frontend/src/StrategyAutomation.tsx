import { useEffect, useState, type ReactNode } from 'react';
import { api } from './api';
import { Notice } from './components';
import './strategyAutomation.css';

const root = '/automation';
const strategies = '/strategies/v1';
const utc = (ms: number) => new Date(ms).toISOString().replace('T', ' ').replace('Z', ' UTC');
const label = (s: string) => s.replaceAll('_', ' ').toLowerCase();
type Version = {
  strategy_id: string;
  version: number;
  version_id: string;
  configuration_fingerprint: string;
  name: string;
  status: string;
};
type Compatibility = {
  lanes: string[][];
  origin: string;
  warmup: number;
  feed_id: string;
  evaluator: string;
  calendar: { kind: string };
};
type Policy = {
  revision: number;
  enabled: boolean;
  symbols: string[];
  version_id: string;
  feed_id: string;
  london: boolean;
};
type Run = {
  retries: number;
  duplicate_starts: number;
  id: number;
  recording_id: string;
  origin: string;
  name: string;
  version: number;
  status: string;
  generation: number;
  version_id: string;
  feed_id: string;
  london: boolean;
  reason?: string;
};
type Step = {
  id: string;
  state: string;
  closed_ms: number;
  reason: string;
  position: number;
  end_ms: number;
  kind?: string;
};
type Detail = {
  run: Run;
  stats: { state: string; n: number; ms: number; reviewed: number }[];
  items: Step[];
  comparison?: {
    other: number;
    status: string;
    equal: number;
    missing: number;
    different: number;
    first?: unknown;
  };
};
export type DecisionPin = {
  id: string;
  recording_id: string;
  position: number;
  end_ms: number;
  rule: { side: 'bid'; frame: string };
};
type Draft = {
  draft_id: string;
  plan: {
    entry: string;
    stop: string;
    target: string;
    direction: string;
    symbol: string;
    risk_percent: string;
    knowledge_cutoff_utc: string;
  };
  risk: { illustrative_lots: string; illustrative_risk_usd: string; reward_risk: string };
};
type Resolution = {
  kind: string;
  note: string;
  trade_id?: string;
  payload: { journal_id: string } & Partial<Draft>;
};
type Proof = {
  trace: Step & {
    recording_id: string;
    attempt: number;
    committed_ms: number;
    phase_results?: Record<string, string>;
  };
  definition: { timeframes: { trigger: string } };
  paper_block: string;
  resolution?: Resolution;
};

function useRead<T>(url: string, refresh = 0, poll = false): { data?: T; error?: string } {
  const [value, write] = useState<{ url: string; data?: T; error?: string }>();
  useEffect(() => {
    if (!url) return;
    let active = true,
      timer: number | undefined;
    async function read() {
      try {
        const data = await api.get<T>(url);
        if (active) write({ url, data });
      } catch (e) {
        if (active) write({ url, error: (e as Error).message });
      } finally {
        if (active && poll) timer = window.setTimeout(read, 2000);
      }
    }
    void read();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [url, refresh, poll]);
  return value?.url === url ? value : {};
}

function Json({ name, value }: { name: string; value: unknown }) {
  return (
    <details>
      <summary>{name}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  );
}

function Sizing({ draft: { plan, risk } }: { draft: Draft }) {
  return (
    <div className="sa-panel">
      <strong>
        {plan.direction} {plan.symbol} · indicative BID {plan.entry}
      </strong>
      <p>
        Stop {plan.stop} · Target {plan.target} · {risk.reward_risk} R
      </p>
      <p>
        Risk {plan.risk_percent}% · {risk.illustrative_lots} illustrative lots · USD {risk.illustrative_risk_usd}{' '}
        at stop
      </p>
      <p>Knowledge cutoff {plan.knowledge_cutoff_utc}. Excludes costs, margin and broker constraints.</p>
    </div>
  );
}

const fields = {
  equity_usd: 'Equity USD',
  pip_value_per_lot_usd: 'Pip value USD per lot',
  open_risk_pct: 'Open risk %',
  session_loss_pct: 'Session loss %',
  hypothesis: 'Hypothesis',
};
function Review({ step, replay, changed }: { step: Step; replay: (p: DecisionPin) => void; changed: () => void }) {
  const path = root + '/decisions/' + step.id;
  const [revision, refresh] = useState(0);
  const { data, error } = useRead<Proof>(path, revision);
  const [inputs, setInputs] = useState<Record<string, string>>({});
  const [draft, setDraft] = useState<Draft>();
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [failure, fail] = useState('');
  async function act(action: 'draft' | 'PLAN' | 'PASS') {
    setBusy(true);
    fail('');
    try {
      if (action === 'draft') setDraft(await api.post<Draft>(path + '/draft', inputs));
      else {
        await api.post(path + '/resolve', {
          kind: action,
          note,
          ...(action === 'PLAN' ? { inputs, draft_id: draft?.draft_id } : {}),
        });
        refresh((n) => n + 1);
        changed();
      }
    } catch (e) {
      fail((e as Error).message);
      refresh((n) => n + 1);
    } finally {
      setBusy(false);
    }
  }
  if (!data) return <p>{error || 'Loading decision…'}</p>;
  const { trace, resolution } = data;
  return (
    <section className="sa-panel" aria-label="Decision evidence">
      <strong>
        {utc(trace.closed_ms)} · {label(trace.state)}
      </strong>
      <p>
        {trace.reason} · Read #{trace.attempt} · Sequence {trace.position} · Exclusive end {utc(trace.end_ms)}
      </p>
      <div className="engine-line">
        {Object.entries(trace.phase_results ?? {}).map(([key, value]) => (
          <span key={key}>
            {key} · {label(value)}
          </span>
        ))}
      </div>
      <div className="engine-line">
        <button
          className="small-tool"
          onClick={() =>
            replay({
              id: step.id,
              recording_id: trace.recording_id,
              position: trace.position,
              end_ms: trace.end_ms,
              rule: { side: 'bid', frame: data.definition.timeframes.trigger },
            })
          }
        >
          Replay decision
        </button>
        <a href={'/research/api' + path} download={'decision-' + step.id + '.json'}>
          Download evidence
        </a>
      </div>
      <Json name="Rules, transitions and source evidence" value={trace} />
      <Json name="Frozen strategy" value={data.definition} />
      <p>{data.paper_block}</p>
      {resolution ? (
        <>
          <strong>
            Saved {resolution.kind} · {resolution.payload.journal_id} {resolution.trade_id}
          </strong>
          <p>{resolution.note}</p>
          {resolution.payload.plan && <Sizing draft={resolution.payload as Draft} />}
        </>
      ) : (
        <fieldset disabled={busy}>
          <legend>Journal review</legend>
          {trace.state === 'TRIGGER_QUALIFIED' && (
            <>
              <p>Enter current research assumptions to calculate risk. Include all outstanding exposure.</p>
              <div className="sa-fields">
                {Object.entries(fields).map(([name, text]) => (
                  <label key={name} className="field">
                    {text}
                    <input
                      value={inputs[name] ?? ''}
                      inputMode={name === 'hypothesis' ? 'text' : 'decimal'}
                      onChange={(e) => {
                        setDraft(undefined);
                        setInputs({ ...inputs, [name]: e.target.value });
                      }}
                    />
                  </label>
                ))}
              </div>
              <button
                className="small-tool"
                onClick={() => void act('draft')}
                disabled={Object.keys(fields).some((k) => !inputs[k]?.trim())}
              >
                Calculate risk
              </button>
              {draft && <Sizing draft={draft} />}
            </>
          )}
          <label className="field">
            Review reason
            <input value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="engine-line">
            {draft && (
              <button
                className="btn btn-primary"
                disabled={note.trim().length < 3}
                onClick={() => void act('PLAN')}
              >
                Save research plan
              </button>
            )}
            <button className="small-tool" disabled={note.trim().length < 3} onClick={() => void act('PASS')}>
              Pass with reason
            </button>
          </div>
        </fieldset>
      )}
      {failure && <Notice tone="red">{failure}</Notice>}
    </section>
  );
}

function Timeline({ id, replay, changed }: { id: number; replay: (p: DecisionPin) => void; changed: () => void }) {
  const [state, setState] = useState('');
  const [before, setBefore] = useState(0);
  const [step, select] = useState<Step>();
  const [revision, refresh] = useState(0);
  const [failure, fail] = useState('');
  const [busy, setBusy] = useState(false);
  const path = root + '/runs/' + id;
  const { data, error } = useRead<Detail>(
    path + '?state=' + encodeURIComponent(state) + (before ? '&before=' + before : ''),
    revision,
    true,
  );
  if (!data) return <p>{error || 'Reading run…'}</p>;
  const { run, stats, items, comparison: c } = data;
  async function control(action: string) {
    setBusy(true);
    fail('');
    try {
      if (action === 'compare') await api.post(path + '/compare', {});
      else await api.post(path + '/control', { action, generation: run.generation });
    } catch (e) {
      fail((e as Error).message);
    } finally {
      refresh((n) => n + 1);
      changed();
      setBusy(false);
    }
  }
  const actions =
    (
      { RUNNING: ['pause', 'stop'], PAUSED: ['resume', 'stop'], ERROR: ['retry', 'stop'] } as Record<
        string,
        string[]
      >
    )[run.status] ?? [];
  return (
    <>
      <div className="engine-line">
        <strong>
          Run #{run.id} · {run.status} · {run.origin}
        </strong>
        {run.origin === 'MONITOR' && !c && run.status === 'COMPLETE' && (
          <button className="small-tool" disabled={busy} onClick={() => void control('compare')}>
            Scan same version
          </button>
        )}
        {actions.map((action) => (
          <button key={action} className="small-tool" disabled={busy} onClick={() => void control(action)}>
            {action} run
          </button>
        ))}
      </div>
      <p>
        {run.name} v{run.version} · {run.london ? 'London CISD · ' : ''}
        {run.recording_id} · Feed {run.feed_id} · {run.version_id}
        <br />
        {run.retries} retries · {run.duplicate_starts} duplicate starts suppressed
      </p>
      {(failure || run.reason) && <Notice tone="red">{failure || run.reason}</Notice>}
      <div className="engine-line">
        <strong>{stats.reduce((n, x) => n + x.n, 0)} closes</strong>
        {stats.map((s) => (
          <span key={s.state}>
            {label(s.state)} · {s.n}
          </span>
        ))}
        <span>
          {stats.reduce((n, x) => n + x.reviewed, 0)} reviewed · Peak compute{' '}
          {Math.max(0, ...stats.map((s) => s.ms))} ms
        </span>
      </div>
      {c ? (
        <>
          <p>
            Compared with #{c.other} ({c.status}) · {c.equal} identical · {c.missing} unpaired · {c.different}{' '}
            different
          </p>
          {!!c.first && <Json name="First rule difference" value={c.first} />}
        </>
      ) : (
        <p>Monitor and scan the same recording and revision to compare evidence.</p>
      )}
      <div className="engine-line">
        <label className="field">
          Outcome
          <select
            value={state}
            onChange={(e) => {
              select(undefined);
              setBefore(0);
              setState(e.target.value);
            }}
          >
            <option value="">All outcomes</option>
            {stats.map((s) => (
              <option key={s.state} value={s.state}>
                {label(s.state)}
              </option>
            ))}
          </select>
        </label>
        {before > 0 && (
          <button className="small-tool" onClick={() => setBefore(0)}>
            Latest closes
          </button>
        )}
        {items.length === 40 && (
          <button className="small-tool" onClick={() => setBefore(items[39].closed_ms)}>
            Earlier closes
          </button>
        )}
      </div>
      <div className="sa-grid">
        <div className="sa-steps">
          {items.map((s) => (
            <button key={s.id} aria-pressed={step?.id === s.id} onClick={() => select(s)}>
              <strong>
                {label(s.state)} {s.kind && ' · ' + s.kind}
              </strong>
              <span>{utc(s.closed_ms)}</span>
              <span>{s.reason}</span>
            </button>
          ))}
          {!items.length && <p>No closes in this view.</p>}
        </div>
        {step ? (
          <Review key={step.id} step={step} replay={replay} changed={() => refresh((n) => n + 1)} />
        ) : (
          <p>Select a close to review the evidence and replay.</p>
        )}
      </div>
    </>
  );
}

export function StrategyAutomation({
  session,
  replay,
  snapshot,
}: {
  session: string;
  replay: (p: DecisionPin) => void;
  snapshot: ReactNode;
}) {
  const [revision, refresh] = useState(0);
  const [picked, pick] = useState('');
  const [london, setLondon] = useState(false);
  const [origin, filter] = useState('');
  const [current, limit] = useState(true);
  const [byVersion, setByVersion] = useState(false);
  const [run, setRun] = useState(0);
  const [before, setBefore] = useState(0);
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [failure, fail] = useState('');
  const versions = useRead<Version[]>(strategies + '?limit=100&offset=' + offset, revision);
  const policy = useRead<Policy>(root + '/policy', revision);
  const saved = policy.data;
  const v = versions.data?.find((x) => x.version_id === picked);
  const selection =
    v && session
      ? {
          strategy_id: v.strategy_id,
          version: v.version,
          version_id: v.version_id,
          configuration_fingerprint: v.configuration_fingerprint,
          recording_id: session,
          london,
        }
      : null;
  const [check, checked] = useState<{ key: string; info?: Compatibility; error?: string }>();
  const key = JSON.stringify(selection);
  useEffect(() => {
    let alive = true;
    if (selection)
      api.post<Compatibility>(root + '/compatibility', selection).then(
        (info) => {
          if (alive) checked({ key, info });
        },
        (e) => {
          if (alive) checked({ key, error: e.message });
        },
      );
    return () => {
      alive = false;
    };
  }, [key, revision]);
  const valid = check?.key === key ? check : undefined;
  const info = valid?.info;
  const params = new URLSearchParams({
    origin,
    recording_id: current ? session : '',
    version_id: byVersion ? picked : '',
  });
  if (before) params.set('before', String(before));
  const runs = useRead<Run[]>(root + '/runs?' + params, revision, true);
  const chosen = run || runs.data?.[0]?.id;
  useEffect(() => {
    if (!run && chosen) setRun(chosen);
  }, [run, chosen]);
  const error = failure || versions.error || policy.error || runs.error;
  function reset() {
    setBefore(0);
    setRun(0);
  }
  async function act(action: 'template' | 'run' | 'enable' | 'disable') {
    fail('');
    setBusy(true);
    try {
      if (action === 'template') {
        const created = await api.post<Version>(strategies, await api.get(root + '/template'));
        setOffset(0);
        pick(created.version_id);
        setLondon(false);
        reset();
      } else if (action === 'run') {
        const result = await api.post<Run>(root + '/runs', selection);
        setBefore(0);
        setRun(result.id);
        filter('');
        limit(true);
      } else
        await api.post(root + '/policy', {
          revision: saved?.revision,
          selection: action === 'disable' ? null : selection,
        });
    } catch (e) {
      fail((e as Error).message);
    } finally {
      refresh((n) => n + 1);
      setBusy(false);
    }
  }
  return (
    <section aria-label="Strategy automation" className="sa">
      {snapshot}
      <div hidden={!!snapshot}>
        <div className="engine-line">
          <strong>Strategy automation · Research only</strong>
          <button
            className="small-tool"
            disabled={busy}
            onClick={() => {
              fail('');
              refresh((n) => n + 1);
            }}
          >
            Refresh strategies
          </button>
        </div>
        <p>
          Simulated BID closes from recorded ticks. Coverage and cross-symbol arrival order are unverified. No
          automatic orders.
        </p>
        {error && <Notice tone="red">{error}</Notice>}
        <fieldset disabled={busy}>
          <legend>Strategy binding</legend>
          <div className="engine-tools">
            <label className="field">
              Saved strategy
              <select
                value={picked}
                onChange={(e) => {
                  pick(e.target.value);
                  reset();
                }}
              >
                <option value="">Choose a version</option>
                {versions.data?.map((x) => (
                  <option key={x.version_id} value={x.version_id}>
                    {x.name} · v{x.version} · {x.version_id.slice(3, 10)} · {x.status}
                  </option>
                ))}
              </select>
            </label>
            {offset > 0 && (
              <button
                className="small-tool"
                onClick={() => {
                  setOffset(offset - 100);
                  pick('');
                  reset();
                }}
              >
                Newer strategies
              </button>
            )}
            {versions.data?.length === 100 && (
              <button
                className="small-tool"
                onClick={() => {
                  setOffset(offset + 100);
                  pick('');
                  reset();
                }}
              >
                Older strategies
              </button>
            )}
            <button className="small-tool" onClick={() => void act('template')}>
              Save M1 gap example
            </button>
            <label>
              <input type="checkbox" checked={london} onChange={(e) => setLondon(e.target.checked)} /> Require
              London CISD
            </label>
          </div>
          {valid?.error && <Notice>{valid.error}</Notice>}
          {!session && <p>Select a tick recording first.</p>}
          {info && (
            <p>
              {info.lanes.map((l) => l.join(' ')).join(' · ')} · {info.calendar.kind} · Warm-up ≥ {info.warmup} min
              · Feed {info.feed_id} · Evaluator {info.evaluator} · {v?.configuration_fingerprint.slice(0, 12)}
            </p>
          )}
          <div className="engine-line">
            <button className="btn btn-primary" disabled={!info} onClick={() => void act('run')}>
              {info?.origin === 'MONITOR' ? 'Monitor recording' : 'Scan recording'}
            </button>
            <button className="small-tool" disabled={!info || !saved} onClick={() => void act('enable')}>
              {saved?.enabled ? 'Replace future monitor' : 'Monitor future recordings'}
            </button>
            {saved?.enabled ? (
              <>
                <span>
                  Auto on · {saved.symbols.join(' / ')} · {saved.feed_id} · {saved.version_id}{' '}
                  {saved.london ? '· London CISD' : ''}
                </span>
                <button className="small-tool" onClick={() => void act('disable')}>
                  Disable future starts
                </button>
              </>
            ) : (
              saved && <span>Auto off</span>
            )}
          </div>
        </fieldset>
        <div className="engine-tools">
          <label className="field">
            Run source
            <select
              value={origin}
              onChange={(e) => {
                filter(e.target.value);
                reset();
              }}
            >
              <option value="">All sources</option>
              <option value="SCAN">Scan</option>
              <option value="MONITOR">Monitor</option>
            </select>
          </label>
          <label>
            <input
              type="checkbox"
              checked={current}
              onChange={(e) => {
                limit(e.target.checked);
                reset();
              }}
            />{' '}
            This session
          </label>
          <label>
            <input
              type="checkbox"
              checked={byVersion}
              onChange={(e) => {
                setByVersion(e.target.checked);
                reset();
              }}
            />{' '}
            This version
          </label>
          <label className="field">
            Run history
            <select value={chosen ?? ''} onChange={(e) => setRun(Number(e.target.value))}>
              {runs.data?.map((x) => (
                <option key={x.id} value={x.id}>
                  #{x.id} · {x.name} v{x.version} · {x.origin} · {x.status}
                </option>
              ))}
            </select>
          </label>
          {before > 0 && (
            <button className="small-tool" onClick={reset}>
              Latest runs
            </button>
          )}
          {runs.data?.length === 40 && (
            <button
              className="small-tool"
              onClick={() => {
                setBefore(runs.data![39].id);
                setRun(0);
              }}
            >
              Earlier runs
            </button>
          )}
        </div>
        {chosen ? (
          <Timeline key={chosen} id={chosen} replay={replay} changed={() => refresh((n) => n + 1)} />
        ) : (
          <p>No runs for this selection.</p>
        )}
      </div>
    </section>
  );
}
