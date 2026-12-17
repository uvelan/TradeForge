// Owner annotations, 12 June 2026. Times are minutes from midnight in New York.
// Only the three printed plan levels are exact. Zones and times are read from the axes.
export const sessionStart = Date.parse('2026-06-12T04:00:00Z') / 1000;
export const price = (points: number) => (points / 100000).toFixed(5);
export function clock(minute: number) {
  const time = (minute + 1440) % 1440;
  return [Math.floor(time / 60), time % 60].map(n => String(n).padStart(2, '0')).join(':');
}

type Zone = [from: number, to: number, high: number, low: number];
export type Study = {
  id: string;
  pair: string;
  broker: string;
  label: string;
  captured: number;
  levels: [entry: number, stop: number, target: number];
  plan: [number, number];
  midnight: number;
  asia: [high: number, low: number, highUntil: number, lowUntil: number];
  london: [high: number, low: number];
  structure: [from: number, to: number, price: number, label: string];
  gaps: Zone[];
  bounds: Zone;
  tick: number;
  ask: number;
  bid?: number;
};

export const studies: Study[] = [
  {
    id: 'gbp-short', pair: 'GBPUSD', broker: 'FP Markets', label: 'FP Markets · GBP short',
    captured: 212, levels: [134059,134108,133961], plan: [159,210],
    midnight: 134145, asia: [134166,133997,57,105], london: [134064,133906],
    structure: [144,150,134076,'MSS'],
    gaps: [[45,225,134094,134074], [147,222,134078,134056]],
    bounds: [-29,310,134166,133903], tick: 10, ask: 133915,
  },
  {
    id: 'aud-long', pair: 'AUDUSD', broker: 'OANDA', label: 'OANDA · AUD reversal long',
    captured: 263, levels: [70252,70212,70355], plan: [234,246],
    midnight: 70396, asia: [70455,70288,177,108], london: [70492,70212],
    structure: [213,222,70248,'MSS'],
    gaps: [[45,225,70400,70379], [219,249,70244,70227], [256,261,70414,70350]],
    bounds: [38,308,70516,70130], tick: 20, ask: 70490, bid: 70476,
  },
  {
    id: 'aud-short', pair: 'AUDUSD', broker: 'OANDA', label: 'OANDA · AUD short',
    captured: 254, levels: [70360,70400,70280], plan: [147,186],
    midnight: 70396, asia: [70455,70288,177,108], london: [70356,70212],
    structure: [117,186,70275,'Swing low'],
    gaps: [[45,225,70400,70379], [132,159,70374,70358], [180,201,70300,70284]],
    bounds: [34,280,70460,70225], tick: 10, ask: 70347, bid: 70333,
  },
];

export function planMetrics({levels: [entry, stop, target]}: Study) {
  const risk = Math.abs(entry - stop);
  const reward = Math.abs(target - entry);
  return {side: target > entry ? 'Buy' : 'Sell', multiple: Number((reward / risk).toFixed(3)), risk: risk / 10, reward: reward / 10};
}

export function replayHref(study: Study) {
  return '/?midnight=' + study.pair + '/2026-06-12/baseline&at=' + (sessionStart + 301 * 60) + '&reference=' + study.id;
}
