import { lazy, useEffect, useState } from 'react';
import {
  ArrowRight,
  ArrowUpRight,
  BarChart3,
  BrainCircuit,
  Database,
  FileText,
  Plus,
  Radio,
  ShieldAlert,
  ShieldCheck,
  Target,
  TrendingUp,
} from 'lucide-react';
import { api } from '../api';
import { Badge, Card, Empty, Metric, Notice, SectionTitle, Spinner } from '../components';
import { SnapshotDetails, useCaptureSelection, type DecisionLocation } from '../SnapshotDetails';
import { useTimestampFormat } from '../timezone';
import type { JournalEntry, Overview } from '../types';
import type { Section } from '../workspaceMenu';
import { LazyBoundary, PageHeading } from './shared';

const Terminal = lazy(() => import('./TerminalChart'));

function ForexOverview({ onReplay }: { onReplay: (location: DecisionLocation) => void }) {
  const [session, setSession] = useState<(DecisionLocation & { cutoff: number }) | null>();
  const [decisions, setDecisions] = useState<JournalEntry[]>();
  const [error, setError] = useState('');
  const format = useTimestampFormat();
  const selection = useCaptureSelection(onReplay);
  useEffect(() => {
    let active = true;
    Promise.all([
      api.get<(DecisionLocation & { cutoff: number }) | null>('/replay/last-checkpoint'),
      ...(['Plan', 'Pass'] as const).map(kind => api.get<{ items: JournalEntry[] }>('/journal/page?limit=3&decision=' + kind)),
    ] as const)
      .then(([saved, ...pages]) => {
        if (active) {
          setSession(saved);
          setDecisions(
            pages
              .flatMap(p => p.items)
              .sort((a, b) => b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id))
              .slice(0, 3),
          );
        }
      })
      .catch(e => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, []);
  return (
    <section className="session-summary">
      <h2>Forex session</h2>
      {session && (
        <p>
          {session.symbol} {session.timeframe} · {format(session.cutoff * 1000)}{' '}
          <button className="text-button" onClick={() => onReplay(session)}>
            Resume last session
          </button>
        </p>
      )}
      {session === null && <p>No saved Forex replay checkpoint.</p>}
      {error && <p role="alert">{error}</p>}
      {decisions?.length === 0 && <p>No recorded decisions yet.</p>}
      {decisions?.map(e => (
        <div key={e.id}>
          {e.title} · {format(e.created_at)} {e.snapshot_id && <SnapshotDetails id={e.snapshot_id} selection={selection} />}
        </div>
      ))}
    </section>
  );
}

export default function Dashboard({
  overview,
  loading,
  error,
  onRetry,
  go,
  onReplay,
}: {
  onReplay: (location: DecisionLocation) => void;
  overview: Overview | null;
  loading: boolean;
  error: string;
  onRetry: () => void;
  go: (s: Section) => void;
}) {
  const formatDate = useTimestampFormat();
  const a = overview?.analytics;
  return (
    <>
      <PageHeading
        title="Overview"
        daily="overview"
        action={
          <button className="btn btn-primary" onClick={() => go('plans')}>
            <Plus size={17} /> Create Trade Plan
          </button>
        }
      />
      {loading && !overview ? (
        <div className="metrics-grid" aria-busy="true" aria-label="Loading workspace overview">
          {[0, 1, 2, 3].map(item => (
            <div key={item} className="metric card">
              <div className="skeleton-grid">
                <div className="skeleton-line" style={{ width: '55%' }} />
                <div className="skeleton-line" style={{ width: '40%', height: 28 }} />
                <div className="skeleton-line" style={{ width: '75%' }} />
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="metrics-grid">
          <Metric
            title="Total trade plans"
            value={String(a?.trades ?? '—')}
            change="Immutable version history"
            icon={<FileText size={18} />}
          />
          <Metric
            title="Active plans"
            value={String(a?.active_plans ?? '—')}
            change="Awaiting decision or review"
            icon={<Target size={18} />}
          />
          <Metric
            title="Journal outcomes"
            value={String(a?.closed ?? '—')}
            change="Manually recorded outcomes"
            icon={<BarChart3 size={18} />}
          />
          <Metric
            title="Historical expectancy"
            value={a?.expectancy_r == null ? '—' : `${a.expectancy_r > 0 ? '+' : ''}${a.expectancy_r} R`}
            change={a?.closed ? `${a.closed} recorded outcomes` : 'Requires actual closed trades'}
            icon={<TrendingUp size={18} />}
          />
        </div>
      )}
      <ForexOverview onReplay={onReplay} />
      {error && !overview && (
        <Notice tone="red">
          Overview metrics unavailable until the local API responds.{' '}
          <button type="button" className="text-button" onClick={onRetry}>
            Retry connection
          </button>
        </Notice>
      )}
      <div className="dashboard-main">
        <div className="main-chart-column">
          <SectionTitle
            title="Market overview"
            action={
              <button className="text-button" onClick={() => go('terminal')}>
                Full terminal <ArrowUpRight size={15} />
              </button>
            }
          />
          <LazyBoundary label="market chart">
            <Terminal />
          </LazyBoundary>
        </div>
        <div className="right-column">
          <SectionTitle title="System readiness" />
          <Card className="readiness-card">
            <div className="readiness-item">
              <span className="status-icon">
                <Radio size={17} />
              </span>
              <div>
                <strong>MT5 terminal</strong>
                <small>{overview?.mt5.connected ? 'Connected to broker' : 'Connection required'}</small>
              </div>
              <Badge tone={overview?.mt5.connected ? 'green' : 'amber'}>{overview?.mt5.connected ? 'ONLINE' : 'OFFLINE'}</Badge>
            </div>
            <div className="readiness-item">
              <span className="status-icon">
                <Database size={17} />
              </span>
              <div>
                <strong>Verified datasets</strong>
                <small>Imported market data</small>
              </div>
              <strong className="mono">{overview?.datasets.length ?? 0}</strong>
            </div>
            <div className="readiness-item">
              <span className="status-icon">
                <ShieldCheck size={17} />
              </span>
              <div>
                <strong>Order execution</strong>
                <small>Read-only environment</small>
              </div>
              <Badge tone="green">LOCKED</Badge>
            </div>
            <div className="readiness-item">
              <span className="status-icon">
                <BrainCircuit size={17} />
              </span>
              <div>
                <strong>AI integration</strong>
                <small>Offline export / import</small>
              </div>
              <Badge tone="blue">MANUAL</Badge>
            </div>
          </Card>
          <Card className="quick-card">
            <h3>Trade planning</h3>
            <p>Document a setup and calculate its risk.</p>
            <button className="btn btn-secondary full" onClick={() => go('plans')}>
              Launch Trade Planner <ArrowRight size={16} />
            </button>
          </Card>
        </div>
      </div>
      <div className="bottom-dashboard">
        <Card>
          <SectionTitle
            eyebrow="WORKFLOW"
            title="Recent trade plans"
            action={
              <button className="text-button" onClick={() => go('plans')}>
                View all <ArrowRight size={15} />
              </button>
            }
          />
          {loading && !overview ? (
            <div className="loading-zone" role="status">
              <Spinner />
              <span>Loading recent trade plans…</span>
            </div>
          ) : overview?.recent_trades.length ? (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>PAIR</th>
                    <th>BIAS</th>
                    <th>STATUS</th>
                    <th>CREATED</th>
                  </tr>
                </thead>
                <tbody>
                  {overview.recent_trades.map(t => (
                    <tr key={t.id}>
                      <td className="mono">{t.id}</td>
                      <td>
                        <strong>{t.symbol}</strong>
                      </td>
                      <td>
                        <Badge tone={t.direction === 'BUY' ? 'green' : 'red'}>{t.direction}</Badge>
                      </td>
                      <td>{t.status}</td>
                      <td>{formatDate(t.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty
              icon={<FileText />}
              title="No plans recorded yet"
              body="Create your first trading hypothesis to populate this timeline."
            />
          )}
        </Card>
        <Card>
          <SectionTitle eyebrow="DISCIPLINE" title="Learning checkpoint" />
          <div className="checkpoint">
            <div className="check-progress">
              <div className="check-progress-inner">{overview?.journal_count ?? 0}</div>
            </div>
            <div>
              <strong>Master journal entries</strong>
              <p>Each question, review, and corrected mistake becomes part of your cumulative history.</p>
            </div>
          </div>
          <button className="btn btn-outline full" onClick={() => go('journal')}>
            Open Learning Journal <ArrowRight size={16} />
          </button>
        </Card>
      </div>
      <div className="demo-strip">
        <ShieldAlert size={17} />
        <span>Research-only workspace. Demo candles are synthetic; no profitability or live execution is implied.</span>
      </div>
    </>
  );
}
