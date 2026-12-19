import {useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {BookOpen,ChevronLeft,ChevronRight,Layers3,X} from 'lucide-react';
import {api,ApiError} from '../api';
import {HoldingEntry} from './HoldingEntry';
import {Investment} from './Investment';
import './paperHoldings.css';

const root='/markets/holdings';
type Cash={currency:string;balance:number;available:number;unsettled:number;reserved:number;
  realized:number;fees:number;financing:number;dividends:number;unrealized:number|null;initial:number};
type Asset={venue:string;symbol:string;identity:string;isin:string;horizon:string;currency:string;quantity:number;
  cost:number;mark:number|null;mark_day:string|null;price_scale:number;unrealized:number|null;status:string;
  review_date:string|null;review_due:boolean;stop:number|null;adjusted_close:number|null;next_day:string|null;
  average_cost:{numerator:number;denominator:number};
  lots:{day:string;quantity:number;cost:number;raw_price:number;raw_quantity:number}[]};
type Journal={day:string;kind:string;revision:number;receipt:string;symbol?:string;amount:number|null;
  price:number|null;price_scale:number|null;quantity:number|null;reason:string;currency:string|null};
type Account={portfolio:string;mode:string;preview:boolean;order_authority:boolean;head:string|null;revision:number;
  total:number;reconciled:boolean;as_of:string|null;cash:Cash[];history:Journal[];positions:Asset[];
  exceptions:{code:string;day:string;symbol:string}[];
  orders:{key:string;symbol:string;venue:string;quantity:number;side:string;due:string;horizon:string}[];
  actions:{action_id:string;symbol:string;action:string;ex_date:string;ref:string}[]};
const words=(s:string)=>s.replaceAll('_',' ').toLowerCase();
const money=(value:number|null,currency:string)=>value==null?'Unavailable':
  (value/100).toLocaleString('en-IN',{style:'currency',currency});
const price=(v:number|null,n:number)=>v==null?'—':(v/n).toFixed(n===100?2:5);
const namePattern=/^[A-Za-z0-9_-]{1,48}$/;
function validate(a:Account,name:string,preview:boolean){
  if(a.mode!=='PAPER'||a.order_authority!==false||a.portfolio!==name||a.preview!==preview||
      a.reconciled!==true||a.history.length!==a.revision||a.total<a.revision||
      a.head!==(a.history.at(-1)?.receipt??null)||a.history.some((h,i)=>h.revision!==i+1||!/^[a-f0-9]{64}$/.test(h.receipt)))
    throw Error();
  return a;
}

function Balance({row:c}:{row:Cash}){
  const amounts=[['Opening',c.initial],['Balance',c.balance],['Reserved',c.reserved],['Unsettled',c.unsettled],
    ['Realized P&L',c.realized],['Open P&L',c.unrealized],['Fees',c.fees],['Dividends',c.dividends],
    ['Financing',c.financing]] as const;
  return <section className="ph-cash">
    <h3>{c.currency} <span>Available cash</span></h3><strong>{money(c.available,c.currency)}</strong>
    <dl>{amounts.map(([label,n])=><div key={label}><dt>{label}</dt><dd>{money(n,c.currency)}</dd></div>)}</dl>
  </section>;
}

function Position({asset:p}:{asset:Asset}){
  const unit=(v:number|null)=>price(v,p.price_scale);
  const avg=p.average_cost;
  return <article>
    <div className="ph-row"><h3>{p.symbol}</h3><span>{p.venue}</span>
      <span>{p.horizon==='INVEST'?'Investment':'Swing'}</span><b>{words(p.status)}</b></div>
    <dl>
      <div><dt>Quantity</dt><dd>{p.quantity}</dd></div>
      <div><dt>Total cost</dt><dd>{money(p.cost,p.currency)}</dd></div>
      <div><dt>Average cost</dt><dd title={avg.numerator+' / '+avg.denominator+' minor units'}>
        {(avg.numerator/avg.denominator/100).toFixed(p.price_scale===100?2:5)}</dd></div>
      <div><dt>Raw mark</dt><dd>{unit(p.mark)}</dd></div>
      <div><dt>Unrealized</dt><dd>{money(p.unrealized,p.currency)}</dd></div>
      <div><dt>{p.horizon==='INVEST'?'Review date':'Stop'}</dt>
        <dd>{p.horizon==='INVEST'?p.review_date:unit(p.stop)}</dd></div>
    </dl>
    <p>{p.mark_day?'Mark on '+p.mark_day:'No current mark'}
      {p.adjusted_close!=null?' · Adjusted research close '+unit(p.adjusted_close):''}
      {p.review_due?' · Review due':''}{p.next_day?' · Next session '+p.next_day:''}</p>
    <details><summary>{p.lots.length} open {p.lots.length===1?'lot':'lots'}</summary>
      {p.lots.map((lot,i)=><p key={i}>{lot.day} · {lot.quantity} remaining · {money(lot.cost,p.currency)} cost
        · Original {lot.raw_quantity} at {unit(lot.raw_price)}</p>)}</details>
  </article>;
}

function Ledger({data,inspect}:{data:Account;inspect:(v:number)=>void}){
  return <>
    <div className="ph-balances">{data.cash.map(c=><Balance key={c.currency} row={c}/>)}</div>
    {!!data.exceptions.length&&<section className="ph-review"><b>Needs review</b>
      {data.exceptions.map((e,i)=><p key={i}>{e.day} · {e.symbol} · {words(e.code)}</p>)}</section>}
    {!!data.orders.length&&<section><h3>Waiting for the next opening</h3>
      {data.orders.map(o=><p key={o.key}>{o.due} · {o.venue} {o.symbol} · {o.side} {o.quantity} · {words(o.horizon)}</p>)}</section>}
    {data.positions.map(p=><Position key={p.identity+p.horizon} asset={p}/>)}
    {!!data.actions.length&&<details><summary>Corporate actions · {data.actions.length}</summary>
      {data.actions.map(a=><p key={a.ref}>{a.ex_date} · {a.symbol} · {words(a.action)} · {a.action_id}<code>{a.ref}</code></p>)}
    </details>}
    {!!data.history.length&&<details className="ph-log"><summary>Event history · {data.history.length}</summary>
      {[...data.history].reverse().map(h=><div key={h.receipt}>
        <button type="button" onClick={()=>inspect(h.revision)}>#{h.revision} · {h.day} · {h.symbol} {words(h.reason)}</button>
        {h.quantity!=null&&<span> {h.quantity} units</span>}
        {h.price!=null&&h.price_scale&&<span> at {price(h.price,h.price_scale)}</span>}
        {h.currency&&h.amount!=null&&<span> · {money(h.amount,h.currency)}</span>}
        <code>{h.receipt}</code>
      </div>)}
    </details>}
  </>;
}

function Holdings({close}:{close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [scope,select]=useState<'Preview'|'Saved example'|'My portfolios'>('Preview');
  const [name,input]=useState('');
  const [account,choose]=useState('practice');
  const [data,show]=useState<Account>();
  const [through,inspect]=useState<number>();
  const [error,fail]=useState('');
  const [busy,lock]=useState(false);
  const [attempt,reload]=useState(0);
  const saving=useRef(false);
  const preview=scope==='Preview';
  const custom=scope==='My portfolios';
  useEffect(()=>{dialog.current?.showModal();},[]);
  useEffect(()=>{
    if(!account)return;
    let active=true;
    const query=new URLSearchParams();
    if(!preview)query.set('portfolio',account);
    if(through!==undefined)query.set('through',String(through));
    const timer=window.setTimeout(async()=>{
      try{
        const path=root+(preview?'/example':'')+(query.size?'?'+query:'');
        const result=validate(await api.get<Account>(path),account,preview);
        if(through!==undefined&&through!==result.revision)throw Error();
        if(active)show(result);
      }catch{if(active)fail('Cannot verify this portfolio revision. Load the latest history.');}
    },0);
    return ()=>{active=false;window.clearTimeout(timer);};
  },[account,preview,through,attempt]);
  function read(book:string,rev?:number){
    if(saving.current)return;
    fail('');show(undefined);inspect(rev);choose(book);reload(n=>n+1);
  }
  async function record(event?:object){
    if(saving.current||!data)return;
    saving.current=true;lock(true);fail('');
    try{
      const body=event?{portfolio:account,expected_head:data.head,consent:true,event}:
        {portfolio:'practice',expected_head:(await api.get<Account>(root+'?portfolio=practice')).head,through:data.revision,consent:true};
      const next=validate(await api.post<Account>(root+(event?'':'/example'),body),account,false);
      if(!event){select('Saved example');inspect(undefined);}
      show(next);
    }catch(e){
      fail(e instanceof ApiError&&[409,422].includes(e.status)?e.message:
        'Update unconfirmed. Reload and check the last receipt before continuing.');
    }finally{saving.current=false;lock(false);}
  }
  const latest=()=>read(account);
  const canLoad=namePattern.test(name)&&name.toLowerCase()!=='practice';
  const current=data?.history.at(-1);
  return <dialog aria-label="Paper holdings" className="ph-book" ref={dialog} onClose={close}
    onKeyDown={e=>{if(e.key==='Escape')e.stopPropagation();}}>
    <header className="ph-row"><Layers3 size={21}/><h2>Swing and investments</h2><span>Paper only</span>
      <button type="button" aria-label="Close paper holdings" onClick={()=>dialog.current?.close()}><X size={16}/></button>
    </header>
    <p>Follow each lot from a decision to its next eligible opening. All balances and events here are simulated.</p>
    <div className="ph-row">
      {(['Preview','Saved example','My portfolios'] as const).map(tab=><button type="button" key={tab}
        aria-pressed={scope===tab} disabled={busy} onClick={()=>{select(tab);read(tab==='My portfolios'?'':'practice');}}>
        {tab==='Preview'?<><BookOpen size={15}/>Worked example</>:tab}</button>)}
    </div>
    {custom&&<form className="ph-row" onSubmit={e=>{e.preventDefault();if(canLoad)read(name);}}>
      <label>Portfolio name<input value={name} onChange={e=>{input(e.target.value);read('');}}
        placeholder="e.g. weekly-study" maxLength={48} disabled={busy}/></label>
      <button disabled={!canLoad||busy}>Load portfolio</button>
    </form>}
    {!!error&&<div role="alert">{error} {account&&<button type="button" onClick={latest}>Reload</button>}</div>}
    {!data&&!error&&account&&<p role="status">Reconciling paper history…</p>}
    {data&&<>
      {(preview||custom&&data.revision===data.total&&!!current)&&data.head&&data.as_of&&!error&&
        <Investment key={'research-'+data.head} demo={preview} portfolio={data.portfolio} head={data.head}
          day={data.as_of} positions={data.positions}/>}
      <div className="ph-row ph-cursor">
        <strong>{preview?'Synthetic example':data.portfolio}</strong>
        <span>{data.revision} of {data.total} · {data.as_of??'New portfolio'}</span>
        <button type="button" disabled={busy||data.revision<=1} onClick={()=>read(account,data.revision-1)}>
          <ChevronLeft size={14}/>Previous event</button>
        <button type="button" disabled={busy||data.revision>=data.total} onClick={()=>read(account,data.revision+1)}>
          Next event<ChevronRight size={14}/></button>
        <button type="button" disabled={busy} onClick={latest}>Latest</button>
      </div>
      {current&&<p className="ph-now">#{current.revision} · {current.symbol} {words(current.reason)} · Cash and lots reconciled</p>}
      {!current&&!custom&&<p>No saved example yet. Open the worked example to save a point in its history.</p>}
      <Ledger data={data} inspect={rev=>read(account,rev)}/>
      {preview&&<button type="button" disabled={busy||!current} onClick={()=>void record()}>Save example through event {data.revision}</button>}
      {custom&&data.revision===data.total&&!error&&<HoldingEntry key={data.head??account}
        empty={!current} busy={busy} save={event=>void record(event)} day={data.as_of}/>}
    </>}
  </dialog>;
}

export function HoldingsButton(){
  const [opened,toggle]=useState(false);
  return <><button type="button" className="small-tool ph-open" onClick={()=>toggle(true)}>
    <Layers3 size={15}/>Swing and investments</button>
    {opened&&createPortal(<Holdings close={()=>toggle(false)}/>,document.body)}
  </>;
}
