import { afterEach, describe, expect, it, vi } from 'vitest';
import { mergeMt5Candles, subscribeMt5Live } from './mt5Stream';
import type { CandleResponse } from './types';

class FakeEventSource {
  static instances: FakeEventSource[] = [];
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;

  url: string;
  readyState = FakeEventSource.CONNECTING;
  onerror: ((ev: Event) => void) | null = null;
  private listeners = new Map<string, Array<(ev: MessageEvent<string>) => void>>();
  closed = false;

  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }

  addEventListener(type: string, cb: (ev: MessageEvent<string>) => void) {
    const list = this.listeners.get(type) ?? [];
    list.push(cb);
    this.listeners.set(type, list);
  }

  emit(type: string, payload: unknown) {
    if (this.closed) return;
    this.readyState = FakeEventSource.OPEN;
    const event = { data: JSON.stringify(payload) } as MessageEvent<string>;
    for (const cb of this.listeners.get(type) ?? []) cb(event);
  }

  triggerError() {
    this.onerror?.(new Event('error'));
  }

  close() {
    this.closed = true;
    this.readyState = FakeEventSource.CLOSED;
  }
}

const makeResp = (candles: CandleResponse['candles'], feed = 'mt5:demo'): CandleResponse => ({
  source: 'MT5',
  synthetic: false,
  price_basis: 'BID',
  feed_id: feed,
  candles,
  latest_unconfirmed: true,
});

describe('mt5Stream', () => {
  const originalEs = globalThis.EventSource;
  const originalFetch = globalThis.fetch;
  const originalDocument = globalThis.document;

  class FakeDocument extends EventTarget {
    hidden = false;
    setHidden(value: boolean) {
      this.hidden = value;
      this.dispatchEvent(new Event('visibilitychange'));
    }
  }

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    FakeEventSource.instances = [];
    globalThis.EventSource = originalEs;
    globalThis.fetch = originalFetch;
    if (originalDocument === undefined) {
      delete (globalThis as { document?: Document }).document;
    } else {
      globalThis.document = originalDocument;
    }
  });

  it('merges same-bar revisions, new bars, feed switches, and ignores stale tails', () => {
    const base = makeResp([
      { time: 100, open: 1.0, high: 1.1, low: 0.9, close: 1.05 },
      { time: 400, open: 1.05, high: 1.06, low: 1.02, close: 1.04 },
    ]);

    const sameBar = mergeMt5Candles(base, makeResp([{ time: 400, open: 1.05, high: 1.09, low: 1.02, close: 1.08 }]), 200);
    expect(sameBar?.candles).toHaveLength(2);
    expect(sameBar?.candles[1].close).toBe(1.08);

    const nextBar = mergeMt5Candles(sameBar, makeResp([{ time: 700, open: 1.08, high: 1.12, low: 1.07, close: 1.11 }]), 200);
    expect(nextBar?.candles.map(b => b.time)).toEqual([100, 400, 700]);

    const stale = mergeMt5Candles(nextBar, makeResp([{ time: 400, open: 1, high: 1, low: 1, close: 1 }]), 200);
    expect(stale?.candles.at(-1)?.time).toBe(700);
  });

  it('streams SSE snapshots without polling, isolates post-close events, and switches cleanly to non-overlapping polling fallback', async () => {
    vi.useFakeTimers();
    globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => makeResp([{ time: 700, open: 1.1, high: 1.2, low: 1.0, close: 1.15 }]),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const received: number[] = [];
    const quotes: Array<Record<string, number | null>> = [];
    const modes: string[] = [];

    const stop = subscribeMt5Live({
      symbol: 'EURUSD',
      timeframe: 'M5',
      quoteSymbols: ['EURUSD', 'GBPUSD'],
      onCandles: u => received.push(u.candles.at(-1)!.close),
      onQuotes: q => quotes.push(q),
      onTransportChange: m => modes.push(m),
      pollIntervalMs: 5000,
      quotePollIntervalMs: 10000,
      reconnectDelayMs: 15000,
    });

    expect(FakeEventSource.instances).toHaveLength(1);
    const es = FakeEventSource.instances[0];
    expect(modes).toEqual(['sse']);

    // While SSE is healthy, no polling requests happen
    await vi.advanceTimersByTimeAsync(12000);
    expect(fetchMock).not.toHaveBeenCalled();

    es.emit('snapshot', { candles: makeResp([{ time: 400, open: 1, high: 1.1, low: 0.9, close: 1.01 }]), quotes: { EURUSD: 1.01, GBPUSD: 1.25 } });
    es.emit('candles', { candles: makeResp([{ time: 400, open: 1, high: 1.1, low: 0.9, close: 1.02 }]) });
    es.emit('quote', { quotes: { EURUSD: 1.03, GBPUSD: 1.26 } });
    expect(received).toEqual([1.01, 1.02]);
    expect(quotes).toEqual([{ EURUSD: 1.01, GBPUSD: 1.25 }, { EURUSD: 1.03, GBPUSD: 1.26 }]);

    // Error shuts down EventSource before starting polling fallback (no overlap)
    es.triggerError();
    expect(es.closed).toBe(true);
    expect(modes.at(-1)).toBe('polling');

    // Quote poll ran once immediately on fallback; candle poll runs after 5000ms
    await vi.advanceTimersByTimeAsync(5000);
    expect(received).toEqual([1.01, 1.02, 1.15]);

    // Cleanup prevents late events from propagating
    stop();
    es.emit('candles', { candles: makeResp([{ time: 1000, open: 1, high: 1, low: 1, close: 9.99 }]) });
    await vi.advanceTimersByTimeAsync(10000);
    expect(received).toEqual([1.01, 1.02, 1.15]);
  });

  it('pauses on document hide, skips polling while hidden, and resumes SSE once on show', async () => {
    vi.useFakeTimers();
    const fakeDoc = new FakeDocument();
    globalThis.document = fakeDoc as unknown as Document;
    globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ bid: 1.23 }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const modes: string[] = [];
    fakeDoc.hidden = true;

    const stop = subscribeMt5Live({
      symbol: 'EURUSD',
      timeframe: 'M5',
      quoteSymbols: ['EURUSD'],
      onCandles: () => {},
      onQuotes: () => {},
      onTransportChange: m => modes.push(m),
      pollIntervalMs: 5000,
      quotePollIntervalMs: 10000,
    });

    // Starts idle while hidden
    expect(FakeEventSource.instances).toHaveLength(0);
    expect(fetchMock).not.toHaveBeenCalled();

    // Becoming visible opens SSE once
    fakeDoc.setHidden(false);
    expect(FakeEventSource.instances).toHaveLength(1);
    expect(modes.at(-1)).toBe('sse');

    // Duplicate visibilitychange while still visible does not double-connect
    fakeDoc.dispatchEvent(new Event('visibilitychange'));
    expect(FakeEventSource.instances).toHaveLength(1);

    // Fallback to polling, then hide cancels polling and closes reconnect timer
    FakeEventSource.instances[0].triggerError();
    expect(modes.at(-1)).toBe('polling');
    fetchMock.mockClear();

    fakeDoc.setHidden(true);
    expect(modes.at(-1)).toBe('idle');
    await vi.advanceTimersByTimeAsync(30000);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(FakeEventSource.instances).toHaveLength(1);

    // Showing again resumes SSE once
    fakeDoc.setHidden(false);
    expect(FakeEventSource.instances).toHaveLength(2);
    expect(modes.at(-1)).toBe('sse');

    stop();
  });

  it('aborts in-flight poll requests when stopped', async () => {
    vi.useFakeTimers();
    globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;
    const signals: AbortSignal[] = [];
    const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      if (init?.signal) signals.push(init.signal);
      return new Promise<Response>(() => {});
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const stop = subscribeMt5Live({
      symbol: 'EURUSD',
      timeframe: 'M5',
      quoteSymbols: ['EURUSD'],
      onCandles: () => {},
      onQuotes: () => {},
      pollIntervalMs: 1000,
      quotePollIntervalMs: 5000,
      reconnectDelayMs: 60000,
    });

    // Switch to polling (triggers immediate quote poll) and advance to trigger candle poll
    FakeEventSource.instances[0].triggerError();
    await vi.advanceTimersByTimeAsync(1000);
    expect(signals.length).toBeGreaterThanOrEqual(2);
    expect(signals.every(s => !s.aborted)).toBe(true);

    stop();
    expect(signals.every(s => s.aborted)).toBe(true);
  });

  it('uses capped exponential backoff with jitter and resets on valid SSE message', async () => {
    vi.useFakeTimers();
    const randomSpy = vi.spyOn(Math, 'random').mockReturnValue(0.5); // jitter factor = 1.0
    globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => makeResp([{ time: 700, open: 1, high: 1, low: 1, close: 1 }]),
    }) as unknown as typeof fetch;

    const stop = subscribeMt5Live({
      symbol: 'EURUSD',
      timeframe: 'M5',
      onCandles: () => {},
      reconnectDelayMs: 5000,
      maxReconnectDelayMs: 60000,
    });

    const expectedDelays = [5000, 10000, 20000, 40000, 60000, 60000];
    for (const delay of expectedDelays) {
      const countBefore = FakeEventSource.instances.length;
      FakeEventSource.instances.at(-1)!.triggerError();
      await vi.advanceTimersByTimeAsync(delay - 1);
      expect(FakeEventSource.instances).toHaveLength(countBefore);
      await vi.advanceTimersByTimeAsync(1);
      expect(FakeEventSource.instances).toHaveLength(countBefore + 1);
    }

    // Valid SSE message resets backoff back to base 5000ms
    FakeEventSource.instances.at(-1)!.emit('candles', {
      candles: makeResp([{ time: 800, open: 1, high: 1.1, low: 0.9, close: 1.05 }]),
    });
    const countAfterMessage = FakeEventSource.instances.length;
    randomSpy.mockReturnValue(0); // jitter factor = 0.8 => 4000ms
    FakeEventSource.instances.at(-1)!.triggerError();
    await vi.advanceTimersByTimeAsync(3999);
    expect(FakeEventSource.instances).toHaveLength(countAfterMessage);
    await vi.advanceTimersByTimeAsync(1);
    expect(FakeEventSource.instances).toHaveLength(countAfterMessage + 1);

    stop();
  });

  it('ignores stale candle and quote poll results after fallback generation advances', async () => {
    vi.useFakeTimers();
    vi.spyOn(Math, 'random').mockReturnValue(0.5);
    globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;

    let resolveCandle!: (value: Response) => void;
    let resolveQuote!: (value: Response) => void;
    const fetchMock = vi.fn((url: string) => {
      if (url.includes('/market/candles')) {
        return new Promise<Response>(resolve => {
          resolveCandle = resolve;
        });
      }
      return new Promise<Response>(resolve => {
        resolveQuote = resolve;
      });
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const receivedCandles: number[] = [];
    const receivedQuotes: Array<Record<string, number | null>> = [];
    const errors: string[] = [];

    const stop = subscribeMt5Live({
      symbol: 'EURUSD',
      timeframe: 'M5',
      quoteSymbols: ['EURUSD'],
      onCandles: u => receivedCandles.push(u.candles.at(-1)!.close),
      onQuotes: q => receivedQuotes.push(q),
      onError: e => errors.push(e),
      pollIntervalMs: 1000,
      quotePollIntervalMs: 10000,
      reconnectDelayMs: 5000,
    });

    // Enter polling fallback and start both quote & candle polls
    FakeEventSource.instances[0].triggerError();
    await vi.advanceTimersByTimeAsync(1000);
    expect(resolveCandle).toBeDefined();
    expect(resolveQuote).toBeDefined();

    // Reconnect switches back to SSE and aborts/invalidates old polling generation
    await vi.advanceTimersByTimeAsync(4000);
    expect(FakeEventSource.instances).toHaveLength(2);

    // Late resolutions from the stale polling generation must be discarded
    resolveCandle({
      ok: true,
      json: async () => makeResp([{ time: 999, open: 1, high: 1, low: 1, close: 9.99 }]),
    } as Response);
    resolveQuote({
      ok: true,
      json: async () => ({ bid: 9.99 }),
    } as Response);
    for (let i = 0; i < 8; i++) await Promise.resolve();

    expect(receivedCandles).toEqual([]);
    expect(receivedQuotes).toEqual([]);
    expect(errors).toEqual([]);

    stop();
  });

  it('applies a 12s per-request timeout signal on candle polling', async () => {
    vi.useFakeTimers();
    globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;
    const timeoutController = new AbortController();
    const timeoutSpy = vi.spyOn(AbortSignal, 'timeout').mockReturnValue(timeoutController.signal);
    let capturedSignal: AbortSignal | undefined;
    const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      capturedSignal = init?.signal ?? undefined;
      return new Promise<Response>(() => {});
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const stop = subscribeMt5Live({
      symbol: 'EURUSD',
      timeframe: 'M5',
      onCandles: () => {},
      pollIntervalMs: 1000,
      reconnectDelayMs: 60000,
    });

    FakeEventSource.instances[0].triggerError();
    await vi.advanceTimersByTimeAsync(1000);

    expect(timeoutSpy).toHaveBeenCalledWith(12000);
    expect(capturedSignal).toBeDefined();
    expect(capturedSignal!.aborted).toBe(false);

    timeoutController.abort(new DOMException('Timeout', 'TimeoutError'));
    expect(capturedSignal!.aborted).toBe(true);

    stop();
  });

  it('preserves exponential backoff across visibility hide and show until a valid SSE message arrives', async () => {
    vi.useFakeTimers();
    vi.spyOn(Math, 'random').mockReturnValue(0.5); // jitter factor = 1.0
    const fakeDoc = new FakeDocument();
    globalThis.document = fakeDoc as unknown as Document;
    globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => makeResp([{ time: 700, open: 1, high: 1, low: 1, close: 1 }]),
    }) as unknown as typeof fetch;

    const stop = subscribeMt5Live({
      symbol: 'EURUSD',
      timeframe: 'M5',
      onCandles: () => {},
      reconnectDelayMs: 5000,
      maxReconnectDelayMs: 60000,
    });

    // First error schedules reconnect at 5000ms (attempt 0 -> 1)
    FakeEventSource.instances[0].triggerError();
    await vi.advanceTimersByTimeAsync(5000);
    expect(FakeEventSource.instances).toHaveLength(2);

    // Hide and show must NOT reset backoff (attempt stays 1 -> next delay is 10000ms)
    fakeDoc.setHidden(true);
    fakeDoc.setHidden(false);
    expect(FakeEventSource.instances).toHaveLength(3);

    FakeEventSource.instances[2].triggerError();
    await vi.advanceTimersByTimeAsync(9999);
    expect(FakeEventSource.instances).toHaveLength(3);
    await vi.advanceTimersByTimeAsync(1);
    expect(FakeEventSource.instances).toHaveLength(4);

    // Valid SSE message resets backoff back to 5000ms
    FakeEventSource.instances[3].emit('candles', {
      candles: makeResp([{ time: 800, open: 1, high: 1.1, low: 0.9, close: 1.05 }]),
    });
    FakeEventSource.instances[3].triggerError();
    await vi.advanceTimersByTimeAsync(4999);
    expect(FakeEventSource.instances).toHaveLength(4);
    await vi.advanceTimersByTimeAsync(1);
    expect(FakeEventSource.instances).toHaveLength(5);

    stop();
  });

  it('closes EventSource and stays idle when es.onerror fires while document is hidden', async () => {
    vi.useFakeTimers();
    const fakeDoc = new FakeDocument();
    globalThis.document = fakeDoc as unknown as Document;
    globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;
    const fetchMock = vi.fn();
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const modes: string[] = [];
    const stop = subscribeMt5Live({
      symbol: 'EURUSD',
      timeframe: 'M5',
      quoteSymbols: ['EURUSD'],
      onCandles: () => {},
      onQuotes: () => {},
      onTransportChange: m => modes.push(m),
      pollIntervalMs: 1000,
      reconnectDelayMs: 5000,
    });

    const es = FakeEventSource.instances[0];
    // Simulate document becoming hidden before visibilitychange listener runs
    fakeDoc.hidden = true;
    es.triggerError();

    expect(es.closed).toBe(true);
    expect(modes.at(-1)).toBe('idle');
    await vi.advanceTimersByTimeAsync(20000);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(FakeEventSource.instances).toHaveLength(1);

    stop();
  });

  it('cleans up polling and EventSource even if onTransportChange throws during stop', async () => {
    vi.useFakeTimers();
    globalThis.EventSource = FakeEventSource as unknown as typeof EventSource;
    const signals: AbortSignal[] = [];
    const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      if (init?.signal) signals.push(init.signal);
      return new Promise<Response>(() => {});
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const stop = subscribeMt5Live({
      symbol: 'EURUSD',
      timeframe: 'M5',
      quoteSymbols: ['EURUSD'],
      onCandles: () => {},
      onQuotes: () => {},
      onTransportChange: mode => {
        if (mode === 'idle') throw new Error('observer failure');
      },
      pollIntervalMs: 1000,
      reconnectDelayMs: 60000,
    });

    const es = FakeEventSource.instances[0];
    es.triggerError();
    await vi.advanceTimersByTimeAsync(1000);
    expect(signals.length).toBeGreaterThanOrEqual(2);

    expect(() => stop()).toThrow('observer failure');
    expect(es.closed).toBe(true);
    expect(signals.every(s => s.aborted)).toBe(true);

    const callsAfterStop = fetchMock.mock.calls.length;
    await vi.advanceTimersByTimeAsync(10000);
    expect(fetchMock.mock.calls.length).toBe(callsAfterStop);
  });
});
