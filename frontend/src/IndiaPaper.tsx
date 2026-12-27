import {useEffect,useState} from 'react';
import {api} from './api';
import './indiaPaper.css';

type Venue='NSE'|'BSE';
type Trade={symbol:string;score:number;opened_ms:number;closed_ms:number|null;buy:number;sell:number|null;
  exposure?:'OPEN'|'UNVERIFIED'|'CLOSED';valuation?:'REALIZED'|'MARKED'|'UNPRICED';session?:string;
  mark:number|null;mark_ms:number|null;mark_until_ms:number|null;fees:number|null;realized:number|null;floating:number|null};
type Book={venue:Venue;day:string;trades:Trade[];realized:number;floating:number|null;pending:number;scored:number;
  closed_unpriced?:number;reserved?:number;complete?:boolean;
  signals:number;blocked:number;last_scan:number|null;
  model:{model_format?:string;sha256:string;id:string;threshold:number;unit:'bps'|'probability';audit_bps:number|null}};
type Snapshot={venue:Venue;paper_only:true;order_authority:false;provider:'UPSTOX';currency:'INR';
  status:string;updated_ms:number;instruments:number;ready:number;model_sha256:string;
  live:Book;replay?:Book|null};
const inr=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'});
const clock=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',hourCycle:'h23',hour:'2-digit',minute:'2-digit',second:'2-digit'});
const money=(value:number|null)=>value==null?'Unpriced':inr.format(value/100);
const tone=(n:number|null)=>n==null?'ip-warning':n>0?'ag-gain':n<0?'ag-loss':'';
const labels:Record<string,string>={
  NORMAL_OPEN:'Market open',WAITING_FOR_QUOTES:'Waiting for fresh quotes',AUTH_REQUIRED:'Refresh Upstox access in India Settings',
  UNAVAILABLE:'Upstox unavailable',INVALID_FEED:'Unverified quote source',UNRESOLVED:'Previous session needs review',
  OUTSIDE_SESSION:'Outside regular session',CLOSING_END:'Market closed',NORMAL_CLOSE:'Market closed',CLOSED:'Market closed'
};

function checked(x:Snapshot,venue:Venue){
  if(x.venue!==venue||x.order_authority!==false)throw Error();
  if(x.status==='OFFLINE')return;
  if(x.paper_only!==true||x.provider!=='UPSTOX'||x.currency!=='INR'||!Number.isSafeInteger(x.updated_ms)||
      !x.model_sha256||typeof x.status!=='string')throw Error();
  for(const b of x.replay?[x.live,x.replay]:[x.live]){
    if(b.venue!==venue||b.model.sha256!==x.model_sha256||!Number.isFinite(b.model.threshold)||
        (b.model.audit_bps!==null&&!Number.isFinite(b.model.audit_bps))||!Array.isArray(b.trades)||
        !Number.isSafeInteger(b.realized)||(b.floating!==null&&!Number.isSafeInteger(b.floating))||
        b.trades.some(t=>!Number.isFinite(t.score)||!Number.isSafeInteger(t.opened_ms)||
          !Number.isSafeInteger(t.buy)||t.buy<=0||(t.closed_ms!==null&&!Number.isSafeInteger(t.closed_ms))||
          (t.exposure!==undefined&&(t.exposure==='CLOSED')!==(t.closed_ms!==null))||
          (t.realized!==null&&(!Number.isSafeInteger(t.realized)||t.closed_ms===null))))throw Error();
    const unknown=b.trades.filter(t=>t.closed_ms!==null&&t.realized===null).length;
    if((b.closed_unpriced!==undefined&&b.closed_unpriced!==unknown)||
        (unknown>0&&(b.complete!==false||b===x.replay))||
        b.realized!==b.trades.reduce((sum,t)=>sum+(t.realized??0),0))throw Error();
  }
  return x;
}

export function IndiaPaper({venue,openLab}:{venue:Venue;openLab:()=>void}){
  const [snapshot,set]=useState<Snapshot>(),[error,fail]=useState(false),[replay,showReplay]=useState(false);
  const [now,tick]=useState(Date.now);
  useEffect(()=>{
    const ctrl=new AbortController();
    let timer:number;
    const clockId=window.setInterval(()=>tick(Date.now()),1000);
    async function poll(){
      try{
        const response=await api.get<Snapshot>('/markets/agents/india-paper/'+venue,{
          signal:AbortSignal.any([ctrl.signal,AbortSignal.timeout(8000)])});
        if(ctrl.signal.aborted)return;
        const next=checked(response,venue);
        if(!next?.replay)showReplay(false);
        tick(Date.now());set(next);fail(false);
      }catch{if(!ctrl.signal.aborted)fail(true)}
      finally{if(!ctrl.signal.aborted)timer=window.setTimeout(poll,5000)}
    }
    void poll();
    return ()=>{ctrl.abort();clearTimeout(timer);clearInterval(clockId)};
  },[venue]);
  const lab=<button onClick={openLab}>Open {venue} Cash lab</button>;
  if(!snapshot)return <section className="ag-panel ag-empty" aria-label={venue+' research'}>
    <h2>{venue} · Research only</h2>
    <p>{error?'Paper feed unavailable or unverified.':'No paper feed connected for this exchange.'}</p>{lab}
  </section>;
  const book=replay&&snapshot.replay?snapshot.replay:snapshot.live;
  const age=now-snapshot.updated_ms;
  const active=['NORMAL_OPEN','WAITING_FOR_QUOTES'].includes(snapshot.status);
  const stale=error||age<0||age>(active?20000:150000);
  const status=stale?'Feed stale':labels[snapshot.status]??snapshot.status.replaceAll('_',' ').toLowerCase();
  const open=book.trades.filter(t=>t.closed_ms===null);
  const unknown=book.trades.filter(t=>t.closed_ms!==null&&t.realized===null).length;
  const reserved=book.trades.reduce((sum,t)=>sum+(t.realized===null?t.buy:0),0);
  const priced=(t:Trade)=>t.exposure!=='UNVERIFIED'&&!stale&&snapshot.status==='NORMAL_OPEN'&&t.mark_ms!=null&&t.mark_until_ms!=null&&
    now>=t.mark_ms&&now<=t.mark_until_ms&&now-t.mark_ms<=10000;
  const floating=open.every(priced)?book.floating:null;
  const net=floating===null||unknown||book.complete===false?null:book.realized+floating;
  const model=book.model;
  const score=(n:number)=>model.unit==='probability'?(n*100).toFixed(2)+'%':n.toFixed(2)+' bps';
  const rows=[...book.trades].reverse();
  return <section className="ag-panel ip" aria-label={venue+' paper desk'}>
    <div className="ag-line ip-bar">
      <div><h2>{venue} equities · Upstox paper</h2>
        <p role="status" className={stale||snapshot.status==='AUTH_REQUIRED'?'ip-warning':''}>{status} · {snapshot.instruments}/10 listings verified · {clock.format(snapshot.updated_ms)} IST</p>
      </div>
      <div role="group" className="ag-tools" aria-label="India trade source">
        <button aria-pressed={!replay} onClick={()=>showReplay(false)}>Live paper</button>
        {snapshot.replay&&<button aria-pressed={replay} onClick={()=>showReplay(true)}>Replay · {snapshot.replay.day}</button>}
      </div>
    </div>
    <div className="ip-note">{replay?'Historical replay · Next open to 15-minute close · Excludes spread and slippage':
      'Live paper · One share per position · '+(stale?'Quotes unavailable':snapshot.ready+'/10 fresh quotes at last update')} · {book.day} · INR · No broker orders</div>
    {reserved>0&&<p className="ip-note ip-warning" role="status">
      Entries paused · {money(reserved)} reserved{unknown>0&&' · '+unknown+' closed without a price'}
      {net===null&&' · P&L incomplete'}
    </p>}
    {rows.some(t=>t.session&&t.session!==book.day)&&<p className="ip-note">Includes prior-session adjustments</p>}
    <dl className="ip-summary">
      <div><dt>Net P&amp;L</dt><dd className={tone(net)}>{money(net)}</dd></div>
      <div><dt>{unknown?'Known realized':'Realized'}</dt><dd className={tone(book.realized)}>{money(book.realized)}</dd></div>
      <div><dt>Floating</dt><dd className={tone(floating)}>{money(floating)}</dd></div>
      <div><dt>Open / closed</dt><dd>{open.length} / {book.trades.length-open.length}</dd></div>
    </dl>
    <div className="ag-line ip-detail">
      <span>{model.model_format==='xgboost-ubj-v1'?'XGBoost':'LightGBM'} · {model.id} · Cutoff {score(model.threshold)}</span>
      <span>{book.scored} scored · {book.signals} signals · {book.pending} pending · {book.blocked} skipped</span>
      {book.last_scan&&<span>Last signal window {clock.format(book.last_scan)} IST</span>}
    </div>
    {!rows.length?<div className="ip-empty"><h2>No {replay?'replay':'paper'} trades for this session</h2>
      <p>{stale?'Waiting for a verified update.':'Entries require an eligible signal and a later fresh Upstox quote during regular trading.'}</p>
    </div>:<div className="ip-list" tabIndex={0} role="region" aria-label="Trade history">
      <table><thead><tr>{['Symbol','Score','Entry IST','Buy','Exit IST','Sell / mark','Est. fees','Net P&L'].map(t=><th key={t}>{t}</th>)}</tr></thead>
        <tbody>{rows.map(t=>{
          const closed=t.closed_ms!==null,valid=closed?t.realized!==null:priced(t);
          const pnl=closed?t.realized:valid?t.floating:null;
          return <tr key={t.symbol+t.opened_ms}><th>{t.symbol}</th><td>{score(t.score)}</td>
            <td>{t.session&&t.session!==book.day&&<span>{t.session} </span>}{clock.format(t.opened_ms)}</td><td>{money(t.buy)}</td>
            <td>{t.closed_ms!==null?clock.format(t.closed_ms):t.exposure==='UNVERIFIED'?'Unverified':'Open'}</td>
            <td>{money(closed?t.sell:valid?t.mark:null)}</td><td>{valid?money(t.fees):'—'}</td>
            <td className={tone(pnl)}>{money(pnl)}</td></tr>;
        })}</tbody>
      </table>
    </div>}
    <div className="ag-line ip-foot"><p>Research candidate · Held-out mean {model.audit_bps==null?'unavailable':model.audit_bps.toFixed(2)+' bps per trade'}.
      P&amp;L includes estimated round-trip charges. Open trades use the fresh bid.</p>{lab}</div>
  </section>;
}
