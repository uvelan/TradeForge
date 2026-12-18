import {useEffect, useState} from 'react';
import {api} from './api';
import './strategyCompatibility.css';

const states={PAPER_ELIGIBLE:'Paper eligible',RESEARCH_ONLY:'Research only',SUSPENDED:'Suspended',RETIRED:'Retired'};
type Status=keyof typeof states;
type Entry={
  id:string;source_ref:string;title:string;family:string;version:string;schema_version:number|null;
  origin:'SAVED'|'BUILTIN';state:Status;market:'FX'|'INDIA';symbols:string[];venues:string[];
  horizon:string;data_requirements:string[];price_basis:string;calendar:string;warmup:string;
  timeframes:string[];peers:string[];decision_time:string;entry:string;invalidation:string;
  expiry:string;management:string;cost_model:string;resource_budget:string;capabilities:string[];
  reasons:string[];definition_digest:string;configuration_digest:string;code_digest:string|null;contract_digest:string;
  lesson:string|null;order_authority:false;
};
type Report={version:1;items:Entry[];order_authority:false;total:number;offset:number;limit:number;
  counts:{all:number;saved:number;builtin:number;paper_eligible:number}};
const size=15;
const list=(items:string[])=>items.join(', ')||'None';

function Contract({entry:r,open}:{entry:Entry;open:(id:string)=>void}){
  const facts=[
    ['Supported uses',list(r.capabilities)],['Rule family',r.family],['Venue',list(r.venues)],
    ['Instruments',r.symbols.length?list(r.symbols):r.origin==='BUILTIN'?'Selected at setup':'Unspecified'],
    ['Horizon',r.horizon],['Required data',list(r.data_requirements)],
    ['Price basis',r.price_basis],['Calendar',r.calendar],['Warm-up',r.warmup],
    ['Timeframes',list(r.timeframes)],['Comparison',list(r.peers)],['Decision time',r.decision_time],
    ['Entry',r.entry],['Invalidation',r.invalidation],['Expiry',r.expiry],['Management',r.management],
    ['Costs',r.cost_model],['Resource limits',r.resource_budget]
  ];
  return <details className="sc-rule">
    <summary>
      <span><strong>{r.title}</strong><small>{r.market==='FX'?'Forex':'India'} · {r.origin==='SAVED'?'Saved':'Built in'} · Version {r.version}
        {r.schema_version!=null?' · Schema '+r.schema_version:''}</small></span>
      <b data-state={r.state}>{states[r.state]}</b>
    </summary>
    {r.reasons.length>0&&<div className="sc-reasons"><strong>Limits on use</strong>
      <ul>{r.reasons.map((reason,i)=><li key={i}>{reason}</li>)}</ul></div>}
    <dl>{facts.map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {r.lesson&&<button type="button" onClick={()=>open(r.lesson!)}>Open related lesson</button>}
    <details><summary>Version and evidence</summary>
      {([['Source',r.source_ref],['Definition',r.definition_digest],['Configuration',r.configuration_digest],
         ['Code',r.code_digest??'Unavailable'],['Contract',r.contract_digest]]).map(([label,pin])=>
        <div key={label}>{label}<code>{pin}</code></div>)}
    </details>
  </details>;
}

export function StrategyCompatibility({open}:{open:(id:string)=>void}){
  const [filter,set]=useState({q:'',market:'ALL',origin:'ALL',state:'ALL',offset:0});
  const [attempt,retry]=useState(0);
  const [page,show]=useState<Report>();
  const [error,fail]=useState(false);
  const {q,market,origin,state,offset}=filter;
  function update(props:Partial<typeof filter>){
    show(undefined);fail(false);
    set(current=>({...current,offset:0,...props}));
  }
  useEffect(()=>{
    let active=true;
    const timer=window.setTimeout(async()=>{
      try{
        const params=new URLSearchParams({q:q.trim(),market,origin,state,limit:String(size),offset:String(offset)});
        const data=await api.get<Report>('/markets/strategies/compatibility?'+params);
        if(data.version!==1||data.order_authority!==false||data.offset!==offset||data.limit!==size||
           data.items.some(r=>r.order_authority!==false||!Object.hasOwn(states,r.state)||
             ![r.reasons,r.capabilities,r.venues,r.symbols,r.data_requirements,r.timeframes,r.peers].every(Array.isArray)))throw Error();
        if(active)show(data);
      }catch{if(active)fail(true);}
    },180);
    return ()=>{active=false;window.clearTimeout(timer);};
  },[filter,attempt]);
  return <section className="sc-report" aria-label="Strategy compatibility report">
    <h3>Which strategies can run?</h3>
    <p>Paper eligibility describes the strategy. A fresh feed, active session and risk checks are still required.
      This report can’t start trading.</p>
    <div className="ml-fields">
      <label>Find a strategy<input type="search" value={q} maxLength={80} placeholder="Name, version or symbol"
        onChange={e=>update({q:e.target.value})}/></label>
      <label>Strategy market<select value={market} onChange={e=>update({market:e.target.value})}>
        <option value="ALL">All markets</option><option value="FX">Forex</option><option value="INDIA">India</option></select></label>
      <label>Origin<select value={origin} onChange={e=>update({origin:e.target.value})}>
        <option value="ALL">All versions</option><option value="SAVED">Saved</option><option value="BUILTIN">Built in</option></select></label>
      <label>Eligibility<select value={state} onChange={e=>update({state:e.target.value})}>
        <option value="ALL">All states</option>{Object.entries(states).map(([key,title])=>
          <option value={key} key={key}>{title}</option>)}</select></label>
    </div>
    {error?<div role="alert">Couldn’t verify the local report. <button type="button" onClick={()=>{fail(false);retry(attempt+1);}}>Retry</button></div>:
     !page?<p role="status">Checking strategy versions…</p>:<>
      <div className="sc-totals"><span>{page.counts.all} total versions</span><span>{page.counts.saved} saved</span>
        <span>{page.counts.paper_eligible} paper eligible</span></div>
      <p role="status">{page.total===1?'1 match':page.items.length?(offset+1)+'–'+(offset+page.items.length)+' of '+page.total+' matches':'No matches. Change a filter or clear the search.'}</p>
      {page.items.map(r=><Contract key={r.id} entry={r} open={open}/>)}
      <div className="ml-tags">
        {offset>0&&<button type="button" onClick={()=>update({offset:Math.max(0,offset-size)})}>Previous versions</button>}
        {offset+size<page.total&&<button type="button" onClick={()=>update({offset:offset+size})}>Next versions</button>}
      </div>
    </>}
  </section>;
}
