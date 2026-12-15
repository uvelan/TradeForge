import { useEffect, useState } from 'react';
import { api } from '../api';
import { useData } from '../useResearchData';
import { root, price, scale, stamp, useAction } from './model';
import type { Quote, Scope } from './model';

type Intent = { symbol: string; side: string; quantity: number; price: string; stop?: string; target?: string };
type Preview = { id: string; request: Intent; quote: Quote; phrase: string; expires: number };
type Outcome = { id: string; status: string; evidence: Record<string,string>; api_key?: string; basket?: object[] };
type Row = Outcome & { request: Intent; created: number };
type Position = { product: string; quantity: number | string; symbol: string; average: string; pnl: string; currency: string };

export function Tickets({ scope }: { scope: Scope }) {
  const { venue, symbol, provider } = scope;
  const india = venue !== 'FX';
  const [side, select] = useState('BUY');
  const [quantity, size] = useState('');
  const [limit, setLimit] = useState('');
  const [stop, setStop] = useState('');
  const [target, setTarget] = useState('');
  const [positions, display] = useState<Position[]>();
  const [preview, show] = useState<Preview>();
  const [answer, type] = useState('');
  const [result, report] = useState<Outcome>();
  const [checked, reconcile] = useState('');
  const [revision, update] = useState(0);
  const history = useData<Row[]>(root + '/tickets?venue=' + venue, revision);
  const { busy, run, error } = useAction();
  const factor = scale(venue, symbol);
  const allowed = provider.tickets && (!india && ['EURUSD','GBPUSD'].includes(symbol));
  function reset() { show(undefined); report(undefined); type(''); }
  useEffect(() => {
    if (!preview) return;
    const timer = window.setTimeout(() => show(undefined), Math.max(0, preview.expires - Date.now()));
    return () => window.clearTimeout(timer);
  }, [preview]);
  return <section>
    <h3>{india ? 'Zerodha Kite · ' + venue + ' cash' : 'OANDA · practice only'}</h3>
    <p>Positions are read only on request. Check the broker for the latest status, open exposure and exits.</p>
    <button disabled={!provider.configured || busy} onClick={() => run(async () => {
      display(undefined);
      display(await api.post<Position[]>(root + '/positions?venue=' + venue, {}));
    })}>Read broker positions</button>
    {positions && <div>
      <p>{positions.length} open positions at last request</p>
      {positions.map((p, i) => <p key={i}>{p.symbol} · {p.product} · {p.quantity} at {p.average} · P&amp;L {p.pnl} {p.currency}</p>)}
    </div>}
    <details>
      <summary>Prepare a practice order · {symbol}</summary>
      <p className="md-caution">{'Practice account only. Fill-or-kill order with a worst price, stop and target. A stop can slip. Manage open trades directly in OANDA.'}</p>
      {!allowed && <p>Disabled. Configure server limits and opt in for a supported instrument.</p>}
      <fieldset className="md-grid" disabled={!allowed || busy} onChange={reset}>
        <label>Side<select value={side} onChange={(e) => select(e.target.value)}>
          <option>BUY</option><option>SELL</option>
        </select></label>
        <label>{india ? 'Shares' : 'Units'}<input type="number" min={1} step={1} value={quantity} onChange={(e) => size(e.target.value)} /></label>
        <label>{india ? 'Limit · INR' : 'Worst price · USD'}<input inputMode="decimal" value={limit} onChange={(e) => setLimit(e.target.value)} /></label>
        {!india && <>
          <label>Stop loss<input inputMode="decimal" value={stop} onChange={(e) => setStop(e.target.value)}/></label>
          <label>Take profit<input inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)}/></label>
        </>}
      </fieldset>
      <button disabled={!allowed || busy || !quantity || !limit || (!india && (!stop || !target))}
        onClick={() => run(async () => {
          reset();
          const next = await api.post<Preview>(root + '/tickets/preview', {
            venue, symbol, side, quantity: Number(quantity), price: limit, ...(!india ? { stop, target } : {}),
          });
          show(next);
        })}>Check price and limits</button>
      {preview && <article>
        <strong>{preview.phrase} · {preview.request.price} · expires {stamp(venue, preview.expires)}</strong>
        <p>Bid {price(preview.quote.bid, factor)} · ask {price(preview.quote.ask, factor)}
          {india ? ' · MIS DAY' : ' · stop ' + preview.request.stop + ' · target ' + preview.request.target}</p>
        <label>Type {preview.phrase} to continue
          <input value={answer} autoComplete="off" onChange={(e) => type(e.target.value)} />
        </label>
        <button className="md-warn" disabled={answer !== preview.phrase || busy} onClick={() => run(async () => {
          show(undefined); type('');
          try {
            report(await api.post<Outcome>(root + '/tickets/confirm', { id: preview.id, phrase: answer }));
          } finally { update((n) => n+1); }
        })}>Submit to OANDA practice</button>
      </article>}
      {result && <p role="status">{result.status} · {result.id.slice(0, 10)} · verify broker status before repeating.</p>}
    </details>
    {(error || history?.error) && <p role="alert">{error || history?.error}</p>}
    <details>
      <summary>Recent broker tickets · {history?.data?.length ?? 0}</summary>
      {checked && <p role="status">{checked}</p>}
      {history?.data?.map((row) => <article key={row.id}>
        <strong>{row.request.symbol} · {row.request.side} {row.request.quantity} · {row.request.price}</strong>
        <p>{stamp(venue,row.created,true)} · {row.status} · {row.id.slice(0,20)}</p>
        <button disabled={busy} onClick={() => run(async () => {
          reconcile('');
          const proof = await api.post<Record<string, string>>(root + '/tickets/' + row.id + '/reconcile', {});
          reconcile(row.id.slice(0,10) + ' · ' + Object.entries(proof).map(([k,v]) => k + ' ' + v).join(' · '));
          update((n) => n+1);
        })}>Check broker status</button>
      </article>)}
    </details>
  </section>;
}
