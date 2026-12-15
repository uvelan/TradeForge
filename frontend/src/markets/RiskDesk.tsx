import { useState } from 'react';
import { useData } from '../useResearchData';
import { api } from '../api';
import { root, stamp, useAction } from './model';
import type { Scope } from './model';

type Account={
  gross:number; pnl:number; user:string; unsupported:boolean; direct:boolean; blocked:boolean;
  positions:{exchange:string;symbol:string;quantity:number;last:number;product:string;pnl:number}[];
  orders:{id:string;symbol:string;exchange:string;side:string;product:string;quantity:number;price:number;
    status:string;filled:number;trigger:number}[];
  audit:{id:string;status:string;created:number;proof:string}[];
};
type Preferences={kite_login:string|null;locked:boolean;direct:boolean;calendar:Record<string,string>[]};
function money(p:number){return (p/100).toLocaleString('en-IN',{style:'currency',currency:'INR'});}

export function RiskDesk({scope}:{scope:Scope}) {
  const {venue,symbol}=scope;
  const [book,view]=useState<Account>();
  const [resume,unlock]=useState('');
  const [notice,message]=useState('');
  const [revision,refresh]=useState(0);
  const monitor=useData<{state:string;warnings?:string[];observed?:number;cancel_review?:string[];exits?:{symbol:string;side:string;quantity:number;pending_stop_units:number}[]}>(root+'/surveillance',revision,true);
  const [order,choose]=useState(''),[paise,setPrice]=useState('');
  const {busy,error,run}=useAction();
  const reset=()=>{message('');};
  const read=async()=>{view(undefined);view(await api.post<Account>(root+'/broker/read?venue='+venue,{}));};
  return <section>
    <div className="md-title"><h3>Kite · read only · {venue}</h3>
      <div className="md-inline">
        <button disabled={busy||!scope.provider.configured} onClick={()=>run(async()=>{reset();await read();})}>Refresh and reconcile</button>
        <button className="md-warn" onClick={async()=>{
          try {await api.post(root+'/broker/lock',{});reset();view(undefined);message('New entries locked. Existing orders and positions remain active.');}
          catch {message('Lock not confirmed. Check Kite immediately.');}
        }}>Block new orders</button>
      </div>
    </div>
    <p>The lock blocks new TradeForge entries. It cannot cancel pending orders, close positions or control Kite outside this desk.
      Account figures are snapshots. Verify the broker order book before any action.</p>
    {notice&&<p role="status">{notice}</p>}{error&&<p role="alert">{error}</p>}
    {book&&<>
      <div className="mx-kpis">{Object.entries({'User':book.user,'Gross with orders':money(book.gross),
        'Day P&L':money(book.pnl),'Entry gate':book.blocked||book.unsupported?'BLOCKED':book.direct?'MANUAL':'Direct API off'}).map(([k,v])=>
          <div key={k}><small>{k}</small><strong>{v}</strong></div>)}</div>
      {book.blocked&&<details><summary>Review order lock</summary>
        <p>Flat account and no unresolved requests required. A daily loss lock cannot be lifted the same day.</p>
        <label>Type UNLOCK {book.user}<input value={resume} onChange={e=>unlock(e.target.value)}/></label>
        <button disabled={busy||resume!=='UNLOCK '+book.user} onClick={()=>run(async()=>{
          await api.post(root+'/broker/unlock',{phrase:resume});unlock('');reset();await read();
        })}>Clear local lock</button>
      </details>}
      {book.positions.map((p,i)=><article key={i}><strong>{p.exchange} · {p.symbol} · {p.product}</strong>
        <p>{p.quantity} units · {money(p.last)} · P&amp;L {money(p.pnl)}</p>
      </article>)}
      <details><summary>Broker orders · latest 50</summary><div className="mx-scroll">
        {book.orders.slice().reverse().map(o=><p key={o.id}>{o.id} · {o.exchange} {o.symbol} · {o.product} · {o.side} {o.filled}/{o.quantity}
          {' '}at {money(o.price)} · {o.status}</p>)}</div></details>
      <details><summary>Local requests · latest 30</summary><div className="mx-scroll">
        {book.audit.map(o=><p key={o.id}>{stamp(venue,o.created,true)} · {o.id.slice(0,20)} · {o.status} · {o.proof}</p>)}
      </div></details>
      <details><summary>Check replacement exposure · read only</summary>
        <select aria-label="Working order" value={order} onChange={e=>choose(e.target.value)}>
          <option value="">Select an unfilled limit order</option>
          {book.orders.filter(o=>o.exchange===venue&&o.symbol===symbol&&o.product==='MIS'&&!o.filled&&o.status==='OPEN')
            .map(o=><option value={o.id} key={o.id}>{o.id} · {o.quantity} shares</option>)}
        </select>
        <label>Proposed price in paise<input type="number" min="1" value={paise} onChange={e=>setPrice(e.target.value)}/></label>
        <button disabled={busy||!order||!paise} onClick={()=>run(async()=>{
          const r=await api.post<{projected:number;current:number;blocked:string|null}>(root+'/exposure',{order,price_paise:Number(paise)});
          message(money(r.current)+' → '+money(r.projected)+' · '+(r.blocked||'Within configured exposure limits'));
        })}>Calculate exposure</button>
      </details>
    </>}
    <h4>Read-only account monitor · {monitor?.data?.state??'Loading'}</h4>
    <p>Polls Kite every 15 seconds while the server is running. Stops on restart. Manage actual orders directly in Kite.</p>
    {[true,false].map(on=><button key={String(on)} disabled={busy||(on&&!scope.provider.configured)} onClick={()=>run(async()=>{
      await api.post(root+'/surveillance?enabled='+on,{});refresh(v=>v+1);
    })}>{on?'Start monitor':'Stop monitor'}</button>)}
    {monitor?.error&&<p role="alert">{monitor.error}</p>}
    {monitor?.data?.observed&&<p>Checked {stamp(venue,monitor.data.observed,true)}</p>}
    {monitor?.data?.warnings?.map((w,i)=><p key={i} role="alert">{w}</p>)}
    {monitor?.data?.cancel_review?.length ? <p>Working orders to review in Kite · {monitor.data.cancel_review.join(', ')}</p>:null}
    {monitor?.data?.exits?.map((x,i)=><p key={i}>{x.symbol} · {x.quantity} open · {x.pending_stop_units} pending stop units</p>)}
  </section>;
}

export function Settings({scope,prefs}:{scope:Scope;prefs:Preferences}) {
  const [token,enter]=useState(''),[day,date]=useState(''),[closed,mark]=useState(true);
  const [start,begin]=useState('09:15'),[end,finish]=useState('15:30'),[reference,source]=useState('');
  const {busy,error,run}=useAction();
  const [msg,notify]=useState('');
  return <section><h3>Provider and exchange settings</h3>
    {prefs.kite_login?<div className="md-inline">
      <a href={prefs.kite_login} target="_blank" rel="noreferrer">Sign in at Kite</a>
      <label>One-time request token<input type="password" autoComplete="off" value={token} onChange={e=>enter(e.target.value)}/></label>
      <button disabled={busy||!token} onClick={()=>run(async()=>{
        enter('');await api.post(root+'/kite/session',{request_token:token});window.location.reload();
      })}>Connect this server session</button>
    </div>:<p>Set the Kite API key, secret and user pin on the server for session exchange. Alternatively supply an access token outside TradeForge.</p>}
    <p>Exchange overrides take precedence over default opening hours on {scope.venue}. Existing sessions retain their original timestamps.</p>
    <fieldset disabled={busy} className="md-grid">
      <label>Date<input type="date" value={day} onChange={e=>date(e.target.value)}/></label>
      <label className="mx-check"><input type="checkbox" checked={closed} onChange={e=>mark(e.target.checked)}/>Closed all day</label>
      {!closed&&<><label>Open IST<input type="time" value={start} onChange={e=>begin(e.target.value)}/></label>
        <label>Close IST<input type="time" value={end} onChange={e=>finish(e.target.value)}/></label></>}
      <label>Exchange notice reference<input value={reference} onChange={e=>source(e.target.value)}/></label>
    </fieldset>
    <button disabled={busy||!day||reference.length<4} onClick={()=>run(async()=>{
      await api.post(root+'/calendar',{venue:scope.venue,day,closed,start,end,reference});notify('Saved override for '+day);
    })}>Save override</button>
    <p>{msg}</p>{error&&<p role="alert">{error}</p>}
    <details><summary>Recent overrides at page load</summary>
      {prefs.calendar.map(r=><p key={r.day+r.venue}>{r.day} · {r.venue} · {r.closed?'Closed':r.start+'–'+r.end} · {r.reference}</p>)}
    </details>
  </section>;
}
