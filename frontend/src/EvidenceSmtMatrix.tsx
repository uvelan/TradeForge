import { useEffect, useMemo, useState } from 'react';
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
  TrendingUp,
  Zap,
} from 'lucide-react';
import { api } from './api';
import { Badge, Notice, Spinner } from './components';
import {
  ConfluenceGauge,
  DataTable,
  KpiCard,
  StatusPill,
  TimeframeChips,
} from './ObsidianComponents';
import type { SignalRecord } from './SignalExplorer';
import type { Candle, Overview, Plan, Timeframe } from './types';

interface EvidenceSmtMatrixProps {
  onRecordDecision?: (seed?: Partial<Plan>) => void;
  onOpenChart?: (location: { brokerSymbol: string; timeframe: Timeframe; source: 'MT5' }) => void;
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
  if (now.getUTCDay() !== 0 && now.getUTCDay() !== 6 && utcMins < 300) {
    const e = utcMins;
    return {
      name: 'Asian Range',
      window: '00:00 – 05:00 UTC',
      elapsed: `+${Math.floor(e / 60)}h ${String(e % 60).padStart(2, '0')}m`,
      active: true,
    };
  }
  if (now.getUTCDay() !== 0 && now.getUTCDay() !== 6 && utcMins >= 480 && utcMins < 630) {
    const e = utcMins - 480;
    return {
      name: 'London Open',
      window: '08:00 – 10:30 UTC',
      elapsed: `+${Math.floor(e / 60)}h ${String(e % 60).padStart(2, '0')}m`,
      active: true,
    };
  }
  if (now.getUTCDay() !== 0 && now.getUTCDay() !== 6 && utcMins >= 780 && utcMins < 960) {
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
  return denom === 0 ? null : num / denom;
}

function alignedReturnCorrelation(primary: Candle[], comparison: Candle[]): number | null {
  const comparisonByTime = new Map(comparison.map(bar => [bar.time, bar.close]));
  const pairs = primary.flatMap(bar => {
    const peer = comparisonByTime.get(bar.time);
    return peer && bar.close > 0 ? [[bar.close, peer]] : [];
  });
  return pearsonCorrelation(
    pairs.slice(1).map(([a], index) => Math.log(a / pairs[index][0])),
    pairs.slice(1).map(([, b], index) => Math.log(b / pairs[index][1])),
  );
}

function priceChange(candles: Candle[]): number | null {
  const first = candles[0];
  const last = candles.at(-1);
  return first && last && first.open > 0 ? (last.close / first.open - 1) * 100 : null;
}

function PriceDelta({value}: {value: number | null}) {
  return <span className={value == null ? 'muted' : value < 0 ? 'negative' : 'positive'}>
    {value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(2)}%`}
  </span>;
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
        const color = bull ? accentColor : 'var(--tf-bear)';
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
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const [overview, setOverview] = useState<Overview | null>(null);
  const [indicators, setIndicators] = useState<{ id: string; label: string }[]>([]);
  const [signals, setSignals] = useState<SignalRecord[]>([]);
  const [brokerPrimary, setBrokerPrimary] = useState('EURUSD');
  const [revision, setRevision] = useState(0);
  const [marketWarning, setMarketWarning] = useState('');
  const [now, setNow] = useState(() => new Date());
  const [eurCandles, setEurCandles] = useState<Candle[]>([]);
  const [gbpCandles, setGbpCandles] = useState<Candle[]>([]);
  const [usdjpyCandles, setUsdjpyCandles] = useState<Candle[]>([]);

  const [checklist, setChecklist] = useState<ChecklistItem[]>([
    {
      id: 'htf-bias',
      label: 'HTF Bias Aligned',
      tag: 'Daily / H4',
      description: 'Higher-timeframe order block or structure direction verified.',
      checked: false,
    },
    {
      id: 'smt-div',
      label: 'SMT Divergence Confirmed',
      tag: 'EUR / GBP',
      description: 'Correlated pair divergence detected on closed candles.',
      checked: false,
    },
    {
      id: 'kill-zone',
      label: 'Kill Zone Timing Validated',
      tag: 'Session',
      description: 'Displacement initiated inside London or NY AM Kill Zone.',
      checked: false,
    },
    {
      id: 'liq-sweep',
      label: 'Liquidity Sweep Completed',
      tag: 'SSL / BSL',
      description: 'Prior session extreme swept before displacement.',
      checked: false,
    },
    {
      id: 'mss',
      label: 'Market Structure Shift (MSS)',
      tag: 'Pending',
      description: 'Body candle close beyond intermediate swing point.',
      checked: false,
    },
  ]);

  const loadMatrix = () => setRevision(value => value + 1);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    setMarketWarning('');
    async function load() {
      const market = api.brokerSymbols().catch(() => []).then(async instruments => {
        const names = ['EURUSD', 'GBPUSD', 'USDJPY'].map(name =>
          instruments.find(item => item.name.toUpperCase() === name)?.name ??
          instruments.find(item => item.name.toUpperCase().startsWith(name))?.name ?? name
        );
        const candles = await Promise.allSettled(names.map(name => api.candles(name, timeframe, 'MT5', 60)));
        return {names, candles};
      });
      const [overviewResult, catalog, saved, {names, candles}] = await Promise.all([
        api.overview().catch(() => null),
        api.get<{id: string; label: string}[]>('/indicators').catch(() => []),
        api.get<{items: SignalRecord[]}>(`/indicators/signals?limit=12&timeframe=${timeframe}&source=MT5`)
          .catch((error: Error) => ({error: error.message, items: []})),
        market,
      ]);
      if (!active) return;
      const [eur, gbp, jpy] = candles.map(result => result.status === 'fulfilled' ? result.value.candles : []);
      setOverview(overviewResult);
      setIndicators(catalog);
      setSignals(saved.items);
      setError('error' in saved ? String(saved.error) : '');
      setBrokerPrimary(names[0]);
      setEurCandles(eur);
      setGbpCandles(gbp);
      setUsdjpyCandles(jpy);
      setMarketWarning(candles.some((result, i) => result.status === 'rejected' || ![eur, gbp, jpy][i].length)
        ? 'MT5 candles are unavailable for one or more instruments.' : '');
      setLoading(false);
    }
    void load();
    return () => {active = false;};
  }, [timeframe, revision]);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 30000);
    return () => window.clearInterval(timer);
  }, []);
  const killZone = getActiveKillZone(now);

  const checkedCount = checklist.filter(item => item.checked).length;
  const confluenceScore = Math.round((checkedCount / checklist.length) * 100);

  const eurGbpCorr = useMemo(() => alignedReturnCorrelation(eurCandles, gbpCandles), [eurCandles, gbpCandles]);
  const eurJpyCorr = useMemo(() => alignedReturnCorrelation(eurCandles, usdjpyCandles), [eurCandles, usdjpyCandles]);
  const eurChange = priceChange(eurCandles);
  const gbpChange = priceChange(gbpCandles);
  const jpyChange = priceChange(usdjpyCandles);
  const displaySignals = loading ? [] : signals;
  const confirmed = displaySignals.find(signal => signal.status === 'SMT_CONFIRMED');

  const pairMatrixRows = [
    {symbol: 'GBPUSD', correlation: eurGbpCorr, change: gbpChange},
    {symbol: 'USDJPY', correlation: eurJpyCorr, change: jpyChange},
  ].map(pair => ({
    pairA: <strong>EURUSD</strong>,
    pairB: <strong>{pair.symbol}</strong>,
    corr: pair.correlation == null ? '—' : pair.correlation.toFixed(2),
    deltaA: <PriceDelta value={eurChange}/>,
    deltaB: <PriceDelta value={pair.change}/>,
  }));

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
    <div className="obsidian-page obsidian-evidence-page">
      {/* Context Strip & Actions */}
      <div className="obsidian-header-strip">
        <div className="obsidian-header-title-group">
          <div className="obsidian-header-badges">
            <Badge tone="green">SMT ENGINE · {indicators.length} INDICATORS</Badge>
            <StatusPill
              label={loading ? 'Loading MT5 candles' : marketWarning ? 'MT5 coverage incomplete' : 'MT5 closed candles'}
              tone={loading || marketWarning ? 'amber' : 'green'}
            />
            <span className="mono muted">
              Correlated Asset Divergence &amp; Institutional Confluence
            </span>
          </div>
          <h1>Institutional Evidence &amp; SMT Matrix</h1>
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
                  entry: !loading && lastEur ? lastEur.close.toFixed(5) : '',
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
          label="Checklist Completion"
          status="MANUAL REVIEW"
          factors={`${checkedCount} of ${checklist.length} Factors`}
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
          value={loading || eurGbpCorr == null ? '—' : eurGbpCorr.toFixed(2)}
          detail="Returns from matching closed bars"
          icon={<TrendingUp size={16} />}
        />
        <KpiCard
          label="Saved Trade Plans"
          value={String(overview?.analytics.active_plans ?? '—')}
          change={overview ? `${overview.analytics.trades} Total` : undefined}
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
                <span>Tri-Asset Comparison ({timeframe})</span>
              </div>
              <div className="obsidian-header-actions">
                {onOpenChart && (
                  <button
                    type="button"
                    className="small-tool"
                    onClick={() => onOpenChart({ brokerSymbol: brokerPrimary, timeframe, source: 'MT5' })}
                  >
                    Open in Chart
                  </button>
                )}
              </div>
            </div>

            {confirmed && <div className="obsidian-signal-banner">
              <Zap size={15} aria-hidden="true"/>
              <strong>{confirmed.direction === 'bullish' ? 'Bullish' : 'Bearish'} SMT confirmed - {confirmed.provenance.primary.symbol} / {confirmed.provenance.comparison.symbol}</strong>
              {onOpenSignal && <button type="button" className="small-tool"
                onClick={() => onOpenSignal({event_key: confirmed.event_key, status: confirmed.status})}>Inspect signal</button>}
            </div>}
            {marketWarning && <p role="status" className="obsidian-feed-message">{marketWarning}</p>}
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
                    <span className="mono">{lastEur?.close.toFixed(5) ?? '—'} <PriceDelta value={eurChange}/></span>
                  </div>
                  <MiniCandlesSvg candles={eurCandles} accentColor="var(--tf-bull)" />
                </div>

                <div className="obsidian-mini-chart-card">
                  <div className="obsidian-panel-head">
                    <strong>GBPUSD</strong>
                    <span className="mono">{lastGbp?.close.toFixed(5) ?? '—'} <PriceDelta value={gbpChange}/></span>
                  </div>
                  <MiniCandlesSvg candles={gbpCandles} accentColor="var(--tf-bull)" />
                </div>

                <div className="obsidian-mini-chart-card">
                  <div className="obsidian-panel-head">
                    <strong>USDJPY</strong>
                    <span className="mono">{lastJpy?.close.toFixed(3) ?? '—'} <PriceDelta value={jpyChange}/></span>
                  </div>
                  <MiniCandlesSvg candles={usdjpyCandles} accentColor="var(--tf-bull)" />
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
              <span className="mono muted">Pearson return correlation · up to 60 bars</span>
            </div>
            <DataTable
              columns={[
                { key: 'pairA', label: 'Primary' },
                { key: 'pairB', label: 'Comparison' },
                { key: 'corr', label: 'Correlation', align: 'right', mono: true },
                { key: 'deltaA', label: 'Primary Δ', align: 'right', mono: true },
                { key: 'deltaB', label: 'Comp Δ', align: 'right', mono: true },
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
                    entry: !loading && lastEur ? lastEur.close.toFixed(5) : '',
                    evidence: `Checklist reviewed ${checkedCount}/${checklist.length}; EUR/GBP return correlation ${eurGbpCorr?.toFixed(2) ?? 'unavailable'}.`,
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
