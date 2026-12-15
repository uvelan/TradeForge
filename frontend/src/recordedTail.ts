import type {Side, Slot} from './RecordedCandles';

// null means rebuild. pop() counts priced observations and skips whitespace.
export function incrementalStart(
  previous: Slot[], slots: Slot[], priorSide: Side | undefined, side: Side, averages: boolean,
): number | null {
  if (priorSide !== side) return null;
  const shared = Math.min(previous.length, slots.length);
  let changed = 0;
  while (changed < shared) {
    const a = previous[changed], b = slots[changed], x = a[side], y = b[side];
    if (a.open_ms !== b.open_ms || a.status !== b.status || x?.open !== y?.open ||
        x?.high !== y?.high || x?.low !== y?.low || x?.close !== y?.close ||
        a.sma5 !== b.sma5 || a.sma10 !== b.sma10) break;
    changed++;
  }
  if (changed === 0 || previous.length - changed > 32) return null;
  for (let i = changed; i < previous.length; i++) {
    const bar = previous[i];
    if (!bar[side] || (averages && (bar.sma5 == null || bar.sma10 == null))) return null;
  }
  return changed;
}
