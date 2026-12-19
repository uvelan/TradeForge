import {useEffect,useState} from 'react';
import {api} from './api';

const root='/markets/shadow';
const examples=['MISSED_WINNER','AVOIDED_LOSS','FILL_FAILURE','UNKNOWN','BREAKEVEN'];
const words=(s:string)=>s.toLowerCase().replaceAll('_',' ');
const stamp=(ms:number)=>new Date(ms).toLocaleString('en-GB',{timeZone:'Asia/Kolkata'})+' IST';
type Summary={id:string;symbol:string;parent:string;original:string;decision_ms:number;status:string;venue:string};
type Item=Summary&{mode:'SHADOW'|'SYNTHETIC';order_authority:false;blocked?:string;scale:number;
  observations:number;deadline_ms:number;quote_digest:string;
  plan?:{side:string;quantity:number;latency_ms:number;expires_ms:number;stop:number;target:number;cost:number};
  outcome:{reason:string;entry?:number;exit?:number;net?:number;mae?:number;mfe?:number;entry_ms?:number;exit_ms?:number};
  comparisons:{id:string;version:string;status:string;net:number|null;reason:string}[];
  actual:{status:string;currency?:string;net_minor?:number;fees_minor?:number;as_of_ms?:number;
    fills:{event:string;price:number;quantity:number;fee:number;at_ms:number;receipt:string}[]}};
type Page={mode:'SHADOW';order_authority:false;items:Summary[];next?:string};

function Outcome({r}:{r:Item}){
  const v=r.outcome,p=r.plan,a=r.actual;
  const value=(n?:number|null)=>n==null?'Unknown':(n/r.scale).toFixed(r.scale===100?2:5);
  const money=(n?:number)=>n==null?'Unresolved':(n/100).toLocaleString('en-IN',{style:'currency',currency:a.currency});
  return <section className="ct">
    <small>{r.mode==='SYNTHETIC'?'Synthetic illustration':'Recorded counterfactual'} · {stamp(r.decision_ms)}</small>
    <h3>{r.venue} · {r.symbol} · {words(r.status)}</h3>
    <p>Original decision · {words(r.original)}{r.blocked?' · '+words(r.blocked):''}</p>
    <div className="ml-example">
      <h4>What if the signal had been taken?</h4>
      {p?<><p>{p.side} · {p.quantity} units · Stop {value(p.stop)} · Target {value(p.target)}</p>
        <p>Wait {p.latency_ms} ms. Use the first eligible quote before {stamp(p.expires_ms)}.
          Review through {stamp(r.deadline_ms)}.</p>
        <div className="ct-context">{[['Entry',value(v.entry)],['Exit',value(v.exit)],['Cost allowance',value(p.cost)],
          ['Net per unit',value(v.net)],['Adverse move',value(v.mae)],['Favorable move',value(v.mfe)]].map(([k,n])=>
            <div key={k}><small>{k}</small><br/><strong>{n}</strong></div>)}</div>
        {v.entry_ms&&<p>Entry evidence · {stamp(v.entry_ms)}</p>}
        {v.exit_ms&&<p>Exit evidence · {stamp(v.exit_ms)}</p>}</>:<p>No shadow order was evaluated.</p>}
      <p>Reason · {words(v.reason)} · {r.observations} observations</p>
      <small>Values are per unit in {r.venue==='FX'?'USD':'INR'}. The cost allowance includes slippage and estimated fees.</small>
    </div>
    <h4>Paper ledger · {words(a.status)}</h4>
    {a.currency?<><p>{a.currency} · Net {money(a.net_minor)} · Fees {money(a.fees_minor)}</p>
      {a.as_of_ms&&<small>Latest account evidence · {stamp(a.as_of_ms)}</small>}
      {a.fills.map(f=><p key={f.receipt}>{words(f.event)} · {f.quantity} at {value(f.price)} · {stamp(f.at_ms)}</p>)}</>:
      <p>No linked paper reservation for this observation.</p>}
    <p className="ml-context">One opportunity · {r.parent.slice(0,12)}. Alternatives share the same price path.
      Never add their hypothetical results to the account.</p>
    <details><summary>Compare {r.comparisons.length} trials</summary>
      {r.comparisons.map(x=><p key={x.id}>{x.version} · {words(x.status)} · {words(x.reason)} · {value(x.net)}</p>)}
      <small>Quote digest {r.quote_digest.slice(0,12)}</small>
    </details>
  </section>;
}

export function ShadowReview(){
  const [example,choose]=useState(examples[0]);
  const [key,open]=useState('');
  const [pages,change]=useState<string[]>([]);
  const [version,bump]=useState(0);
  const path=example?'/example?case='+example:key?'/'+key:'?page='+version+(pages.length?'&before='+pages.at(-1):'');
  const [reply,show]=useState<{path:string;item?:Item;index?:Page;warning?:boolean;error?:boolean}>();
  const result=reply?.path===path?reply:undefined;
  useEffect(()=>{
    const c=new AbortController();
    const options={signal:c.signal};
    async function read(){
      try{
        if(example||key){
          const r=await api.get<Item>(root+path,options);
          if(r.order_authority!==false||r.mode!==(example?'SYNTHETIC':'SHADOW')||
            (example?r.status!==example:r.id!==key)||![100,100000].includes(r.scale))throw Error();
          if(!c.signal.aborted)show({path,item:r});
        }else{
          const [index,health]=await Promise.all([api.get<Page>(root+path,options),api.get<{state:string}>(root+'/health',options)]);
          if(index.order_authority!==false||index.mode!=='SHADOW')throw Error();
          if(!c.signal.aborted)show({path,index,warning:['CHECK_EVIDENCE','OFF'].includes(health.state)});
        }
      }catch{if(!c.signal.aborted)show({path,error:true});}
    }
    void read();
    return ()=>c.abort();
  },[path,example,key]);
  return <>
    <h3>Shadow outcomes</h3>
    <p>Explore the same blocked order under different future quotes. These scenarios cannot change the original rule or its limits.</p>
    <div className="ml-tags">
      {examples.map(x=><button type="button" key={x} aria-pressed={x===example} onClick={()=>{open('');choose(x);}}>{words(x)}</button>)}
      <button type="button" aria-pressed={!example} onClick={()=>{choose('');open('');change([]);bump(n=>n+1);}}>Review history</button>
    </div>
    {key&&<button type="button" onClick={()=>open('')}>Back to outcomes</button>}
    {!result?<p>Reading the frozen evidence…</p>:result.error?<p role="alert">Review unavailable. Check the paper receipts.</p>:
      result.item?<Outcome r={result.item}/>:<>
        {result.warning&&<p role="alert">Shadow updates unavailable. Check the local worker and data history.</p>}
        {result.index?.items.length===0&&<p>No completed reviews. The paper worker needs a completed decision and the predeclared observation window.</p>}
        {result.index?.items.map(row=><button className="ml-row" type="button" key={row.id} onClick={()=>open(row.id)}>
          <b>{row.venue} · {row.symbol}</b><span>{words(row.status)}</span>
          <small>{stamp(row.decision_ms)} · {row.parent.slice(0,12)}</small></button>)}
        {!!pages.length&&<button type="button" onClick={()=>change(pages.slice(0,-1))}>Newer outcomes</button>}
        {result.index?.next&&<button type="button" onClick={()=>change([...pages,result.index!.next!])}>Older outcomes</button>}
      </>}
  </>;
}
