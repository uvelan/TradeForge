import { expect, it } from 'vitest';
import type { Slot } from './RecordedCandles';
import { incrementalStart } from './recordedTail';

function slot(index: number): Slot {
  const price = {open: 1, high: 3, low: 1, close: 2};
  return {open_ms: index * 60000, status: 'OBSERVED', clipped: false,
    minutes_with_ticks: 1, tick_count: 4, late_count: 0, bid: price, ask: price, sma5: 2, sma10: 2};
}

it('rebuilds across missing observations and average warm-up without popping earlier points', () => {
  const bars = [slot(1), slot(2), slot(3)];
  const earlier = bars.slice(0, 1);
  for (const side of ['bid', 'ask'] as const) {
    expect(incrementalStart(bars, earlier, side, side, true)).toBe(1);
    const gap: Slot = {...slot(2), status: 'EMPTY', bid: null, ask: null, tick_count: 0};
    expect(incrementalStart([bars[0], gap, bars[2]], earlier, side, side, false)).toBeNull();
    expect(incrementalStart([...bars, gap], bars, side, side, false)).toBeNull();
    const warm = [bars[0], {...bars[1], sma10: null}];
    expect(incrementalStart(warm, earlier, side, side, true)).toBeNull();
    expect(incrementalStart(warm, earlier, side, side, false)).toBe(1);
    expect(incrementalStart(earlier, bars, side, side, true)).toBe(1);
  }
  expect(incrementalStart(bars, earlier, 'ask', 'bid', true)).toBeNull();
  const revised = [bars[0], {...bars[1], bid: {...bars[1].bid!, high: 4}}, bars[2]];
  expect(incrementalStart(bars, revised, 'bid', 'bid', true)).toBe(1);
  expect(incrementalStart(bars, revised, 'ask', 'ask', true)).toBe(3);
});
