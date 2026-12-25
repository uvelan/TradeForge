import { lazy, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  Clock3,
  CloudOff,
  Crosshair,
  Database,
  Eraser,
  FileText,
  Layers,
  ListFilter,
  Minus,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import { api, ApiError } from '../api';
import {
  archiveViewIds,
  FrozenReplayCoverage,
  ReplayCandleInspector,
  replayPaneName,
  type ArchivePane,
  type ArchiveViewId,
} from '../ArchiveReplay';
import { BrokerHeartbeat } from '../BrokerHeartbeat';
import { useStableCandles } from '../candleSeriesSync';
import { ChartLink } from '../ChartLink';
import { ChartPanes, paneCounts, type PaneLayout } from '../ChartPanes';
import { ChartView, frameMinutes, useViewCandles } from '../chartViews';
import {
  Badge,
  CandleChart,
  Card,
  Empty,
  PriceChange,
  Select,
  Spinner,
  type ChartLevel,
  type ComparisonPlacement,
} from '../components';
import { DataTrust } from '../DataTrust';
import {
  DrawingToolbox,
  DrawingToolIcon,
  drawingChartProps,
  drawingToolGroups,
  tools as drawingTools,
  usePaneDrawingBooks,
  type Drawing,
  type DrawingTool,
} from '../Drawings';
import { ErrorBoundary } from '../ErrorBoundary';
import { Input, SearchInput, SelectControl } from '../FormControls';
import { FrozenSmtReceipt } from '../FrozenSmtReceipt';
import { InspectorSettingsRow } from '../IndicatorPanel';
import { useChartIndicator } from '../indicators';
import { readDeskSetting, saveDeskSetting } from '../markets/model';
import { mergeMt5Candles, subscribeMt5Live, type Mt5TransportMode } from '../mt5Stream';
import { Sparkline } from '../ObsidianComponents';
import { MaximizePane, PaneGrid } from '../PaneGrid';
import { mt5Disabled, offlineMessage } from '../providerMode';
import { replayAvailability, replayTime } from '../replayClock';
import { ReplayControls, visibleAt } from '../ReplayControls';
import { SavedRange } from '../SavedRange';
import { MatchText } from '../SearchableDropdowns';
import { SessionIntelligence } from '../SessionIntelligence';
import {
  comparisonLabels,
  prependSmtHistory,
  smtCoverageNotice,
  smtFeed,
  useComparisonMode,
  useSmt,
  type SmtRules,
} from '../smt';
import { smtTime } from '../smtClock';
import { SmtMonitor } from '../SmtMonitor';
import { dukascopyBid, snapshotLane } from '../snapshotLanes';
import {
  TERMINAL_SHORTCUT_GUIDE,
  isEditableOrModalElement,
  resolveTerminalShortcut,
} from '../terminalKeyboard';
import { ChartJournal, ChartPassEditor, TerminalSurface } from '../TerminalSurface';
import { useTimestampFormat, useTimezone } from '../timezone';
import type {
  BrokerSymbol,
  CandleRange,
  CandleResponse,
  ChartSource,
  ReplaySelection,
  ReplaySession,
  ReplayViewRequest,
  SymbolName,
  Timeframe,
} from '../types';
import { useBinanceCandles } from '../useBinanceCandles';
import { useWorkspacePreference } from '../useWorkspacePreference';
import { DockPanel, PanelActions, PanelDeck, WorkspacePanels, WorkspaceSplitter } from '../WorkspacePanels';
import {
  LazyBoundary,
  chartSources,
  chartTimeframes,
  localSources,
  watchSymbols,
  type TerminalProps,
  type TerminalSource,
} from './shared';

const YahooTerminal = lazy(() => import('../markets/YahooTerminal').then(m => ({ default: m.YahooTerminal })));
const QuoteMonitor = lazy(() => import('../markets/ProviderPanel').then(m => ({ default: m.QuoteMonitor })));
const MarketDepth = lazy(() => import('../MarketDepth').then(m => ({ default: m.MarketDepth })));
const ReplayEvidencePanels = lazy(() =>
  import('../ReplayEvidencePanels').then(m => ({ default: m.ReplayEvidencePanels })),
);
const LondonSetup = lazy(() => import('../LondonSetup').then(m => ({ default: m.LondonSetup })));

const yahooPairs = ['EURUSD', 'GBPUSD', 'USDJPY', 'AUDUSD', 'USDCHF', 'USDCAD', 'NZDUSD'];
function yahooPair(symbol: string) {
  const match = /^([A-Z]{6})(?:[._-][A-Z0-9]+)?$/i.exec(symbol);
  const code = match?.[1].toUpperCase();
  return code && yahooPairs.includes(code) ? code : undefined;
}

type ReplayLoadKind = 'quick' | 'archive' | 'resume';
const archiveReplayLimit = 5000;
const evidenceBookmarksKey = 'tradeforge.workspace.evidence-bookmarks.v1';
type EvidenceBookmark = {
  id: string;
  session_id: string;
  source: ChartSource;
  symbol: string;
  timeframe: Timeframe;
  position: number;
  view: ArchiveViewId;
  instrument: string;
  candle_timeframe: Timeframe;
  time: number;
  cutoff: number;
  utc_time?: number | null;
  created_at: string;
};
function loadEvidenceBookmarks(): EvidenceBookmark[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(evidenceBookmarksKey) ?? '[]');
    if (Array.isArray(parsed))
      return parsed
        .filter(
          (item): item is EvidenceBookmark =>
            Boolean(
              item &&
                typeof item.id === 'string' &&
                typeof item.session_id === 'string' &&
                typeof item.time === 'number' &&
                typeof item.cutoff === 'number',
            ),
        )
        .slice(0, 25)
        .map(item => (item.source === 'MT5' || item.source === 'MT5_SAVED' ? { ...item, utc_time: null } : item));
  } catch {}
  return [];
}

function validLiveResponse(value: CandleResponse, symbol: string, frame: Timeframe) {
  return (
    value?.source === 'MT5' &&
    !value.synthetic &&
    (!value.symbol || value.symbol === symbol) &&
    (!value.timeframe || value.timeframe === frame) &&
    !!value.candles?.length
  );
}

function initialSource(): ChartSource {
  if (mt5Disabled) {
    try {
      const saved = localStorage.getItem('tradeforge.workspace.source');
      const choice = localSources.find(item => item === saved);
      if (choice) return choice;
    } catch {
      /* Storage is optional. Show the source picker. */
    }
  }
  return 'MT5';
}

export default function Terminal(props: TerminalProps) {
  const [viewCount, setViewCount] = useWorkspacePreference('chart-views', '1', paneCounts);
  // Keep the ordinary terminal preference intact across offline launch and exit.
  const [source, setSource] = useWorkspacePreference<TerminalSource>(
    mt5Disabled ? 'offline-source' : 'source',
    initialSource(),
    chartSources,
  );
  const [brokerSymbol, setBrokerSymbol] = useWorkspacePreference<string>('broker-symbol', 'EURUSD');
  const [ignoreLocation, ignore] = useState<typeof props.initialLocation>();
  const [manualPair, setManualPair] = useState(
    () => yahooPair(readDeskSetting('tf.yahoo.fx.pair') ?? '') ?? yahooPair(brokerSymbol) ?? 'EURUSD',
  );
  const requested = props.initialLocation?.source;
  useEffect(() => {
    if (mt5Disabled && requested) setSource(requested);
    else if (props.initialLocation && source === 'YAHOO') setSource(requested ?? 'MT5');
  }, [props.initialLocation, requested, setSource]);
  if (mt5Disabled && !chartSources.includes(source)) {
    return (
      <section className="card" aria-label="Offline market data" style={{ padding: '1rem' }}>
        <h3>{offlineMessage}</h3>
        <p>Choose an imported archive or explicitly start a synthetic chart. No live prices are available.</p>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          <button type="button" className="btn btn-secondary" onClick={() => setSource('MT5_SAVED')}>
            Saved MT5
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => setSource('DUKASCOPY_SAVED')}>
            Saved Dukascopy
          </button>
          <button type="button" className="btn btn-outline" onClick={() => setSource('DEMO')}>
            Use synthetic demo
          </button>
        </div>
        <p className="muted">Use Data Library to inspect imported partitions and their coverage.</p>
      </section>
    );
  }
  function selectPair(value: string) {
    setManualPair(value);
    saveDeskSetting('tf.yahoo.fx.pair', value);
  }
  function sourcePicker(symbol: string) {
    return (
      <Select
        label="Market data source"
        value={source}
        options={chartSources}
        onChange={next => {
          if (next === 'YAHOO') {
            ignore(props.initialLocation);
            selectPair(yahooPair(symbol) ?? manualPair);
          }
          if (source === 'YAHOO' && next === 'MT5' && yahooPair(brokerSymbol) !== manualPair) setBrokerSymbol(manualPair);
          setSource(next as TerminalSource);
        }}
      />
    );
  }
  if (source === 'YAHOO')
    return (
      <LazyBoundary label="Yahoo terminal">
        <YahooTerminal
          pair={manualPair}
          onPair={selectPair}
          active={props.active !== false}
          viewCount={viewCount}
          setViewCount={setViewCount}
          picker={sourcePicker(manualPair)}
        />
      </LazyBoundary>
    );
  return (
    <TerminalChart
      {...props}
      initialLocation={ignoreLocation === props.initialLocation ? undefined : props.initialLocation}
      source={source}
      setSource={setSource}
      brokerSymbol={brokerSymbol}
      viewCount={viewCount}
      setViewCount={setViewCount}
      setBrokerSymbol={setBrokerSymbol}
      sourcePicker={sourcePicker}
    />
  );
}

function TerminalChart({
  expanded = false,
  active = true,
  onPlan,
  onSignal,
  initialLocation,
  onChartLesson,
  onLeaveDecision,
  onJournalReturn,
  source,
  setSource,
  brokerSymbol,
  setBrokerSymbol,
  sourcePicker,
  viewCount,
  setViewCount,
}: TerminalProps &
  PaneLayout & {
    source: ChartSource;
    setSource: (value: ChartSource) => void;
    brokerSymbol: string;
    setBrokerSymbol: React.Dispatch<React.SetStateAction<string>>;
    sourcePicker: (symbol: string) => React.ReactNode;
  }) {
  const [strip, setStrip] = useState<HTMLDivElement | null>(null);
  const [mobileControls, setMobileControls] = useState(false);
  const [surface, setSurface] = useState<'layers' | 'sessions' | 'decision' | 'inspector'>();
  useLayoutEffect(() => {
    if (!active) setSurface(undefined);
  }, [active]);
  const [journalRevision, setJournalRevision] = useState(0);
  const captureButton = useRef<HTMLButtonElement>(null);
  const terminalClock = useTimestampFormat();
  const [planPrices, setPlanPrices] = useState<string[]>([]);
  const [captureState, setCaptureState] = useState<{
    generation: object;
    saving: boolean;
    id?: string;
    status?: string;
  }>();
  const liveCaptureGeneration = useRef<object | null>(null);
  const captureSequence = useRef(0);
  const { zone } = useTimezone();
  const [forexSymbol, setSymbol] = useWorkspacePreference<SymbolName>('forex-symbol', 'EURUSD', watchSymbols);
  const [timeframe, setTimeframe] = useWorkspacePreference<Timeframe>('timeframe', 'M5', chartTimeframes);
  const [selectedRange, setRange] = useState<CandleRange | undefined>(initialLocation?.range);
  const [draftDirty, setDraftDirty] = useState(false);
  const savedSource = source === 'MT5_SAVED' || source === 'DUKASCOPY_SAVED';
  const rangeDirty = savedSource && draftDirty;
  const isBinance = source === 'BINANCE_SPOT';
  const symbol = isBinance ? 'BTCUSDT' : source === 'MT5' ? brokerSymbol : forexSymbol;
  const [comparisonPreference, setComparisonSymbol] = useWorkspacePreference<string>('chart-comparison', 'auto');
  const comparisonSymbol =
    comparisonPreference === 'auto'
      ? symbol === 'EURUSD' && timeframe === 'M5' && (savedSource || source === 'MT5')
        ? 'GBPUSD'
        : 'none'
      : comparisonPreference;
  const range = useMemo(() => {
    if (!savedSource) return undefined;
    if (
      selectedRange?.coverage_selection &&
      (source !== 'DUKASCOPY_SAVED' || forexSymbol !== 'EURUSD' || timeframe !== 'M5' || comparisonSymbol !== 'GBPUSD')
    ) {
      return { start: selectedRange.start, end: selectedRange.end, range_domain: 'UTC' as const };
    }
    return selectedRange;
  }, [savedSource, selectedRange, source, forexSymbol, timeframe, comparisonSymbol]);
  const exactEvidence = Boolean(
    initialLocation?.evidencePath &&
      initialLocation.symbol === forexSymbol &&
      initialLocation.timeframe === timeframe &&
      initialLocation.source === source &&
      initialLocation.range === range,
  );
  useEffect(() => {
    if (!initialLocation?.symbol && !initialLocation?.brokerSymbol) return;
    if (initialLocation.source && !mt5Disabled) setSource(initialLocation.source);
    else if (!initialLocation.source && source === 'BINANCE_SPOT') setSource('MT5');
    if (initialLocation.timeframe) setTimeframe(initialLocation.timeframe);
    setRange(initialLocation.range);
    if (initialLocation.pairedCoverage) setComparisonSymbol('GBPUSD');
    const market = initialLocation.brokerSymbol ?? initialLocation.symbol;
    if (market) setBrokerSymbol(market);
    if (initialLocation.symbol) setSymbol(initialLocation.symbol);
  }, [initialLocation]);
  const [instruments, setInstruments] = useState<BrokerSymbol[]>([]);
  const [symbolError, setSymbolError] = useState('');
  const [directoryRetry, reloadDirectory] = useState(0);
  const [pollError, setPollError] = useState('');
  const [sessionZones, setSessionZones] = useState<Record<string, Drawing>>({});
  const updateZone = useCallback((id: string, drawing?: Drawing) => {
    setSessionZones(current => {
      if (drawing) return { ...current, [id]: drawing };
      if (!current[id]) return current;
      const next = { ...current };
      delete next[id];
      return next;
    });
  }, []);
  const digits =
    instruments.find(item => item.name === symbol)?.digits ?? (isBinance ? 2 : symbol === 'EURUSD' || symbol === 'GBPUSD' ? 5 : 3);
  const [data, setData] = useState<CandleResponse | null>(null);
  const dataRef = useRef<CandleResponse | null>(null);
  useLayoutEffect(() => {
    dataRef.current = data;
  }, [data]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(true);
  const [refreshCount, setRefreshCount] = useState(0);
  const [link] = useState(() => new ChartLink());
  const [linkCrosshair, setLinkCrosshair] = useWorkspacePreference('link-crosshair', 'off', ['on', 'off']);
  const [linkRange, setLinkRange] = useWorkspacePreference('link-range', 'off', ['on', 'off']);
  const [linkZoom, setLinkZoom] = useWorkspacePreference('link-zoom', 'off', ['on', 'off']);
  const [linkInstrument, setLinkInstrument] = useWorkspacePreference('link-instrument', 'off', ['on', 'off']);
  const [linkTimeframe, setLinkTimeframe] = useWorkspacePreference('link-timeframe', 'off', ['on', 'off']);
  const [linkReplay, setLinkReplay] = useWorkspacePreference('link-replay', 'on', ['on', 'off']);
  link.options = { crosshair: linkCrosshair === 'on', range: linkRange === 'on', zoom: linkZoom === 'on' };

  const [showSmt, setShowSmt] = useWorkspacePreference('show-smt', 'on', ['on', 'off']);
  const [smtWidth, setSmtWidth] = useWorkspacePreference<string>('smt-width', '3');
  const [smtAlignment, setSmtAlignment] = useWorkspacePreference<string>('smt-alignment', '0');
  const [smtTolerance, setSmtTolerance] = useWorkspacePreference<string>('smt-tolerance', '0.5');
  const [smtConfirmation, setSmtConfirmation] = useWorkspacePreference<string>('smt-confirmation', '1');
  const [placement, setPlacement] = useWorkspacePreference<ComparisonPlacement>('comparison-placement', 'Overlay', [
    'Overlay',
    'New pane',
  ]);
  const [levels, setLevels] = useState<ChartLevel[]>([]);
  const [levelHistory, setLevelHistory] = useState<{ undo: ChartLevel[][]; redo: ChartLevel[][] }>({ undo: [], redo: [] });
  const [replayIndex, setReplayIndex] = useState<number | null>(null);
  const [loadedReplay, setLoadedReplay] = useState<{
    generation: object;
    session: ReplaySession;
    comparisonOverride?: 'Auto' | 'Positive' | 'Inverse';
  }>();
  const [londonNote, setLondonNote] = useState<{
    session: string;
    at: number;
    open: number;
    note: string;
    side: string;
    eligible: boolean;
  }>();
  const [replaySelection, setReplaySelection] = useState<ReplaySelection>();
  const [evidenceBookmarks, setEvidenceBookmarks] = useState<EvidenceBookmark[]>(loadEvidenceBookmarks);
  const [bookmarkStatus, setBookmarkStatus] = useState('');
  const restoreRequest = useRef<EvidenceBookmark | undefined>(undefined);
  const [restoreSequence, setRestoreSequence] = useState(0);
  const checkpointPending = useRef(false);
  const [replayBusy, setReplayBusy] = useState<ReplayLoadKind>();
  const [replayError, setReplayError] = useState<{ kind: ReplayLoadKind; message: string; recovery?: ReplayViewRequest[] }>();
  const replayLoadSequence = useRef(0);
  const replayPending = useRef(false);
  const [savedReplays, setSavedReplays] = useState<{ id: string; position: number; updated_at: string }[]>([]);
  const replayListSequence = useRef(0);
  const [quotes, setQuotes] = useState<Record<string, number | null>>({});
  const [mt5Transport, setMt5Transport] = useState<Mt5TransportMode>('idle');
  const replayActiveRef = useRef(false);
  const indicatorScope = JSON.stringify([source, symbol, timeframe, range]);
  const primaryLoadGeneration = useMemo(
    () => ({}),
    [symbol, timeframe, source, expanded, refreshCount, range, initialLocation, exactEvidence, restoreSequence],
  );
  const replaySession = loadedReplay?.generation === primaryLoadGeneration ? loadedReplay.session : undefined;
  const replayData = replaySession?.market;
  const replayActive = replayIndex !== null && Boolean(replayData);
  const restoredRequest = replayActive ? replaySession?.request : undefined;
  const restoredBounds =
    restoredRequest &&
    ((restoredRequest.start ?? undefined) !== range?.start ||
      (restoredRequest.end ?? undefined) !== range?.end ||
      restoredRequest.range_domain !== range?.range_domain);
  const replayArchive = replayActive && Boolean(replaySession?.request?.window_bars);
  const invalidateReplayLoad = useCallback(() => {
    replayLoadSequence.current++;
    replayPending.current = false;
    setReplayBusy(undefined);
    setReplayError(undefined);
  }, []);
  useLayoutEffect(() => {
    invalidateReplayLoad();
    return () => {
      replayLoadSequence.current++;
      replayPending.current = false;
    };
  }, [primaryLoadGeneration, viewCount, comparisonSymbol, linkReplay, linkInstrument, linkTimeframe, invalidateReplayLoad]);
  const [loadedPrimaryGeneration, setLoadedPrimaryGeneration] = useState<object>();
  const [loadedIndicatorScope, setLoadedIndicatorScope] = useState('');
  const [outage, setOutage] = useState<{
    generation: object;
    message: string;
    attempt: number;
    pending: boolean;
    pair?: string;
  }>();
  const issued = source === 'MT5' && !exactEvidence && !replayActive && outage?.generation === primaryLoadGeneration ? outage : undefined;
  const retryDelay = issued ? Math.min(30, 5 * 2 ** Math.min(issued.attempt, 3)) : 5;
  const disconnected = useCallback(
    (message: string, previous?: CandleResponse | null) => {
      const pair = previous?.is_forex === false ? undefined : yahooPair(previous?.forex_currencies?.join('') ?? symbol);
      setData(null);
      setQuotes({});
      setPollError('');
      setOutage({ generation: primaryLoadGeneration, message, pair, attempt: 0, pending: false });
    },
    [primaryLoadGeneration, symbol],
  );
  const refreshCandles = useCallback(() => setRefreshCount(n => n + 1), []);
  const live = useBinanceCandles(isBinance && active, timeframe, refreshCandles);
  const historical = useMemo(() => (data?.source === source ? data.candles : []), [data, source]);
  const liveRows = live?.candles ?? [];
  const candles =
    isBinance && liveRows.length
      ? [...new Map([...historical, ...liveRows].map(row => [row.time, row])).values()]
          .sort((a, b) => a.time - b.time)
          .slice(-600)
      : historical;
  const replayLinked = replayArchive || linkReplay === 'on';
  const replayStep = frameMinutes[timeframe] * 60;
  const archiveCutoff = replayArchive && replayIndex !== null ? replayData?.replay_cutoffs?.[replayIndex] : undefined;
  const rawVisibleCandles = useMemo(() => {
    if (!replayData || replayIndex === null) return candles;
    return archiveCutoff === undefined
      ? replayData.candles.slice(0, replayIndex + 1)
      : visibleAt(replayData.candles, archiveCutoff, replayStep);
  }, [replayData, replayIndex, candles, archiveCutoff, replayStep]);
  const visibleCandles = useStableCandles(rawVisibleCandles);
  const cutoff =
    archiveCutoff ??
    (replayActive
      ? visibleCandles.reduce((known, bar) => Math.max(known, bar.time + replayStep, bar.available_at ?? 0), 0)
      : undefined);
  const brokerReplay = (source === 'MT5' || source === 'MT5_SAVED') && replayActive;
  const boundaryBar = visibleCandles.at(-1);
  // Chart coordinates remain native. A missing projection cannot authorize a frozen decision.
  const decisionCutoff = brokerReplay
    ? archiveCutoff !== undefined && replayIndex !== null
      ? replayData?.replay_cutoffs_utc?.[replayIndex] ?? null
      : replayAvailability(boundaryBar, replayStep, true)
    : cutoff;
  const unverifiedDecision = brokerReplay && decisionCutoff == null;
  const cutoffLabel =
    unverifiedDecision && cutoff != null
      ? replayTime(undefined, cutoff, true)
      : decisionCutoff != null
        ? terminalClock(decisionCutoff * 1000) + ' · ' + zone
        : '';
  const companionScope = (view: '2' | '3' | '4') => {
    const pane = replayArchive ? replaySession?.views[view] : undefined;
    return {
      scope: pane && 'candles' in pane ? `${source}:${pane.symbol}:${pane.timeframe}` : '',
      candles: pane && 'candles' in pane ? pane.candles : undefined,
      step: pane ? frameMinutes[pane.timeframe] * 60 : replayStep,
    };
  };
  const drawingBooks = usePaneDrawingBooks(
    cutoff,
    {
      scope: expanded ? `${source}:${symbol}:${timeframe}` : '',
      candles: replayArchive ? replayData?.candles : undefined,
      step: replayStep,
    },
    companionScope('2'),
    companionScope('3'),
    companionScope('4'),
  );
  const drawingBook = drawingBooks.primary;
  const { interaction, setInteraction } = drawingBook;
  const picking = interaction.mode === 'plan';
  const picked = picking ? interaction.prices : planPrices;
  useEffect(() => {
    if (source !== 'MT5') return;
    let active = true;
    api
      .brokerSymbols()
      .then(items => {
        if (!active) return;
        setSymbolError('');
        setInstruments(items);
        setBrokerSymbol(current =>
          items.some(item => item.name === current)
            ? current
            : items.find(item => yahooPair(current) && yahooPair(item.name) === yahooPair(current))?.name ?? current,
        );
      })
      .catch(error => {
        if (active) setSymbolError(error.message);
      });
    return () => {
      active = false;
    };
  }, [source, refreshCount, directoryRetry]);
  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setOutage(undefined);
    setError('');
    setPollError('');
    setData(null);
    setReplayIndex(null);
    setLoadedReplay(undefined);
    setReplaySelection(undefined);
    setPlanPrices([]);
    setInteraction(current => (current.mode === 'plan' ? { mode: 'navigate' } : current));
    const pendingRestore = restoreRequest.current;
    const decision =
      pendingRestore &&
      pendingRestore.symbol === symbol &&
      pendingRestore.source === source &&
      pendingRestore.timeframe === timeframe
        ? {
            session_id: pendingRestore.session_id,
            position: pendingRestore.position,
            view: pendingRestore.view,
            time: pendingRestore.time,
          }
        : initialLocation?.decision;
    if (
      decision &&
      (pendingRestore ||
        (initialLocation &&
          symbol === initialLocation.symbol &&
          source === initialLocation.source &&
          timeframe === initialLocation.timeframe))
    ) {
      api
        .replay(decision.session_id, { signal: controller.signal })
        .then(session => {
          if (controller.signal.aborted) return;
          setLoadedReplay({ generation: primaryLoadGeneration, session });
          setReplaySelection({ view: decision.view, time: decision.time });
          setReplayIndex(decision.position);
          if (restoreRequest.current === pendingRestore) restoreRequest.current = undefined;
        })
        .catch(e => {
          if (!controller.signal.aborted) setError(e.message);
        })
        .finally(() => {
          if (!controller.signal.aborted) setBusy(false);
        });
      return () => {
        controller.abort();
      };
    }
    (exactEvidence
      ? api.get<CandleResponse>(initialLocation!.evidencePath!, { signal: controller.signal })
      : api.candles(symbol, timeframe, source, expanded ? 600 : 200, source === 'MT5', range, { signal: controller.signal })
    )
      .then(main => {
        if (controller.signal.aborted) return;
        if (source === 'MT5' && !exactEvidence && !validLiveResponse(main, symbol, timeframe)) {
          disconnected('No usable MT5 candles received.');
          return;
        }
        setData(main);
        setLoadedIndicatorScope(indicatorScope);
        setLoadedPrimaryGeneration(primaryLoadGeneration);
      })
      .catch(e => {
        if (controller.signal.aborted) return;
        if (source === 'MT5' && !exactEvidence) disconnected(e.message);
        else {
          setError(e.message);
          setData(null);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => {
      controller.abort();
    };
  }, [symbol, timeframe, source, expanded, refreshCount, range, initialLocation, exactEvidence, primaryLoadGeneration]);
  // Keep the failed chart generation pinned. Retry only this feed and restore
  // a full window before resubscribing, so an outage cannot leave a price gap.
  const retryNow = useCallback(() => {
    setOutage(current => (current && !current.pending ? { ...current, pending: true } : current));
  }, []);
  useEffect(() => {
    if (!issued || !active) return;
    if (!issued.pending) {
      const timer = window.setTimeout(retryNow, retryDelay * 1000);
      return () => window.clearTimeout(timer);
    }
    let cancelled = false;
    api
      .candles(symbol, timeframe, 'MT5', expanded ? 600 : 200, true)
      .then(main => {
        if (cancelled) return;
        if (!validLiveResponse(main, symbol, timeframe)) throw Error('No usable MT5 candles received.');
        setData(main);
        setLoadedIndicatorScope(indicatorScope);
        setLoadedPrimaryGeneration(primaryLoadGeneration);
        setError('');
        setPollError('');
        setOutage(undefined);
        reloadDirectory(n => n + 1);
      })
      .catch(e => {
        if (!cancelled) setOutage({ ...issued, attempt: issued.attempt + 1, pending: false, message: e.message });
      });
    return () => {
      cancelled = true;
    };
  }, [issued, active, retryNow, retryDelay, primaryLoadGeneration, symbol, timeframe, expanded, indicatorScope]);
  useEffect(() => {
    replayActiveRef.current = replayIndex !== null;
  }, [replayIndex]);
  useEffect(() => {
    if (!active || source !== 'MT5' || issued || busy || error || replayIndex !== null || exactEvidence || loadedPrimaryGeneration !== primaryLoadGeneration) {
      setMt5Transport('idle');
      return;
    }
    let subscribed = true;
    const stop = subscribeMt5Live({
      symbol,
      timeframe,
      limit: 10,
      includeLatest: true,
      quoteSymbols: expanded ? watchSymbols : [],
      onCandles: update => {
        if (!subscribed || replayActiveRef.current) return;
        if (!validLiveResponse(update, symbol, timeframe)) {
          disconnected('No usable MT5 candles received.', dataRef.current);
          return;
        }
        setPollError('');
        setData(current => {
          const next = mergeMt5Candles(current, update, expanded ? 600 : 200);
          return next === undefined ? current : next;
        });
      },
      onQuotes: next => {
        if (!subscribed || replayActiveRef.current) return;
        setQuotes(next);
      },
      onError: message => {
        if (!subscribed || replayActiveRef.current) return;
        disconnected(message, dataRef.current);
      },
      onTransportChange: mode => {
        if (subscribed) setMt5Transport(mode);
      },
    });
    return () => {
      subscribed = false;
      stop();
    };
  }, [active, source, symbol, timeframe, busy, error, replayIndex, expanded, issued, disconnected, exactEvidence, loadedPrimaryGeneration, primaryLoadGeneration]);
  useEffect(() => {
    if (!expanded) {
      setQuotes({});
      return;
    }
    if (source !== 'DEMO') {
      if (source !== 'MT5') setQuotes({});
      return;
    }
    setQuotes({});
    let active = true;
    void Promise.all(
      watchSymbols.map(async s => {
        try {
          const q = await api.quote(s, 'DEMO');
          return [s, q.bid] as const;
        } catch {
          return [s, null] as const;
        }
      }),
    ).then(entries => {
      if (active) setQuotes(Object.fromEntries(entries));
    });
    return () => {
      active = false;
    };
  }, [expanded, source]);
  useEffect(() => {
    if (!expanded) return;
    setLevelHistory({ undo: [], redo: [] });
    try {
      const raw = window.localStorage.getItem(`tf-levels:${source}:${symbol}:${timeframe}`);
      const arr = raw ? JSON.parse(raw) : [];
      setLevels(Array.isArray(arr) ? arr.filter((v: ChartLevel) => typeof v.price === 'number' && Number.isFinite(v.price)).slice(0, 50) : []);
    } catch {
      setLevels([]);
    }
  }, [expanded, source, symbol, timeframe]);
  const writeLevels = (next: ChartLevel[]) => {
    setLevels(next);
    try {
      window.localStorage.setItem(`tf-levels:${source}:${symbol}:${timeframe}`, JSON.stringify(next));
    } catch {
      /* Browser storage unavailable */
    }
  };
  const changeLevels = (next: ChartLevel[]) => {
    setLevelHistory({ undo: [...levelHistory.undo, levels].slice(-25), redo: [] });
    writeLevels(next);
  };
  const addLevel = (price: number) => {
    if (!Number.isFinite(price) || levels.length >= 50) return;
    changeLevels([...levels, { id: crypto.randomUUID(), price: Number(price.toFixed(digits)) }]);
    setInteraction({ mode: 'navigate' });
  };
  const clearLevels = () => {
    if (window.confirm('Remove all horizontal levels from this chart?')) changeLevels([]);
  };
  const undoLevels = () => {
    const next = levelHistory.undo.at(-1);
    if (!next) return;
    setLevelHistory({ undo: levelHistory.undo.slice(0, -1), redo: [...levelHistory.redo, levels] });
    writeLevels(next);
  };
  const redoLevels = () => {
    const next = levelHistory.redo.at(-1);
    if (!next) return;
    setLevelHistory({ undo: [...levelHistory.undo, levels], redo: levelHistory.redo.slice(0, -1) });
    writeLevels(next);
  };
  const indicatorCandles = !replayActive && data?.latest_unconfirmed ? visibleCandles.slice(0, -1) : visibleCandles;
  const last = visibleCandles.at(-1);
  const first = visibleCandles[0];
  const change = last && first ? ((last.close - first.open) / first.open) * 100 : 0;
  const previewReady = loadedPrimaryGeneration === primaryLoadGeneration && !busy && !error;
  // Freeze verifies the applied bounds independently, including ranges too large to preview.
  const canFreeze = !rangeDirty && Boolean(range);
  const canReplay =
    !rangeDirty && previewReady && expanded && !isBinance && Boolean(data && data.candles.length > (data.latest_unconfirmed ? 1 : 0));
  const replayOptions = useCallback(() => {
    if (!expanded || isBinance) return;
    const sequence = ++replayListSequence.current;
    api
      .replays(symbol, timeframe, source)
      .then(value => {
        if (replayListSequence.current === sequence) setSavedReplays(value);
      })
      .catch(() => {
        if (replayListSequence.current === sequence) setSavedReplays([]);
      });
  }, [symbol, timeframe, source, expanded, isBinance]);
  useLayoutEffect(() => {
    setSavedReplays([]);
    replayOptions();
    return () => {
      replayListSequence.current++;
    };
  }, [replayOptions]);
  async function loadReplay(kind: ReplayLoadKind, id?: string, recovery?: ReplayViewRequest[]) {
    if (replayPending.current || rangeDirty || (kind === 'quick' && !canReplay) || (kind === 'archive' && !canFreeze)) return;
    const sequence = ++replayLoadSequence.current;
    const isCurrent = () => replayLoadSequence.current === sequence;
    replayPending.current = true;
    setReplayBusy(kind);
    setReplayError(undefined);
    const views: ReplayViewRequest[] = [];
    try {
      if (compare) views.push({ view: 'comparison', symbol: compare, timeframe });
      if (kind === 'archive' || linkReplay === 'on')
        for (let number = 2; number <= Number(viewCount); number++) {
          const preference = (key: string) => {
            try {
              return localStorage.getItem('tradeforge.workspace.' + key);
            } catch {
              return null;
            }
          };
          const saved = preference(`view-${number}-symbol`) ?? '';
          const selectedFrame = preference(number === 2 ? 'secondary-timeframe' : `view-${number}-frame`) as Timeframe | null;
          const frame = selectedFrame && chartTimeframes.includes(selectedFrame) ? selectedFrame : number === 2 ? 'H1' : number === 3 ? 'M15' : 'H4';
          views.push({
            view: String(number),
            symbol: linkInstrument === 'on' || !options.includes(saved) ? symbol : saved,
            timeframe: linkTimeframe === 'on' ? timeframe : frame,
          });
        }
      const session = id
        ? await api.replay(id)
        : await api.startReplay(
            symbol,
            timeframe,
            source,
            recovery ?? views,
            range,
            kind === 'archive' ? archiveReplayLimit : undefined,
            compare && validRules ? baseRules : undefined,
          );
      if (!isCurrent()) return;
      if (!session.market.candles.length) throw new Error('No completed replay candles in this range.');
      if (kind === 'archive' && (session.request?.window_bars !== archiveReplayLimit || !session.market.replay_cutoffs?.length)) {
        throw new Error('The API did not return the archive replay window. Restart the API and try again.');
      }
      const lastIndex = (session.market.replay_cutoffs?.length ?? session.market.candles.length) - 1;
      setLoadedReplay({ generation: primaryLoadGeneration, session });
      setReplaySelection(session.checkpoint?.selected ?? undefined);
      setReplayIndex(session.checkpoint?.position ?? (session.request?.window_bars ? lastIndex : Math.floor(lastIndex * 0.6)));
    } catch (failure) {
      if (isCurrent())
        setReplayError({
          kind,
          message: (failure as Error).message,
          recovery:
            kind === 'quick' && range && failure instanceof ApiError && failure.replayError === 'NON_PREFIX_RECEIPTS'
              ? views
              : undefined,
        });
    } finally {
      if (isCurrent()) {
        replayPending.current = false;
        setReplayBusy(undefined);
      }
    }
  }
  const archivePanes = useMemo<ArchivePane[]>(() => {
    if (!replayArchive || !replaySession) return [];
    return ([...archiveViewIds, 'comparison'] as const).flatMap(view => {
      const data = view === 'primary' ? { ...replaySession.market, symbol, timeframe } : replaySession.views[view];
      return data ? [{ view, data }] : [];
    });
  }, [replayArchive, replaySession, symbol, timeframe]);
  useEffect(() => {
    if (replayArchive && initialLocation?.decision && window.matchMedia('(max-width: 800px)').matches) setSurface('inspector');
  }, [replayArchive, initialLocation?.sequence]);
  const chartViewCount = replayArchive
    ? Math.max(1, ...archivePanes.map(({ view }) => (view === 'primary' || view === 'comparison' ? 1 : Number(view))))
    : Number(viewCount);
  const inspectedPane = archivePanes.find(({ view }) => view === replaySelection?.view) ?? archivePanes[0];
  const drawingView = inspectedPane?.view ?? 'primary';
  const activeBook = drawingView === 'comparison' ? undefined : drawingBooks[drawingView];
  const drawingDestination = inspectedPane && `${replayPaneName(drawingView)} · ${inspectedPane.data.symbol} ${inspectedPane.data.timeframe}`;
  // Cancel an unfinished gesture when the operator leaves its pane. Committed writes
  // still resolve against the originating book and chart market.
  useLayoutEffect(() => () => activeBook?.setEdit(undefined), [drawingView, activeBook?.setEdit]);
  const inspectionFeed = inspectedPane && 'candles' in inspectedPane.data ? inspectedPane.data : undefined;
  const inspectedTime = replaySelection && replaySelection.view === inspectedPane?.view ? replaySelection.time : undefined;
  const inspectionCandles = useMemo(() => {
    if (!inspectedPane || !inspectionFeed || archiveCutoff === undefined) return [];
    if (inspectedPane.view === 'primary') return visibleCandles;
    return visibleAt(inspectionFeed.candles, archiveCutoff, frameMinutes[inspectionFeed.timeframe] * 60);
  }, [inspectedPane, inspectionFeed, archiveCutoff, visibleCandles]);
  const selectedVisibleTime =
    inspectedTime !== undefined && inspectionCandles.some(bar => bar.time === inspectedTime) ? inspectedTime : undefined;
  const selectInspectionPane = useCallback(
    (view: ArchiveViewId) => {
      const pane = archivePanes.find(item => item.view === view)?.data;
      if (!pane || 'error' in pane || archiveCutoff === undefined) return;
      const bar = visibleAt(pane.candles, archiveCutoff, frameMinutes[pane.timeframe] * 60).at(-1) ?? pane.candles[0];
      if (bar) setReplaySelection({ view, time: bar.time });
    },
    [archivePanes, archiveCutoff],
  );
  const toggleLevel = useCallback(() => {
    if (levels.length >= 50) return;
    if (drawingView !== 'primary') selectInspectionPane('primary');
    setInteraction(current => ({ mode: current.mode === 'level' ? 'navigate' : 'level' }));
  }, [levels.length, drawingView, selectInspectionPane, setInteraction]);
  const primaryDrawings = useMemo(
    () => [...drawingBook.items, ...Object.values(sessionZones).filter(zone => drawingBook.eligible(zone.anchors))],
    [drawingBook.items, drawingBook.eligible, sessionZones],
  );
  const [armedTool, setArmedTool] = useState<DrawingTool>();
  useLayoutEffect(() => {
    if (activeBook?.interaction.mode !== 'navigate') setArmedTool(undefined);
  }, [activeBook?.interaction.mode]);
  const [lastTool, setLastTool] = useWorkspacePreference<DrawingTool>(
    'drawing-tool',
    'trend',
    Object.keys(drawingTools) as DrawingTool[],
  );
  const railPicker = useRef<HTMLDetailsElement>(null);
  const [toolQuery, setToolQuery] = useState('');
  const toolGroups = drawingToolGroups
    .map(group => ({
      ...group,
      tools: group.tools.filter(kind => (group.label + ' ' + drawingTools[kind][0]).toLowerCase().includes(toolQuery.trim().toLowerCase())),
    }))
    .filter(group => group.tools.length);
  const chartZone = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const picker = railPicker.current;
    if (!picker) return;
    const dismiss = (event: Event) => {
      if (picker.open && event.target instanceof Node && !picker.contains(event.target)) picker.open = false;
    };
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('focusin', dismiss);
    return () => {
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('focusin', dismiss);
    };
  }, []);
  const cannotDraw = !activeBook?.current || activeBook.saving || activeBook.conflict || activeBook.atCapacity;
  function armTool(kind: DrawingTool) {
    activeBook?.setEdit(undefined);
    setLastTool(kind);
    setArmedTool(kind);
    if (railPicker.current) railPicker.current.open = false;
  }
  function paneTool(view: Exclude<ArchiveViewId, 'comparison'>) {
    const book = drawingBooks[view];
    return armedTool && book.current && !book.saving && !book.conflict && !book.atCapacity
      ? {
          kind: armedTool,
          claim: (time: number) => {
            setArmedTool(undefined);
            if (replayArchive) setReplaySelection({ view, time });
          },
        }
      : undefined;
  }
  function inspectPlot(view: ArchiveViewId, time: number) {
    if (activeBook?.edit && view !== drawingView) return;
    setReplaySelection({ view, time });
  }
  useEffect(() => {
    setArmedTool(undefined);
  }, [source, symbol, timeframe, replaySession?.id]);
  const primaryProps = drawingChartProps(drawingBook, digits, drawingView === 'primary', paneTool('primary'));
  const indicatorFeed = replayActive ? replayData : data;
  const strictSmtCutoff =
    cutoff ??
    Math.min(
      Math.floor(Date.now() / 1000),
      Math.max((indicatorCandles.at(-1)?.time ?? 0) + frameMinutes[timeframe] * 60, indicatorCandles.at(-1)?.available_at ?? 0),
    );
  const indicator = useChartIndicator(
    expanded && !isBinance && (replayActive || (!busy && !error && indicatorScope === loadedIndicatorScope)),
    indicatorCandles,
    source,
    timeframe,
    symbol,
    cutoff,
    indicatorFeed ?? undefined,
    replayActive,
    initialLocation,
  );
  const sessionRows = indicator.sessionInput?.rows ?? indicatorCandles;
  const sessionAxis = indicator.sessionInput?.chartTimes;
  const drawSessionZone = useCallback(
    (id: string, drawing?: Drawing) => {
      if (!drawing || !sessionAxis) return updateZone(id, drawing);
      const anchors = drawing.anchors.flatMap(anchor => {
        const time = sessionAxis.get(anchor.time);
        return time === undefined ? [] : [{ ...anchor, time }];
      });
      updateZone(id, anchors.length === drawing.anchors.length ? { ...drawing, anchors } : undefined);
    },
    [sessionAxis, updateZone],
  );
  const options = [
    ...new Set([
      symbol,
      ...(isBinance ? [] : source === 'MT5' ? (instruments.length ? instruments.map(item => item.name) : watchSymbols) : watchSymbols),
    ]),
  ];
  const returningToDecision =
    initialLocation?.decision &&
    initialLocation.symbol === symbol &&
    initialLocation.source === source &&
    initialLocation.timeframe === timeframe;
  const compare = replaySession
    ? replaySession.views.comparison?.symbol ?? ''
    : !issued && !returningToDecision && expanded && comparisonSymbol !== symbol && options.includes(comparisonSymbol)
      ? comparisonSymbol
      : '';
  const frozenComparison = replaySession?.views.comparison;
  const comparison = useViewCandles(compare, timeframe, source, refreshCount, cutoff, true, range, frozenComparison);
  const feedIdentity = (feed: CandleResponse | null | undefined) =>
    feed && [feed.feed_id, feed.price_basis, feed.dataset_id, feed.partitions?.map(part => [part.id, part.sha256])];
  const frozenPlacement =
    replaySession && initialLocation?.decision?.session_id === replaySession.id ? initialLocation.decision.comparison_placement : undefined;
  const displayedPlacement = frozenPlacement ?? placement;
  const decisionTime = inspectedTime === undefined ? inspectionCandles.at(-1)?.time : selectedVisibleTime;
  const replayCacheRef = useRef<Map<string, ReplaySession>>(new Map());
  const failedReplayIdsRef = useRef<Set<string>>(new Set());
  const bookmarkIdentity = evidenceBookmarks.map(item => `${item.id}:${item.utc_time == null ? 'n' : 'y'}`).join('|');
  useEffect(() => {
    const unresolved = evidenceBookmarks.filter(item => (item.source === 'MT5' || item.source === 'MT5_SAVED') && item.utc_time == null);
    if (!unresolved.length) return;
    const controller = new AbortController();
    const cache = replayCacheRef.current;
    const failed = failedReplayIdsRef.current;
    const fetched = new Map<string, ReplaySession>();
    const cacheSession = (id: string, session: ReplaySession) => {
      if (cache.has(id)) cache.delete(id);
      cache.set(id, session);
      while (cache.size > 30) {
        const oldest = cache.keys().next().value;
        if (oldest === undefined) break;
        cache.delete(oldest);
      }
    };
    const readCached = (id: string) => {
      const hit = cache.get(id);
      if (!hit) return undefined;
      cache.delete(id);
      cache.set(id, hit);
      return hit;
    };
    if (replaySession) {
      failed.delete(replaySession.id);
      cacheSession(replaySession.id, replaySession);
      fetched.set(replaySession.id, replaySession);
    }
    const uniqueIds = [...new Set(unresolved.map(item => item.session_id))];
    const missingIds: string[] = [];
    for (const id of uniqueIds) {
      const hit = fetched.get(id) ?? readCached(id);
      if (hit) fetched.set(id, hit);
      else if (!failed.has(id)) missingIds.push(id);
    }
    let nextIndex = 0;
    const runWorker = async () => {
      while (!controller.signal.aborted && nextIndex < missingIds.length) {
        const id = missingIds[nextIndex++];
        try {
          const session = await api.replay(id, { signal: controller.signal });
          if (!controller.signal.aborted) {
            fetched.set(id, session);
            cacheSession(id, session);
          }
        } catch {
          if (controller.signal.aborted) return;
          if (failed.size >= 100) {
            const oldest = failed.values().next().value;
            if (oldest !== undefined) failed.delete(oldest);
          }
          failed.add(id);
        }
      }
    };
    const workers = Array.from({ length: Math.min(4, missingIds.length) }, () => runWorker());
    void Promise.all(workers).then(() => {
      if (controller.signal.aborted) return;
      const items = evidenceBookmarks.map(item => {
        if ((item.source !== 'MT5' && item.source !== 'MT5_SAVED') || item.utc_time != null) return item;
        const session = fetched.get(item.session_id);
        if (!session) return item;
        const pane = item.view === 'primary' ? session.market : session.views[item.view];
        const context =
          item.view === 'primary'
            ? { symbol: session.request?.symbol ?? session.market.symbol, timeframe: session.request?.timeframe ?? session.market.timeframe }
            : session.views[item.view];
        const bar =
          pane && context && 'candles' in pane && context.symbol === item.instrument && context.timeframe === item.candle_timeframe
            ? pane.candles.find(b => b.time === item.time)
            : undefined;
        return { ...item, utc_time: bar?.session_utc_open ?? null };
      });
      if (!items.some((item, i) => item.utc_time !== evidenceBookmarks[i]?.utc_time)) return;
      setEvidenceBookmarks(items);
      try {
        localStorage.setItem(evidenceBookmarksKey, JSON.stringify(items));
      } catch {}
    });
    return () => {
      controller.abort();
    };
  }, [bookmarkIdentity, replaySession]);
  const decisionReplay =
    replayArchive && replaySession && replayIndex !== null && inspectedPane && decisionTime !== undefined
      ? {
          session_id: replaySession.id,
          position: replayIndex,
          view: inspectedPane.view,
          time: decisionTime,
          ...(compare ? { comparison_placement: displayedPlacement } : {}),
        }
      : undefined;
  const captureKey = JSON.stringify([
    symbol,
    timeframe,
    source,
    range,
    refreshCount,
    expanded,
    exactEvidence ? initialLocation : undefined,
    feedIdentity(isBinance ? undefined : indicatorFeed),
    compare,
    feedIdentity(comparison.feed),
    Boolean(comparison.candles?.length),
    placement,
    chartViewCount,
    replayActive,
    replaySession?.id,
    loadedReplay?.comparisonOverride,
    replayIndex,
    cutoff,
    decisionReplay,
  ]);
  const canSaveCapture =
    !rangeDirty &&
    (!replayArchive || Boolean(decisionReplay)) &&
    (replayActive || (loadedPrimaryGeneration === primaryLoadGeneration && !busy && !error)) &&
    !replayBusy &&
    (Boolean(decisionReplay) ||
      !compare ||
      (savedSource ? Boolean(comparison.feed && comparison.candles?.length) : Boolean(comparison.feed || comparison.error)));
  const captureGeneration = useMemo(() => ({}), [captureKey, primaryLoadGeneration, canSaveCapture]);
  useLayoutEffect(() => {
    liveCaptureGeneration.current = canSaveCapture ? captureGeneration : null;
    return () => {
      liveCaptureGeneration.current = null;
    };
  }, [canSaveCapture, captureGeneration]);
  const currentCapture = canSaveCapture && captureState?.generation === captureGeneration ? captureState : undefined;
  const chartCapture = currentCapture?.id;
  async function saveChartEvidence(png: string) {
    if (liveCaptureGeneration.current !== captureGeneration) return;
    if (rangeDirty || unverifiedDecision) return;
    const sequence = ++captureSequence.current;
    const isCurrent = () => liveCaptureGeneration.current === captureGeneration && captureSequence.current === sequence;
    setCaptureState({ generation: captureGeneration, saving: true, id: chartCapture });
    try {
      const quickSaved = replayActive && savedSource && !replayArchive;
      if (quickSaved && source === 'DUKASCOPY_SAVED' && !compare && !dukascopyBid(replayData)) {
        throw new Error('Cannot verify the saved Dukascopy BID feed. Reload the imported range before saving.');
      }
      const lanes =
        !decisionReplay && savedSource && (compare || quickSaved)
          ? [
              snapshotLane('primary', symbol, timeframe, quickSaved ? replayData : indicatorFeed ?? undefined, visibleCandles),
              ...(compare ? [snapshotLane('comparison', compare, timeframe, comparison.feed, comparison.candles ?? [])] : []),
            ]
          : undefined;
      const replayLanes: ('primary' | 'comparison')[] = ['primary'];
      if (compare && comparison.candles?.length) replayLanes.push('comparison');
      const native = brokerReplay ? cutoff : undefined;
      const saved = await api.saveSnapshot(
        png,
        symbol,
        timeframe,
        source,
        decisionCutoff ?? undefined,
        undefined,
        lanes,
        decisionReplay,
        decisionReplay ? replayLanes : undefined,
        native,
        native !== undefined ? replaySession?.id : undefined,
      );
      if (isCurrent()) setCaptureState({ generation: captureGeneration, saving: false, id: saved.id, status: 'Chart capture saved' });
    } catch (error) {
      if (isCurrent())
        setCaptureState({
          generation: captureGeneration,
          saving: false,
          id: chartCapture,
          status: error instanceof Error ? error.message : 'Chart capture could not be saved',
        });
    }
  }
  async function storeCheckpoint(session: ReplaySession, position: number, bookmarks: number[], selection?: ReplaySelection | null) {
    if (checkpointPending.current) throw new Error('A replay checkpoint is already being saved.');
    const merged = [...new Set([...(session.checkpoint?.bookmarks ?? []), ...bookmarks])].sort((a, b) => a - b);
    if (merged.length > 50) throw new Error('This replay already has 50 bookmarks.');
    checkpointPending.current = true;
    try {
      await api.saveCheckpoint(session.id, position, merged, selection);
      setLoadedReplay(current =>
        current?.session === session
          ? { ...current, session: { ...session, checkpoint: { position, bookmarks: merged, selected: selection } } }
          : current,
      );
      replayOptions();
    } finally {
      checkpointPending.current = false;
    }
  }
  const bookmarkEvidenceRef = useRef<() => Promise<void>>(async () => {});
  useLayoutEffect(() => {
    bookmarkEvidenceRef.current = async () => {
      if (!replayActive || !replaySession || replayIndex === null) return;
      const targetView = inspectedPane?.view ?? 'primary';
      const targetInstrument = inspectedPane?.data.symbol ?? symbol;
      const targetFrame = inspectedPane?.data.timeframe ?? timeframe;
      const targetTime = replayArchive ? decisionTime : visibleCandles.at(-1)?.time;
      const targetCutoff = cutoff ?? (targetTime !== undefined ? targetTime + frameMinutes[targetFrame] * 60 : undefined);
      if (targetTime === undefined || targetCutoff === undefined) {
        setBookmarkStatus('Choose a candle visible at this replay cutoff.');
        return;
      }
      const nextSelection = replayArchive ? { view: targetView, time: targetTime } : undefined;
      const entry: EvidenceBookmark = {
        id: `${replaySession.id}:${replayIndex}:${targetView}:${targetTime}`,
        session_id: replaySession.id,
        source,
        symbol,
        timeframe,
        position: replayIndex,
        view: targetView,
        instrument: targetInstrument,
        candle_timeframe: targetFrame,
        time: targetTime,
        cutoff: targetCutoff,
        ...(brokerReplay
          ? { utc_time: (replayArchive ? inspectionCandles : visibleCandles).find(bar => bar.time === targetTime)?.session_utc_open ?? null }
          : {}),
        created_at: new Date().toISOString(),
      };
      try {
        await storeCheckpoint(replaySession, replayIndex, [replayIndex], nextSelection);
      } catch (reason) {
        setBookmarkStatus(reason instanceof Error ? reason.message : 'Bookmark could not be saved');
        return;
      }
      setEvidenceBookmarks(prev => {
        const updated = [entry, ...prev.filter(item => item.id !== entry.id)].slice(0, 25);
        try {
          localStorage.setItem(evidenceBookmarksKey, JSON.stringify(updated));
        } catch {}
        return updated;
      });
      setBookmarkStatus(
        `Bookmarked ${targetInstrument} ${targetFrame} (${replayPaneName(targetView)}) · candle ${
          brokerReplay
            ? replayTime(
                (replayArchive ? inspectionCandles : visibleCandles).find(bar => bar.time === targetTime),
                targetTime,
                true,
              )
            : terminalClock(targetTime * 1000)
        } · cutoff ${cutoffLabel}`,
      );
    };
  });
  const bookmarkEvidence = useCallback(() => {
    void bookmarkEvidenceRef.current();
  }, []);
  useEffect(() => {
    if (!expanded || !active) return;
    const onKey = (e: KeyboardEvent) => {
      const { insideModal, insideEditable, hasOpenModalDialog } = isEditableOrModalElement(e.target);
      const focusedView = link.focused(drawingView) ?? 'primary';
      const focusedPaneFrozen = replayActive || (focusedView !== 'primary' && linkTimeframe === 'on');
      const canDraw = Boolean(activeBook && !activeBook.saving && !activeBook.conflict && activeBook.current && !activeBook.atCapacity);
      const action = resolveTerminalShortcut({
        defaultPrevented: e.defaultPrevented,
        repeat: e.repeat,
        key: e.key,
        altKey: e.altKey,
        ctrlKey: e.ctrlKey,
        metaKey: e.metaKey,
        shiftKey: e.shiftKey,
        insideModal,
        insideEditable,
        hasOpenModalDialog,
        replayActive,
        focusedPaneFrozen,
        canDraw,
      });
      if (!action) return;
      if (action.type === 'escape') {
        setArmedTool(undefined);
        activeBook?.setInteraction(current => (current.mode === 'navigate' ? current : { mode: 'navigate' }));
        return;
      }
      e.preventDefault();
      if (action.type === 'level') toggleLevel();
      else if (action.type === 'fit') link.fitFocused(drawingView);
      else if (action.type === 'bookmark') bookmarkEvidence();
      else if (action.type === 'tool') armTool(action.tool);
      else if (action.type === 'timeframe') {
        if (focusedView === 'primary') setTimeframe(action.timeframe);
        else link.setFocusedTimeframe(action.timeframe, focusedView);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [expanded, active, activeBook, drawingView, link, linkTimeframe, replayActive, toggleLevel, bookmarkEvidence, setTimeframe]);
  const pinnedRules = replaySession?.request?.smt_rules ?? replaySession?.signal_rules;
  const [manualRelationship, setComparisonMode] = useComparisonMode(source, symbol, compare);
  const baseRules: SmtRules = pinnedRules ?? {
    ...(manualRelationship ? { relationship: manualRelationship } : {}),
    period: Number(smtWidth),
    alignment_bars: Number(smtAlignment),
    tolerance_bps: Number(smtTolerance),
    confirmation_bars: Number(smtConfirmation),
  };
  const canOverrideComparison =
    replayActive && source === 'MT5' && Boolean(replaySession?.request?.smt_rules) && !replaySession?.signal_rules && !replaySession?.request?.london_origin;
  const override = canOverrideComparison ? loadedReplay?.comparisonOverride : undefined;
  const savedMode = baseRules.relationship ? comparisonLabels[baseRules.relationship] : 'Auto';
  const rules: SmtRules = override
    ? { ...baseRules, relationship: override === 'Auto' ? undefined : override === 'Positive' ? 'POSITIVE' : 'INVERSE' }
    : baseRules;
  function changeComparisonMode(mode: string) {
    if (!canOverrideComparison) {
      if (!pinnedRules) setComparisonMode(mode);
      return;
    }
    if (mode !== 'Auto' && mode !== 'Positive' && mode !== 'Inverse') return;
    setLoadedReplay(current =>
      current && current.session === replaySession ? { ...current, comparisonOverride: mode === savedMode ? undefined : mode } : current,
    );
  }
  const ruleInputs = [
    ['Swing width', String(pinnedRules?.period ?? smtWidth), setSmtWidth, 2, 20, 1],
    ['UTC match (bars)', String(pinnedRules?.alignment_bars ?? smtAlignment), setSmtAlignment, 0, 10, 1],
    ['Tolerance (bps)', String(pinnedRules?.tolerance_bps ?? smtTolerance), setSmtTolerance, 0, 100, 0.1],
    ['Confirmation bars', String(pinnedRules?.confirmation_bars ?? smtConfirmation), setSmtConfirmation, 0, 20, 1],
  ] as const;
  const validRules = ruleInputs.every(
    ([, value, , min, max, step]) => value !== '' && Number(value) >= min && Number(value) <= max && (step !== 1 || Number.isInteger(Number(value))),
  );
  const firstFeed = smtFeed(symbol, replayData ?? (data?.source === source ? data : undefined));
  const secondFeed = smtFeed(compare, comparison.feed);
  const missingSmtFeed = source !== 'DEMO' && Boolean(compare) && Boolean(data && comparison.feed) && (!firstFeed || !secondFeed);
  const nativeSmtPair = replayArchive && replayData && frozenComparison && 'candles' in frozenComparison ? [replayData, frozenComparison] : [];
  const smtPartitionLimit = nativeSmtPair.some(feed => (feed.partitions?.length ?? 0) > 50);
  const smtUnaligned = nativeSmtPair.some(({ coverage }) => coverage && (coverage.start % replayStep !== 0 || coverage.end % replayStep !== 0));
  const legacySmtLimit =
    showSmt === 'on'
      ? nativeSmtPair.some(feed => feed.candles.length > 2000)
        ? 'SMT overlay unavailable. Each archive must contain at most 2,000 candles.'
        : smtPartitionLimit
          ? 'SMT overlay unavailable. Each archive must contain at most 50 source partitions.'
          : smtUnaligned
            ? 'SMT overlay unavailable. Archive boundaries must align with the chart timeframe.'
            : undefined
      : undefined;
  const strictSmtLimit = smtPartitionLimit
    ? 'Strict SMT unavailable. Each archive must contain at most 50 source partitions.'
    : nativeSmtPair.some(({ coverage }) => coverage && coverage.end - coverage.start > 10000 * replayStep)
      ? 'Strict SMT unavailable. Each archive must span at most 10,000 UTC candle slots.'
      : smtUnaligned
        ? 'Strict SMT unavailable. Archive boundaries must align with the chart timeframe.'
        : undefined;
  const smt = useSmt(
    indicatorCandles,
    comparison.candles,
    timeframe,
    showSmt === 'on' && !legacySmtLimit && Boolean(compare) && (replayActive || (!busy && !error)) && validRules && (source === 'DEMO' || Boolean(firstFeed && secondFeed)),
    rules,
    firstFeed,
    secondFeed,
    replayActive,
    refreshCount,
    frameMinutes[timeframe] * 60,
  );
  const primaryPlotCandles = useMemo(() => prependSmtHistory(visibleCandles, smt.prefix?.primary), [visibleCandles, smt.prefix?.primary]);
  const comparisonPlotCandles = useMemo(
    () => comparison.candles && prependSmtHistory(comparison.candles, smt.prefix?.comparison),
    [comparison.candles, smt.prefix?.comparison],
  );
  const peerTimes = useMemo(() => new Set(comparison.candles?.map(bar => bar.time)), [comparison.candles]);
  const missingPeer = showSmt === 'on' && compare && comparison.candles && rules.alignment_bars === 0 && indicatorCandles.find(bar => !peerTimes.has(bar.time));
  const precisionFor = (name: string) => instruments.find(item => item.name === name)?.digits ?? (name === 'BTCUSDT' ? 2 : name === 'USDJPY' || name === 'XAUUSD' ? 3 : 5);

  const pairText = symbol === 'XAUUSD' ? 'Gold / US Dollar' : `${symbol.slice(0, 3)} / ${symbol.slice(3)}`;
  const label = isBinance
    ? `BINANCE SPOT · ${live?.status ?? 'Connecting'}`
    : source === 'DEMO'
      ? 'SYNTHETIC · NOT LIVE'
      : source === 'MT5'
        ? 'MT5 BROKER FEED'
        : source.replaceAll('_', ' ') + ' · ARCHIVED';
  const brokerDirectory = useMemo(() => {
    const preferred = ['EURUSD', 'GBPUSD', 'USDJPY', 'USDCHF', 'AUDUSD', 'USDCAD', 'NZDUSD', 'USTEC', 'USTECH100M', 'XAUUSD', 'XAGUSD'];
    const rank = (name: string) => {
      const index = preferred.findIndex(pair => name.toUpperCase().includes(pair));
      return index < 0 ? preferred.length : index;
    };
    const names = instruments.map(item => item.name).sort((a, b) => rank(a) - rank(b));
    const keywords = new Map(
      instruments.map(item => [item.name, item.description + (['USTEC', 'USTECH100M'].includes(item.name) ? ' Nasdaq 100' : '')]),
    );
    return { names, keywords };
  }, [instruments]);
  const brokerOptions = useMemo(() => [brokerSymbol, ...brokerDirectory.names.filter(name => name !== brokerSymbol)], [brokerSymbol, brokerDirectory]);
  const brokerPicker = source === 'MT5' && (
    <div className="broker-picker">
      <Select label="Broker instrument" value={brokerSymbol} options={brokerOptions} keywords={brokerDirectory.keywords} onChange={setBrokerSymbol} />
      {symbolError && (
        <small className="broker-search-status" role="status">
          {symbolError}
        </small>
      )}
    </div>
  );
  const primaryOptions = source === 'MT5' ? brokerOptions : Array.from(new Set([symbol, ...options]));
  const watchTrend = (instrument: string) => {
    const candles = symbol.toUpperCase().startsWith(instrument)
      ? visibleCandles
      : compare && compare.toUpperCase().startsWith(instrument)
        ? comparison.candles
        : undefined;
    const closes = candles?.slice(-16).map(bar => bar.close) ?? [];
    return closes.length >= 2 && <Sparkline values={closes} positive={closes.at(-1)! >= closes[0]} width={46} height={16} />;
  };
  const latestNotice =
    !replayActive && data?.latest_unconfirmed
      ? mt5Transport === 'sse'
        ? 'Latest MT5 bar · close unconfirmed · live stream connected'
        : mt5Transport === 'polling'
          ? 'Latest MT5 bar · close unconfirmed · polling fallback'
          : 'Latest MT5 bar · close unconfirmed'
      : '';
  const resumeReplay = savedReplays.length > 0 && (
    <label>
      Resume saved replay{' '}
      <SelectControl
        value=""
        disabled={rangeDirty || Boolean(replayBusy)}
        onChange={event => {
          if (event.target.value) void loadReplay('resume', event.target.value);
        }}
      >
        <option value="">Choose checkpoint</option>
        {savedReplays.map(item => (
          <option key={item.id} value={item.id}>
            {new Date(item.updated_at).toLocaleString()} · replay step {item.position + 1}
          </option>
        ))}
      </SelectControl>
    </label>
  );
  const resumeFeedback = (
    <>
      {replayBusy === 'resume' && <span role="status">Loading saved replay…</span>}
      {replayError?.kind === 'resume' && <span role="alert">{replayError.message}</span>}
    </>
  );
  const replayControls = replayActive && replayData && replaySession && (
    <ReplayControls
      brokerClock={brokerReplay}
      key={replaySession.id}
      active={active}
      pauseRequested={Boolean(surface)}
      candles={replayData.candles}
      cutoffs={replayData.replay_cutoffs}
      utcCutoffs={replayData.replay_cutoffs_utc}
      index={replayIndex!}
      onSeek={setReplayIndex}
      onExit={() => {
        if (initialLocation?.decision) onLeaveDecision?.();
        setReplayIndex(null);
        setLoadedReplay(undefined);
        setReplaySelection(undefined);
      }}
      onCheckpoint={async (position, bookmarks) => {
        const selection = replaySelection && selectedVisibleTime === undefined ? null : replaySelection;
        await storeCheckpoint(replaySession, position, bookmarks, replayArchive ? selection : undefined);
      }}
      initialBookmarks={replaySession.checkpoint?.bookmarks}
      step={replayStep}
    />
  );
  const recovery = issued && (
    <LazyBoundary label="Yahoo recovery">
      <YahooTerminal
        embedded={expanded}
        key={symbol}
        active={active}
        pair={issued.pair}
        onPair={value => setBrokerSymbol(instruments.find(item => yahooPair(item.name) === value)?.name ?? value)}
        viewCount={viewCount}
        setViewCount={setViewCount}
        picker={
          expanded ? null : (
            <>
              {brokerPicker}
              {sourcePicker(symbol)}
            </>
          )
        }
        recovery={{ symbol, timeframe, message: issued.message, retry: retryNow, pending: issued.pending, delay: retryDelay }}
      />
    </LazyBoundary>
  );
  if (!expanded && recovery) return recovery;
  const primaryControls = chartViewCount > 1 && !replayActive && !isBinance && (
    <>
      <Select
        label="View 1 instrument"
        value={symbol}
        options={primaryOptions}
        keywords={brokerDirectory.keywords}
        onChange={value => (source === 'MT5' ? setBrokerSymbol(value) : setSymbol(value as SymbolName))}
      />
      <Select label="View 1 timeframe" value={timeframe} options={chartTimeframes} onChange={value => setTimeframe(value as Timeframe)} />
    </>
  );
  const panePicker = (
    <div className="chart-layout-controls">
      <ChartPanes count={chartViewCount} onChange={setViewCount} locked={replayArchive} />
      {chartViewCount > 1 && !replayActive && (linkInstrument === 'on' || linkTimeframe === 'on') && (
        <button
          className="small-tool"
          onClick={() => {
            setLinkInstrument('off');
            setLinkTimeframe('off');
          }}
        >
          Unlink panes
        </button>
      )}
    </div>
  );
  const extraCharts = archiveViewIds.slice(1, chartViewCount).map(view => {
    const inspecting = inspectedPane?.view === view;
    return (
      <ErrorBoundary key={view} label={`chart pane ${view}`} resetKey={`${source}-${view}-${chartViewCount}`}>
        <ChartView
          active={active}
          number={Number(view)}
          mainSymbol={symbol}
          source={source}
          options={options}
          refresh={refreshCount}
          cutoff={replayLinked ? cutoff : undefined}
          precision={precisionFor}
          range={range}
          frozen={
            replayActive && replayLinked
              ? replaySession?.views[view] ?? { symbol, timeframe, error: 'This pane was not captured in the replay snapshot' }
              : undefined
          }
          link={link}
          linkedFrame={linkTimeframe === 'on' ? timeframe : undefined}
          linkedSymbol={linkInstrument === 'on' ? symbol : undefined}
          armedDrawing={replayArchive ? paneTool(view) : undefined}
          drawingBook={replayArchive ? drawingBooks[view] : undefined}
          inspecting={inspecting}
          selectedCandle={inspecting ? selectedVisibleTime : undefined}
          onCandleSelect={replayArchive ? time => inspectPlot(view, time) : undefined}
          onConfigurationChange={invalidateReplayLoad}
        />
      </ErrorBoundary>
    );
  });
  if (!expanded)
    return (
      <Card className="market-card">
        <div className="market-header">
          <div className="market-title">
            <div className="pair-icon">
              <Activity size={19} />
            </div>
            <div>
              <div className="market-pair-row">
                <h3>{pairText}</h3>
                <Badge tone={source === 'DEMO' ? 'amber' : 'blue'}>{source === 'DEMO' ? 'SIMULATED' : source}</Badge>
              </div>
              <p>Market context · research environment</p>
            </div>
          </div>
          <div className="price-head">
            {last ? (
              <>
                <strong>{last.close.toFixed(digits)}</strong>
                <PriceChange value={change} />
              </>
            ) : (
              <strong>—</strong>
            )}
          </div>
        </div>
        <div className="chart-toolbar">
          <div className="timeframe-buttons">
            {(['M1', 'M3', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] as Timeframe[]).map(t => (
              <button key={t} aria-pressed={timeframe === t} className={timeframe === t ? 'on' : ''} onClick={() => setTimeframe(t)}>
                {t}
              </button>
            ))}
          </div>
          <div className="chart-actions">
            {!isBinance && source !== 'MT5' && (
              <Select label="Chart instrument" value={forexSymbol} options={watchSymbols} onChange={s => setSymbol(s as SymbolName)} />
            )}
            {sourcePicker(symbol)}
          </div>
          {brokerPicker}
        </div>
        {panePicker}
        <PaneGrid className="overview-chart-grid" scope="forex-overview" count={chartViewCount}>
          <div className="chart-frame">
            <div className="pane-label view-controls">
              {primaryControls || (
                <span>
                  {symbol} · {timeframe}
                </span>
              )}
              <MaximizePane />
            </div>
            {busy ? (
              <div className="chart-loading">
                <Spinner /> Loading candles
              </div>
            ) : error ? (
              <div className="chart-loading error-text">
                <CloudOff /> {error}
              </div>
            ) : candles.length ? (
              <ErrorBoundary label="chart pane" resetKey={`${symbol}-${timeframe}-${source}`}>
                <CandleChart unconfirmed={Boolean(latestNotice)} candles={candles} height={300} symbol={symbol} precision={digits} link={link} linkId="primary" />
              </ErrorBoundary>
            ) : (
              <Empty title="No candles" body="Connect MT5 or import a validated dataset." />
            )}
          </div>
          {extraCharts}
        </PaneGrid>
        <div className="chart-footer">
          <span>
            {label} {latestNotice} {pollError}
          </span>
          <span>
            {candles.length} candles · {zone}
          </span>
        </div>
      </Card>
    );
  const decisionSymbol = inspectedPane?.data.symbol ?? symbol;
  const primaryDecision = drawingView === 'primary';
  const decisionFrame = inspectedPane?.data.timeframe ?? timeframe;
  const decisionFeed = inspectedPane ? inspectionFeed : indicatorFeed;
  const openTime = decisionTime;
  const origin = replaySession?.request?.london_origin;
  const visibleOrigin = origin && cutoff != null && cutoff >= origin.cutoff ? origin : undefined;
  const playbook =
    londonNote && londonNote.session === replaySession?.id && londonNote.at === cutoff && londonNote.open === openTime && drawingView === 'primary'
      ? londonNote
      : undefined;
  const companionAtOpen =
    compare && openTime !== undefined && ['primary', 'comparison'].includes(inspectedPane?.view ?? '')
      ? (inspectedPane?.view === 'comparison' ? visibleCandles : comparison.candles)?.find(bar => bar.time === openTime)
      : undefined;
  const counterpart = inspectedPane?.view === 'comparison' ? symbol : compare;
  const closeSurface = () => setSurface(undefined);
  function inspectSection(id: string) {
    if (id === 'terminal-journal') setJournalRevision(value => value + 1);
    const section = document.getElementById(id);
    if (!section) return;
    if (window.matchMedia('(max-width: 800px)').matches || section.closest('.hide-inspector')) setSurface('inspector');
    else if (surface === 'layers') closeSurface();
    requestAnimationFrame(() => {
      const toolbox = section.querySelector<HTMLDetailsElement>('details.inspector-settings');
      if (toolbox) {
        toolbox.open = true;
        toolbox.querySelector('summary')?.focus({ preventScroll: true });
        const dock = section.closest<HTMLElement>('.terminal-dock');
        const dialog = dock?.closest('dialog');
        const scrollPane = dialog?.matches(':modal') ? dock : dialog;
        const nav = dock?.querySelector('nav');
        if (scrollPane && nav)
          scrollPane.scrollTop += section.getBoundingClientRect().top - scrollPane.getBoundingClientRect().top - scrollPane.clientTop - nav.offsetHeight;
      } else section.focus();
    });
  }
  function placeFromToolbox(keyboard: boolean) {
    if (surface === 'inspector') closeSurface();
    requestAnimationFrame(() => chartZone.current?.querySelector<HTMLElement>('.chart-input[tabindex="0"]')?.focus({ preventScroll: !keyboard }));
  }
  const levelPrompt = primaryDecision && picking && (
    <span className="level-prompt" role="status">
      Click primary price for {['entry', 'stop', 'target'][picked.length]}
    </span>
  );
  const decisionActions =
    !issued &&
    onPlan &&
    watchSymbols.includes(decisionSymbol as SymbolName) && (
      <div className="research-controls">
        <button
          className="small-tool"
          disabled={!primaryDecision || !visibleCandles.length || (!replayActive && (busy || Boolean(error)))}
          onClick={() => {
            if (!primaryDecision) return;
            closeSurface();
            setPlanPrices([]);
            setInteraction(picking ? { mode: 'navigate' } : { mode: 'plan', prices: [] });
          }}
        >
          {picking ? 'Cancel level selection' : 'Select plan levels'}
        </button>
        {!primaryDecision && (
          <small id="manual-plan-levels">Enter {decisionSymbol} levels in the trade plan. Chart picking is available on the primary pane.</small>
        )}
        {surface === 'decision' && levelPrompt}
        <button
          className="small-tool"
          aria-describedby={primaryDecision ? undefined : 'manual-plan-levels'}
          disabled={rangeDirty || replayBusy !== undefined || (!replayActive && !previewReady) || unverifiedDecision || playbook?.eligible === false || (replayArchive && !chartCapture)}
          onClick={() => {
            if (rangeDirty || replayBusy || (!replayActive && !previewReady)) return;
            closeSurface();
            onPlan({
              ...(visibleOrigin ? { signal_reference: visibleOrigin.signal_reference } : {}),
              ...(playbook
                ? { strategy: 'London CISD v1', setup: playbook.note, direction: playbook.side === 'bearish' ? ('SELL' as const) : ('BUY' as const) }
                : {}),
              symbol: decisionSymbol as SymbolName,
              timeframe: decisionFrame,
              snapshot_id: chartCapture,
              knowledge_cutoff_utc: decisionCutoff == null ? undefined : new Date(decisionCutoff * 1000).toISOString(),
              context: `${decisionFeed?.source ?? source} · ${decisionFeed?.feed_id ?? 'unverified feed'} · ${decisionFeed?.price_basis ?? 'unverified basis'}`,
              entry: inspectedPane && inspectedPane.view !== 'primary' ? '' : picked[0] ?? '',
              stop: inspectedPane && inspectedPane.view !== 'primary' ? '' : picked[1] ?? '',
              target: inspectedPane && inspectedPane.view !== 'primary' ? '' : picked[2] ?? '',
            });
          }}
        >
          Create trade plan
        </button>
        {replayArchive && compare && !comparison.candles?.length && (
          <p role="status">
            {compare} · {comparison.error ? 'Comparison source unavailable · ' + comparison.error : 'No comparison candles available at this cutoff'}
          </p>
        )}
        {replayArchive && !chartCapture && <small>Save chart evidence to attach this candle to a decision.</small>}
        {onChartLesson && (
          <button disabled={!chartCapture} className="small-tool" onClick={() => chartCapture && onChartLesson(chartCapture)}>
            Record chart lesson
          </button>
        )}
      </div>
    );
  return (
    <div className="terminal-suite">
      <div className="terminal-suite-header">
        <h1>Market Terminal</h1>
        <span className="terminal-hint">
          <ShieldCheck size={14} /> Local research
        </span>
      </div>
      {active && source === 'MT5' && !replayActive && !exactEvidence && <BrokerHeartbeat key={'heartbeat:' + symbol} symbol={symbol} />}
      {active && !mt5Disabled && source === 'MT5' && !replayActive && !exactEvidence && yahooPair(symbol) && (
        <LazyBoundary label="quote monitor" fallback={null}>
          <QuoteMonitor key={symbol} compact venue="FX" symbol={yahooPair(symbol)!} brokerSymbol={symbol} />
        </LazyBoundary>
      )}
      <WorkspacePanels>
        <div className="terminal-layout">
          <section className="terminal-core" data-mobile-controls={mobileControls}>
            <div className="terminal-identity">
              <div className="terminal-pair">
                <div className="pair-badge">{symbol.slice(0, 3)}</div>
                <div>
                  <SelectControl
                    aria-label="Primary instrument"
                    value={symbol}
                    disabled={replayArchive || isBinance}
                    onChange={event => (source === 'MT5' ? setBrokerSymbol(event.target.value) : setSymbol(event.target.value as SymbolName))}
                  >
                    {primaryOptions.map(value => (
                      <option key={value} value={value} data-keywords={brokerDirectory.keywords.get(value)}>
                        {value === symbol ? pairText : value}
                      </option>
                    ))}
                  </SelectControl>
                  <span>
                    {label}
                    {replayArchive ? ' · Archive replay' : source === 'MT5' ? ' · Read-only feed' : ''}
                  </span>
                  <small>
                    {latestNotice} {pollError && 'Stale · ' + pollError}
                  </small>
                </div>
              </div>
              <div className="terminal-head-price">
                {last ? (
                  <>
                    <small>Latest visible close</small>
                    <strong>{last.close.toFixed(digits)}</strong>
                    <PriceChange value={change} />
                  </>
                ) : (
                  <span>—</span>
                )}
              </div>
              <button className="workspace-overflow" aria-expanded={mobileControls} onClick={() => setMobileControls(!mobileControls)}>
                Chart settings · {timeframe}
              </button>
              <div className="terminal-controls">
                <div className="timeframe-buttons">
                  {(['M1', 'M3', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1'] as Timeframe[]).map(t => (
                    <button key={t} aria-pressed={timeframe === t} className={timeframe === t ? 'on' : ''} onClick={() => setTimeframe(t)}>
                      {t}
                    </button>
                  ))}
                </div>
                <PanelActions id="toolbar" />
              </div>
            </div>

            <div className="terminal-action-strip">
              {surface !== 'decision' && decisionActions}
              {unverifiedDecision && (
                <small role="status">The broker clock is unverified. Saving frozen chart evidence or a trade plan requires a verified UTC cutoff.</small>
              )}
              <button
                disabled={!indicator.controls}
                title={!indicator.controls ? 'Indicator evidence requires a supported chart feed with loaded candles' : undefined}
                onClick={() => setSurface('layers')}
              >
                Indicators &amp; layers
              </button>
              <button disabled={!last} onClick={() => setSurface('sessions')}>
                Sessions
              </button>
              <button onClick={() => inspectSection('terminal-evidence')}>Inspect evidence</button>
              <button className="decision-trigger" disabled={!!issued} onClick={() => setSurface('decision')}>
                Record decision
              </button>
            </div>
            <div className="terminal-chart-zone" ref={chartZone}>
              {recovery || (
                <>
                  <div className="chart-toolbar-row">
                    {panePicker}
                    <div className="drawing-strip" role="toolbar" aria-label="Drawing shortcuts">
                      <details
                        className="rail-picker"
                        ref={railPicker}
                        onToggle={event => {
                          if (event.currentTarget.open) event.currentTarget.querySelector('input')?.focus({ preventScroll: true });
                          else setToolQuery('');
                        }}
                        onKeyDown={event => {
                          if (event.key === 'Escape' && event.currentTarget.open) {
                            event.currentTarget.open = false;
                            event.currentTarget.querySelector('summary')?.focus();
                          }
                        }}
                      >
                        <summary title={'Choose drawing tool · ' + drawingTools[lastTool][0]} aria-label="Choose drawing tool">
                          All tools <ChevronDown size={14} aria-hidden="true" />
                        </summary>
                        <div className="rail-menu" role="group" aria-label="Drawing tools">
                          <SearchInput
                            className="rail-tool-search"
                            aria-label="Search drawing tools"
                            placeholder="Search drawing tools…"
                            value={toolQuery}
                            onValueChange={setToolQuery}
                          />
                          {!toolGroups.length && (
                            <div className="tf-options-empty" role="status">
                              No matching tools
                            </div>
                          )}
                          {toolGroups.map(group => (
                            <div className="rail-menu-group" key={group.label} role="group" aria-label={group.label}>
                              <span>{group.label}</span>
                              {group.tools.map(kind => (
                                <button
                                  type="button"
                                  key={kind}
                                  disabled={cannotDraw}
                                  data-tool={kind}
                                  aria-label={'Draw ' + drawingTools[kind][0]}
                                  aria-pressed={(armedTool ?? lastTool) === kind}
                                  onClick={event => {
                                    armTool(kind);
                                    if (event.detail === 0) railPicker.current?.querySelector('summary')?.focus();
                                  }}
                                >
                                  <DrawingToolIcon tool={kind} />
                                  <span>
                                    <MatchText text={drawingTools[kind][0]} query={toolQuery} />
                                  </span>
                                  {(armedTool ?? lastTool) === kind && <CheckCircle2 size={14} className="rail-tool-check" aria-hidden="true" />}
                                </button>
                              ))}
                            </div>
                          ))}
                        </div>
                      </details>
                      {(['trend', 'rectangle', 'horizontal'] as const).map(kind => (
                        <button
                          type="button"
                          key={kind}
                          disabled={cannotDraw}
                          aria-pressed={(armedTool ?? (activeBook?.interaction.mode === 'place' ? activeBook.edit?.kind : undefined)) === kind}
                          onClick={() => armTool(kind)}
                        >
                          <DrawingToolIcon tool={kind} />
                          {drawingTools[kind][0]}
                        </button>
                      ))}
                      {surface !== 'decision' && levelPrompt}
                      <PanelActions id="tools" />
                    </div>
                  </div>
                  <div className="terminal-plot-row">
                    <div className="chart-tool-rail" role="toolbar" aria-label="Chart drawing tools">
                      <button
                        className="rail-tool"
                        title="Crosshair (Esc)"
                        aria-label="Cursor"
                        aria-pressed={!armedTool && !activeBook?.edit}
                        onClick={() => {
                          setArmedTool(undefined);
                          activeBook?.setEdit(undefined);
                        }}
                      >
                        <Crosshair size={18} />
                      </button>
                      <button
                        type="button"
                        className="rail-tool rail-draw"
                        aria-label="Draw"
                        title={'Draw ' + drawingTools[lastTool][0]}
                        disabled={cannotDraw}
                        aria-pressed={Boolean(armedTool || activeBook?.interaction.mode === 'place')}
                        onClick={event => {
                          setArmedTool(undefined);
                          activeBook?.begin(lastTool);
                          placeFromToolbox(event.detail === 0);
                        }}
                      >
                        <DrawingToolIcon tool={lastTool} size={18} />
                      </button>

                      <button
                        className="rail-tool"
                        title="Snap to wick"
                        aria-label="Toggle wick snapping"
                        disabled={!activeBook}
                        aria-pressed={activeBook?.snap ?? false}
                        onClick={() => activeBook?.setSnap(!activeBook.snap)}
                      >
                        <Activity size={18} />
                      </button>
                      <button
                        className="rail-tool"
                        title="Undo drawing edit"
                        aria-label="Undo"
                        disabled={!activeBook?.canUndo || activeBook.saving}
                        onClick={() => activeBook && void activeBook.save(activeBook.history.undo.at(-1)!, 'undo')}
                      >
                        ↶
                      </button>
                      <button
                        className="rail-tool"
                        title="Redo drawing edit"
                        aria-label="Redo"
                        disabled={!activeBook?.canRedo || activeBook.saving}
                        onClick={() => activeBook && void activeBook.save(activeBook.history.redo.at(-1)!, 'redo')}
                      >
                        ↷
                      </button>
                      <button className="rail-tool" title="Place horizontal level (Alt+H)" disabled={levels.length >= 50} onClick={toggleLevel}>
                        <Minus size={18} />
                      </button>
                      <button className="rail-tool" title="Remove all saved levels" disabled={!levels.length} onClick={clearLevels}>
                        <Eraser size={17} />
                      </button>
                      {activeBook && (
                        <button
                          type="button"
                          className="rail-tool drawing-sidebar-trigger"
                          title="Drawing layers"
                          aria-label="Drawing layers"
                          aria-controls="terminal-drawings"
                          onClick={() => inspectSection('terminal-drawings')}
                        >
                          <Layers size={18} />
                        </button>
                      )}
                    </div>
                    <PaneGrid className={'terminal-chart-columns ' + (chartViewCount > 1 ? 'multi-chart' : '')} scope="forex-terminal" count={chartViewCount}>
                      <div className="primary-chart" role="region" aria-label="Primary chart" data-inspecting={inspectedPane?.view === 'primary' || undefined}>
                        <div className="pane-label view-controls">
                          {primaryControls || (
                            <>
                              <span className="dot green" />
                              {symbol} · {timeframe}
                            </>
                          )}
                          <MaximizePane />
                          <span className="muted">{replayActive ? 'REPLAY' : exactEvidence ? 'FROZEN STRATEGY EVIDENCE' : 'PRICE'}</span>
                          <span className="muted">
                            {source}
                            {visibleCandles.length ? ' · ' + new Date(visibleCandles.at(-1)!.time * 1000).toISOString().slice(0, 16).replace('T', ' ') : ''}
                          </span>
                        </div>
                        {!replayActive && busy ? (
                          <div className="chart-loading">
                            <Spinner /> Loading candles
                          </div>
                        ) : !replayActive && error ? (
                          <div className="chart-loading error-text">
                            <CloudOff /> {error}
                          </div>
                        ) : visibleCandles.length ? (
                          <ErrorBoundary label="chart pane" resetKey={`${symbol}-${timeframe}-${source}`}>
                            <CandleChart
                              key={`${symbol}-${timeframe}-${source}`}
                              active={active}
                              brokerClock={brokerReplay}
                              unconfirmed={Boolean(latestNotice)}
                              candles={primaryPlotCandles}
                              focus={
                                exactEvidence && !replayArchive && initialLocation?.timestamp !== undefined
                                  ? { epoch: initialLocation.timestamp, sequence: initialLocation.sequence }
                                  : undefined
                              }
                              link={link}
                              linkId="primary"
                              height={chartViewCount > 1 ? 360 : 510}
                              onSetTimeframe={replayActive ? undefined : setTimeframe}
                              replayCandleTime={inspectedPane?.view === 'primary' || inspectedPane?.view === 'comparison' ? selectedVisibleTime : undefined}
                              onReplayCandleSelect={replayArchive ? time => inspectPlot('primary', time) : undefined}
                              timeframe={timeframe}
                              comparison={
                                compare && comparisonPlotCandles?.length
                                  ? {
                                      symbol: compare,
                                      candles: comparisonPlotCandles,
                                      precision: precisionFor(compare),
                                      placement: displayedPlacement,
                                      fixedPlacement: Boolean(frozenPlacement),
                                      onPlacementChange: setPlacement,
                                      smt: smt.events,
                                      smtMode: rules.relationship ? 'Manual' : 'Auto',
                                      smtWindowOnly: savedSource && replayActive,
                                    }
                                  : undefined
                              }
                              symbol={symbol}
                              precision={digits}
                              indicators={indicator.chartData}
                              levels={levels}
                              drawings={primaryDrawings}
                              {...primaryProps}
                              drawingPrompt={picking ? `Select ${['entry', 'stop', 'target'][picked.length]}` : primaryProps.drawingPrompt}
                              captureButtonRef={captureButton}
                              onSaveSnapshot={canSaveCapture || rangeDirty ? saveChartEvidence : undefined}
                              snapshotDisabled={rangeDirty || unverifiedDecision}
                              savingSnapshot={currentCapture?.saving ?? false}
                              snapshotStatus={currentCapture?.status}
                              onSmtSelect={
                                !replayActive && onSignal
                                  ? event => {
                                      if (event.event_key) void onSignal({ event_key: event.event_key, status: event.status }).catch(reason => setPollError(reason.message));
                                    }
                                  : undefined
                              }
                              onAddLevel={
                                interaction.mode === 'plan'
                                  ? price => {
                                      const prices = [...interaction.prices, price.toFixed(digits)];
                                      if (prices.length === 3) {
                                        setPlanPrices(prices);
                                        setInteraction({ mode: 'navigate' });
                                      } else setInteraction({ mode: 'plan', prices });
                                    }
                                  : interaction.mode === 'level'
                                    ? addLevel
                                    : undefined
                              }
                              showSnapshot
                              showDataLegend
                              startLegendCollapsed={chartViewCount > 1}
                            />
                          </ErrorBoundary>
                        ) : (
                          <Empty title="Market data unavailable" body="Connect MetaTrader 5 or import saved MT5 / Dukascopy candles." />
                        )}
                      </div>
                      {extraCharts}
                    </PaneGrid>
                  </div>
                </>
              )}
            </div>
          </section>
          <WorkspaceSplitter />
          <PanelDeck>
            <DockPanel id="watchlist">
              <section id="terminal-watchlist" tabIndex={-1}>
                <aside className="market-watchlist">
                  <div className="watch-head">
                    <div>
                      <span className="eyebrow">INSTRUMENTS</span>
                      <h3>Watchlist</h3>
                    </div>
                    <ListFilter size={17} />
                  </div>
                  <div className="watch-columns">
                    <span>PAIR</span>
                    <span>{replayActive ? 'CLOSE' : isBinance ? 'LAST' : 'BID'}</span>
                  </div>
                  {isBinance && (
                    <div className="watch-row current">
                      <strong>BTCUSDT</strong>
                      <span>{last?.close.toFixed(2) ?? '—'}</span>
                    </div>
                  )}
                  {(isBinance ? [] : watchSymbols).map(w => (
                    <button
                      key={w}
                      className={'watch-row ' + ((source === 'MT5' ? symbol === w || symbol.toUpperCase().includes(w) : symbol === w) ? 'current' : '')}
                      onClick={() => (source === 'MT5' ? setBrokerSymbol(instruments.find(item => item.name.toUpperCase().includes(w))?.name ?? w) : setSymbol(w))}
                    >
                      <span className="watch-symbol">
                        <strong>{w}</strong>
                        <small>{w === 'XAUUSD' ? 'Spot gold' : w.slice(0, 3) + ' / ' + w.slice(3)}</small>
                      </span>
                      {watchTrend(w)}
                      <span className="watch-price">
                        {(replayActive ? (w === symbol ? visibleCandles.at(-1)?.close : w === compare ? comparison.candles?.at(-1)?.close : undefined) : quotes[w])?.toFixed(precisionFor(w)) ?? '—'}
                      </span>
                    </button>
                  ))}
                  <div className="watch-detail">
                    <span className="eyebrow">ACTIVE WORKSPACE</span>
                    <div>
                      <span>Feed</span>
                      <strong>{source}</strong>
                    </div>
                    <div>
                      <span>Instrument</span>
                      <strong>{symbol}</strong>
                    </div>
                    <div>
                      <span>Session clock</span>
                      <strong>{zone}</strong>
                    </div>
                    <p>
                      {source === 'DEMO'
                        ? 'All displayed demo quotes are synthetic and are not suitable for market decisions.'
                        : 'Broker/data availability is not guaranteed. Confirm quote freshness before use.'}
                    </p>
                  </div>
                  <div className="watch-shortcuts">
                    <strong>Keyboard</strong>
                    {TERMINAL_SHORTCUT_GUIDE.map(([binding, action]) => (
                      <span key={binding}>
                        {binding} <em>{action}</em>
                      </span>
                    ))}
                  </div>
                </aside>
              </section>
            </DockPanel>
            <DockPanel id="replay">
              <section className="replay-card">
                <div className="terminal-control-right">
                  {expanded && !replayActive && (
                    <button
                      className="small-tool"
                      onClick={() => {
                        setSymbol('EURUSD');
                        setTimeframe('M5');
                        setComparisonSymbol('GBPUSD');
                        setSmtAlignment('0');
                        setShowSmt('on');
                        setSource('DUKASCOPY_SAVED');
                      }}
                    >
                      Forex M5 workspace
                    </button>
                  )}
                  {sourcePicker(symbol)}
                  <Select
                    label="Chart layout"
                    value={String(chartViewCount)}
                    options={['1', '2', '3', '4']}
                    disabled={replayArchive}
                    onChange={value => setViewCount(value as typeof viewCount)}
                  />
                  <button className="small-tool" onClick={() => setRefreshCount(n => n + 1)} title="Refresh candles">
                    <RefreshCw size={16} />
                  </button>
                </div>
                {brokerPicker}
                {replayArchive && <div className="archive-replay-transport">{replayControls}</div>}
                <div className="terminal-replay">
                  {!replayArchive &&
                    (replayActive ? (
                      replayControls
                    ) : (
                      <div className="research-controls">
                        <button
                          className="small-tool"
                          onClick={() => void loadReplay('quick')}
                          disabled={!canReplay || Boolean(replayBusy)}
                          title={savedSource && range ? 'Quick replay uses at most 600 candles' : undefined}
                        >
                          <Clock3 size={17} /> Bar replay
                        </button>
                        {!savedSource && resumeReplay}
                        {!savedSource && resumeFeedback}
                        {replayBusy === 'quick' && <span role="status">Loading bar replay…</span>}
                        {replayError?.kind === 'quick' && (
                          <span role="alert">
                            {replayError.message}
                            {replayError.recovery && (
                              <>
                                {' '}
                                Candles arrived out of order.{' '}
                                <button disabled={!canFreeze || !!replayBusy} onClick={() => void loadReplay('archive', undefined, replayError.recovery)}>
                                  Freeze this range
                                </button>
                              </>
                            )}
                          </span>
                        )}
                      </div>
                    ))}
                  <div className="terminal-footer-info">
                    {zone} · {visibleCandles.length} bars · {(replayData ?? data)?.price_basis || 'unverified'}
                  </div>
                </div>
                {levels.length > 0 || levelHistory.undo.length > 0 || levelHistory.redo.length > 0 ? (
                  <details className="data-trust">
                    <summary>Horizontal levels ({levels.length})</summary>
                    <div className="research-controls">
                      <button className="small-tool" disabled={!levelHistory.undo.length} onClick={undoLevels}>
                        Undo level edit
                      </button>
                      <button className="small-tool" disabled={!levelHistory.redo.length} onClick={redoLevels}>
                        Redo level edit
                      </button>
                      {levels.map(level => (
                        <button className="small-tool" key={level.id} onClick={() => changeLevels(levels.filter(item => item.id !== level.id))}>
                          Remove {level.price.toFixed(digits)}
                        </button>
                      ))}
                    </div>
                  </details>
                ) : null}

                {chartViewCount > 1 && (
                  <details className="data-trust">
                    <summary>Chart synchronization</summary>
                    <div className="research-controls">
                      {(
                        [
                          ['Crosshair', linkCrosshair, setLinkCrosshair],
                          ['Time range', linkRange, setLinkRange],
                          ['Zoom', linkZoom, setLinkZoom],
                          ['Instrument', linkInstrument, setLinkInstrument],
                          ['Timeframe', linkTimeframe, setLinkTimeframe],
                          ['Replay', linkReplay, setLinkReplay],
                        ] as const
                      ).map(([name, value, update]) => (
                        <label key={name}>
                          <Input
                            type="checkbox"
                            checked={name === 'Replay' ? replayLinked : value === 'on'}
                            disabled={name === 'Replay' && replayActive}
                            onChange={event => update(event.target.checked ? 'on' : 'off')}
                          />
                          {name}
                        </label>
                      ))}
                    </div>
                  </details>
                )}
                {!replayArchive && range?.coverage_selection && <p>Coverage chart feed · {range.coverage_selection.feed_id}</p>}
                {savedSource && restoredBounds && (
                  <span role="status">
                    Restored replay ·{' '}
                    {restoredRequest.start != null && restoredRequest.end != null
                      ? [new Date(restoredRequest.start * 1000).toISOString(), new Date(restoredRequest.end * 1000).toISOString()].join(' – ') +
                        (restoredRequest.range_domain ? ' UTC' : ' (native labels)')
                      : 'recent archive'}
                  </span>
                )}
                {savedSource && !replayArchive && !restoredBounds && (
                  <SavedRange
                    key={JSON.stringify([range?.start, range?.end, restoreSequence])}
                    range={range}
                    onDirty={setDraftDirty}
                    onChange={next => setRange(next && { ...(next.start === range?.start && next.end === range?.end ? range : next), ...next, range_domain: 'UTC' })}
                    onFreeze={() => void loadReplay('archive')}
                    freezeBusy={!canFreeze || Boolean(replayBusy)}
                    onEdit={() => {
                      captureSequence.current++;
                      invalidateReplayLoad();
                    }}
                  />
                )}
                {!replayActive &&
                  savedSource &&
                  (resumeReplay || replayBusy === 'archive' || replayBusy === 'resume' || replayError?.kind === 'archive' || replayError?.kind === 'resume') && (
                    <div className="research-controls archive-replay-status">
                      {resumeReplay}
                      {resumeFeedback}
                      {replayBusy === 'archive' && <span role="status">Freezing selected range…</span>}
                      {replayError?.kind === 'archive' && <span role="alert">{replayError.message}</span>}
                    </div>
                  )}
                {!replayArchive && data?.coverage && (
                  <div className="indicator-controls" role="status">
                    {data.coverage.gaps.length} UTC coverage gaps · {data.coverage.duplicate_bars} duplicate bars ·{' '}
                    {data.coverage.truncated ? 'Showing latest 600 candles' : 'Requested range loaded'}
                  </div>
                )}
              </section>
            </DockPanel>
            <DockPanel id="indicators" expanded={surface === 'layers'}>
              <TerminalSurface title="Indicators & layers" active={surface === 'layers'} close={closeSurface} inline>
                {surface === 'layers' && (
                  <section className="layer-search-row">
                    <label htmlFor="layer-search">Find a layer</label>
                    <div className="layer-search-actions">
                      <SearchInput id="layer-search" placeholder="Search layers…" value={indicator.search} onValueChange={indicator.searchLayers} />
                      {'evidence provenance'.includes(indicator.search.toLowerCase()) && (
                        <button onClick={() => setSurface('inspector')}>Inspect candle evidence</button>
                      )}
                    </div>
                    <div className="layer-search-results">
                      {activeBook?.items
                        .filter(d => (d.label + ' ' + d.kind + ' drawing').toLowerCase().includes(indicator.search.toLowerCase()))
                        .map(d => (
                          <button
                            key={d.id}
                            onClick={() => {
                              activeBook.setSelected(d.id);
                              inspectSection('terminal-drawings');
                            }}
                          >
                            {d.label || d.kind} · {drawingDestination}
                          </button>
                        ))}
                    </div>
                  </section>
                )}
                {indicator.controls ?? <p>Load supported candles to inspect indicators.</p>}
              </TerminalSurface>
            </DockPanel>
            <DockPanel id="sessions" title="Sessions · Asia/Kolkata" expanded={surface === 'sessions'}>
              <TerminalSurface title="Session settings" active={surface === 'sessions'} close={closeSurface} inline>
                {last && <div className="session-strip" aria-label="Session hours at chart time" ref={setStrip} />}
                {last && (
                  <SessionIntelligence
                    rows={sessionRows}
                    step={frameMinutes[timeframe] * 60}
                    cutoff={cutoff ?? Math.min(Date.now() / 1000, (sessionRows.at(-1)?.time ?? Date.now() / 1000) + frameMinutes[timeframe] * 60)}
                    digits={digits}
                    onZone={drawSessionZone}
                    strip={strip}
                    indicatorWindows={indicator.sessionWindows}
                  />
                )}
              </TerminalSurface>
            </DockPanel>
            <DockPanel id="inspector" expanded={surface === 'inspector'}>
              <TerminalSurface title="Inspector" active={surface === 'inspector'} close={closeSurface} inline>
                <aside className="terminal-dock" aria-label="Chart workspace inspector">
                  <nav aria-label="Inspector views">
                    {['Evidence', ...(activeBook ? ['Drawings'] : []), ...(!replayActive && source === 'MT5' ? ['Depth'] : []), 'Provenance', 'Journal'].map(name => (
                      <button
                        key={name}
                        className={name === 'Drawings' ? 'drawing-inspector-tab' : undefined}
                        aria-controls={'terminal-' + name.toLowerCase()}
                        onClick={() => inspectSection('terminal-' + name.toLowerCase())}
                      >
                        {name}
                      </button>
                    ))}
                  </nav>
                  {!replayActive && source === 'MT5' && (
                    <section id="terminal-depth" tabIndex={-1} aria-label="Depth">
                      <InspectorSettingsRow label="Depth" icon={<Activity size={15} />} value={symbol} keepMounted={false}>
                        <LazyBoundary label="market depth">
                          <MarketDepth symbol={symbol} />
                        </LazyBoundary>
                      </InspectorSettingsRow>
                    </section>
                  )}
                  {activeBook && (
                    <section id="terminal-drawings" className="terminal-drawing-tools" aria-label="Drawings" tabIndex={-1}>
                      <DrawingToolbox
                        key={drawingView}
                        book={activeBook}
                        destination={drawingDestination}
                        onPlacement={placeFromToolbox}
                        onFocus={drawing => {
                          if (!link.focusDrawing(drawingView, drawing)) return false;
                          setArmedTool(undefined);
                          activeBook.setEdit(undefined);
                          if (surface === 'inspector') closeSurface();
                          return true;
                        }}
                      />
                    </section>
                  )}
                  <section id="terminal-evidence" tabIndex={-1} aria-label="Evidence">
                    <InspectorSettingsRow label="Evidence" icon={<FileText size={15} />} value={compare || undefined}>
                      {replayActive && (
                        <div className="evidence-bookmark-bar">
                          <button type="button" className="small-tool" onClick={bookmarkEvidence}>
                            Bookmark candle (E)
                          </button>
                          {bookmarkStatus && <small role="status">{bookmarkStatus}</small>}
                        </div>
                      )}
                      {!replayActive && bookmarkStatus && <small role="status">{bookmarkStatus}</small>}
                      {evidenceBookmarks.length > 0 && (
                        <details className="data-trust">
                          <summary>Evidence bookmarks ({evidenceBookmarks.length})</summary>
                          {evidenceBookmarks.map(item => (
                            <div key={item.id} className="evidence-bookmark-row">
                              <span>
                                <strong>
                                  {item.instrument} {item.candle_timeframe}
                                </strong>{' '}
                                · {replayPaneName(item.view)} ·{' '}
                                {item.source !== 'MT5' && item.source !== 'MT5_SAVED'
                                  ? terminalClock(item.time * 1000)
                                  : item.utc_time != null
                                    ? terminalClock(item.utc_time * 1000)
                                    : replayTime({ time: item.time }, item.time, true)}
                              </span>
                              <button
                                type="button"
                                className="small-tool"
                                onClick={() => {
                                  setSource(item.source as ChartSource);
                                  setSymbol(item.symbol as SymbolName);
                                  setTimeframe(item.timeframe as Timeframe);
                                  restoreRequest.current = item;
                                  setRestoreSequence(value => value + 1);
                                }}
                              >
                                Open
                              </button>
                            </div>
                          ))}
                        </details>
                      )}
                      {cutoff != null && (
                        <p className="cutoff-readout">
                          Replay cutoff{' '}
                          <time dateTime={decisionCutoff == null ? undefined : new Date(decisionCutoff * 1000).toISOString()}>{cutoffLabel}</time>
                        </p>
                      )}
                      {inspectedPane && (
                        <ReplayCandleInspector
                          panes={archivePanes}
                          pane={inspectedPane}
                          candles={inspectionCandles}
                          selectedTime={inspectedTime}
                          precision={precisionFor(inspectedPane.data.symbol)}
                          onView={selectInspectionPane}
                          onCandle={time => setReplaySelection({ view: inspectedPane.view, time })}
                        />
                      )}
                      {counterpart && openTime !== undefined && ['primary', 'comparison'].includes(inspectedPane?.view ?? '') && (
                        <p className="peer-readout">
                          {counterpart} · same UTC open{' '}
                          <strong>
                            {companionAtOpen ? companionAtOpen.close.toFixed(precisionFor(counterpart)) : comparison.error ?? 'Missing candle at this open'}
                          </strong>
                        </p>
                      )}
                      {openTime !== undefined && inspectedPane?.view === 'primary' && indicator.data.length > 0 && (
                        <details className="data-trust">
                          <summary>Indicator evidence at selected open</summary>
                          {indicator.data.map(result => (
                            <section key={result.id}>
                              <strong>{result.id}</strong>
                              {Object.entries(result.series).map(([name, points]) => {
                                const point = points.find(item => item.time === openTime);
                                return (
                                  <p key={name}>
                                    {name} · {point ? `${point.value} · ${point.status}` : 'No published point at this open'}
                                  </p>
                                );
                              })}
                              {result.warnings.length > 0 && <p>{result.warnings.join(' · ')}</p>}
                              {result.coverage && (
                                <p>
                                  {result.coverage.confirmation_status} · {result.coverage.status}
                                </p>
                              )}
                            </section>
                          ))}
                        </details>
                      )}
                      <div className="indicator-controls comparison-controls smt-evidence-form">
                        <div className="smt-pair-controls">
                          <label>
                            SMT comparison
                            <Select label="SMT comparison" value={compare || 'none'} options={['none', ...options.filter(item => item !== symbol)]} onChange={setComparisonSymbol} />
                          </label>
                          {compare && (
                            <label>
                              <Input className="smt-toggle" type="checkbox" checked={showSmt === 'on'} onChange={event => setShowSmt(event.target.checked ? 'on' : 'off')} /> Mark SMT
                            </label>
                          )}
                        </div>
                        {compare && showSmt === 'on' && (
                          <details>
                            <summary>SMT rules</summary>
                            <div className="smt-rules">
                              <div className="smt-relationship-setting">
                                <label>
                                  Comparison mode
                                  <Select
                                    label="SMT comparison mode"
                                    value={rules.relationship ? comparisonLabels[rules.relationship] : 'Auto'}
                                    options={['Auto', 'Positive', 'Inverse']}
                                    onChange={changeComparisonMode}
                                    disabled={Boolean(pinnedRules) && !canOverrideComparison}
                                  />
                                </label>
                                {canOverrideComparison && <small>Changes apply to this replay view. Saved mode is {savedMode}.</small>}
                                <small role="status">
                                  {smt.relationship ? (
                                    <>
                                      <strong>
                                        {rules.relationship ? 'Using' : 'Auto selected'} {comparisonLabels[smt.relationship.effective]}.
                                      </strong>{' '}
                                      {rules.relationship && `Auto selects ${comparisonLabels[smt.relationship.automatic]}. `}
                                      {smt.relationship.reason}
                                    </>
                                  ) : smt.pending ? (
                                    'Checking comparison mode…'
                                  ) : (
                                    'Waiting for comparison data.'
                                  )}
                                </small>
                              </div>
                              <div className="smt-rule-inputs">
                                {ruleInputs.map(([label, value, setValue, min, max, step]) => (
                                  <label key={label}>
                                    {label}
                                    <Input type="number" value={value} disabled={Boolean(pinnedRules)} min={min} max={max} step={step} onChange={event => setValue(event.target.value)} />
                                  </label>
                                ))}
                              </div>
                              {replayActive && !pinnedRules && <small>Legacy replay · workspace rules are shown because this session did not record SMT settings.</small>}
                              {!validRules && <small role="status">Enter values within the displayed limits.</small>}
                            </div>
                          </details>
                        )}
                        <SmtMonitor
                          watch={source === 'MT5' && compare && validRules && !replayActive ? { primary_symbol: symbol, comparison_symbol: compare, timeframe, ...rules } : undefined}
                          strict={
                            compare && validRules && (source === 'MT5_SAVED' || source === 'DUKASCOPY_SAVED')
                              ? {
                                  primary: replayActive || (!busy && indicatorScope === loadedIndicatorScope) ? firstFeed : undefined,
                                  comparison: replayActive && !replaySession?.views.comparison ? undefined : secondFeed,
                                  timeframe,
                                  cutoff: strictSmtCutoff,
                                  rules,
                                  unavailable: strictSmtLimit,
                                }
                              : undefined
                          }
                        />
                        <div className="smt-data-status">
                          {compare && showSmt === 'on' && (
                            <button
                              type="button"
                              className="small-tool"
                              disabled={!validRules || busy || replayActive}
                              onClick={refreshCandles}
                              title={replayActive ? 'Exit replay to refresh market data' : undefined}
                            >
                              <RefreshCw size={15} /> Refresh SMT data
                            </button>
                          )}
                          <small role="status">
                            {legacySmtLimit ||
                              smt.error ||
                              comparison.error ||
                              smtCoverageNotice(smt.coverage) ||
                              (smt.authority === 'VERIFIED_MT5_CAPTURE'
                                ? 'SMT · verified MT5 candles'
                                : smt.authority === 'VERIFIED_SAVED_DATASET'
                                  ? 'SMT · verified archive evidence'
                                  : smt.authority === 'CLIENT_SUPPLIED_UNVERIFIED'
                                    ? 'SMT preview · unverified candle input'
                                    : undefined) ||
                              (missingSmtFeed
                                ? 'SMT requires an identified feed and price basis for both instruments'
                                : compare
                                  ? busy
                                    ? 'Refreshing chart data…'
                                    : smt.pending
                                      ? 'Recalculating SMT…'
                                      : comparison.candles?.length
                                        ? `${compare} · closed candles`
                                        : 'Waiting for comparison candles'
                                  : 'Compare instruments on the same chart')}
                          </small>
                          {missingPeer ? (
                            <small role="status">
                              Missing peer candle · {compare} · {new Date(missingPeer.time * 1000).toISOString()}
                            </small>
                          ) : (
                            smt.events &&
                            !smtCoverageNotice(smt.coverage) && (
                              <small role="status">
                                {smt.events.length
                                  ? `${smt.events.length} SMT divergence${smt.events.length === 1 ? '' : 's'} in paired candles`
                                  : 'No SMT divergence in the paired candles at this cutoff'}
                              </small>
                            )
                          )}
                        </div>
                        {!replayActive && smt.alert?.confirmed_at && (
                          <strong role="status">
                            {smt.pending || smt.error || smtCoverageNotice(smt.coverage) ? 'Saved SMT_CONFIRMED' : 'SMT_CONFIRMED'} · {smt.alert.direction} · {symbol} / {compare} ·{' '}
                            {smtTime(smt.alert, smt.alert.confirmed_at)}
                          </strong>
                        )}
                        {!replayActive && smt.alert?.event_key && onSignal && (
                          <button
                            className="small-tool"
                            onClick={() => void onSignal({ event_key: smt.alert!.event_key!, status: 'SMT_CONFIRMED' }).catch(reason => setPollError(reason.message))}
                          >
                            Inspect alert evidence
                          </button>
                        )}
                      </div>
                      {source === 'DUKASCOPY_SAVED' &&
                        cutoff != null &&
                        replaySession?.market.source === source &&
                        (replayArchive || loadedPrimaryGeneration === primaryLoadGeneration) && (
                          <LazyBoundary label="replay evidence">
                            <ReplayEvidencePanels
                              session={replaySession}
                              cutoff={cutoff}
                              symbol={symbol}
                              timeframe={timeframe}
                              linkedViews={replayLinked ? chartViewCount : 1}
                            />
                          </LazyBoundary>
                        )}
                      {savedSource && cutoff != null && firstFeed && (!compare || secondFeed) && (
                        <FrozenSmtReceipt cutoff={cutoff} timeframe={timeframe} primary={firstFeed} comparison={compare ? secondFeed : undefined} />
                      )}
                    </InspectorSettingsRow>
                  </section>
                  <section id="terminal-provenance" tabIndex={-1} aria-label="Provenance">
                    <InspectorSettingsRow label="Provenance" icon={<Database size={15} />} value={source}>
                      <p>Candle evidence · {source}. Executable bid/ask quote coverage is available in Data Library.</p>
                      {replayArchive && replaySession && cutoff != null && symbol === 'EURUSD' && timeframe === 'M1' && (
                        <LazyBoundary label="London setup">
                          <LondonSetup
                            session={replaySession.id}
                            cutoff={cutoff}
                            cutoffs={replaySession.market.replay_cutoffs ?? []}
                            decide={(open, at, note, side, eligible) => {
                              const pos = replaySession.market.replay_cutoffs?.indexOf(at) ?? -1;
                              const candle = open ?? visibleCandles.at(-1)?.time;
                              if (pos < 0 || candle === undefined) return;
                              setReplayIndex(pos);
                              setReplaySelection({ view: 'primary', time: candle });
                              setLondonNote({ session: replaySession.id, at, open: candle, note, side, eligible });
                              setSurface('decision');
                            }}
                          />
                        </LazyBoundary>
                      )}
                      {replayArchive && (
                        <FrozenReplayCoverage panes={archivePanes} start={replaySession?.request?.start} end={replaySession?.request?.end} />
                      )}
                      <div className="terminal-inspector" role="region" aria-label="Evidence Inspector">
                        <DataTrust
                          key={inspectedPane?.view ?? 'primary'}
                          data={
                            inspectedPane
                              ? inspectionFeed && { ...inspectionFeed, candles: inspectionCandles }
                              : replayData
                                ? { ...replayData, candles: visibleCandles, coverage: undefined }
                                : data
                          }
                          symbol={inspectedPane?.data.symbol ?? symbol}
                          timeframe={inspectedPane?.data.timeframe ?? timeframe}
                          error={replayActive ? undefined : error || pollError}
                        />
                      </div>
                    </InspectorSettingsRow>
                  </section>
                  <section id="terminal-journal" tabIndex={-1} aria-label="Journal">
                    <InspectorSettingsRow label="Journal" icon={<BookOpen size={15} />} keepMounted={false}>
                      <ChartJournal
                        revision={journalRevision}
                        onReturn={location => {
                          const journal = document.querySelector<HTMLDetailsElement>('#terminal-journal .inspector-settings');
                          if (journal) journal.open = false;
                          closeSurface();
                          onJournalReturn?.(location);
                        }}
                      />
                    </InspectorSettingsRow>
                  </section>
                </aside>
              </TerminalSurface>
            </DockPanel>
          </PanelDeck>
          <TerminalSurface title="Record decision" active={surface === 'decision'} close={closeSurface}>
            <p>
              {decisionSymbol} · {decisionFrame}
              {openTime !== undefined && ' · Candle ' + terminalClock(openTime * 1000) + ' ' + zone}
            </p>
            {cutoff != null && <p>Decision cutoff · {cutoffLabel}</p>}
            {playbook && <p>{playbook.note}</p>}
            {visibleOrigin && (
              <p>
                Originating scan revision · {visibleOrigin.signal_reference.event_key} · {visibleOrigin.signal_reference.status}
              </p>
            )}
            {!chartCapture && (
              <button disabled={unverifiedDecision || !canSaveCapture || !visibleCandles.length || currentCapture?.saving} onClick={() => captureButton.current?.click()}>
                Attach chart capture
              </button>
            )}
            {surface === 'decision' && currentCapture?.status && <p role="status">{currentCapture.status}</p>}
            {surface === 'decision' && decisionActions}
            {chartCapture && (
              <ChartPassEditor
                key={chartCapture}
                snapshot={chartCapture}
                symbol={decisionSymbol}
                initialReason={playbook?.note}
                reference={visibleOrigin?.signal_reference}
                active={surface === 'decision'}
                onCommitted={() => setJournalRevision(value => value + 1)}
              />
            )}
          </TerminalSurface>
        </div>
      </WorkspacePanels>
    </div>
  );
}
