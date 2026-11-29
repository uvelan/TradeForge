import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  CheckSquare,
  Download,
  FileCheck2,
  Layers,
  Plus,
  RefreshCw,
  ShieldCheck,
  Square,
  TrendingDown,
  TrendingUp,
  Zap,
} from 'lucide-react';
import { api } from './api';
import { Badge, Empty, Notice, Spinner } from './components';
import {
  ConfluenceGauge,
  DataTable,
  KpiCard,
  StatusPill,
  TimeframeChips,
} from './ObsidianComponents';
import type { SignalRecord } from './SignalExplorer';
import type { Candle, ChartSource, Overview, Plan, SymbolName, Timeframe } from './types';

interface EvidenceSmtMatrixProps {
  onRecordDecision?: (seed?: Partial<Plan>) => void;
  onOpenChart?: (location: { symbol: SymbolName; timeframe: Timeframe }) => void;
  onOpenSignal?: (ref: { event_key: string; status: SignalRecord['status'] }) => void;
}

interface ChecklistItem {
  id: string;
  label: string;
  tag: string;
  description: string;
  checked: boolean;
}

function getActiveKillZone(now: Date): {
  name: string;
  window: string;
  elapsed: string;
  active: boolean;
} {
  const utcMins = now.getUTCHours() * 60 + now.getUTCMinutes();
  if (utcMins >= 0 && utcMins < 300) {
    const e = utcMins;
    return {
      name: 'Asian Range',
      window: '00:00 – 05:00 UTC',
      elapsed: `+${Math.floor(e / 60)}h ${String(e % 60).padStart(2, '0')}m`,
      active: true,
    };
  }
  if (utcMins >= 480 && utcMins < 630) {
    const e = utcMins - 480;
    return {
      name: 'London Open',
      window: '08:00 – 10:30 UTC',
      elapsed: `+${Math.floor(e / 60)}h ${String(e % 60).padStart(2, '0')}m`,
      active: true,
    };
  }
  if (utcMins >= 780 && utcMins < 960) {
    const e = utcMins - 780;
    return {
      name: 'NY AM KillZone',
      window: '13:00 – 16:00 UTC',
      elapsed: `+${Math.floor(e / 60)}h ${String(e % 60).padStart(2, '0')}m`,
      active: true,
    };
  }
  return {
    name: 'Inter-Session',
    window: 'Off KillZone',
    elapsed: `${String(now.getUTCHours()).padStart(2, '0')}:${String(now.getUTCMinutes()).padStart(2, '0')} UTC`,
    active: false,
  };
}

function pearsonCorrelation(a: number[], b: number[]): number | null {
  const n = Math.min(a.length, b.length);
  if (n < 5) return null;
  const xs = a.slice(-n);
  const ys = b.slice(-n);
  const meanX = xs.reduce((s, v) => s + v, 0) / n;
  const meanY = ys.reduce((s, v) => s + v, 0) / n;
  let num = 0;
  let denX = 0;
  let denY = 0;
  for (let i = 0; i < n; i++) {
    const dx = xs[i] - meanX;
    const dy = ys[i] - meanY;
    num += dx * dy;
    denX += dx * dx;
    denY += dy * dy;
  }
  const denom = Math.sqrt(denX * denY);
  return denom === 0 ? 0 : num / denom;
}

function MiniCandlesSvg({
  candles,
  accentColor,
}: {
  candles: Candle[];
  accentColor: string;
}) {
  const slice = candles.slice(-18);
  if (slice.length < 2) {
    return (
      <div className="obsidian-mini-chart-card" style={{ minHeight: 140, justifyContent: 'center', alignItems: 'center' }}>
        <span className="mono muted">No candle data</span>
      </div>
    );
  }
  const highs = slice.map((c) => c.high);
  const lows = slice.map((c) => c.low);
  const max = Math.max(...highs);
  const min = Math.min(...lows);
  const span = max - min || 1;
  const w = 240;
  const h = 130;
  const step = w / slice.length;
  const toY = (price: number) => h - 10 - ((price - min) / span) * (h - 20);

  return (
    <svg viewBox={`0 0 ${w} ${h}`} style={{ width: '100%', height: 140 }} preserveAspectRatio="none" aria-hidden="true">
      <line x1="0" x2={w} y1={35} y2={35} stroke="var(--tf-border-micro)" strokeDasharray="2 2" />
      <line x1="0" x2={w} y1={65} y2={65} stroke="var(--tf-border-micro)" strokeDasharray="2 2" />
      <line x1="0" x2={w} y1={95} y2={95} stroke="var(--tf-border-micro)" strokeDasharray="2 2" />
      {slice.map((bar, idx) => {
        const cx = idx * step + step / 2;
        const bull = bar.close >= bar.open;
        const color = bull ? accentColor : '#f87171';
        const yHigh = toY(bar.high);
        const yLow = toY(bar.low);
        const yOpen = toY(bar.open);
        const yClose = toY(bar.close);
        const bodyTop = Math.min(yOpen, yClose);
        const bodyH = Math.max(2, Math.abs(yClose - yOpen));
        return (
          <g key={bar.time}>
            <line x1={cx} x2={cx} y1={yHigh} y2={yLow} stroke={color} strokeWidth="1.2" />
            <rect x={cx - 3} y={bodyTop} width="6" height={bodyH} fill={color} rx="0.5" />
          </g>
        );
      })}
    </svg>
  );
}

export default function EvidenceSmtMatrix({
  onRecordDecision,
  onOpenChart,
  onOpenSignal,
}: EvidenceSmtMatrixProps) {
  const [timeframe, setTimeframe] = useState<Timeframe>('M5');
  const [source, setSource] = useState<ChartSource>('MT5');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [overview, setOverview] = useState<Overview | null>(null);
  const [indicators, setIndicators] = useState<{ id: string; label: string }[]>([]);
  const [signals, setSignals] = useState<SignalRecord[]>([]);
  const [eurCandles, setEurCandles] = useState<Candle[]>([]);
  const [gbpCandles, setGbpCandles] = useState<Candle[]>([]);
  const [usdjpyCandles, setUsdjpyCandles] = useState<Candle[]>([]);

  const [checklist, setChecklist] = useState<ChecklistItem[]>([
    {
      id: 'htf-bias',
      label: 'HTF Bias Aligned',
      tag: 'Daily / H4',
      description: 'Higher-timeframe order block or structure direction verified.',
      checked: true,
    },
    {
      id: 'smt-div',
      label: 'SMT Divergence Confirmed',
      tag: 'EUR / GBP',
      description: 'Correlated pair divergence detected on closed candles.',
      checked: true,
    },
    {
      id: 'kill-zone',
      label: 'Kill Zone Timing Validated',
      tag: 'Session',
      description: 'Displacement initiated inside London or NY AM Kill Zone.',
      checked: true,
    },
    {
      id: 'liq-sweep',
      label: 'Liquidity Sweep Completed',
      tag: 'SSL / BSL',
      description: 'Prior session extreme swept before displacement.',
      checked: true,
    },
    {
      id: 'mss',
      label: 'Market Structure Shift (MSS)',
      tag: 'Pending',
      description: 'Body candle close beyond intermediate swing point.',
      checked: false,
    },
  ]);

  const loadMatrix = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [ovRes, indRes, sigRes] = await Promise.allSettled([
        api.overview(),
        api.get<{ id: string; label: string }[]>('/indicators'),
        api.get<{ items: SignalRecord[]; total: number }>('/indicators/signals?limit=25'),
      ]);

      if (ovRes.status === 'fulfilled') setOverview(ovRes.value);
      if (indRes.status === 'fulfilled') setIndicators(indRes.value);
      if (sigRes.status === 'fulfilled') setSignals(sigRes.value.items ?? []);

      // Try primary source, fallback to DEMO if MT5 unavailable
      let activeSource: ChartSource = source;
      let eurRes = await api.candles('EURUSD', timeframe, activeSource, 60).catch(() => null);
      if (!eurRes && activeSource === 'MT5') {
        activeSource = 'DEMO';
        eurRes = await api.candles('EURUSD', timeframe, 'DEMO', 60).catch(() => null);
        if (eurRes) setSource('DEMO');
      }
      const [gbpRes, jpyRes] = await Promise.all([
        api.candles('GBPUSD', timeframe, activeSource, 60).catch(() => null),
        api.candles('USDJPY', timeframe, activeSource, 60).catch(() => null),
      ]);

      setEurCandles(eurRes?.candles ?? []);
      setGbpCandles(gbpRes?.candles ?? []);
      setUsdjpyCandles(jpyRes?.candles ?? []);

      if (
        ovRes.status === 'rejected' &&
        indRes.status === 'rejected' &&
        !eurRes
      ) {
        setError('Unable to reach local TradeForge API. Start the API server to inspect live SMT evidence.');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load SMT matrix');
    } finally {
      setLoading(false);
    }
  }, [timeframe, source]);

  useEffect(() => {
    void loadMatrix();
  }, [loadMatrix]);

  const killZone = useMemo(() => getActiveKillZone(new Date()), []);

  const checkedCount = checklist.filter((c) => c.checked).length;
  const confluenceScore = Math.round((checkedCount / checklist.length) * 100);

  const eurGbpCorr = useMemo(
    () =>
      pearsonCorrelation(
        eurCandles.map((c) => c.close),
        gbpCandles.map((c) => c.close)
      ),
    [eurCandles, gbpCandles]
  );

  const eurJpyCorr = useMemo(
    () =>
      pearsonCorrelation(
        eurCandles.map((c) => c.close),
        usdjpyCandles.map((c) => c.close)
      ),
    [eurCandles, usdjpyCandles]
  );

  const eurChange = useMemo(() => {
    const first = eurCandles[0];
    const last = eurCandles.at(-1);
    return first && last ? ((last.close - first.open) / first.open) * 100 : 0;
  }, [eurCandles]);

  const gbpChange = useMemo(() => {
    const first = gbpCandles[0];
    const last = gbpCandles.at(-1);
    return first && last ? ((last.close - first.open) / first.open) * 100 : 0;
  }, [gbpCandles]);

  const jpyChange = useMemo(() => {
    const first = usdjpyCandles[0];
    const last = usdjpyCandles.at(-1);
    return first && last ? ((last.close - first.open) / first.open) * 100 : 0;
  }, [usdjpyCandles]);

  const filteredSignals = useMemo(
    () => signals.filter((s) => !timeframe || s.provenance.timeframe === timeframe),
    [signals, timeframe]
  );

  const displaySignals = filteredSignals.length ? filteredSignals : signals;

  const pairMatrixRows = useMemo(() => {
    const rows: Record<string, React.ReactNode>[] = [
      {
        pairA: <strong>EURUSD</strong>,
        pairB: <strong>GBPUSD</strong>,
        corr: eurGbpCorr !== null ? `${(eurGbpCorr * 100).toFixed(1)}%` : '—',
        divergence:
          eurChange * gbpChange < 0 ? (
            <StatusPill label="Diverging" tone="green" pulse />
          ) : (
            <StatusPill label="Aligned" tone="neutral" />
          ),
        deltaA: (
          <span className={eurChange >= 0 ? 'positive' : 'negative'}>
            {eurChange >= 0 ? '+' : ''}
            {eurChange.toFixed(2)}%
          </span>
        ),
        deltaB: (
          <span className={gbpChange >= 0 ? 'positive' : 'negative'}>
            {gbpChange >= 0 ? '+' : ''}
            {gbpChange.toFixed(2)}%
          </span>
        ),
      },
      {
        pairA: <strong>EURUSD</strong>,
        pairB: <strong>USDJPY</strong>,
        corr: eurJpyCorr !== null ? `${(eurJpyCorr * 100).toFixed(1)}%` : '—',
        divergence:
          eurChange * jpyChange > 0 ? (
            <StatusPill label="Inverse Break" tone="amber" />
          ) : (
            <StatusPill label="Inverse Normal" tone="blue" />
          ),
        deltaA: (
          <span className={eurChange >= 0 ? 'positive' : 'negative'}>
            {eurChange >= 0 ? '+' : ''}
            {eurChange.toFixed(2)}%
          </span>
        ),
        deltaB: (
          <span className={jpyChange >= 0 ? 'positive' : 'negative'}>
            {jpyChange >= 0 ? '+' : ''}
            {jpyChange.toFixed(2)}%
          </span>
        ),
      },
    ];
    return rows;
  }, [eurGbpCorr, eurJpyCorr, eurChange, gbpChange, jpyChange]);

  const signalRows = useMemo(
    () =>
      displaySignals.slice(0, 12).map((sig) => ({
        pair: (
          <strong>
            {sig.provenance.primary.symbol} / {sig.provenance.comparison.symbol}
          </strong>
        ),
        tf: sig.provenance.timeframe,
        direction: (
          <Badge tone={sig.direction === 'bullish' ? 'green' : 'red'}>
            {sig.direction.toUpperCase()}
          </Badge>
        ),
        status: (
          <Badge
            tone={
              sig.status === 'SMT_CONFIRMED'
                ? 'green'
                : sig.status === 'SMT_INVALIDATED'
                  ? 'red'
                  : 'amber'
            }
          >
            {sig.status.replace('SMT_', '')}
          </Badge>
        ),
        leader: sig.leader,
        time: sig.confirmed_at
          ? new Date(sig.confirmed_at * 1000).toISOString().slice(11, 16) + ' UTC'
          : 'Pending',
      })),
    [displaySignals]
  );

  function exportCsv() {
    const header = ['EventKey', 'Primary', 'Comparison', 'Timeframe', 'Direction', 'Status', 'Leader'];
    const lines = displaySignals.map((s) => [
      s.event_key,
      s.provenance.primary.symbol,
      s.provenance.comparison.symbol,
      s.provenance.timeframe,
      s.direction,
      s.status,
      s.leader,
    ]);
    const csv = [header, ...lines].map((row) => row.join(',')).join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `smt-matrix-${timeframe}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function toggleChecklist(id: string) {
    setChecklist((prev) =>
      prev.map((item) => (item.id === id ? { ...item, checked: !item.checked } : item))
    );
  }

  const lastEur = eurCandles.at(-1);
  const lastGbp = gbpCandles.at(-1);
  const lastJpy = usdjpyCandles.at(-1);

  return (
    <div className="obsidian-page">
      {/* Context Strip & Actions */}
      <div className="obsidian-header-strip">
        <div className="obsidian-header-title-group">
          <div className="obsidian-header-badges">
            <Badge tone="green">SMT ENGINE · {indicators.length} INDICATORS</Badge>
            <StatusPill
              label={source === 'DEMO' ? 'DEMO FALLBACK' : `${source} FEED`}
              tone={source === 'DEMO' ? 'amber' : 'green'}
              pulse
            />
            <span className="mono muted">
              Correlated Asset Divergence &amp; Institutional Confluence
            </span>
          </div>
          <h1>Institutional Evidence &amp; Smart Money Technique (SMT) Matrix</h1>
        </div>
        <div className="obsidian-header-actions">
          <TimeframeChips
            options={['M5', 'M15', 'H1']}
            active={timeframe}
            onChange={(tf) => setTimeframe(tf as Timeframe)}
            ariaLabel="SMT matrix timeframe"
          />
          <button
            type="button"
            className="small-tool"
            onClick={() => void loadMatrix()}
            aria-label="Refresh SMT matrix"
          >
            <RefreshCw size={15} />
            <span>Refresh</span>
          </button>
          <button type="button" className="small-tool" onClick={exportCsv}>
            <Download size={15} />
            <span>Export Matrix</span>
          </button>
          {onRecordDecision && (
            <button
              type="button"
              className="btn btn-primary"
              onClick={() =>
                onRecordDecision({
                  symbol: 'EURUSD',
                  timeframe,
                  strategy: 'SMT Divergence',
                  entry: lastEur ? lastEur.close.toFixed(5) : '',
                })
              }
            >
              <Plus size={16} />
              <span>Record Decision</span>
            </button>
          )}
        </div>
      </div>

      {error && (
        <Notice tone="red">
          {error}{' '}
          <button type="button" className="text-button" onClick={() => void loadMatrix()}>
            Retry
          </button>
        </Notice>
      )}

      {/* Confluence Summary Bar */}
      <div className="obsidian-kpi-grid">
        <ConfluenceGauge
          score={confluenceScore}
          label="Confluence Score"
          status={confluenceScore >= 75 ? 'HIGH PROBABILITY' : 'DEVELOPING'}
          factors={`${checkedCount} of ${checklist.length} Factors`}
          biasLabel={eurChange >= gbpChange ? 'Bullish Bias' : 'Bearish Bias'}
        />
        <KpiCard
          label="Active Kill Zone"
          value={killZone.name}
          change={killZone.active ? 'ACTIVE' : 'STANDBY'}
          changeTone={killZone.active ? 'bull' : 'neutral'}
          detail={`${killZone.window} (${killZone.elapsed})`}
          icon={<Activity size={16} />}
        />
        <KpiCard
          label="EUR / GBP Correlation"
          value={eurGbpCorr !== null ? `${(eurGbpCorr * 100).toFixed(1)}%` : '—'}
          change={`${eurChange >= 0 ? '+' : ''}${eurChange.toFixed(2)}%`}
          changeTone={eurChange >= 0 ? 'bull' : 'bear'}
          detail={
            eurChange * gbpChange < 0
              ? 'SMT Divergence Active'
              : 'Correlated Price Flow'
          }
          icon={eurChange >= 0 ? <TrendingUp size={16} /> : <TrendingDown size={16} />}
        />
        <KpiCard
          label="Saved Trade Plans"
          value={String(overview?.analytics.active_plans ?? '—')}
          change={`${overview?.analytics.trades ?? 0} Total`}
          changeTone="neutral"
          detail={
            overview?.analytics.expectancy_r != null
              ? `Expectancy: ${overview.analytics.expectancy_r} R`
              : 'Read-only research mode'
          }
          icon={<ShieldCheck size={16} />}
        />
      </div>

      {/* Main 12-Col Matrix Grid */}
      <div className="obsidian-split-12">
        {/* Left/Center 8 cols */}
        <div className="obsidian-col-8">
          <div className="obsidian-panel">
            <div className="obsidian-panel-head">
              <div className="obsidian-panel-title">
                <Layers size={16} />
                <span>Synchronized Tri-Asset Comparison ({timeframe})</span>
              </div>
              <div className="obsidian-header-actions">
                {onOpenChart && (
                  <button
                    type="button"
                    className="small-tool"
                    onClick={() => onOpenChart({ symbol: 'EURUSD', timeframe })}
                  >
                    Open in Chart
                  </button>
                )}
              </div>
            </div>

            {loading ? (
              <div className="obsidian-table-state" role="status">
                <Spinner />
                <span>Loading synchronized candles…</span>
              </div>
            ) : (
              <div className="obsidian-tri-grid">
                <div className="obsidian-mini-chart-card">
                  <div className="obsidian-panel-head">
                    <strong>EURUSD</strong>
                    <span className={`mono ${eurChange >= 0 ? 'positive' : 'negative'}`}>
                      {lastEur ? lastEur.close.toFixed(5) : '—'} ({eurChange >= 0 ? '+' : ''}
                      {eurChange.toFixed(2)}%)
                    </span>
                  </div>
                  <MiniCandlesSvg candles={eurCandles} accentColor="#36d6ad" />
                </div>

                <div className="obsidian-mini-chart-card">
                  <div className="obsidian-panel-head">
                    <strong>GBPUSD</strong>
                    <span className={`mono ${gbpChange >= 0 ? 'positive' : 'negative'}`}>
                      {lastGbp ? lastGbp.close.toFixed(5) : '—'} ({gbpChange >= 0 ? '+' : ''}
                      {gbpChange.toFixed(2)}%)
                    </span>
                  </div>
                  <MiniCandlesSvg candles={gbpCandles} accentColor="#60a5fa" />
                </div>

                <div className="obsidian-mini-chart-card">
                  <div className="obsidian-panel-head">
                    <strong>USDJPY</strong>
                    <span className={`mono ${jpyChange >= 0 ? 'positive' : 'negative'}`}>
                      {lastJpy ? lastJpy.close.toFixed(3) : '—'} ({jpyChange >= 0 ? '+' : ''}
                      {jpyChange.toFixed(2)}%)
                    </span>
                  </div>
                  <MiniCandlesSvg candles={usdjpyCandles} accentColor="#fbbf24" />
                </div>
              </div>
            )}
          </div>

          {/* Correlated Pair Matrix */}
          <div className="obsidian-panel">
            <div className="obsidian-panel-head">
              <div className="obsidian-panel-title">
                <Activity size={16} />
                <span>Correlated Pair Matrix</span>
              </div>
              <span className="mono muted">60-bar Pearson window</span>
            </div>
            <DataTable
              columns={[
                { key: 'pairA', label: 'Primary' },
                { key: 'pairB', label: 'Comparison' },
                { key: 'corr', label: 'Correlation', align: 'right', mono: true },
                { key: 'deltaA', label: 'Primary Δ', align: 'right', mono: true },
                { key: 'deltaB', label: 'Comp Δ', align: 'right', mono: true },
                { key: 'divergence', label: 'SMT State', align: 'center' },
              ]}
              rows={pairMatrixRows}
              loading={loading}
              ariaLabel="Correlated pair matrix"
            />
          </div>

          {/* SMT Divergence Signals Table */}
          <div className="obsidian-panel">
            <div className="obsidian-panel-head">
              <div className="obsidian-panel-title">
                <Zap size={16} />
                <span>SMT Divergence Signals</span>
              </div>
              <Badge tone="neutral">{displaySignals.length} records</Badge>
            </div>
            <DataTable
              columns={[
                { key: 'pair', label: 'Pair' },
                { key: 'tf', label: 'TF', align: 'center', mono: true },
                { key: 'direction', label: 'Direction', align: 'center' },
                { key: 'status', label: 'Status', align: 'center' },
                { key: 'leader', label: 'Leader', align: 'center', mono: true },
                { key: 'time', label: 'Confirmed', align: 'right', mono: true },
              ]}
              rows={signalRows}
              loading={loading}
              emptyTitle="No SMT signals recorded"
              emptyBody="Run an SMT comparison in the Market Terminal or Signal Explorer to populate signals."
              onRowClick={
                onOpenSignal
                  ? (idx) => {
                      const sig = displaySignals[idx];
                      if (sig) {
                        onOpenSignal({ event_key: sig.event_key, status: sig.status });
                      }
                    }
                  : undefined
              }
              ariaLabel="SMT divergence signals"
            />
          </div>
        </div>

        {/* Right 4 cols: Institutional Checklist & Quick Formulation */}
        <div className="obsidian-col-4">
          <div className="obsidian-panel">
            <div className="obsidian-panel-head">
              <div className="obsidian-panel-title">
                <FileCheck2 size={16} />
                <span>Institutional Checklist</span>
              </div>
              <span className="mono" style={{ color: 'var(--tf-accent)' }}>
                {checkedCount}/{checklist.length} Met
              </span>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {checklist.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => toggleChecklist(item.id)}
                  aria-pressed={item.checked}
                  style={{
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: 10,
                    textAlign: 'left',
                    padding: '10px 12px',
                    borderRadius: 'var(--tf-radius-sm)',
                    border: '1px solid var(--tf-border-micro)',
                    background: 'var(--tf-bg-surface-container)',
                    color: 'var(--tf-text-primary)',
                  }}
                >
                  <span style={{ color: item.checked ? 'var(--tf-accent)' : 'var(--tf-text-muted)', marginTop: 2 }}>
                    {item.checked ? <CheckSquare size={16} /> : <Square size={16} />}
                  </span>
                  <div style={{ flex: 1 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                      <strong style={{ fontSize: 13 }}>{item.label}</strong>
                      <Badge tone={item.checked ? 'green' : 'neutral'}>{item.tag}</Badge>
                    </div>
                    <p style={{ fontSize: 12, color: 'var(--tf-text-secondary)', marginTop: 4 }}>
                      {item.description}
                    </p>
                  </div>
                </button>
              ))}
            </div>
          </div>

          <div className="obsidian-panel">
            <div className="obsidian-panel-head">
              <div className="obsidian-panel-title">
                <ShieldCheck size={16} />
                <span>Quick Trade Plan Formulation</span>
              </div>
              <Badge tone="green">Research Only</Badge>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
              <div className="obsidian-mini-chart-card">
                <span className="obsidian-kpi-label">Primary Pair</span>
                <strong className="mono">EURUSD ({timeframe})</strong>
              </div>
              <div className="obsidian-mini-chart-card">
                <span className="obsidian-kpi-label">Reference Close</span>
                <strong className="mono">{lastEur ? lastEur.close.toFixed(5) : '—'}</strong>
              </div>
              <div className="obsidian-mini-chart-card">
                <span className="obsidian-kpi-label">Confluence</span>
                <strong className="mono" style={{ color: 'var(--tf-accent)' }}>
                  {confluenceScore}%
                </strong>
              </div>
              <div className="obsidian-mini-chart-card">
                <span className="obsidian-kpi-label">Kill Zone</span>
                <strong className="mono">{killZone.name}</strong>
              </div>
            </div>
            {onRecordDecision && (
              <button
                type="button"
                className="btn btn-primary full"
                onClick={() =>
                  onRecordDecision({
                    symbol: 'EURUSD',
                    timeframe,
                    strategy: 'SMT Confluence',
                    entry: lastEur ? lastEur.close.toFixed(5) : '',
                    evidence: `Confluence ${confluenceScore}% (${checkedCount}/${checklist.length}); EUR/GBP corr ${eurGbpCorr !== null ? (eurGbpCorr * 100).toFixed(1) + '%' : 'N/A'}.`,
                  })
                }
              >
                <Zap size={16} />
                <span>Commit to Trade Plan</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
