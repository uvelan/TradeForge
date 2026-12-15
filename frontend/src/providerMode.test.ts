import { describe, expect, it, vi } from 'vitest';
import { needsLiveMt5 } from './providerMode';

describe('launcher capabilities', () => {
  it('separates saved archives and synthetic charts from the live adapter', () => {
    for (const path of ['/market/mt5/symbols', '/market/mt5/stream?symbol=EURUSD',
      '/market/mt5/depth', '/market/candles?symbol=GBPUSD&source=MT5',
      '/market/quote?source=MT5', '/market/import/mt5', '/market/import/mt5-deals?days=30']) {
      expect(needsLiveMt5(path)).toBe(true);
    }
    for (const source of ['MT5_SAVED', 'DUKASCOPY_SAVED', 'DEMO']) {
      expect(needsLiveMt5('/market/candles?source=' + source)).toBe(false);
    }
    expect(needsLiveMt5('/market/recordings')).toBe(false);
  });

  it('never opens a socket or starts poll fallback when the adapter is disabled', async () => {
    vi.resetModules();
    vi.useFakeTimers();
    const fetch = vi.fn();
    const eventSource = vi.fn();
    vi.stubGlobal('fetch', fetch);
    vi.stubGlobal('EventSource', eventSource);
    vi.stubGlobal('document', {querySelector: () => ({getAttribute: () => 'disabled'})});
    try {
      const { api } = await import('./api');
      const { subscribeMt5Live } = await import('./mt5Stream');
      await expect(api.brokerSymbols()).rejects.toThrow('Live MT5 is disabled');
      await expect(api.candles('EURUSD', 'M5', 'MT5')).rejects.toThrow('Live MT5 is disabled');
      const state = vi.fn();
      const stop = subscribeMt5Live({
        symbol: 'GBPUSD', timeframe: 'M5', onCandles: vi.fn(), onTransportChange: state,
      });
      await vi.advanceTimersByTimeAsync(30000);
      expect(state).toHaveBeenCalledWith('idle');
      expect(eventSource).not.toHaveBeenCalled();
      expect(fetch).not.toHaveBeenCalled();
      stop();
    } finally {
      vi.unstubAllGlobals();
      vi.useRealTimers();
      vi.resetModules();
    }
  });
});
