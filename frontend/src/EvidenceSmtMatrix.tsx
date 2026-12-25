import {PriceView} from './PriceView';
import {smtTime} from './smtClock';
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
import { api, escapeCsvCell } from './api';
import { Badge, Notice, Spinner } from './components';
import {
  ConfluenceGauge,
  DataTable,
  KpiCard,
  StatusPill,
  TimeframeChips,
} from './ObsidianComponents';
import { mt5Disabled, offlineMessage } from './providerMode';
import type { SignalRecord } from './SignalExplorer';
import type { Candle, CandleResponse, Overview, Plan, Timeframe } from './types';
import { frameMinutes } from './chartViews';
import { activeKillZones, marketSessions, sessionClock } from './marketSessions';
import { matchClosedCandles, matchedReturnCorrelation, priceChange } from './smtMatrixCandles';
import { useWorkspacePreference } from './useWorkspacePreference';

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

interface MatrixLoad {
  requestKey: string;
  instruments: MatrixInstrument[];
  feeds: (CandleResponse | undefined)[];
  overview: Overview | null;
  catalog: {id:string;label:string}[];
  signals: SignalRecord[];
  error: string;
}

interface PrimaryLoad {
  requestKey: string;
  instrument: MatrixInstrument;
  feed: CandleResponse;
}

interface MatrixInstrument {
  symbol: string;
  digits?: number;
}

const matrixSymbols = ['EURUSD', 'GBPUSD', 'USDJPY'];

function formatClose(price: number, {digits}: MatrixInstrument): string {
  return digits === undefined ? String(price) : price.toFixed(digits);
}

function exactCloseText(price: number, instrument: MatrixInstrument): string {
  const quote = formatClose(price, instrument);
  const observed = String(price);
  const unpadded = quote.includes('.') ? quote.replace(/0+$/, '').replace(/\.$/, '') : quote;
  return unpadded === observed ? quote : observed;
}

function closedCandles(feed:CandleResponse|undefined):Candle[]{
  if(!feed||feed.source!=='MT5'||feed.synthetic)return [];
  const bars=feed.latest_unconfirmed?feed.candles.slice(0,-1):feed.candles;
  return bars.filter(bar=>[bar.time,bar.open,bar.high,bar.low,bar.close].every(Number.isFinite)&&bar.open>0&&bar.close>0)
    .sort((a,b)=>a.time-b.time);
}

function pairedObservation(result:MatrixLoad,timeframe:Timeframe){
  const [primary,comparison]=result.feeds;
  if(!primary?.price_basis||primary.price_basis!==comparison?.price_basis)return;
  const {primary:eur,comparison:gbp}=matchClosedCandles(closedCandles(primary),closedCandles(comparison));
  const lastPrimary=eur.at(-1), lastComparison=gbp.at(-1);
  if(!lastPrimary||!lastComparison)return;
  const [primaryInstrument,comparisonInstrument]=result.instruments;
  const identity=JSON.stringify([timeframe,primaryInstrument.symbol,comparisonInstrument.symbol,primary.feed_id,comparison.feed_id,
    primary.price_basis,[eur,gbp].map(candles=>candles.map(bar=>[
      bar.time,bar.open,bar.high,bar.low,bar.close,bar.available_at,bar.availability_basis,
    ]))]);
  return {identity,primaryInstrument,comparisonInstrument,eur,gbp,last:{primary:lastPrimary,comparison:lastComparison},
    basis:primary.price_basis,correlation:matchedReturnCorrelation(eur,gbp)};
}

const iso=(time:number)=>new Date(time*1000).toISOString();

function recordedAvailability(bar: Candle, frameSeconds: number): number | undefined {
  const available = bar.available_at;
  return available !== undefined && Number.isFinite(available)
    && bar.availability_basis !== 'MODELED_NOMINAL_CLOSE' && available >= bar.time + frameSeconds
    ? available
    : undefined;
}

function decisionWindow(timeframe: Timeframe, primary: Candle[], comparison?: Candle[]) {
  const open = primary.at(-1)!.time;
  const frameSeconds = frameMinutes[timeframe] * 60;
  const close = open + frameSeconds;
  const cutoff = [...primary, ...(comparison ?? [])].reduce(
    (latest, bar) => Math.max(latest, recordedAvailability(bar, frameSeconds) ?? bar.time + frameSeconds), close,
  );
  return {
    close: iso(close),
    cutoff: iso(cutoff),
    text: `${iso(primary[0].time)} to ${iso(close)} · ${primary.length} ${comparison ? 'matched ' : ''}closed bars`,
    timing: `Closing bar opened at ${iso(open)}. Knowledge cutoff ${iso(cutoff)}.`,
  };
}

function closeAvailability(symbol: string, bar: Candle, timeframe: Timeframe): string {
  const available = recordedAvailability(bar, frameMinutes[timeframe] * 60);
  return available === undefined
    ? `${symbol} close availability unknown.`
    : `${symbol} recorded close availability ${iso(available)}.`;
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
  if (slice.length === 0) {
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
    <PriceView scope={"matrix."+accentColor} label="Price" digits={5} bars={candles.map(b=>({...b,time:b.time*1000}))}><svg viewBox={`0 0 ${w} ${h}`} style={{ width: '100%', height: 140 }} aria-hidden="true">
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
    </svg></PriceView>
  );
}

export default function EvidenceSmtMatrix({
  onRecordDecision,
  onOpenChart,
  onOpenSignal,
}: EvidenceSmtMatrixProps) {
  const [timeframe, setTimeframe] = useState<Timeframe>('M5');
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<MatrixLoad>();
  const [primaryResult,setPrimaryResult] = useState<PrimaryLoad>();
  const [review,setReview] = useState<{identity:string;checked:string[]}>();
  const [now, setNow] = useState(() => new Date());
  const [asiaKill]=useWorkspacePreference('kill-v1-asia',marketSessions[0].kill);
  const [londonKill]=useWorkspacePreference('kill-v1-london',marketSessions[1].kill);
  const [newYorkKill]=useWorkspacePreference('kill-v1-new-york',marketSessions[2].kill);
  const requestKey=`${timeframe}:${revision}`;

  const [checklistItems] = useState<ChecklistItem[]>([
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
    const controller = new AbortController();
    async function load() {
      const market = mt5Disabled ? Promise.resolve({
        instruments: matrixSymbols.map(symbol => ({symbol, digits: undefined})),
        candles: [] as PromiseSettledResult<CandleResponse>[],
      }) : api.brokerSymbols({signal:controller.signal}).catch(() => []).then(async brokerSymbols => {
        if (controller.signal.aborted) return {instruments: [] as MatrixInstrument[], candles: [] as PromiseSettledResult<CandleResponse>[]};
        const instruments = matrixSymbols.map(symbol => {
          const broker = brokerSymbols.find(item => item.name.toUpperCase() === symbol) ??
            brokerSymbols.find(item => item.name.toUpperCase().startsWith(symbol));
          const digits = broker?.digits;
          return {
            symbol: broker?.name ?? symbol,
            digits: digits !== undefined && Number.isInteger(digits) && digits >= 0 && digits <= 100 ? digits : undefined,
          };
        });
        const requests=instruments.map(({symbol})=>api.candles(symbol,timeframe,'MT5',60,false,undefined,{signal:controller.signal}));
        void requests[0].then(feed=>{
          if(!controller.signal.aborted)setPrimaryResult({requestKey,instrument:instruments[0],feed});
        }).catch(()=>{});
        const candles = await Promise.allSettled(requests);
        return {instruments, candles};
      });
      const [overviewResult, catalog, saved, {instruments, candles}] = await Promise.all([
        api.overview({signal:controller.signal}).catch(() => null),
        api.get<{id: string; label: string}[]>('/indicators',{signal:controller.signal}).catch(() => []),
        api.get<{items: SignalRecord[]}>(`/indicators/signals?limit=12&timeframe=${encodeURIComponent(timeframe)}&source=MT5`,{signal:controller.signal})
          .catch((error: Error) => ({error: error.message, items: []})),
        market,
      ]);
      if (controller.signal.aborted) return;
      const next={requestKey,instruments,feeds:candles.map(result=>result.status==='fulfilled'?result.value:undefined),
        overview:overviewResult,catalog,signals:saved.items,error:'error' in saved?String(saved.error):''};
      const observation=pairedObservation(next,timeframe);
      if(observation&&observation.eur.length>=2)setReview(previous=>previous?.identity===observation.identity?previous:undefined);
      setResult(next);
    }
    void load();
    return () => {controller.abort();};
  }, [timeframe, requestKey]);

  useEffect(() => {
    const tick = () => { if (!document.hidden) setNow(new Date()); };
    const onVisibility = () => { if (!document.hidden) setNow(new Date()); };
    const timer = window.setInterval(tick, 30000);
    document.addEventListener('visibilitychange', onVisibility);
    return () => { window.clearInterval(timer); document.removeEventListener('visibilitychange', onVisibility); };
  }, []);
  const observationTime=now.getTime()/1000;
  const killZones=activeKillZones(observationTime,{asia:asiaKill,london:londonKill,'new-york':newYorkKill});
  const killNames=killZones.map(({session})=>session.name).join(' / ');
  const killClock=`Wall clock ${sessionClock(observationTime,'UTC')} UTC · ${sessionClock(observationTime,'Asia/Kolkata')} IST`;
  const killDetail=[...killZones.map(({session,bounds})=>
    `${sessionClock(observationTime,session.zone)} ${session.name} · ${bounds.map(bound=>sessionClock(bound,session.zone)).join('–')} ${session.zone}`
  ),killClock].join(' · ');

  const current=result?.requestKey===requestKey?result:undefined;
  const primary=primaryResult?.requestKey===requestKey?primaryResult:undefined;
  const primaryCandles=closedCandles(primary?.feed);
  const primaryClose=primaryCandles.at(-1);
  const canRecordPrimary=Boolean(primary?.feed.price_basis&&primaryClose);
  const loading=!current;
  const eurGbp=useMemo(()=>current&&pairedObservation(current,timeframe),[current,timeframe]);
  const observation=eurGbp&&eurGbp.eur.length>=2?eurGbp:undefined;
  const [primarySymbol,comparisonSymbol,jpySymbol]=current?.instruments.map(({symbol})=>symbol)??matrixSymbols;
  const eurCandles=closedCandles(current?.feeds[0]);
  const gbpCandles=closedCandles(current?.feeds[1]);
  const usdjpyCandles=closedCandles(current?.feeds[2]);
  const eurJpy=matchClosedCandles(eurCandles,usdjpyCandles);
  const overview=current?.overview;
  const error=current?.error;
  const marketWarning=mt5Disabled ? offlineMessage + ' Saved signals remain available.' : loading?'':!observation?'Matching MT5 candles are unavailable for EURUSD and GBPUSD. Refresh to retry.'
    : !usdjpyCandles.length?'MT5 candles are unavailable for USDJPY.':'';
  const checklist=checklistItems.map(item=>({...item,checked:Boolean(observation&&review?.identity===observation.identity&&review.checked.includes(item.id))}));
  const checkedCount = checklist.filter(item => item.checked).length;
  const confluenceScore = Math.round((checkedCount / checklist.length) * 100);

  const eurGbpCorr = eurGbp?.correlation ?? null;
  const displaySignals = current?.signals ?? [];
  const confirmed = displaySignals.find(signal => signal.status === 'SMT_CONFIRMED');

  const pairMatrixRows = [
    {symbol: comparisonSymbol, correlation: eurGbpCorr, primary: eurGbp?.eur ?? [], comparison: eurGbp?.gbp ?? []},
    {symbol: jpySymbol, correlation: matchedReturnCorrelation(eurJpy.primary, eurJpy.comparison), ...eurJpy},
  ].map(pair => ({
    pairA: <strong>{primarySymbol}</strong>,
    pairB: <strong>{pair.symbol}</strong>,
    corr: pair.correlation == null ? '—' : pair.correlation.toFixed(2),
    deltaA: <PriceDelta value={priceChange(pair.primary)}/>,
    deltaB: <PriceDelta value={priceChange(pair.comparison)}/>,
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
          ? smtTime(sig,sig.confirmed_at,ms=>new Date(ms).toISOString().slice(11,16)+' UTC')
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
    const csv = [header, ...lines].map((row) => row.map(escapeCsvCell).join(',')).join('\r\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `smt-matrix-${timeframe}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function toggleChecklist(id: string) {
    if(!observation)return;
    setReview(previous=>{
      const checked=previous?.identity===observation.identity?previous.checked:[];
      return {identity:observation.identity,checked:checked.includes(id)?checked.filter(item=>item!==id):[...checked,id]};
    });
  }

  const pairedWindow=observation&&decisionWindow(timeframe,observation.eur,observation.gbp);
  const referenceClose=observation&&formatClose(observation.last.primary.close,observation.primaryInstrument);
  function recordPrimary(){
    if(!primary?.feed.price_basis||!primaryClose)return;
    const window=decisionWindow(timeframe,primaryCandles);
    const {symbol}=primary.instrument;
    const close=exactCloseText(primaryClose.close,primary.instrument);
    onRecordDecision?.({
      symbol:'EURUSD',timeframe,strategy:'SMT Divergence',entry:close,
      knowledge_cutoff_utc:window.cutoff,
      context:`MT5 · ${symbol} · ${timeframe} · ${primary.feed.price_basis} · ${window.text}`,
      evidence:`Primary close at ${window.close}: ${symbol} ${close}. ${window.timing} ${closeAvailability(symbol,primaryClose,timeframe)}`,
    });
  }

  function commitDecision(){
    if(!observation||!pairedWindow)return;
    const labels=checklist.filter(item=>item.checked).map(item=>item.label);
    const {primaryInstrument,comparisonInstrument,last}=observation;
    const primaryName=primaryInstrument.symbol,comparisonName=comparisonInstrument.symbol;
    const primaryCloseText=exactCloseText(last.primary.close,primaryInstrument);
    const comparisonCloseText=exactCloseText(last.comparison.close,comparisonInstrument);
    onRecordDecision?.({
      symbol:'EURUSD',timeframe,strategy:'SMT Confluence',entry:primaryCloseText,
      knowledge_cutoff_utc:pairedWindow.cutoff,
      context:`MT5 · ${primaryName} / ${comparisonName} · ${timeframe} · ${observation.basis} · ${pairedWindow.text}`,
      evidence:`Matched closes at ${pairedWindow.close}: ${primaryName} ${primaryCloseText}, ${comparisonName} ${comparisonCloseText}. ${pairedWindow.timing} ${closeAvailability(primaryName,last.primary,timeframe)} ${closeAvailability(comparisonName,last.comparison,timeframe)} Return correlation ${observation.correlation?.toFixed(2)??'unavailable'}. Checklist reviewed ${checkedCount}/${checklist.length}${labels.length?': '+labels.join(', '):''}.`,
    });
  }

  return (
    <div className="obsidian-page obsidian-evidence-page">
      {/* Context Strip & Actions */}
      <div className="obsidian-header-strip">
        <div className="obsidian-header-title-group">
          <div className="obsidian-header-badges">
            <Badge tone="green">SMT ENGINE · {current?.catalog.length??0} INDICATORS</Badge>
            <StatusPill
              label={mt5Disabled ? 'Offline · Saved signals' : loading ? 'Loading MT5 candles' : marketWarning ? 'MT5 coverage incomplete' : 'MT5 closed candles'}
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
            onChange={tf=>{if(tf!==timeframe){setTimeframe(tf as Timeframe);loadMatrix();}}}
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
              disabled={!canRecordPrimary}
              onClick={recordPrimary}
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
          value={killNames || 'Inter-Session'}
          change={killZones.length ? 'ACTIVE' : 'STANDBY'}
          changeTone={killZones.length ? 'bull' : 'neutral'}
          detail={killDetail}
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
                    disabled={loading}
                    onClick={() => onOpenChart({ brokerSymbol: primarySymbol, timeframe, source: 'MT5' })}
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
                {current.instruments.map((instrument, index) => {
                  const candles = [eurCandles, gbpCandles, usdjpyCandles][index];
                  const {symbol} = instrument;
                  const last = candles.at(-1);
                  const barOpen = last && iso(last.time);
                  return (
                    <div key={symbol} className="obsidian-mini-chart-card">
                      <div className="obsidian-panel-head">
                        <strong>{symbol}</strong>
                        <span className="mono">{last ? formatClose(last.close,instrument) : '—'} <PriceDelta value={priceChange(candles)}/></span>
                      </div>
                      {barOpen && <time className="mono muted" dateTime={barOpen}>
                        Bar open · {barOpen.slice(0, 16).replace('T', ' ')} UTC
                      </time>}
                      <MiniCandlesSvg candles={candles} accentColor="var(--tf-bull)" />
                    </div>
                  );
                })}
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
                  disabled={!observation}
                  className="tf-control tf-checklist-item"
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
                <strong className="mono">{primarySymbol} ({timeframe})</strong>
              </div>
              <div className="obsidian-mini-chart-card">
                <span className="obsidian-kpi-label">Reference Close</span>
                <strong className="mono">{referenceClose ?? '—'}</strong>
              </div>
              <div className="obsidian-mini-chart-card">
                <span className="obsidian-kpi-label">Confluence</span>
                <strong className="mono" style={{ color: 'var(--tf-accent)' }}>
                  {confluenceScore}%
                </strong>
              </div>
              <div className="obsidian-mini-chart-card">
                <span className="obsidian-kpi-label">Kill Zone</span>
                <strong className="mono">{killNames || 'Inter-Session'}</strong>
              </div>
            </div>
            {pairedWindow&&<p className="mono muted">{pairedWindow.text}</p>}
            {onRecordDecision && (
              <button
                type="button"
                className="btn btn-primary full"
                disabled={!observation}
                onClick={commitDecision}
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
