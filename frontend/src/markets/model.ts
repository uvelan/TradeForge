import { useRef, useState } from 'react';

export const root = '/markets';

// Preferences must never block navigation when the browser refuses storage.
export function readDeskSetting(key:string) {
  try { return localStorage.getItem(key); } catch { return null; }
}

export function saveDeskSetting(key:string,value:string) {
  try { localStorage.setItem(key,value); return true; } catch { return false; }
}
export type Venue = 'NSE' | 'BSE' | 'FX';
export type Provider = { provider: string; configured: boolean; tickets: boolean };
export type Scope = { venue: Venue; symbol: string; provider: Provider };
export type Quote = {
  symbol: string; quality: string; buy_qty?:number; sell_qty?:number;fresh?:boolean; bid: number | null; ask: number | null;
  last: number | null; volume: number | null; observed: number; received: number;
};
export type Capture = {
  id: string; venue: Venue; symbols: string[]; state: string; started: number; deadline: number;
  mode: string; observations: number; gaps: number; reason: string | null; quotes: Quote[]; server_ms: number;
};
export type Bar = [number, number, number, number, number, number];
export type Day = {
  incomplete?:number[];quarantined?:boolean;
  id: string; day: string; venue: Venue; symbol: string; provider: string; basis: string;
  source?: {ask_close_units?: number[];closing?:{seq:number;bid:number;ask:number;observed:number;
    received:number;buy_qty:number|null;sell_qty:number|null}[]};
  scale: number; currency: string; missing: number; segments?:number[][]; bars: Bar[]; start: number; through: number;
};
export type CatalogItem = Omit<Day,'bars'> & { count: number; cursor: number };

export const scale = (venue: Venue, symbol: string) => venue !== 'FX' ? 100 : symbol.endsWith('JPY') ? 1000 : 100000;
export const price = (value: number | null, factor: number) =>
  value == null ? '—' : (value / factor).toFixed(Math.log10(factor));
export function stamp(venue: Venue, ms: number, day = false) {
  const zone = venue !== 'FX' ? 'Asia/Kolkata' : 'UTC';
  return new Date(ms).toLocaleString('en-GB', {
    timeZone: zone, hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
    ...(day ? { day: '2-digit', month: 'short', year: 'numeric' } : {}),
  });
}
export function useAction() {
  const active = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  async function run(work: () => Promise<void>) {
    if (active.current) return;
    active.current = true;
    setBusy(true);
    setError('');
    try { await work(); }
    catch (e) { setError(e instanceof Error ? e.message : 'Request failed'); }
    finally { active.current = false; setBusy(false); }
  }
  return { busy, error, run };
}
