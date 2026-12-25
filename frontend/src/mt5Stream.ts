import { mt5Disabled } from './providerMode';
import { api } from './api';
import type { CandleResponse, MarketQuote, Timeframe } from './types';

export type Mt5TransportMode = 'idle' | 'sse' | 'polling';

export interface Mt5LiveOptions {
  symbol: string;
  timeframe: Timeframe;
  limit?: number;
  includeLatest?: boolean;
  quoteSymbols?: readonly string[];
  onCandles: (update: CandleResponse) => void;
  onQuotes?: (quotes: Record<string, number | null>) => void;
  onError?: (message: string) => void;
  onTransportChange?: (mode: Mt5TransportMode) => void;
  pollIntervalMs?: number;
  quotePollIntervalMs?: number;
  reconnectDelayMs?: number;
  maxReconnectDelayMs?: number;
}

export function mergeMt5Candles(
  current: CandleResponse | null | undefined,
  update: CandleResponse,
  maxBars: number,
): CandleResponse | null | undefined {
  if (!update.candles.length) return current;
  if (!current) return { ...update, candles: update.candles.slice(-maxBars) };
  if (current.feed_id !== update.feed_id || current.price_basis !== update.price_basis) {
    return { ...update, candles: update.candles.slice(-maxBars) };
  }
  const first = update.candles[0].time;
  const lastCurrent = current.candles.at(-1)?.time ?? 0;
  const lastUpdate = update.candles.at(-1)!.time;
  if (lastUpdate < lastCurrent) return current;
  const candles = [...current.candles.filter(bar => bar.time < first), ...update.candles].slice(-maxBars);
  return { ...update, candles };
}

export function mt5StreamUrl(options: {
  symbol: string;
  timeframe: Timeframe;
  limit: number;
  includeLatest: boolean;
  quoteSymbols: readonly string[];
}): string {
  const params = new URLSearchParams({
    symbol: options.symbol,
    timeframe: options.timeframe,
    limit: String(options.limit),
    include_latest: String(options.includeLatest),
  });
  if (options.quoteSymbols.length > 0) {
    params.set('quote_symbols', options.quoteSymbols.join(','));
  }
  return '/research/api/market/mt5/stream?' + params.toString();
}

export function subscribeMt5Live(options: Mt5LiveOptions): () => void {
  if (mt5Disabled) {
    options.onTransportChange?.('idle');
    return () => {};
  }
  const limit = options.limit ?? 10;
  const includeLatest = options.includeLatest ?? true;
  const quoteSymbols = options.quoteSymbols ?? [];
  const pollIntervalMs = options.pollIntervalMs ?? 5000;
  const quotePollIntervalMs = options.quotePollIntervalMs ?? 10000;
  const reconnectBaseMs = options.reconnectDelayMs ?? 5000;
  const maxReconnectDelayMs = options.maxReconnectDelayMs ?? 60_000;

  let closed = false;
  let source: EventSource | null = null;
  let pollTimer: ReturnType<typeof setInterval> | null = null;
  let quoteTimer: ReturnType<typeof setInterval> | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let pollingAbort: AbortController | null = null;
  let fallbackGeneration = 0;
  let reconnectAttempt = 0;
  let pollInFlight = false;
  let quoteInFlight = false;
  let transport: Mt5TransportMode = 'idle';

  const isHidden = () => typeof document !== 'undefined' && document.hidden;

  function setTransport(next: Mt5TransportMode) {
    if (transport === next) return;
    transport = next;
    options.onTransportChange?.(next);
  }

  function stopPolling() {
    if (pollTimer !== null) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    if (quoteTimer !== null) {
      clearInterval(quoteTimer);
      quoteTimer = null;
    }
    if (pollingAbort) {
      pollingAbort.abort();
      pollingAbort = null;
    }
    pollInFlight = false;
    quoteInFlight = false;
  }

  function stopSse() {
    if (source) {
      source.close();
      source = null;
    }
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  }

  function createPollSignal(parent: AbortSignal, timeoutMs: number): { signal: AbortSignal; cleanup: () => void } {
    if (typeof AbortSignal.any === 'function' && typeof AbortSignal.timeout === 'function') {
      return { signal: AbortSignal.any([parent, AbortSignal.timeout(timeoutMs)]), cleanup: () => {} };
    }
    const child = new AbortController();
    const onParentAbort = () => child.abort(parent.reason);
    if (parent.aborted) {
      child.abort(parent.reason);
      return { signal: child.signal, cleanup: () => {} };
    }
    parent.addEventListener('abort', onParentAbort, { once: true });
    const timer = setTimeout(() => child.abort(new DOMException('Request timed out', 'TimeoutError')), timeoutMs);
    return {
      signal: child.signal,
      cleanup: () => {
        clearTimeout(timer);
        parent.removeEventListener('abort', onParentAbort);
      },
    };
  }

  async function pollCandlesOnce() {
    if (closed || transport !== 'polling' || pollInFlight || isHidden()) return;
    const controller = pollingAbort;
    if (!controller || controller.signal.aborted) return;
    const generation = fallbackGeneration;
    pollInFlight = true;
    const { signal, cleanup } = createPollSignal(controller.signal, 12_000);
    try {
      const params = new URLSearchParams({
        symbol: options.symbol,
        timeframe: options.timeframe,
        source: 'MT5',
        limit: String(limit),
        include_latest: String(includeLatest),
      });
      const update = await api.get<CandleResponse>('/market/candles?' + params.toString(), { signal });
      if (!closed && transport === 'polling' && generation === fallbackGeneration && !controller.signal.aborted && !isHidden()) {
        options.onCandles(update);
      }
    } catch {
      if (!closed && transport === 'polling' && generation === fallbackGeneration && !controller.signal.aborted && !isHidden()) {
        options.onError?.('MT5 update unavailable');
      }
    } finally {
      cleanup();
      if (generation === fallbackGeneration) pollInFlight = false;
    }
  }

  async function pollQuotesOnce() {
    if (closed || transport !== 'polling' || !quoteSymbols.length || quoteInFlight || isHidden()) return;
    const controller = pollingAbort;
    if (!controller || controller.signal.aborted) return;
    const generation = fallbackGeneration;
    quoteInFlight = true;
    try {
      const entries = await Promise.all(
        quoteSymbols.map(async symbol => {
          try {
            const quote = await api.get<MarketQuote>(
              `/market/quote?symbol=${encodeURIComponent(symbol)}&source=MT5`,
              { signal: controller.signal },
            );
            return [symbol, quote.bid] as const;
          } catch {
            return [symbol, null] as const;
          }
        }),
      );
      if (!closed && transport === 'polling' && generation === fallbackGeneration && !controller.signal.aborted && !isHidden()) {
        options.onQuotes?.(Object.fromEntries(entries));
      }
    } finally {
      if (generation === fallbackGeneration) quoteInFlight = false;
    }
  }

  function startPollingFallback() {
    if (closed || isHidden()) return;
    // Enforce single active transport: SSE must be closed before polling starts.
    stopSse();
    stopPolling();
    fallbackGeneration++;
    pollingAbort = new AbortController();
    setTransport('polling');
    pollTimer = setInterval(() => {
      void pollCandlesOnce();
    }, pollIntervalMs);
    if (quoteSymbols.length > 0 && options.onQuotes) {
      void pollQuotesOnce();
      quoteTimer = setInterval(() => {
        void pollQuotesOnce();
      }, quotePollIntervalMs);
    }
    if (typeof EventSource !== 'undefined' && reconnectBaseMs > 0 && !isHidden()) {
      const cap = Math.max(reconnectBaseMs, maxReconnectDelayMs);
      const exp = Math.min(cap, reconnectBaseMs * 2 ** reconnectAttempt);
      const delayMs = Math.min(cap, Math.round(exp * (0.8 + Math.random() * 0.4)));
      reconnectAttempt++;
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        if (!closed && !isHidden()) startSse();
      }, delayMs);
    }
  }

  function parsePayload(raw: string): { candles?: CandleResponse; quotes?: Record<string, number | null>; error?: string } | null {
    try {
      return JSON.parse(raw);
    } catch {
      return null;
    }
  }

  function startSse() {
    if (closed || isHidden()) return;
    if (typeof EventSource === 'undefined') {
      startPollingFallback();
      return;
    }
    // Never overlap polling with an active/connecting EventSource.
    stopPolling();
    stopSse();
    setTransport('sse');
    const es = new EventSource(mt5StreamUrl({
      symbol: options.symbol,
      timeframe: options.timeframe,
      limit,
      includeLatest,
      quoteSymbols,
    }));
    source = es;

    const handleFrame = (event: MessageEvent<string>) => {
      if (closed || source !== es || isHidden()) return;
      const data = parsePayload(event.data);
      if (!data) return;
      if (data.candles || data.quotes) reconnectAttempt = 0;
      if (data.candles) options.onCandles(data.candles);
      if (data.quotes && options.onQuotes) options.onQuotes(data.quotes);
    };

    es.addEventListener('snapshot', handleFrame as EventListener);
    es.addEventListener('candles', handleFrame as EventListener);
    es.addEventListener('quote', handleFrame as EventListener);
    es.addEventListener('mt5_error', ((event: MessageEvent<string>) => {
      if (closed || source !== es || isHidden()) return;
      const data = parsePayload(event.data);
      if (data?.error) options.onError?.(data.error);
    }) as EventListener);

    es.onerror = () => {
      if (closed || source !== es) return;
      if (isHidden()) {
        stopSse();
        setTransport('idle');
        return;
      }
      startPollingFallback();
    };
  }

  const onVisibilityChange = () => {
    if (closed) return;
    if (isHidden()) {
      fallbackGeneration++;
      stopPolling();
      stopSse();
      setTransport('idle');
    } else if (transport === 'idle') {
      startSse();
    }
  };

  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', onVisibilityChange);
  }

  if (isHidden()) {
    setTransport('idle');
  } else {
    startSse();
  }

  return () => {
    closed = true;
    fallbackGeneration++;
    if (typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', onVisibilityChange);
    }
    try {
      stopPolling();
      stopSse();
    } finally {
      setTransport('idle');
    }
  };
}
