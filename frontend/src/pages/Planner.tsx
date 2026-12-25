import { lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, FileCheck2, Plus, ShieldCheck, Target, X } from 'lucide-react';
import { api } from '../api';
import { Badge, Card, Empty, Notice, SectionTitle, Select, Spinner, Success, TextArea, TextField } from '../components';
import { Input } from '../FormControls';
import { StrategyDraftSource } from '../MidnightStrategy';
import { PlanAssessment } from '../PlanAssessment';
import { SnapshotDetails } from '../SnapshotDetails';
import { useTimestampFormat } from '../timezone';
import type { Plan, PlanReference, Risk, SignalReference, SymbolName, Timeframe, Trade } from '../types';
import {
  AccessibleDialog,
  LazyBoundary,
  PageHeading,
  draftKey,
  initialPlan,
  loadDraft,
  revisionKey,
  snippets,
} from './shared';

const PlanHistory = lazy(() => import('../PlanHistory').then(m => ({ default: m.PlanHistory })));

export default function Planner({
  embedded,
  refresh,
  incoming,
  onConsume,
  onReview,
  initialLocation,
  onLesson,
  onPassSaved,
  openSignal,
}: {
  embedded: boolean;
  onPassSaved: () => void;
  openSignal: (reference: SignalReference) => Promise<void>;
  refresh: () => void;
  incoming?: Plan;
  onConsume: () => void;
  onReview: (id: string) => void;
  initialLocation?: { id: string; version?: number };
  onLesson: (reference: PlanReference, snapshot?: string) => void;
}) {
  const formatDate = useTimestampFormat();
  const [list, setList] = useState<Trade[]>([]);
  const [loading, setLoading] = useState(true);
  const [formOpen, setFormOpen] = useState(() => Boolean(incoming || loadDraft()));
  const [plan, setPlan] = useState<Plan>(() => incoming ?? loadDraft() ?? { ...initialPlan });
  const [risk, setRisk] = useState<Risk | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [closeId, setCloseId] = useState('');
  const [outcome, setOutcome] = useState({ pnl: '0', r: '0', notes: '' });
  useEffect(() => {
    if (incoming) onConsume();
  }, [incoming, onConsume]);
  const initialPlanJson = useMemo(() => JSON.stringify(initialPlan), []);
  const pendingDraftRef = useRef<string | null>(null);
  const draftTimerRef = useRef<number | undefined>(undefined);
  const flushDraft = useCallback(() => {
    if (draftTimerRef.current !== undefined) {
      window.clearTimeout(draftTimerRef.current);
      draftTimerRef.current = undefined;
    }
    const serialized = pendingDraftRef.current;
    pendingDraftRef.current = null;
    if (serialized === null) return;
    try {
      if (serialized !== initialPlanJson) localStorage.setItem(draftKey, serialized);
    } catch {
      /* The draft remains in memory. */
    }
  }, [initialPlanJson]);
  const clearDraft = useCallback(() => {
    if (draftTimerRef.current !== undefined) {
      window.clearTimeout(draftTimerRef.current);
      draftTimerRef.current = undefined;
    }
    pendingDraftRef.current = null;
    try {
      localStorage.removeItem(draftKey);
    } catch {
      /* Ignore storage errors. */
    }
  }, []);
  useEffect(() => {
    const serialized = JSON.stringify(plan);
    if (serialized === initialPlanJson) {
      pendingDraftRef.current = null;
      if (draftTimerRef.current !== undefined) {
        window.clearTimeout(draftTimerRef.current);
        draftTimerRef.current = undefined;
      }
      return;
    }
    pendingDraftRef.current = serialized;
    if (draftTimerRef.current !== undefined) window.clearTimeout(draftTimerRef.current);
    draftTimerRef.current = window.setTimeout(flushDraft, 350);
  }, [plan, initialPlanJson, flushDraft]);
  useEffect(() => {
    window.addEventListener('pagehide', flushDraft);
    return () => {
      window.removeEventListener('pagehide', flushDraft);
      flushDraft();
    };
  }, [flushDraft]);
  const [history, setHistory] = useState<Trade>();
  const [historyVersion, setHistoryVersion] = useState<number>();
  const historyRequest = useRef(0);
  function openHistory({ id, version }: { id: string; version?: number }) {
    const request = ++historyRequest.current;
    setHistory(undefined);
    setError('');
    api
      .trade(id)
      .then(trade => {
        if (request !== historyRequest.current) return;
        if (version !== undefined && !trade.versions?.some(item => item.version === version)) {
          setError('The requested plan version is unavailable.');
          return;
        }
        setHistoryVersion(version);
        setHistory(trade);
      })
      .catch(error => {
        if (request === historyRequest.current) setError(error.message);
      });
  }
  useEffect(() => {
    if (initialLocation) openHistory(initialLocation);
    return () => {
      historyRequest.current++;
    };
  }, [initialLocation]);
  const [declineId, setDeclineId] = useState('');
  const [reason, setReason] = useState('');
  const [guided, setGuided] = useState(false);
  const [step, setStep] = useState(0);
  const [revision, setRevision] = useState<{ id: string; version: number }>();
  useEffect(() => {
    if (incoming) return;
    try {
      const stored = JSON.parse(localStorage.getItem(revisionKey) ?? 'null');
      if (typeof stored?.id === 'string' && Number.isInteger(stored?.version) && loadDraft()) setRevision(stored);
    } catch {}
  }, []);
  function targetRevision(value?: { id: string; version: number }) {
    setRevision(value);
    try {
      if (value) localStorage.setItem(revisionKey, JSON.stringify(value));
      else localStorage.removeItem(revisionKey);
    } catch {}
  }
  function editLatest() {
    const version = history?.versions?.[0];
    if (!history || !version || (loadDraft() && !window.confirm('Replace the unsaved draft with this revision?'))) return;
    setPlan(version.plan);
    targetRevision({ id: history.id, version: version.version });
    setRisk(null);
    setFormOpen(true);
    setStep(0);
    setError('');
  }
  async function decline() {
    setBusy(true);
    setError('');
    try {
      await api.declinePlan(declineId, reason);
      setMessage('Recorded no-trade decision ' + declineId);
      setDeclineId('');
      setReason('');
      await load();
      refresh();
    } catch (failure) {
      setError((failure as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const [savedContext, setSavedContext] = useState<{ reference: PlanReference; snapshot: string }>();
  const [savedId, setSavedId] = useState('');
  const load = useCallback(
    () => api.trades().then(setList).catch(e => setError(e.message)).finally(() => setLoading(false)),
    [],
  );
  useEffect(() => {
    void load();
  }, [load]);
  const modify = <K extends keyof Plan>(key: K, value: Plan[K]) => {
    setPlan(p => ({ ...p, [key]: value }));
    setRisk(null);
  };
  async function calculate() {
    setBusy(true);
    setError('');
    try {
      setRisk(await api.risk(plan));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function save() {
    setBusy(true);
    setError('');
    try {
      const result = revision ? await api.revisePlan(revision.id, revision.version, plan) : await api.createPlan(plan);
      setMessage((revision ? 'Saved revision for ' : 'Created ') + result.id);
      setSavedContext(
        plan.snapshot_id
          ? { reference: { trade_id: result.id, version: result.version ?? (revision ? revision.version + 1 : 1) }, snapshot: plan.snapshot_id }
          : undefined,
      );
      targetRevision();
      setSavedId(result.id);
      setFormOpen(false);
      setRisk(null);
      setPlan({ ...initialPlan });
      clearDraft();
      await load();
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function finalize() {
    if (!closeId) return;
    setBusy(true);
    setError('');
    try {
      await api.closeTrade(closeId, outcome.pnl, outcome.r, outcome.notes);
      setCloseId('');
      await load();
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageHeading
        title="Trade planner"
        daily={embedded ? undefined : 'archive'}
        action={
          <button
            className="btn btn-primary"
            onClick={() => {
              setFormOpen(true);
              setMessage('');
              setError('');
            }}
          >
            <Plus size={17} /> New Trade Plan
          </button>
        }
      />
      <div className="pill-guidance">
        <ShieldCheck size={17} />
        <div>
          <strong>Evidence-first workflow</strong>
          <span>Context → Observation → Evidence → Hypothesis → Setup → Trigger → Invalidation → Risk → Execution → Review</span>
        </div>
      </div>
      {message && <Success>{message}</Success>}
      {savedContext && (
        <button className="small-tool" onClick={() => onLesson(savedContext.reference, savedContext.snapshot)}>
          Journal this plan revision
        </button>
      )}
      {savedId && (
        <button className="small-tool" onClick={() => onReview(savedId)}>
          Review saved plan
        </button>
      )}
      {error && <Notice tone="red">{error}</Notice>}
      <Card>
        <SectionTitle eyebrow="PLANNED DECISIONS" title="Your trade log" action={<Badge tone="neutral">{list.length} records</Badge>} />
        {loading ? (
          <div className="loading-zone">
            <Spinner />
          </div>
        ) : list.length ? (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>DECISION</th>
                  <th>SYMBOL</th>
                  <th>STRATEGY</th>
                  <th>RISK</th>
                  <th>STATUS</th>
                  <th>CREATED</th>
                  <th>ACTION</th>
                </tr>
              </thead>
              <tbody>
                {list.map(t => (
                  <tr key={t.id}>
                    <td className="mono">{t.id}</td>
                    <td>
                      <strong>{t.symbol}</strong> <span className={t.direction === 'BUY' ? 'positive' : 'negative'}>{t.direction}</span>
                    </td>
                    <td>{t.plan.strategy}</td>
                    <td>{t.plan.risk_percent}%</td>
                    <td>
                      <Badge tone={t.status === 'CLOSED' ? 'blue' : 'green'}>{t.status}</Badge>
                    </td>
                    <td>{formatDate(t.created_at)}</td>
                    <td>
                      <button className="text-button" onClick={() => openHistory({ id: t.id })}>
                        Versions
                      </button>
                      {t.recording_origin ? (
                        <span>Research only</span>
                      ) : t.status === 'PLANNED' ? (
                        <>
                          <button className="text-button" onClick={() => setCloseId(t.id)}>
                            Record outcome <ArrowRight size={14} />
                          </button>
                          <button className="text-button" onClick={() => setDeclineId(t.id)}>
                            No trade
                          </button>
                        </>
                      ) : t.outcome ? (
                        `${t.outcome.result_r} R`
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty
            icon={<Target />}
            title="Your trade log is empty"
            body="Start with a structured plan. Your decisions will be versioned and preserved here."
          />
        )}
      </Card>
      {history && (
        <LazyBoundary label="plan history" resetKey={history.id + (history.versions?.[0]?.version ?? 0)}>
          <PlanHistory
            key={history.id + (history.versions?.[0]?.version ?? 0)}
            trade={history}
            onSignal={ref => void openSignal(ref).catch(e => setError(e.message))}
            initialVersion={historyVersion}
            onRevise={editLatest}
            onLesson={version =>
              onLesson(
                { trade_id: history.id, version },
                history.versions?.find(item => item.version === version)?.plan.snapshot_id,
              )
            }
            onClose={() => setHistory(undefined)}
          />
        </LazyBoundary>
      )}
      {declineId && (
        <AccessibleDialog className="modal-dialog" label="Record no-trade decision" onClose={() => setDeclineId('')}>
          <section className="small-modal">
            <div className="modal-top">
              <h2>Record no-trade decision</h2>
              <button className="icon-btn" aria-label="Close no-trade decision" onClick={() => setDeclineId('')}>
                <X />
              </button>
            </div>
            <TextArea label="Reason for passing" value={reason} onChange={setReason} />
            <div className="research-controls">
              <button className="small-tool" onClick={() => setDeclineId('')}>
                Cancel
              </button>
              <button className="btn btn-primary" disabled={busy || reason.trim().length < 5} onClick={() => void decline()}>
                Save no-trade decision
              </button>
            </div>
            {error && <Notice tone="red">{error}</Notice>}
          </section>
        </AccessibleDialog>
      )}
      {closeId && (
        <AccessibleDialog className="modal-dialog" label="Record outcome" onClose={() => setCloseId('')}>
          <div className="small-modal">
            <div className="modal-top">
              <h2>Record outcome</h2>
              <button className="icon-btn" aria-label="Close record outcome" onClick={() => setCloseId('')}>
                <X />
              </button>
            </div>
            <p className="muted">Manual journal result; this is not broker-reconciled execution accounting.</p>
            <TextField label="Realized P&L (USD)" value={outcome.pnl} onChange={v => setOutcome(s => ({ ...s, pnl: v }))} />
            <TextField label="Result in R" value={outcome.r} onChange={v => setOutcome(s => ({ ...s, r: v }))} />
            <TextArea label="Review notes" value={outcome.notes} onChange={v => setOutcome(s => ({ ...s, notes: v }))} />
            <button className="btn btn-primary full" disabled={busy} onClick={() => void finalize()}>
              Save immutable outcome
            </button>
          </div>
        </AccessibleDialog>
      )}
      {formOpen && (
        <AccessibleDialog className="drawer-dialog" label="Trade plan builder" onClose={() => setFormOpen(false)}>
          <div className="drawer">
            <div className="drawer-heading">
              <div>
                <span className="eyebrow">PLAN BUILDER / V1</span>
                <h2>{revision ? `Revise ${revision.id} · from v${revision.version}` : 'New trade hypothesis'}</h2>
                <p>Complete each evidence field to create an auditable plan.</p>
              </div>
              <button className="icon-btn" aria-label="Close trade plan builder" onClick={() => setFormOpen(false)}>
                <X size={20} />
              </button>
            </div>
            <div className="drawer-body">
              <div className="research-controls">
                <label>
                  <Input type="checkbox" checked={guided} onChange={event => setGuided(event.target.checked)} /> Guided planner
                </label>
                {guided &&
                  ['Context and evidence', 'Levels and risk'].map((label, index) => (
                    <button className="small-tool" key={label} aria-pressed={step === index} onClick={() => setStep(index)}>
                      {label}
                    </button>
                  ))}
              </div>
              {plan.knowledge_cutoff_utc && (
                <p>
                  Decision cutoff · <time dateTime={plan.knowledge_cutoff_utc}>{plan.knowledge_cutoff_utc}</time>
                </p>
              )}
              {plan.strategy_reference && <StrategyDraftSource reference={plan.strategy_reference} />}
              <section hidden={guided && step !== 0}>
                <div className="form-subtitle">Market parameters</div>
                <div className="form-grid three">
                  <label className="field">
                    <span>Instrument</span>
                    <Select
                      value={plan.symbol}
                      disabled={Boolean(plan.strategy_reference)}
                      onChange={v => modify('symbol', v as SymbolName)}
                      options={plan.strategy_reference ? [plan.symbol] : ['EURUSD', 'GBPUSD', 'USDJPY', 'XAUUSD']}
                    />
                  </label>
                  <label className="field">
                    <span>Direction</span>
                    <Select
                      value={plan.direction}
                      disabled={Boolean(plan.strategy_reference)}
                      onChange={v => modify('direction', v as 'BUY' | 'SELL')}
                      options={['BUY', 'SELL']}
                    />
                  </label>
                  <label className="field">
                    <span>Timeframe</span>
                    <Select
                      value={plan.timeframe}
                      disabled={Boolean(plan.strategy_reference)}
                      onChange={v => modify('timeframe', v as Timeframe)}
                      options={['M1', 'M3', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1']}
                    />
                  </label>
                </div>
                <div className="form-grid">
                  <TextField label="Strategy / model" value={plan.strategy} onChange={v => modify('strategy', v)} />
                  <label className="field">
                    <span>Session</span>
                    <Select
                      value={plan.session}
                      onChange={v => modify('session', v as Plan['session'])}
                      options={['ASIA', 'LONDON', 'NEW_YORK', 'OTHER']}
                    />
                  </label>
                </div>
                {plan.snapshot_id && (
                  <p>
                    <a
                      href={`/research/api/chart-snapshots/${encodeURIComponent(plan.snapshot_id)}/image`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Open linked chart capture
                    </a>
                    <button className="text-button" onClick={() => modify('snapshot_id', undefined)}>
                      Remove chart capture
                    </button>
                  </p>
                )}
                {plan.snapshot_id && !revision && (
                  <details>
                    <summary>Pass on this setup</summary>
                    <TextArea label="Reason to pass" value={reason} onChange={setReason} />
                    <button
                      className="small-tool"
                      disabled={busy || reason.trim().length < 5}
                      onClick={async () => {
                        setBusy(true);
                        setError('');
                        try {
                          await api.addJournal('CHART', 'No trade · ' + plan.symbol, reason.trim(), plan.signal_reference, {
                            snapshot_id: plan.snapshot_id,
                            tags: ['no-trade'],
                            origin: 'CHART_PASS',
                          });
                          clearDraft();
                          onPassSaved();
                        } catch (e) {
                          setError((e as Error).message);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      Save pass to journal
                    </button>
                    {error && <p role="alert">{error}</p>}
                  </details>
                )}
                {plan.snapshot_id && <SnapshotDetails id={plan.snapshot_id} />}
                {plan.signal_reference && (
                  <p role="status">
                    Linked SMT revision · {plan.signal_reference.status} · {plan.signal_reference.event_key.slice(0, 12)}
                  </p>
                )}
                <div className="form-subtitle">
                  Evidence chain{' '}
                  <button className="text-button" onClick={() => setPlan(p => ({ ...p, ...snippets }))}>
                    Fill example wording (edit before saving)
                  </button>
                </div>
                {(['context', 'observation', 'evidence', 'hypothesis', 'setup', 'trigger', 'invalidation'] as const).map(
                  (key, index) => (
                    <TextArea
                      key={key}
                      label={`${String(index + 1).padStart(2, '0')} · ${key.charAt(0).toUpperCase() + key.slice(1)}`}
                      value={plan[key]}
                      onChange={v => modify(key, v)}
                      placeholder={`Enter ${key} with observed levels, times, or rules`}
                      rows={2}
                    />
                  ),
                )}
                <TextArea label="Management plan" value={plan.management} onChange={v => modify('management', v)} rows={2} />
              </section>
              <section hidden={guided && step !== 1}>
                <div className="form-subtitle">Levels and risk</div>
                <div className="form-grid three">
                  <TextField label="Entry" value={plan.entry} onChange={v => modify('entry', v)} />
                  <TextField label="Stop" value={plan.stop} onChange={v => modify('stop', v)} />
                  <TextField label="Target" value={plan.target} onChange={v => modify('target', v)} />
                </div>
                <div className="form-grid three">
                  <TextField label="Equity USD" value={plan.equity_usd} onChange={v => modify('equity_usd', v)} />
                  <TextField label="Risk % (max 2)" value={plan.risk_percent} onChange={v => modify('risk_percent', v)} />
                  <TextField
                    label="Pip value / lot USD"
                    value={plan.pip_value_per_lot_usd}
                    onChange={v => modify('pip_value_per_lot_usd', v)}
                  />
                </div>
                <Notice>
                  The pip value and proposed lot step are illustrative; verify broker contract specifications before any real order.
                </Notice>
                <PlanAssessment plan={plan} />
                {risk && (
                  <div className="risk-preview">
                    <div>
                      <span>Planned maximum loss</span>
                      <strong>${risk.maximum_planned_loss_usd}</strong>
                    </div>
                    <div>
                      <span>Illustrative size</span>
                      <strong>{risk.illustrative_lots} lots</strong>
                    </div>
                    <div>
                      <span>Reward/risk</span>
                      <strong>1 : {risk.reward_risk}</strong>
                    </div>
                  </div>
                )}
              </section>
              {error && <Notice tone="red">{error}</Notice>}
            </div>
            <div className="drawer-footer">
              <button className="btn btn-outline" disabled={busy} onClick={() => void calculate()}>
                <ShieldCheck size={16} /> Calculate Risk
              </button>
              <button className="btn btn-primary" disabled={busy} onClick={() => void save()}>
                <FileCheck2 size={16} /> {revision ? 'Save revision' : 'Save plan'} <ArrowRight size={16} />
              </button>
            </div>
          </div>
        </AccessibleDialog>
      )}
    </>
  );
}
