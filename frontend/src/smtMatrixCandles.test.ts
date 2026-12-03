import { expect, test } from 'vitest';
import { eur, gbpCoverage, jpy } from '../e2e/fixtures/evidenceMatrixCandles';
import { matchClosedCandles, matchedReturnCorrelation, priceChange } from './smtMatrixCandles';
import type { Candle } from './types';

const anchor = Date.parse('2026-07-06T00:00:00Z') / 1000;
function bar(slot: number, exponent: number, open = 2 ** exponent): Candle {
  const close = 2 ** exponent;
  return { time: anchor + slot * 300, open, high: Math.max(open, close), low: Math.min(open, close), close };
}

test('eight EUR/USD–USD/JPY closes retain their unrounded correlation across GBP/USD coverage', () => {
  const gbpMatches = [];
  for (const candles of gbpCoverage) {
    gbpMatches.push(matchClosedCandles(eur, candles).primary.length);
    const pair = matchClosedCandles(eur, jpy);
    expect(pair.primary).toHaveLength(8);
    expect(pair.comparison).toHaveLength(8);
    // Independent high-precision Pearson calculation on the literal fixture prices.
    expect(matchedReturnCorrelation(pair.primary, pair.comparison)).toBeCloseTo(.9447465951000131, 12);
  }
  expect(gbpMatches).toEqual([8, 3, 0]);
});

test('each comparison uses the original primary bars at its own exact UTC matches', () => {
  const primary = [bar(0, 0, .5), bar(1, 1, 4), bar(2, 3), bar(3, 2),
    bar(4, 5), bar(5, 5), bar(6, 7), bar(7, 6)];
  const gbp = [bar(0, 7), bar(1.5, 10), bar(2, 4), bar(3, 5),
    bar(4, 2), bar(6, 0), bar(7, 1)];
  const jpy = [bar(-1, 9), bar(1, 0), bar(2, 1), bar(4, 4),
    bar(5, 3), bar(6, 4), bar(7, 1), bar(8, 10)];
  const gbpPair = matchClosedCandles(primary, gbp);
  const jpyPair = matchClosedCandles(primary, jpy);

  expect(gbpPair.primary).toEqual([0, 2, 3, 4, 6, 7].map(slot => primary[slot]));
  expect(jpyPair.primary).toEqual([1, 2, 4, 5, 6, 7].map(slot => primary[slot]));
  // Powers of two yield exponent differences scaled by log(2). GBP returns are the
  // negative of EUR's; JPY's [1, 3, -1, 1, -3] correlate with EUR's [2, 2, 0, 2, -1].
  expect(matchedReturnCorrelation(gbpPair.primary, gbpPair.comparison)).toBeCloseTo(-1, 10);
  expect(matchedReturnCorrelation(jpyPair.primary, jpyPair.comparison)).toBeCloseTo(.930260509419, 10);
  expect([priceChange(gbpPair.primary), priceChange(gbpPair.comparison)]).toEqual([12700, -98.4375]);
  expect([priceChange(jpyPair.primary), priceChange(jpyPair.comparison)]).toEqual([1500, 100]);
});

test('a row with no overlap has no deltas, while one matched bar has open-to-close changes', () => {
  const primary = [bar(0, 2, 2), bar(1, 3)];
  const missing = matchClosedCandles(primary, [bar(0.5, 7)]);
  const one = matchClosedCandles(primary, [bar(0, 1, 4), bar(2, 7)]);

  expect([priceChange(missing.primary), priceChange(missing.comparison)]).toEqual([null, null]);
  expect([priceChange(one.primary), priceChange(one.comparison)]).toEqual([100, -50]);
  expect(matchedReturnCorrelation(one.primary, one.comparison)).toBeNull();
});

test('correlation needs five returns and nonzero variance in both series', () => {
  const varied = [0, 2, 1, 3, 0, 1].map((exponent, slot) => bar(slot, exponent));
  const constantReturns = Array.from({ length: 6 }, (_, slot) => bar(slot, slot));
  expect(matchedReturnCorrelation(varied.slice(1), varied.slice(1))).toBeNull();
  expect(matchedReturnCorrelation(varied, constantReturns)).toBeNull();
  expect(matchedReturnCorrelation(constantReturns, varied)).toBeNull();
  expect(matchedReturnCorrelation(varied, varied)).toBeCloseTo(1, 10);
});
