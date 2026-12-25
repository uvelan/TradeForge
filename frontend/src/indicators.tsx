import { Input, SelectControl } from './FormControls';
import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from './api';
import { isValidIndicatorPeriod, loadIndicatorCatalog, periodBounds } from './indicatorCatalog';
import type { Candle, CandleResponse, ChartSource, Timeframe } from './types';
import { frameMinutes } from './types';
import { useStableCandles } from './candleSeriesSync';
import { MultiChoiceField } from './SearchableDropdowns';
import { IndicatorPanel, type IndicatorRow } from './IndicatorPanel';
import { Explain } from './MethodLibrary';
import { useBrokerStudyPlots, type BrokerStudy } from './brokerStudyPlots';
import { useBrokerPeriodLevels } from './brokerPeriodLevels';
import { useWorkspacePreference } from './useWorkspacePreference';
import {
  CrtEditor,
  FvgEditor,
  LiquidityEditor,
  ObEditor,
  ScheduleEditor,
  StructureEditor,
  crtVisibility,
  fvgVisibility,
  isStructureStudy,
  liquidityVisibility,
  obVisibility,
  structureVisibility,
  type Collection,
  type CurrentLiquidityPool,
  type CrtEvent,
  type Definition,
  type FvgEvent,
  type IndicatorResult,
  type IndicatorSessionWindow,
  type LiquidityEvent,
  type ObEvent,
  type OlderPage,
  type Schedule,
  type Settings,
  type StructureEvent,
  type TimingPolicy,
} from './indicatorEditors';

export type {
  CurrentLiquidityPool,
  CrtEvent,
  FvgEvent,
  IndicatorResult,
  IndicatorSessionWindow,
  LiquidityEvent,
  ObEvent,
  StructureEvent,
};

const coverageLabels: Record<string, string> = {
  COMPLETE: 'Confirmed previous range',
  UNKNOWN_SCHEDULE: 'Unknown trading schedule',
  SOURCE_INTEGRITY_FAILURE: 'Source integrity failure',
  SOURCE_MISMATCH: 'Source identity mismatch',
  MISSING_OPEN_CANDLES: 'Insufficient history: expected market-open candles are missing',
  REFERENCE_ABSENT: 'Insufficient history: reference period absent',
  MARKET_CLOSED: 'Market closed throughout reference period',
  HISTORY_UNAVAILABLE: 'Historical context unavailable',
  HISTORY_LIMIT: 'Historical context exceeds read limits',
  UNALIGNED_MARKET_BOUNDARY: 'Timeframe crosses a market boundary',
  SCHEDULE_MISMATCH: 'Observed bars conflict with the selected schedule',
};

// Only plotted candle anchors use broker labels. Evidence availability and confirmation stay in UTC.
function structureOnBrokerAxis(result: IndicatorResult, times: ReadonlyMap<number, number>): IndicatorResult {
  const lookup = (time?: number | null) => (time == null ? undefined : times.get(time));
  if (result.id === 'market_structure') {
    const project = (e: StructureEvent) => ({
      ...e,
      pivot_time: lookup(e.pivot_time),
      confirmation_bar_time: lookup(e.confirmation_bar_time),
      level_time: lookup(e.level_time),
      break_time: lookup(e.break_time),
    });
    return { ...result, pivots: result.pivots?.map(project), breaks: result.breaks?.map(project) };
  }
  const projectBlock = (e: ObEvent) => {
    const candidate_time = lookup(e.candidate_time),
      observation_time = lookup(e.observation_time),
      break_time = lookup(e.break_time);
    return candidate_time === undefined || observation_time === undefined || break_time === undefined
      ? []
      : [{ ...e, candidate_time, observation_time, break_time }];
  };
  return {
    ...result,
    chart_breaks: result.chart_breaks?.flatMap(e => {
      const time = lookup(e.break_time);
      return time === undefined ? [] : [{ ...e, break_time: time }];
    }),
    ob_revisions: result.ob_revisions?.flatMap(projectBlock),
    current_obs: result.current_obs && {
      ...result.current_obs,
      evaluated_through: lookup(result.current_obs.evaluated_through),
      items: result.current_obs.items.flatMap(projectBlock),
    },
  };
}

const preference = 'tradeforge.workspace.indicators-v1';
const emptyResults: IndicatorResult[] = [];
const candleInputLimit = 2000;
const partitionInputLimit = 500;
function stored(key: string): Settings[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) ?? '[]');
    if (Array.isArray(value))
      return value
        .filter((item): item is Settings => Boolean(item && typeof item.id === 'string' && item.id.length <= 40))
        .slice(0, 8);
  } catch {
    /* Use the primary indicator setting when storage is unavailable. */
  }
  return [];
}

function useObservedCandles(inputCandles: Candle[], timeframe: Timeframe, evaluating: boolean, replayCutoff?: number) {
  // A quote tick can rerender the chart while the closed-bar evidence stays identical.
  // Advance live evidence only when a bar has both closed and become available.
  const [releaseTick, wakeAtRelease] = useState(0);
  const { observed, cutoff, nextRelease } = useMemo(() => {
    if (replayCutoff !== undefined || !evaluating) return { observed: inputCandles, cutoff: replayCutoff, nextRelease: Infinity };
    const now = Math.floor(Date.now() / 1000);
    const observed: Candle[] = [];
    let cutoff: number | undefined;
    let nextRelease = Infinity;
    for (const bar of inputCandles) {
      const release = Math.max(bar.time + frameMinutes[timeframe] * 60, bar.available_at ?? 0);
      if (release <= now) {
        observed.push(bar);
        cutoff = Math.max(cutoff ?? 0, release);
      } else nextRelease = Math.min(nextRelease, release);
    }
    return { observed, cutoff, nextRelease };
  }, [inputCandles, timeframe, replayCutoff, evaluating, releaseTick]);
  useEffect(() => {
    if (!Number.isFinite(nextRelease)) return;
    const timer = window.setTimeout(
      () => wakeAtRelease(n => n + 1),
      Math.min(2_147_483_647, Math.max(0, nextRelease * 1000 - Date.now())),
    );
    return () => window.clearTimeout(timer);
  }, [nextRelease, releaseTick]);
  return { observed, cutoff };
}

function collectionOwner(collection: Collection): string {
  if (collection === 'current_crt' || collection.startsWith('crt_')) return 'candle_range_theory';
  if (collection === 'current_pools' || collection === 'pools' || collection === 'sweeps') return 'liquidity_sweeps';
  if (collection === 'current_obs' || collection === 'ob_formations' || collection === 'ob_revisions')
    return 'order_blocks';
  if (collection === 'current_fvgs' || collection === 'formations' || collection === 'revisions')
    return 'fair_value_gap';
  return 'market_structure';
}

function useIndicatorEvaluation(body: string) {
  const [response, setResponse] = useState<{ key: string; results?: IndicatorResult[]; error?: string }>();
  useEffect(() => {
    if (!body) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const data = await api.post<{ results?: IndicatorResult[] }>('/indicators/evaluate', JSON.parse(body), {
          signal: controller.signal,
        });
        if (!Array.isArray(data?.results)) throw new Error('Invalid indicator settings');
        if (!controller.signal.aborted) setResponse({ key: body, results: data.results });
      } catch (error) {
        if (!controller.signal.aborted) setResponse({ key: body, error: (error as Error).message });
      }
    }, 80);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [body]);

  return response?.key === body ? response : undefined;
}

export function useChartIndicator(
  enabled: boolean,
  candles: Candle[],
  source: ChartSource,
  timeframe: Timeframe,
  symbol: string,
  replayCutoff: number | undefined,
  feed?: CandleResponse,
  frozen = false,
  request?: { indicator?: string; sequence: number },
  pane = '',
) {
  const scope = pane ? pane + '-' : '';
  const libraryKey = pane ? preference + '-' + pane : preference;
  const [timingPreference, setTimingPreference] = useWorkspacePreference<TimingPolicy>(
    scope + 'analytical-timing',
    'LEGACY_RESEARCH',
  );
  const timingPolicy: TimingPolicy = timingPreference === 'STRICT_CAUSAL' ? 'STRICT_CAUSAL' : 'LEGACY_RESEARCH';
  const [selected, setSelected] = useWorkspacePreference<string>(scope + 'indicator', 'none');
  const [periodText, setPeriod] = useWorkspacePreference<string>(scope + 'indicator-period', '');
  const [settings, setSettings] = useState(() => stored(libraryKey));
  const [search, setSearch] = useState('');
  const [candidates, setCandidates] = useState<string[]>([]);
  const [definitions, setDefinitions] = useState<Definition[]>([]);
  const [libraryError, setLibraryError] = useState('');
  const [olderByIndicator, setOlderByIndicator] = useState<Partial<Record<string, OlderPage>>>({});
  const [pageRequestByIndicator, setPageRequestByIndicator] = useState<
    Partial<Record<string, { key: string; collection: Collection; cursor: string }>>
  >({});
  const [pageErrorByIndicator, setPageErrorByIndicator] = useState<Partial<Record<string, string>>>({});
  const pageControllersRef = useRef<Map<string, AbortController>>(new Map());
  const [selectedCrt, setSelectedCrt] = useState<{ key: string; id: string }>();
  const [selectedOb, setSelectedOb] = useState<{ key: string; id: string }>();
  const [selectedFvg, setSelectedFvg] = useState<{ key: string; id: string }>();
  const [selectedLiquidity, setSelectedLiquidity] = useState<{ key: string; id: string }>();
  useEffect(() => {
    if (request?.indicator) {
      setSelected(request.indicator);
      setPeriod('');
    }
  }, [request, setSelected, setPeriod]);
  useEffect(() => {
    try {
      localStorage.setItem(libraryKey, JSON.stringify(settings));
    } catch {
      /* Keep editing in memory. */
    }
  }, [settings, libraryKey]);

  const scheduleScope = JSON.stringify([source, symbol, feed?.feed_id, feed?.price_basis]);
  const fvgSelectionScope = JSON.stringify([scheduleScope, timeframe, feed?.dataset_id, frozen, timingPolicy]);
  const primary = definitions.find(item => item.id === selected && item.period !== null);
  const liveBroker = source === 'MT5' && feed?.source === 'MT5' && !frozen && replayCutoff === undefined;
  const utcStructure = liveBroker && Boolean(feed?.session_clock_zone);
  const dailySchedule = useMemo<Schedule | undefined>(
    () =>
      utcStructure &&
      timeframe === 'D1' &&
      feed?.feed_id === 'mt5:MetaQuotes-Demo' &&
      ['EURUSD', 'GBPUSD', 'USDJPY'].includes(symbol)
        ? { kind: 'broker_weekdays', timezone: feed.session_clock_zone }
        : undefined,
    [utcStructure, timeframe, feed?.feed_id, feed?.session_clock_zone, symbol],
  );
  const active = useMemo(() => {
    const config = primary
      ? [{ id: primary.id, period: periodText }, ...settings.filter(item => item.id !== primary.id)]
      : settings;
    return config.slice(0, 8).flatMap(item => {
      const definition = definitions.find(row => row.id === item.id && row.timeframes.includes(timeframe));
      if (!definition) return [];
      const period = item.period ? Number(item.period) : definition.period;
      if (!isValidIndicatorPeriod(period, definition)) return [];
      const session = item.session ?? definition.parameters.session;
      if (session && (!session.timezone || !session.start || !session.end || session.start === session.end)) return [];
      const schedule = definition.parameters.schedule ? item.schedules?.[scheduleScope] : undefined;
      const structure = item.structure ?? (definition.parameters.ob ? definition.parameters.structure : undefined);
      const brokerDay = isStructureStudy(item.id) ? dailySchedule : undefined;
      const marketSchedule = item.schedules?.[scheduleScope] ?? brokerDay;
      const useEurusdHolidays =
        brokerDay &&
        symbol === 'EURUSD' &&
        marketSchedule?.kind === 'broker_weekdays' &&
        marketSchedule.timezone === 'Europe/Helsinki';
      const structureInput = structure
        ? {
            ...structure,
            ...(structure.algorithm_version === 2
              ? {
                  market_schedule: useEurusdHolidays
                    ? { ...marketSchedule, holiday_calendar: 'metaquotes_demo_eurusd' }
                    : marketSchedule,
                }
              : {}),
            ...(definition.parameters.ob && !source.endsWith('_SAVED')
              ? { history_bars: 2000 as const, history_start: null }
              : {}),
          }
        : undefined;
      const crt = definition.parameters.crt ? { ...definition.parameters.crt, ...item.crt } : undefined;
      if (crt) {
        const frames = definition.parameters.crt_frames?.[timeframe] ?? [];
        if (crt.reference_frame && !frames.includes(crt.reference_frame)) crt.reference_frame = null;
        crt.market_schedule = item.schedules?.[scheduleScope] ?? { kind: 'unknown' };
        if (!source.endsWith('_SAVED') || crt.history_start === null) {
          crt.history_start = null;
          crt.history_bars = 2000;
          crt.reference_mode = 'aggregated';
        }
      }
      const ob = definition.parameters.ob ? { ...definition.parameters.ob, ...item.ob } : undefined;
      const context =
        crt?.include_context || ob?.include_context ? { policy: item.contextPolicy ?? 'independent' } : undefined;
      return [
        {
          id: item.id,
          ...(crt ? { crt } : {}),
          ...(ob ? { ob } : {}),
          ...(context ? { context } : {}),
          ...(period !== null ? { period } : {}),
          ...(session ? { session } : {}),
          ...(schedule ? { schedule } : {}),
          ...(structureInput ? { structure: structureInput } : {}),
          ...(item.liquidity ? { liquidity: item.liquidity } : {}),
          ...(definition.parameters.fvg
            ? {
                fvg: {
                  ...definition.parameters.fvg,
                  ...item.fvg,
                  market_schedule: item.schedules?.[scheduleScope] ?? { kind: 'unknown' },
                  ...(item.fvg?.history_bars === 10000 && (!source.endsWith('_SAVED') || item.fvg.history_start == null)
                    ? { history_bars: 2000, history_start: null }
                    : {}),
                  tick_size:
                    item.tickSize?.[scheduleScope]?.size && item.tickSize?.[scheduleScope]?.reference
                      ? item.tickSize[scheduleScope].size
                      : undefined,
                  tick_size_reference:
                    item.tickSize?.[scheduleScope]?.size && item.tickSize?.[scheduleScope]?.reference
                      ? item.tickSize[scheduleScope].reference
                      : undefined,
                },
              }
            : {}),
        },
      ];
    });
  }, [definitions, periodText, primary, scheduleScope, settings, source, timeframe, dailySchedule, symbol]);
  const replayLimit = feed?.replay_cutoffs
    ? candles.length > candleInputLimit
      ? 'Indicators unavailable at this cutoff. Evaluation accepts up to 2,000 candles.'
      : (feed.partitions?.length ?? 0) > partitionInputLimit
        ? 'Indicators unavailable for this archive. Evaluation accepts up to 500 source partitions.'
        : undefined
    : undefined;
  const inputCandles = useStableCandles(candles);
  const evaluating = enabled && active.length > 0 && !replayLimit;
  const brokerSessions = liveBroker || (source === 'MT5' && feed?.source === 'MT5' && Boolean(feed.session_clock_zone));
  const sessionInput = useMemo(() => {
    if (!brokerSessions) return undefined;
    const rows: Candle[] = [],
      chartTimes = new Map<number, number>();
    for (const bar of inputCandles) {
      const utc = bar.session_utc_open;
      if (typeof utc !== 'number' || !feed?.session_clock_zone) continue;
      chartTimes.set(utc, bar.time);
      rows.push({ ...bar, time: utc });
    }
    return { rows, chartTimes };
  }, [brokerSessions, inputCandles, feed?.session_clock_zone]);
  // Midnight consumes broker-axis candles and checks their close against a UTC cutoff.
  const liveMidnight = liveBroker && active.some(s => s.id === 'midnight_open') && Boolean(feed?.session_clock_zone);
  // Filtering broker wall labels against UTC drops the latest 2–3 hours.
  // Move period studies onto the verified session clock only with a complete
  // mapping. Never reinterpret archived or explicit availability timestamps.
  const utcPeriods =
    utcStructure &&
    sessionInput?.rows.length === inputCandles.length &&
    inputCandles.every(bar => bar.available_at === undefined);
  const sessionSpecs = useMemo(
    () =>
      active.filter(
        s => (brokerSessions && s.session) || (utcStructure && isStructureStudy(s.id)) || (utcPeriods && s.period !== undefined),
      ),
    [active, brokerSessions, utcStructure, utcPeriods],
  );
  const regularSpecs = useMemo(
    () => active.filter(s => !(liveMidnight && s.id === 'midnight_open') && !sessionSpecs.includes(s)),
    [active, sessionSpecs, liveMidnight],
  );
  const sharedSessionContext = brokerSessions && regularSpecs.some(s => s.crt?.include_context && s.context?.policy === 'shared');
  const { observed, cutoff } = useObservedCandles(inputCandles, timeframe, evaluating && regularSpecs.length > 0, replayCutoff);
  const utc = useObservedCandles(
    sessionInput?.rows ?? inputCandles,
    timeframe,
    evaluating && (sessionSpecs.length > 0 || liveMidnight),
    replayCutoff,
  );
  const regularBody = useMemo(
    () =>
      evaluating &&
      regularSpecs.length &&
      cutoff !== undefined &&
      (observed.length || regularSpecs.some(item => item.id.startsWith('previous_')))
        ? JSON.stringify({
            source,
            timeframe,
            symbol,
            cutoff,
            frozen,
            timing_policy: timingPolicy,
            load_reference: true,
            feed_id: feed?.feed_id,
            ...(brokerSessions ? { broker_session_axis: true } : {}),
            dataset_id: feed?.dataset_id,
            partitions: feed?.partitions,
            price_basis: feed?.price_basis,
            indicators: sharedSessionContext ? active : regularSpecs,
            candles: observed.slice(-candleInputLimit),
          })
        : '',
    [
      regularSpecs,
      sharedSessionContext,
      active,
      brokerSessions,
      observed,
      cutoff,
      evaluating,
      frozen,
      feed?.dataset_id,
      feed?.feed_id,
      feed?.price_basis,
      feed?.partitions,
      source,
      symbol,
      timeframe,
      timingPolicy,
    ],
  );
  const sessionBody = useMemo(
    () =>
      evaluating && sessionSpecs.length && utc.cutoff !== undefined
        ? JSON.stringify({
            source,
            timeframe,
            symbol,
            cutoff: utc.cutoff,
            frozen,
            timing_policy: timingPolicy,
            feed_id: feed?.feed_id,
            price_basis: feed?.price_basis,
            indicators: sessionSpecs.some(s => s.context?.policy === 'shared') ? active : sessionSpecs,
            candles: utc.observed.slice(-candleInputLimit),
          })
        : '',
    [evaluating, sessionSpecs, active, utc.observed, utc.cutoff, frozen, source, timeframe, symbol, timingPolicy, feed?.feed_id, feed?.price_basis],
  );
  const current = useIndicatorEvaluation(regularBody);
  const sessions = useIndicatorEvaluation(sessionBody);
  const midnightBody = useMemo(
    () =>
      evaluating && liveMidnight && utc.cutoff !== undefined
        ? JSON.stringify({
            source,
            symbol,
            timeframe,
            frozen,
            cutoff: utc.cutoff,
            load_reference: true,
            timing_policy: timingPolicy,
            feed_id: feed?.feed_id,
            price_basis: feed?.price_basis,
            indicators: [{ id: 'midnight_open' }],
            candles: inputCandles.slice(-candleInputLimit),
          })
        : '',
    [evaluating, liveMidnight, utc.cutoff, source, symbol, timeframe, frozen, timingPolicy, feed?.feed_id, feed?.price_basis, inputCandles],
  );
  const midnight = useIndicatorEvaluation(midnightBody);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    loadIndicatorCatalog<Definition>()
      .then(items => {
        if (active) {
          setDefinitions(items);
          setLibraryError('');
        }
      })
      .catch(error => {
        if (active) setLibraryError(error.message);
      });
    return () => {
      active = false;
    };
  }, [enabled]);

  useEffect(() => {
    for (const controller of pageControllersRef.current.values()) controller.abort();
    pageControllersRef.current.clear();
    setOlderByIndicator({});
    setPageRequestByIndicator({});
    setPageErrorByIndicator({});
  }, [regularBody, sessionBody]);

  useEffect(() => {
    const controllers = pageControllersRef.current;
    return () => {
      for (const controller of controllers.values()) controller.abort();
      controllers.clear();
    };
  }, []);

  function clearIndicatorPage(indicatorId: string) {
    pageControllersRef.current.get(indicatorId)?.abort();
    pageControllersRef.current.delete(indicatorId);
    setPageRequestByIndicator(prev => ({ ...prev, [indicatorId]: undefined }));
    setOlderByIndicator(prev => ({ ...prev, [indicatorId]: undefined }));
    setPageErrorByIndicator(prev => ({ ...prev, [indicatorId]: '' }));
  }

  function requestOlderPage(key: string, collection: Collection, cursor: string) {
    const indicatorId = collectionOwner(collection);
    if (!key || (key !== regularBody && key !== sessionBody)) return;
    pageControllersRef.current.get(indicatorId)?.abort();
    const controller = new AbortController();
    pageControllersRef.current.set(indicatorId, controller);
    setPageErrorByIndicator(prev => ({ ...prev, [indicatorId]: '' }));
    setPageRequestByIndicator(prev => ({ ...prev, [indicatorId]: { key, collection, cursor } }));
    const input = JSON.parse(key);
    const crt = collection === 'current_crt' || collection.startsWith('crt_');
    const crtKind = collection === 'current_crt' ? 'current' : collection.slice(4, -1);
    const current = collection === 'current_pools' || collection === 'current_fvgs' || collection === 'current_obs';
    const liquid = collection === 'current_pools' || collection === 'pools' || collection === 'sweeps';
    const ob = collection === 'current_obs' || collection === 'ob_formations' || collection === 'ob_revisions';
    const fvg = collection === 'current_fvgs' || collection === 'formations' || collection === 'revisions';
    const spec = input.indicators.find((item: { id: string }) => item.id === indicatorId);
    const first = liquid ? 'pool' : fvg || ob ? 'formation' : 'pivot',
      second = liquid ? 'sweep' : fvg || ob ? 'revision' : 'break';
    const isFirst = collection === 'pivots' || collection === 'pools' || collection === 'formations' || collection === 'ob_formations';
    const compatibleContext =
      spec?.context?.policy === 'shared' ? input.indicators.filter((item: { id: string }) => item.id !== spec.id) : [];
    input.indicators = crt
      ? [
          {
            ...spec,
            crt_delivery: {
              formation_limit: 0,
              sweep_limit: 0,
              revision_limit: 0,
              current_limit: 0,
              [crtKind + '_limit']: crtKind === 'current' ? 8 : 24,
              [crtKind + '_cursor']: cursor,
            },
          },
        ]
      : [
          {
            ...spec,
            [liquid ? 'liquidity_delivery' : fvg ? 'fvg_delivery' : ob ? 'ob_delivery' : 'structure_delivery']: {
              [first + '_limit']: !current && isFirst ? 40 : 0,
              [second + '_limit']: !current && !isFirst ? 40 : 0,
              ...(liquid || fvg || ob ? { current_limit: current ? 40 : 0 } : {}),
              [(current ? 'current' : isFirst ? first : second) + '_cursor']: cursor,
            },
          },
        ];
    input.indicators.push(...compatibleContext);
    void (async () => {
      try {
        const value = await api.post<{ results?: IndicatorResult[] }>('/indicators/evaluate', input, {
          signal: controller.signal,
        });
        const result = value?.results?.[0];
        if (!result) throw Error('Historical event page missing');
        const metadata =
          collection === 'current_crt'
            ? result.current_crt
            : collection === 'crt_formations'
              ? result.crt_page?.formations
              : collection === 'crt_sweeps'
                ? result.crt_page?.sweeps
                : collection === 'crt_revisions'
                  ? result.crt_page?.revisions
                  : collection === 'current_obs'
                    ? result.current_obs
                    : collection === 'ob_formations'
                      ? result.ob_page?.formations
                      : collection === 'ob_revisions'
                        ? result.ob_page?.revisions
                        : collection === 'current_fvgs'
                          ? result.current_fvgs
                          : collection === 'formations' || collection === 'revisions'
                            ? result.fvg_page?.[collection]
                            : collection === 'current_pools'
                              ? result.current_pools
                              : collection === 'pools' || collection === 'sweeps'
                                ? result.liquidity_page?.[collection]
                                : result.event_page?.[collection];
        const events =
          collection === 'current_crt'
            ? result.current_crt?.items
            : collection === 'current_obs'
              ? result.current_obs?.items
              : collection === 'current_fvgs'
                ? result.current_fvgs?.items
                : collection === 'current_pools'
                  ? result.current_pools?.items.map(pool => ({ ...pool, id: pool.revision_id }))
                  : result[collection];
        if (!metadata) throw Error('Historical event page missing');
        if (!controller.signal.aborted)
          setOlderByIndicator(prev => ({ ...prev, [indicatorId]: { key, collection, metadata, events: events ?? [] } }));
      } catch (error) {
        if (!controller.signal.aborted) setPageErrorByIndicator(prev => ({ ...prev, [indicatorId]: (error as Error).message }));
      } finally {
        if (pageControllersRef.current.get(indicatorId) === controller) pageControllersRef.current.delete(indicatorId);
        if (!controller.signal.aborted) setPageRequestByIndicator(prev => ({ ...prev, [indicatorId]: undefined }));
      }
    })();
  }

  const sessionData = useMemo(() => {
    if (!sessions?.results || !sessionInput) return emptyResults;
    return sessions.results
      .filter(r => sessionSpecs.some(s => s.id === r.id))
      .map(result => ({
        ...result,
        series: Object.fromEntries(
          Object.entries(result.series).map(([key, points]) => [
            key,
            points.flatMap(point => {
              const time = sessionInput.chartTimes.get(point.time);
              if (time === undefined) return [];
              return [
                {
                  ...point,
                  time,
                  ...(point.pivot_time === undefined ? {} : { pivot_time: sessionInput.chartTimes.get(point.pivot_time) }),
                },
              ];
            }),
          ]),
        ),
      }));
  }, [sessions, sessionInput, sessionSpecs]);
  const visibility = settings.find(item => item.id === 'market_structure')?.visibility ?? structureVisibility;
  const liquidVisibility = settings.find(item => item.id === 'liquidity_sweeps')?.liquidityVisibility ?? liquidityVisibility;
  const rangeVisibility = settings.find(item => item.id === 'candle_range_theory')?.crtVisibility ?? crtVisibility;
  const blockVisibility = settings.find(item => item.id === 'order_blocks')?.obVisibility ?? obVisibility;
  const gapVisibility = settings.find(item => item.id === 'fair_value_gap')?.fvgVisibility ?? fvgVisibility;
  const data = useMemo(
    () =>
      [...(current?.results ?? []).filter(r => regularSpecs.some(s => s.id === r.id)), ...sessionData, ...(midnight?.results ?? [])].map(
        item =>
          item.id === 'market_structure'
            ? { ...item, visibility }
            : item.id === 'liquidity_sweeps'
              ? { ...item, liquidityVisibility: liquidVisibility }
              : item.id === 'fair_value_gap'
                ? { ...item, fvgVisibility: gapVisibility }
                : item.id === 'order_blocks'
                  ? { ...item, obVisibility: blockVisibility }
                  : item.id === 'candle_range_theory'
                    ? { ...item, crtVisibility: rangeVisibility }
                    : item,
      ),
    [current, regularSpecs, sessionData, midnight, visibility, liquidVisibility, gapVisibility, blockVisibility, rangeVisibility],
  );
  const warnings = [...new Set(data.filter(row => !row.coverage).flatMap(row => row.warnings))];
  const brokerClock =
    evaluating &&
    !frozen &&
    replayCutoff === undefined &&
    source === 'MT5' &&
    feed?.timestamp_policy === 'UNVERIFIED_TIMESTAMP_DOMAIN' &&
    observed.length < inputCandles.length &&
    inputCandles.every(bar => bar.available_at === undefined);
  const studies = useMemo(
    () =>
      active.flatMap<BrokerStudy>(item => {
        const def = definitions.find(d => d.id === item.id);
        return def?.period && item.period ? [{ id: item.id, period: item.period, unit: def.unit }] : [];
      }),
    [active, definitions],
  );
  const plots = useBrokerStudyPlots(brokerClock && !utcPeriods ? inputCandles : undefined, timeframe, scheduleScope, studies, data);
  const usesBrokerPeriods = (id: string) =>
    liveBroker &&
    (id === 'previous_day' || id === 'previous_week') &&
    (settings.find(s => s.id === id)?.schedules?.[scheduleScope]?.kind ?? 'unknown') === 'unknown';
  const indicatorLabel = (definition: Definition) =>
    usesBrokerPeriods(definition.id)
      ? definition.id === 'previous_day'
        ? 'Previous broker day'
        : 'Previous broker week'
      : definition.label;
  // Only the opening time of the forming bar is used to place an already-known level.
  const formingTime = feed?.latest_unconfirmed ? feed.candles.at(-1)?.time : undefined;
  const chartTimes = useMemo(() => {
    const times = inputCandles.map(b => b.time);
    if (formingTime !== undefined && formingTime > (times.at(-1) ?? 0)) times.push(formingTime);
    return times;
  }, [inputCandles, formingTime]);
  const brokerRange = (id: string) => evaluating && usesBrokerPeriods(id) && active.some(s => s.id === id);
  const day = useBrokerPeriodLevels('D1', brokerRange('previous_day'), chartTimes, symbol, feed?.feed_id, feed?.price_basis);
  const week = useBrokerPeriodLevels('W1', brokerRange('previous_week'), chartTimes, symbol, feed?.feed_id, feed?.price_basis);
  const chartData = useMemo(() => {
    const rows = plots.data
      .filter(r => !(day.enabled && r.id === 'previous_day') && !(week.enabled && r.id === 'previous_week'))
      .map(r => (utcStructure && sessionInput && isStructureStudy(r.id) ? structureOnBrokerAxis(r, sessionInput.chartTimes) : r));
    if (day.levels) rows.push(day.levels);
    if (week.levels) rows.push(week.levels);
    return rows;
  }, [plots.data, day.enabled, day.levels, week.enabled, week.levels, utcStructure, sessionInput]);
  const choices = definitions.map(item => {
    const enabled = item.id === primary?.id || settings.some(config => config.id === item.id);
    const unsupported = !item.timeframes.includes(timeframe);
    const description = [
      enabled && 'Already enabled',
      unsupported && `Unavailable on ${timeframe}. Supported timeframes: ${item.timeframes.join(', ')}.`,
    ]
      .filter(Boolean)
      .join('. ');
    return {
      value: item.id,
      label: indicatorLabel(item),
      description,
      disabled: enabled || unsupported,
      searchOnly: enabled || unsupported,
    };
  });
  const extraPrimarySlot = primary && !settings.some(item => item.id === primary.id) ? 1 : 0;
  const slots = Math.max(0, 8 - settings.length - extraPrimarySlot);
  const pending = candidates.filter(id => choices.some(item => item.value === id && !item.disabled)).slice(0, slots);
  function update(id: string, patch: Partial<Settings>) {
    setSettings(items => items.map(item => (item.id === id ? { ...item, ...patch } : item)));
  }
  const library = (
    <>
      <label>
        Evidence timing policy{' '}
        <SelectControl value={timingPolicy} onChange={event => setTimingPreference(event.target.value as TimingPolicy)}>
          <option value="LEGACY_RESEARCH">Legacy research</option>
          <option value="STRICT_CAUSAL">Strict causal</option>
        </SelectControl>
      </label>
      <p role="status">
        {timingPolicy === 'LEGACY_RESEARCH'
          ? 'Research-only evidence'
          : 'Strict causal evidence · eligibility is evaluated per observation'}
      </p>
      <MultiChoiceField label="Add indicator" options={choices} values={pending} max={slots} setValues={setCandidates} initial={search} />
      <button
        type="button"
        className="small-tool"
        disabled={!pending.length}
        onClick={() => {
          setSettings(items => [...items, ...pending.map(id => ({ id }))]);
          setCandidates([]);
        }}
      >
        {pending.length > 1 ? `Enable ${pending.length} indicators` : 'Enable indicator'}
      </button>
    </>
  );
  function removeIndicator(id: string) {
    setSettings(items => items.filter(item => item.id !== id));
    if (id === selected) {
      setSelected('none');
      setPeriod('');
    }
  }
  const rows: IndicatorRow[] = [];
  if (primary)
    rows.push({
      id: primary.id,
      label: primary.label,
      value: periodText || String(primary.period),
      renderEditor: () => (
        <fieldset key={primary.id}>
          <legend>{primary.label}</legend>
          <Explain id={'indicator.' + primary.id} label={'Explain ' + primary.label} />
          <label>
            Period{' '}
            <Input
              type="number"
              {...periodBounds(primary)}
              step={1}
              value={periodText}
              placeholder={String(primary.period)}
              onChange={event => setPeriod(event.target.value)}
            />
          </label>
          <button type="button" className="small-tool" onClick={() => removeIndicator(primary.id)}>
            Disable {primary.label}
          </button>
        </fieldset>
      ),
    });
  for (const item of settings.filter(item => item.id !== selected)) {
    const body = sessionSpecs.some(s => s.id === item.id) ? sessionBody : regularBody;
    const definition = definitions.find(row => row.id === item.id);
    if (!definition) continue;
    const session = item.session ?? definition.parameters.session;
    const schedule: Schedule = item.schedules?.[scheduleScope] ?? {
      kind: source === 'DEMO' || source === 'BINANCE_SPOT' ? 'continuous' : 'unknown',
    };
    const updateSchedule = (patch: Partial<Schedule>) =>
      update(item.id, { schedules: { ...item.schedules, [scheduleScope]: { ...schedule, ...patch } } });
    const value = !definition.timeframes.includes(timeframe)
      ? 'Unavailable'
      : session
        ? session.start + '–' + session.end
        : definition.period !== null
          ? item.period || String(definition.period)
          : undefined;
    const paging = {
      body,
      older: olderByIndicator[item.id],
      pageRequest: pageRequestByIndicator[item.id],
      pageError: pageErrorByIndicator[item.id],
      requestOlderPage,
      clearIndicatorPage,
    };
    const result = data.find(row => row.id === item.id);
    rows.push({
      id: item.id,
      label: indicatorLabel(definition),
      value,
      renderEditor: () => (
        <fieldset key={item.id}>
          <legend>{indicatorLabel(definition)}</legend>
          <Explain id={'indicator.' + item.id} label={'Explain ' + indicatorLabel(definition)} />
          {item.id === 'midnight_open' && (
            <small>Opening price at 00:00 America/New_York, shown after the opening candle closes.</small>
          )}
          {definition.period !== null && (
            <label>
              Period{' '}
              <Input
                type="number"
                {...periodBounds(definition)}
                step={1}
                value={item.period ?? ''}
                placeholder={String(definition.period)}
                onChange={event => update(item.id, { period: event.target.value })}
              />
            </label>
          )}
          {session && (
            <>
              <label>
                Timezone{' '}
                <Input
                  value={session.timezone}
                  onChange={event => update(item.id, { session: { ...session, timezone: event.target.value } })}
                />
              </label>
              <label>
                Start{' '}
                <Input
                  type="time"
                  value={session.start}
                  onChange={event => update(item.id, { session: { ...session, start: event.target.value } })}
                />
              </label>
              <label>
                End{' '}
                <Input
                  type="time"
                  value={session.end}
                  onChange={event => update(item.id, { session: { ...session, end: event.target.value } })}
                />
              </label>
            </>
          )}
          {definition.parameters.structure && (
            <StructureEditor
              item={item}
              definition={definition}
              result={result}
              source={source}
              scheduleScope={scheduleScope}
              dailySchedule={dailySchedule}
              visibility={visibility}
              update={update}
              {...paging}
            />
          )}
          {definition.parameters.liquidity && (
            <LiquidityEditor
              item={item}
              definition={definition}
              result={result}
              liquidVisibility={liquidVisibility}
              selectedLiquidity={selectedLiquidity}
              setSelectedLiquidity={setSelectedLiquidity}
              update={update}
              {...paging}
            />
          )}
          {definition.parameters.crt && (
            <CrtEditor
              item={item}
              definition={definition}
              result={result}
              source={source}
              timeframe={timeframe}
              scheduleScope={scheduleScope}
              fvgSelectionScope={fvgSelectionScope}
              rangeVisibility={rangeVisibility}
              selectedCrt={selectedCrt}
              setSelectedCrt={setSelectedCrt}
              update={update}
              {...paging}
            />
          )}
          {definition.parameters.ob && (
            <ObEditor
              item={item}
              definition={definition}
              result={result}
              fvgSelectionScope={fvgSelectionScope}
              blockVisibility={blockVisibility}
              selectedOb={selectedOb}
              setSelectedOb={setSelectedOb}
              update={update}
              {...paging}
            />
          )}
          {definition.parameters.fvg && (
            <FvgEditor
              item={item}
              definition={definition}
              gap={result}
              source={source}
              scheduleScope={scheduleScope}
              fvgSelectionScope={fvgSelectionScope}
              gapVisibility={gapVisibility}
              selectedFvg={selectedFvg}
              setSelectedFvg={setSelectedFvg}
              update={update}
              {...paging}
            />
          )}
          {definition.parameters.schedule && (
            <ScheduleEditor
              itemId={item.id}
              liveBroker={liveBroker}
              schedule={schedule}
              updateSchedule={updateSchedule}
            />
          )}
          {!definition.timeframes.includes(timeframe) && <small>Unavailable on {timeframe}</small>}
          <button className="small-tool" type="button" onClick={() => removeIndicator(item.id)}>
            Disable {indicatorLabel(definition)}
          </button>
        </fieldset>
      ),
    });
  }
  const controls = enabled && (
    <IndicatorPanel
      rows={rows}
      activeCount={active.length}
      library={library}
      onRemove={removeIndicator}
      warning={Boolean(
        libraryError ||
          current?.error ||
          sessions?.error ||
          midnight?.error ||
          warnings.length ||
          plots.failed?.length ||
          brokerClock ||
          (active.length && replayLimit),
      )}
      status={
        <>
          {brokerClock && (
            <small role="status">
              Broker time is unverified. Chart studies use closed broker bars. Timed evidence uses the UTC cutoff.
            </small>
          )}
          {sessionSpecs.some(s => s.session) && (
            <small role="status">
              {feed?.session_clock_zone
                ? 'Session hours use UTC converted from ' + feed.session_clock_zone + ' broker time.'
                : 'Session levels unavailable: broker timezone unknown.'}
            </small>
          )}
          {plots.failed?.length ? (
            <small role="status">Broker chart calculation unavailable for {plots.failed.join(', ')}.</small>
          ) : null}
          {[day, week]
            .filter(range => range.enabled)
            .map(range => (
              <small key={range.id} role="status">
                {range.id === 'previous_day' ? 'Previous broker day' : 'Previous broker week'} · {range.status}
              </small>
            ))}
          {data.flatMap(row => {
            if (!row.coverage || usesBrokerPeriods(row.id)) return [];
            const label = definitions.find(item => item.id === row.id)?.label ?? row.id;
            const status = coverageLabels[row.coverage.status] ?? row.coverage.status;
            return (
              <small key={row.id} role="status">
                {label} · {status}
                {row.coverage.confirmation_status === 'provisional' && ' · provisional evidence'}
              </small>
            );
          })}
          <small role="status">
            {libraryError ||
              (active.length && replayLimit) ||
              current?.error ||
              sessions?.error ||
              midnight?.error ||
              ((regularSpecs.length > 0 || (sessionSpecs.length > 0 && feed?.session_clock_zone)) &&
                cutoff === undefined &&
                utc.cutoff === undefined &&
                'Waiting for an available closed candle') ||
              (warnings.length
                ? warnings.map(value => value.toLowerCase().replaceAll('_', ' ')).join(' · ')
                : selected === 'swings'
                  ? 'Markers appear at the pivot after confirmation'
                  : active.length
                    ? active.some(item => item.session)
                      ? 'Closed candles · dashed session levels are developing'
                      : 'Closed candles'
                    : '')}
          </small>
        </>
      }
    />
  );
  const sessionWindows = definitions.flatMap(definition => {
    const configured = settings.find(item => item.id === definition.id);
    const window = configured?.session ?? definition.parameters.session;
    return window ? [{ id: definition.id, window, enabled: enabled && Boolean(configured) }] : [];
  });
  return {
    data,
    chartData,
    controls,
    sessionWindows,
    sessionInput,
    search,
    searchLayers: (value: string) => {
      setSearch(value);
      setCandidates([]);
    },
  };
}
