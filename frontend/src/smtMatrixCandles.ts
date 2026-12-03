import type { Candle } from './types';

// Inputs are closed candles in ascending UTC order. Keep the last bar at each timestamp.
export function matchClosedCandles(primary: Candle[], comparison: Candle[]) {
  const comparisonByTime = new Map(comparison.map(bar => [bar.time, bar]));
  const matchedPrimary: Candle[] = [];
  const matchedComparison: Candle[] = [];
  for (const bar of new Map(primary.map(bar => [bar.time, bar])).values()) {
    const peer = comparisonByTime.get(bar.time);
    if (peer) {
      matchedPrimary.push(bar);
      matchedComparison.push(peer);
    }
  }
  return { primary: matchedPrimary, comparison: matchedComparison };
}

export function matchedReturnCorrelation(primary: Candle[], comparison: Candle[]): number | null {
  const n = primary.length - 1;
  if (n < 5) return null;
  const returns = (bars: Candle[]) => bars.slice(1).map((bar, index) => Math.log(bar.close / bars[index].close));
  const xs = returns(primary);
  const ys = returns(comparison);
  if (xs.every(value => value === xs[0]) || ys.every(value => value === ys[0])) return null;

  const meanX = xs.reduce((sum, value) => sum + value, 0) / n;
  const meanY = ys.reduce((sum, value) => sum + value, 0) / n;
  let covariance = 0;
  let varianceX = 0;
  let varianceY = 0;
  for (let i = 0; i < n; i++) {
    const dx = xs[i] - meanX;
    const dy = ys[i] - meanY;
    covariance += dx * dy;
    varianceX += dx * dx;
    varianceY += dy * dy;
  }
  const correlation = covariance / Math.sqrt(varianceX * varianceY);
  return Number.isFinite(correlation) ? correlation : null;
}

export function priceChange(candles: Candle[]): number | null {
  const first = candles[0];
  const last = candles.at(-1);
  return first && last && first.open > 0 ? (last.close / first.open - 1) * 100 : null;
}
