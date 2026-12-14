import { useEffect, useState } from 'react';
import { api } from '../api';
import { useData } from '../useResearchData';
import { root, price, scale, stamp, useAction } from './model';
import type { Venue, Quote, Capture, Provider } from './model';
import { History } from './History';
import { Tickets } from './Tickets';
import './markets.css';

const lists = { NSE: ['RELIANCE', 'HDFCBANK', 'INFY'], FX: ['EURUSD', 'GBPUSD'] };
function watch(venue: Venue): string[] {
  try {
    const saved = JSON.parse(localStorage.getItem('markets.' + venue) ?? 'null');
    if (Array.isArray(saved) && saved.length && saved.length <= 12 &&
        saved.every((s) => typeof s === 'string' && /^[A-Z0-9][A-Z0-9&.-]{0,19}$/.test(s))) return saved;
  } catch { /* Use defaults when local storage is disabled. */ }
  return lists[venue];
}

function Quotes({ venue, symbols, quotes, current, select, clock }: {
  venue: Venue; symbols: string[]; quotes: Quote[]; current?: string; select?: (symbol: string) => void; clock: number;
}) {
  return <div className="md-table">
    <table><thead><tr>{['Instrument', 'Bid', 'Ask', 'Last', 'Volume', 'Quote time', 'Receipt lag', 'Quality']
      .map((t) => <th key={t}>{t}</th>)}</tr></thead>
      <tbody>{symbols.map((s) => {
        const q = quotes.find((item) => item.symbol === s);
        const factor = scale(venue, s);
        const observed = q !== undefined && !['UNAVAILABLE', 'INTERRUPTED'].includes(q.quality);
        const stale = q?.quality === 'OBSERVED' && clock - q.observed > 10000;
        return <tr key={s} data-selected={s === current}>
          <td>{select ? <button type="button" onClick={() => select(s)}>{s}</button> : s}</td>
          <td>{price(q?.bid ?? null, factor)}</td><td>{price(q?.ask ?? null, factor)}</td>
          <td>{price(q?.last ?? null, factor)}</td><td>{q?.volume?.toLocaleString('en-IN') ?? '—'}</td>
          <td>{observed ? stamp(venue, q.observed, true) : '—'}</td>
          <td>{observed ? q.received - q.observed + ' ms' : '—'}</td>
          <td>{stale ? 'STALE' : q?.quality ?? '—'}</td>
        </tr>;
      })}</tbody>
    </table>
  </div>;
}

function Recording({ id, refresh }: { id: string; refresh: () => void }) {
  const [poll, setPoll] = useState(true);
  const session = useData<Capture>(root + '/captures/' + id, 0, poll);
  const { busy, error, run } = useAction();
  const data = session?.data;
  useEffect(() => {
    if (data && data.state !== 'RUNNING') setPoll(false);
  }, [data]);
  if (!data) return <p>{session?.error || 'Loading recording…'}</p>;
  return <div>
    <p>{data.state} · {data.observations.toLocaleString()} observations · {data.gaps} flagged · {data.reason}</p>
    <Quotes venue={data.venue} symbols={data.symbols} quotes={data.quotes} clock={data.server_ms} />
    {data.state === 'RUNNING'
      ? <button disabled={busy} onClick={() => run(async () => {
          await api.post(root + '/captures/' + id + '/stop', {}); refresh();
        })}>Stop this recording</button>
      : <a download href={'/research/api/markets/captures/' + id + '/quotes.jsonl'}>Export observations · JSONL</a>}
    {error && <p role="alert">{error}</p>}
  </div>;
}

function Desk({ venue, provider }: { venue: Venue; provider: Provider }) {
  const [symbols, setSymbols] = useState(() => watch(venue));
  const [symbol, select] = useState(symbols[0]);
  const [draft, setDraft] = useState(symbols.join(', '));
  const [quotes, setQuotes] = useState<Quote[]>([]);
  const [readTime, setReadTime] = useState(0);
  const [revision, bump] = useState(0);
  const [minutes, duration] = useState('60');
  const [session, choose] = useState('');
  const { busy, error, run } = useAction();
  const refresh = () => bump((n) => n + 1);
  const captures = useData<Capture[]>(root + '/captures', revision);
  const rows = captures?.data ?? [];
  const selected = session || rows.find((row) => row.state === 'RUNNING')?.id || rows[0]?.id;
  const scope = { venue, symbol, provider };
  return <>
    <section>
      <div className="md-title"><h3>{venue === 'NSE' ? 'Cash equities · IST' : 'Forex practice · UTC'}</h3>
        <span>{provider.provider} · {provider.configured ? 'Credentials configured' : 'Local files only'}</span>
      </div>
      <p>{venue === 'NSE'
        ? 'Use exact NSE trading symbols. Kite recording samples the book every two seconds plus request time.'
        : 'EURUSD, GBPUSD, USDJPY, AUDUSD, USDCHF, USDCAD and NZDUSD. The practice stream can omit intervening prices.'}</p>
      <fieldset disabled={busy} className="md-inline">
        <label className="md-grow">Watchlist · up to 12
          <input value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={280} />
        </label>
        <button onClick={() => run(async () => {
          const next = Array.from(new Set(draft.toUpperCase().split(/[,\s]+/).filter(Boolean)));
          if (!next.length || next.length > 12 || next.some((s) => !/^[A-Z0-9][A-Z0-9&.-]{0,19}$/.test(s)
              || (venue === 'FX' && !['EURUSD','GBPUSD','USDJPY','AUDUSD','USDCHF','USDCAD','NZDUSD'].includes(s))))
            throw Error('Check the symbol list.');
          localStorage.setItem('markets.' + venue, JSON.stringify(next));
          setSymbols(next); setDraft(next.join(', ')); select(next[0]); setQuotes([]); setReadTime(0);
        })}>Save list</button>
        <button disabled={!provider.configured} onClick={() => run(async () => {
          setQuotes([]); setReadTime(0);
          const data = await api.post<{ server_ms: number; quotes: Quote[] }>(root + '/quotes', { venue, symbols });
          setQuotes(data.quotes); setReadTime(data.server_ms);
        })}>Get snapshot</button>
      </fieldset>
      {readTime > 0 && <p>Snapshot at {stamp(venue, readTime, true)} · quality at receipt</p>}
      <Quotes venue={venue} symbols={symbols} quotes={quotes} clock={readTime} current={symbol} select={select} />
      <fieldset disabled={busy} className="md-inline">
        <label>Minutes<input type="number" min="1" max="480" value={minutes} onChange={(e) => duration(e.target.value)} /></label>
        <button className="md-primary" disabled={!provider.configured} onClick={() => run(async () => {
          const { id } = await api.post<{id:string}>(root + '/captures', { venue, symbols, minutes: Number(minutes) });
          choose(id); refresh();
        })}>Record saved watchlist</button>
        <label className="md-grow">Recordings · all markets
          <select value={selected ?? ''} onChange={(e) => choose(e.target.value)}>
            {!rows.length && <option value="">No recordings</option>}
            {rows.map((r) => <option key={r.id} value={r.id}>{r.venue} · {stamp(r.venue, r.started, true)} · {r.symbols.join(', ')}</option>)}
          </select>
        </label>
        <button onClick={refresh}>Refresh</button>
      </fieldset>
      {(error || captures?.error) && <p role="alert">{error || captures?.error}</p>}
      {selected && <Recording key={selected + ':' + revision} id={selected} refresh={refresh} />}
    </section>
    <History key={'day:' + symbol} scope={scope} recording={selected} />
    <Tickets key={'ticket:' + symbol} scope={scope} />
  </>;
}

export default function MarketDesk() {
  const [venue, select] = useState<Venue>('NSE');
  const capabilities = useData<Record<Venue, Provider>>(root + '/capabilities', 0);
  return <div className="market-desk">
    <div className="md-title">
      <h2>Connected markets</h2>
      <div className="md-inline">
        <button aria-pressed={venue === 'NSE'} onClick={() => select('NSE')}>India · NSE</button>
        <button aria-pressed={venue === 'FX'} onClick={() => select('FX')}>Forex · Practice</button>
      </div>
    </div>
    {capabilities?.data ? <Desk key={venue} venue={venue} provider={capabilities.data[venue]} /> :
      <p>{capabilities?.error || 'Reading local configuration…'}</p>}
  </div>;
}
