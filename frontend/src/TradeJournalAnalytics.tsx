import { useEffect, useMemo, useState } from 'react';
import {
  BarChart3,
  Download,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  Target,
  TrendingUp,
} from 'lucide-react';
import { api } from './api';
import { Badge, Notice, Spinner } from './components';
import { type DecisionLocation, ReopenCapture, useCaptureSelection } from './SnapshotDetails';
import {
  DataTable,
  EquityCurve,
  KpiCard,
  StatusPill,
  TimeframeChips,
} from './ObsidianComponents';
import type { Plan, SymbolName, Timeframe, Trade } from './types';

interface TradeJournalAnalyticsProps {
  dataRevision: number;
  onPlan?: (seed?: Partial<Plan>) => void;
  onOpenChart?: (location: { symbol: SymbolName; timeframe: Timeframe }) => void;
  onReturnToDecision?: (location: DecisionLocation) => void;
}

type PeriodFilter = 'MTD' | 'QTD' | 'YTD' | 'All';

function parseNum(v: string | number | null | undefined): number {
  if (typeof v === 'number') return Number.isFinite(v) ? v : 0;
  if (!v) return 0;
  const n = Number(v);
  return Number.isFinite(n) ? n : 0;
}

export default function TradeJournalAnalytics({
  dataRevision,
  onPlan,
  onOpenChart,
  onReturnToDecision,
}: TradeJournalAnalyticsProps) {
  const replaySelection = useCaptureSelection(onReturnToDecision, true);
  const [period, setPeriod] = useState<PeriodFilter>('All');
  const [sessionFilter, setSessionFilter] = useState('ALL');
  const [pairFilter, setPairFilter] = useState('ALL');
  const [outcomeFilter, setOutcomeFilter] = useState('ALL');
  const [searchQuery, setSearchQuery] = useState('');

  const [trades, setTrades] = useState<Trade[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [revision, setRevision] = useState(0);
  const loadData = () => setRevision(value => value + 1);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    async function load() {
      const items: Trade[] = [];
      let cursor: string | undefined;
      try {
        do {
          const page = await api.tradeJournalPage(cursor);
          if (!active) return;
          items.push(...page.items);
          cursor = page.next_cursor ?? undefined;
        } while (cursor);
        setTrades(items);
      } catch (error) {
        if (active) {
          setTrades([]);
          setError((error as Error).message);
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    void load();
    return () => {active = false;};
  }, [revision, dataRevision]);

  const periodTrades = useMemo(() => {
    if (period === 'All') return trades;
    const now = new Date();
    const month = now.getUTCMonth();
    const firstMonth = period === 'MTD' ? month : period === 'QTD' ? month - month % 3 : 0;
    const start = Date.UTC(now.getUTCFullYear(), firstMonth, 1);
    return trades.filter(trade => {
      const timestamp = Date.parse(trade.outcome?.recorded_at ?? trade.created_at);
      return timestamp >= start && timestamp <= now.getTime();
    });
  }, [trades, period]);

  const metrics = useMemo(() => {
    const closed = periodTrades.filter((t) => t.outcome);
    let netPnl = 0;
    let grossWin = 0;
    let grossLoss = 0;
    let wins = 0;
    let losses = 0;
    let totalR = 0;

    // Build equity curve & max drawdown
    let running = 0;
    let peak = 0;
    let maxDd = 0;
    const equityPoints: number[] = [0];

    const outcomeTime = (trade: Trade) => trade.outcome?.recorded_at ?? trade.created_at;
    const chronological = [...closed].sort((a, b) => outcomeTime(a).localeCompare(outcomeTime(b)));
    const equityLabels = chronological.length
      ? [outcomeTime(chronological[0]).slice(0, 10), outcomeTime(chronological.at(-1)!).slice(0, 10)]
      : [];
    for (const t of chronological) {
      const pnl = parseNum(t.outcome?.pnl_usd);
      const r = parseNum(t.outcome?.result_r);
      netPnl += pnl;
      totalR += r;
      if (r > 0) wins++;
      if (r < 0) losses++;
      if (pnl > 0) {
        grossWin += pnl;
      } else if (pnl < 0) {
        grossLoss += Math.abs(pnl);
      }
      running += pnl;
      equityPoints.push(running);
      if (running > peak) peak = running;
      const dd = peak - running;
      if (dd > maxDd) maxDd = dd;
    }

    const winRate = closed.length ? (wins / closed.length) * 100 : null;
    const profitFactor = grossLoss > 0 ? grossWin / grossLoss : null;
    const avgR = closed.length ? totalR / closed.length : null;

    return {
      closedCount: closed.length,
      wins,
      losses,
      netPnl,
      grossWin,
      grossLoss,
      winRate,
      profitFactor,
      avgR,
      maxDd,
      equityLabels,
      recentOutcomes: chronological.slice(-20),
      equityPoints: chronological.length ? equityPoints : [],
    };
  }, [periodTrades]);

  const strategyBreakdown = useMemo(() => {
    const map = new Map<string, { count: number; closed: number; wins: number; pnl: number }>();
    for (const t of periodTrades) {
      const key = t.plan.strategy || 'Unspecified';
      const entry = map.get(key) ?? { count: 0, closed: 0, wins: 0, pnl: 0 };
      entry.count++;
      if (t.outcome) {
        const pnl = parseNum(t.outcome.pnl_usd);
        entry.pnl += pnl;
        entry.closed++;
        if (parseNum(t.outcome.result_r) > 0) entry.wins++;
      }
      map.set(key, entry);
    }
    return [...map.entries()].map(([name, stats]) => ({
      name,
      ...stats,
      winRate: stats.closed ? Math.round((stats.wins / stats.closed) * 100) : null,
    }));
  }, [periodTrades]);

  const filteredTrades = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return periodTrades.filter((t) => {
      if (sessionFilter !== 'ALL' && t.plan.session !== sessionFilter) return false;
      if (pairFilter !== 'ALL' && t.symbol !== pairFilter) return false;
      if (outcomeFilter === 'WINS' && (!t.outcome || parseNum(t.outcome.result_r) <= 0)) return false;
      if (outcomeFilter === 'LOSSES' && (!t.outcome || parseNum(t.outcome.result_r) >= 0)) return false;
      if (outcomeFilter === 'PLANNED' && t.status !== 'PLANNED') return false;
      if (
        q &&
        !`${t.id} ${t.symbol} ${t.plan.strategy} ${t.plan.setup} ${t.plan.hypothesis}`
          .toLowerCase()
          .includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [periodTrades, sessionFilter, pairFilter, outcomeFilter, searchQuery]);

  const tableRows = useMemo(
    () =>
      filteredTrades.map((t) => {
        const pnl = t.outcome ? parseNum(t.outcome.pnl_usd) : null;
        const r = t.outcome ? parseNum(t.outcome.result_r) : null;
        return {
          date: (t.outcome?.recorded_at ?? t.created_at).replace('T', ' ').slice(0, 16),
          instrument: <strong>{t.symbol}</strong>,
          side: <Badge tone={t.direction === 'BUY' ? 'green' : 'red'}>{t.direction}</Badge>,
          session: t.plan.session,
          strategy: t.plan.strategy,
          result:
            pnl !== null && r !== null ? (
              <span className={pnl >= 0 ? 'positive' : 'negative'}>
                {pnl >= 0 ? '+' : '-'}${Math.abs(pnl).toFixed(2)} ({r >= 0 ? '+' : ''}
                {r.toFixed(2)}R)
              </span>
            ) : (
              <Badge tone="neutral">{t.status}</Badge>
            ),
          notes: (
            <span style={{ color: 'var(--tf-text-secondary)', fontSize: 12 }}>
              {t.plan.setup || t.plan.hypothesis || '—'}
            </span>
          ),
          chart: (
            <div key={t.id}>
              {t.chart_action === 'REPLAY' && t.plan.snapshot_id && onReturnToDecision && (
                <ReopenCapture id={t.plan.snapshot_id} selection={replaySelection} label="Return to decision candle" />
              )}
              {onOpenChart && (
                <button type="button" className="text-button"
                  onClick={() => onOpenChart({ symbol: t.symbol, timeframe: t.plan.timeframe })}>
                  Open instrument chart
                </button>
              )}
            </div>
          ),
        };
      }),
    [filteredTrades, onOpenChart, onReturnToDecision, replaySelection]
  );

  function exportCsv() {
    const header = ['ID', 'CreatedAt', 'OutcomeRecordedAt', 'Symbol', 'Direction', 'Session', 'Strategy', 'Status', 'PnL_USD', 'Result_R'];
    const lines = filteredTrades.map((t) => [
      t.id,
      t.created_at,
      t.outcome?.recorded_at ?? '',
      t.symbol,
      t.direction,
      t.plan.session,
      `"${(t.plan.strategy || '').replace(/"/g, '""')}"`,
      t.status,
      t.outcome?.pnl_usd ?? '',
      t.outcome?.result_r ?? '',
    ]);
    const csv = [header, ...lines].map((row) => row.join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `trade-journal-${period.toLowerCase()}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="obsidian-page obsidian-journal-page">
      {/* Sub-header & Action Bar */}
      <div className="obsidian-header-strip">
        <div className="obsidian-header-title-group">
          <div className="obsidian-header-badges">
            <StatusPill label="Recorded decisions" tone="green" />
            <span className="mono muted">{loading || error ? '—' : periodTrades.length} decisions · UTC</span>
          </div>
          <h1>Trade Journal &amp; Analytics</h1>
        </div>
        <div className="obsidian-header-actions">
          <TimeframeChips
            options={['MTD', 'QTD', 'YTD', 'All']}
            active={period}
            onChange={(p) => setPeriod(p as PeriodFilter)}
            ariaLabel="Analytics time period"
          />
          <button
            type="button"
            className="small-tool"
            onClick={() => void loadData()}
            aria-label="Refresh journal analytics"
          >
            <RefreshCw size={14} />
          </button>
          <button type="button" className="small-tool" disabled={loading || !filteredTrades.length} onClick={exportCsv}>
            <Download size={14} />
            <span>Export CSV</span>
          </button>
          {onPlan && (
            <button type="button" className="btn btn-primary" onClick={() => onPlan()}>
              <Plus size={16} />
              <span>Record Decision</span>
            </button>
          )}
        </div>
      </div>

      {error && (
        <Notice tone="red">
          {error}{' '}
          <button type="button" className="text-button" onClick={() => void loadData()}>
            Retry
          </button>
        </Notice>
      )}

      {/* KPI Strip */}
      <div className="obsidian-kpi-grid">
        <KpiCard
          label={`Net P&L (${period})`}
          value={metrics.closedCount ? `${metrics.netPnl >= 0 ? '+' : '-'}$${Math.abs(metrics.netPnl).toFixed(2)}` : '—'}
          changeTone={!metrics.closedCount ? 'neutral' : metrics.netPnl >= 0 ? 'bull' : 'bear'}
          detail={`${metrics.closedCount} closed outcomes`}
          icon={<TrendingUp size={16} />}
        />
        <KpiCard
          label="Win Rate"
          value={metrics.winRate !== null ? `${metrics.winRate.toFixed(1)}%` : '—'}
          change={metrics.closedCount ? `${metrics.wins}W / ${metrics.losses}L` : undefined}
          changeTone={
            metrics.winRate !== null && metrics.winRate >= 50 ? 'bull' : 'neutral'
          }
          detail="Manually recorded outcomes"
          icon={<Target size={16} />}
        />
        <KpiCard
          label="Profit Factor"
          value={metrics.profitFactor?.toFixed(2) ?? '—'}
          detail={metrics.closedCount ? `Gross +$${metrics.grossWin.toFixed(0)} / -$${metrics.grossLoss.toFixed(0)}` : undefined}
          icon={<BarChart3 size={16} />}
        />
        <KpiCard
          label="Avg Realized R"
          value={
            metrics.avgR !== null
              ? `${metrics.avgR >= 0 ? '+' : ''}${metrics.avgR.toFixed(2)}R`
              : '—'
          }
          changeTone={metrics.avgR == null ? 'neutral' : metrics.avgR >= 0 ? 'bull' : 'bear'}
          detail="Per closed trade"
          icon={<TrendingUp size={16} />}
        />
        <KpiCard
          label="Max Drawdown"
          value={metrics.closedCount ? `$${metrics.maxDd.toFixed(2)}` : '—'}
          changeTone={metrics.maxDd > 0 ? 'bear' : 'neutral'}
          detail="Peak-to-trough realized"
          icon={<ShieldAlert size={16} />}
        />
      </div>

      {/* Equity Curve + Strategy Breakdown */}
      <div className="obsidian-split-12">
        <div className="obsidian-col-8">
          <div className="obsidian-panel">
            <div className="obsidian-panel-head">
              <div className="obsidian-panel-title">
                <TrendingUp size={16} />
                <span>Cumulative Realized P&amp;L</span>
              </div>
              <span className="mono muted">
                {metrics.closedCount} closed trades
              </span>
            </div>
            {loading ? (
              <div className="obsidian-table-state" role="status">
                <Spinner />
                <span>Calculating equity curve…</span>
              </div>
            ) : (
              <EquityCurve data={metrics.equityPoints} height={260} labels={metrics.equityLabels} />
            )}

            {metrics.closedCount > 0 && (
              <div className="obsidian-panel-head" style={{ borderBottom: 'none', paddingBottom: 0 }}>
                <span className="obsidian-kpi-label">Recent Outcome Momentum</span>
                <div className="obsidian-heatmap-strip">
                  {metrics.recentOutcomes
                    .map((t) => {
                      const pnl = parseNum(t.outcome?.pnl_usd);
                      return (
                        <div
                          key={t.id}
                          className={`obsidian-heatmap-cell ${pnl > 0 ? 'bull' : pnl < 0 ? 'bear' : 'flat'}`}
                          title={`${t.symbol}: ${pnl >= 0 ? '+' : ''}$${pnl.toFixed(2)}`}
                        />
                      );
                    })}
                </div>
              </div>
            )}
          </div>
        </div>

        <div className="obsidian-col-4">
          <div className="obsidian-panel">
            <div className="obsidian-panel-head">
              <div className="obsidian-panel-title">
                <BarChart3 size={16} />
                <span>Setup Performance</span>
              </div>
              <Badge tone="neutral">{periodTrades.length} plans</Badge>
            </div>
            {metrics.winRate != null && <div className="obsidian-outcome-summary">
              <div className="obsidian-outcome-ring" style={{background: `conic-gradient(var(--tf-accent) ${metrics.winRate}%, var(--tf-bg-surface-highest) 0)`}}>
                <span><strong>{metrics.closedCount}</strong><small>closed</small></span>
              </div>
              <div><strong>{metrics.winRate.toFixed(1)}% win rate</strong><p>{metrics.wins} wins · {metrics.losses} losses</p></div>
            </div>}
            {strategyBreakdown.length === 0 ? (
              <p style={{ fontSize: 13, color: 'var(--tf-text-muted)' }}>
                No trade plans recorded in this period.
              </p>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                {strategyBreakdown.slice(0, 5).map((item) => (
                  <div key={item.name} className="obsidian-mini-chart-card">
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                      <strong>{item.name}</strong>
                      <span className="mono" style={{ color: 'var(--tf-accent)' }}>
                        {item.winRate == null ? '—' : `${item.winRate}% (${item.wins}/${item.closed})`}
                      </span>
                    </div>
                    <div className="obsidian-progress-track">
                      <div
                        className="obsidian-progress-fill tone-bull"
                        style={{ width: `${item.winRate ?? 0}%` }}
                      />
                    </div>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--tf-text-muted)' }}>
                      <span>{item.count} plans</span>
                      <span className={item.pnl >= 0 ? 'positive' : 'negative'}>
                        {item.pnl >= 0 ? '+' : ''}${item.pnl.toFixed(2)}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Decision Logs Table */}
      <div className="obsidian-panel">
        <div className="obsidian-panel-head">
          <div className="obsidian-panel-title">
            <Target size={16} />
            <span>Decision Logs</span>
          </div>
          <div className="obsidian-header-actions">
            <select
              aria-label="Filter by session"
              value={sessionFilter}
              onChange={(e) => setSessionFilter(e.target.value)}
              style={{
                background: 'var(--tf-bg-input)',
                border: '1px solid var(--tf-border-panel)',
                borderRadius: 'var(--tf-radius-sm)',
                padding: '6px 10px',
                fontSize: 12,
              }}
            >
              <option value="ALL">All Sessions</option>
              <option value="LONDON">London</option>
              <option value="NEW_YORK">New York</option>
              <option value="ASIA">Asia</option>
              <option value="OTHER">Other</option>
            </select>
            <select
              aria-label="Filter by instrument"
              value={pairFilter}
              onChange={(e) => setPairFilter(e.target.value)}
              style={{
                background: 'var(--tf-bg-input)',
                border: '1px solid var(--tf-border-panel)',
                borderRadius: 'var(--tf-radius-sm)',
                padding: '6px 10px',
                fontSize: 12,
              }}
            >
              <option value="ALL">All Pairs</option>
              <option value="EURUSD">EURUSD</option>
              <option value="GBPUSD">GBPUSD</option>
              <option value="USDJPY">USDJPY</option>
              <option value="XAUUSD">XAUUSD</option>
            </select>
            <select
              aria-label="Filter by outcome"
              value={outcomeFilter}
              onChange={(e) => setOutcomeFilter(e.target.value)}
              style={{
                background: 'var(--tf-bg-input)',
                border: '1px solid var(--tf-border-panel)',
                borderRadius: 'var(--tf-radius-sm)',
                padding: '6px 10px',
                fontSize: 12,
              }}
            >
              <option value="ALL">All Outcomes</option>
              <option value="WINS">Wins (&gt; 0R)</option>
              <option value="LOSSES">Losses (&lt; 0R)</option>
              <option value="PLANNED">Planned / Open</option>
            </select>
            <div className="obsidian-search-box">
              <Search size={14} aria-hidden="true" />
              <input
                type="search"
                aria-label="Search decision logs"
                placeholder="Search strategy, notes..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
          </div>
        </div>

        <DataTable
          columns={[
            { key: 'date', label: 'Decision / outcome (UTC)', mono: true },
            { key: 'instrument', label: 'Instrument' },
            { key: 'side', label: 'Side', align: 'center' },
            { key: 'session', label: 'Session', mono: true },
            { key: 'strategy', label: 'Strategy' },
            { key: 'result', label: 'Result', mono: true },
            { key: 'notes', label: 'Hypothesis / Setup' },
            { key: 'chart', label: 'Chart' },
          ]}
          rows={tableRows}
          loading={loading}
          emptyTitle="No matching trade decisions"
          emptyBody="Record a trade plan or adjust your session/outcome filters."
          ariaLabel="Trade decision logs"
        />
      </div>
    </div>
  );
}
