import { useState } from 'react';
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
type Preview={id:string;phrase:string;expires:number;fields:Record<string,string|number>;position?:number};
type Preferences={kite_login:string|null;locked:boolean;direct:boolean;calendar:Record<string,string>[]};
function money(p:number){return (p/100).toLocaleString('en-IN',{style:'currency',currency:'INR'});}

export function RiskDesk({scope}:{scope:Scope}) {
  const {venue,symbol}=scope;
  const [book,view]=useState<Account>();
  const [resume,unlock]=useState('');
  const [action,act]=useState('ENTRY'),[side,direction]=useState('BUY'),[quantity,size]=useState('');
  const [price,limit]=useState(''),[trigger,stop]=useState(''),[order,choose]=useState('');
  const [preview,show]=useState<Preview>(),[phrase,type]=useState(''),[notice,message]=useState('');
  const {busy,error,run}=useAction();
  const reset=()=>{show(undefined);type('');message('');};
  const read=async()=>{view(undefined);view(await api.post<Account>(root+'/broker/read?venue='+venue,{}));};
  const existing=action==='MODIFY'||action==='CANCEL';
  return <section>
    <div className="md-title"><h3>Kite account controls · {venue}</h3>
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
        })}>Restore manual review</button>
      </details>}
      {book.positions.map((p,i)=><article key={i}><strong>{p.exchange} · {p.symbol} · {p.product}</strong>
        <p>{p.quantity} units · {money(p.last)} · P&amp;L {money(p.pnl)}</p>
        {p.product==='MIS'&&p.exchange===venue&&p.symbol===symbol&&book.direct&&<button onClick={()=>{
          reset();act('FLATTEN');size(String(Math.abs(p.quantity)));direction(p.quantity>0?'SELL':'BUY');choose('');limit('');
        }}>Prepare full exit</button>}
      </article>)}
      <details><summary>Broker orders · latest 50</summary><div className="mx-scroll">
        {book.orders.slice().reverse().map(o=><p key={o.id}>{o.id} · {o.exchange} {o.symbol} · {o.product} · {o.side} {o.filled}/{o.quantity}
          {' '}at {money(o.price)} · {o.status}</p>)}</div></details>
      <details><summary>Local requests · latest 30</summary><div className="mx-scroll">
        {book.audit.map(o=><p key={o.id}>{stamp(venue,o.created,true)} · {o.id.slice(0,20)} · {o.status} · {o.proof}</p>)}
      </div></details>
      {book.direct&&<details><summary>Manual real-money order · {symbol}</summary>
        <p className="md-caution">Every confirmation sends a real broker request. LIMIT entries have no automatic protection.
          SL exits are stop-limit orders and can remain unfilled. Full exit covers one selected MIS position.</p>
        <fieldset disabled={busy} className="md-grid" onChange={reset}>
          <label>Action<select value={action} onChange={e=>{act(e.target.value);choose('');}}>
            {['ENTRY','MODIFY','CANCEL','REDUCE','PROTECT','FLATTEN'].map(k=><option key={k}>{k}</option>)}
          </select></label>
          {existing&&<label>Order ID<select value={order} onChange={e=>{
            choose(e.target.value);const o=book.orders.find(o=>o.id===e.target.value);
            if(o){direction(o.side);size(String(o.quantity));limit(String(o.price/100));stop(String(o.trigger/100));}
          }}><option value="">Choose matching order</option>
            {book.orders.filter(o=>o.symbol===symbol&&o.exchange===venue&&o.product==='MIS'&&!['CANCELLED','COMPLETE','REJECTED'].includes(o.status))
              .map(o=><option key={o.id} value={o.id}>{o.id} · {o.side} · {o.quantity}</option>)}</select></label>}
          <label>Order side<select disabled={existing} value={side} onChange={e=>direction(e.target.value)}><option>BUY</option><option>SELL</option></select></label>
          <label>Shares<input type="number" disabled={existing||action==='FLATTEN'} value={quantity} onChange={e=>size(e.target.value)}/></label>
          {action!=='CANCEL'&&<label>Limit ₹<input inputMode="decimal" value={price} onChange={e=>limit(e.target.value)}/></label>}
          {(action==='PROTECT'||(action==='MODIFY'&&book.orders.some(o=>o.id===order&&o.trigger>0)))&&<label>Trigger ₹<input inputMode="decimal" value={trigger} onChange={e=>stop(e.target.value)}/></label>}
        </fieldset>
        <button disabled={busy||(existing&&!order)} onClick={()=>run(async()=>{
          reset();show(await api.post<Preview>(root+'/broker/preview',{venue,symbol,side,action,
            quantity:action==='FLATTEN'?1:Number(quantity),price:action==='CANCEL'?'0':price,
            trigger:action==='PROTECT'||action==='MODIFY'?trigger||'0':'0',order:existing?order:''}));
        })}>Prepare request</button>
        {preview&&<article><strong>{book.user} · {preview.phrase} · expires {stamp(venue,preview.expires)}</strong>
          <p>{Object.entries(preview.fields).map(([k,v])=>k+' '+v).join(' · ')}</p>
          <label>Type the complete confirmation phrase<input autoComplete="off" value={phrase} onChange={e=>type(e.target.value)}/></label>
          <button className="md-warn" disabled={busy||phrase!==preview.phrase} onClick={()=>run(async()=>{
            const id=preview.id;reset();
            message('Confirmation consumed. If interrupted, check the broker before any other action.');
            const r=await api.post<{status:string}>(root+'/broker/send',{id,phrase});
            message(r.status+' · refresh and verify the final order state in Kite.');await read();
          })}>Send real request to Kite</button></article>}
      </details>}
    </>}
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
