import {Input} from './FormControls';
import {useEffect,useState} from 'react';
import {api} from './api';
type Candidate={trigger:number;direction?:string;state:string;reason:string;reference?:number;reference_points?:number;
  confirmed_at?:number;zone_at?:number;zone_points?:number[];smt?:{id:string;confirmed_at:number;available_at:number};
  decision_at?:number;decision_open?:number;sweep?:{pivot:number;level_points:number;reclaim?:number}};
type Receipt={version:string;cutoff:number;window:[number,number];candidates:Candidate[];execution:string;
  primary_pins:{id:string;sha256:string}[];peer_pins:{id:string;sha256:string}[]};
type RangeDay={date:string;state:string;candidates?:Candidate[];missing?:Record<string,number[]>};
const clock=(time:number,zone:string)=>new Intl.DateTimeFormat('en-GB',{timeZone:zone,dateStyle:'short',timeStyle:'medium'}).format(time*1000);
const londonMinute=new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/London',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const price=(points:number)=>(points/100000).toFixed(5);

function LondonDay({day}:{day:RangeDay}){
  const gaps=Object.entries(day.missing??{}).filter(([,opens])=>opens.length>0);
  return <section aria-label={day.date}>
    <p>{day.date} · {day.state} · {day.candidates?.filter(c=>c.state==='MATCHED').length??0} eligible</p>
    {day.missing&&(gaps.length>0?<><p>Missing M1 candle opens (London time)</p>
      <ul>{gaps.map(([pair,opens])=><li key={pair}>{pair}: {opens.map(open=>
        londonMinute.format(open*1000)).join(', ')}</li>)}</ul>
    </>:<p>No missing M1 candle opens reported.</p>)}
  </section>;
}

function LondonRange({session,cutoff,sweep}:{session:string;cutoff:number;sweep:boolean}){
  const today=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/London',year:'numeric',month:'2-digit',day:'2-digit'}).format(cutoff*1000);
  const [first,setFirst]=useState(today),[last,setLast]=useState(today),[run,setRun]=useState(0);
  const [result,setResult]=useState<{report_id:string;days:RangeDay[]}>();
  const [error,setError]=useState('');
  useEffect(()=>{
    setResult(undefined);setError('');
    if(!run)return;
    let active=true;
    const query=new URLSearchParams({first,last,cutoff:String(cutoff),require_sweep:String(sweep)});
    api.get<NonNullable<typeof result>>('/replay/sessions/'+session+'/london-range?'+query)
      .then(r=>{if(active)setResult(r);}).catch(e=>{if(active)setError(e.message);});
    return()=>{active=false;};
  },[run,first,last,session,cutoff,sweep]);
  return <details><summary>Backtest London dates on this frozen archive</summary>
    <label>First London date<Input type="date" value={first} onChange={e=>{setRun(0);setFirst(e.target.value);}}/></label>
    <label>Last London date<Input type="date" value={last} onChange={e=>{setRun(0);setLast(e.target.value);}}/></label>
    <button onClick={()=>setRun(n=>n+1)}>Evaluate closed windows</button>
    {error&&<p role="alert">{error}</p>}{result&&<><p>Result {result.report_id}</p>{result.days.map(day=><LondonDay key={day.date} day={day}/>)}
    <p>Execution requires separate bid/ask evidence. These counts describe setup eligibility.</p></>}</details>;
}

export function LondonSetup({session,cutoff,cutoffs,decide}:{session:string;cutoff:number;cutoffs:readonly number[];decide:(open:number|undefined,at:number,note:string,side:string,eligible:boolean)=>void}){
  const [expanded,setExpanded]=useState(false),[sweep,setSweep]=useState(false);
  const key=session+':'+cutoff+':'+sweep;
  const [read,setRead]=useState<{key:string;data?:Receipt;error?:string}>();
  useEffect(()=>{
    if(!expanded)return;
    let current=true;
    api.get<Receipt>('/replay/sessions/'+session+'/london-setup?cutoff='+cutoff+'&require_sweep='+sweep)
      .then(data=>{if(current)setRead({key,data});}).catch(e=>{if(current)setRead({key,error:e.message});});
    return()=>{current=false;};
  },[expanded,session,cutoff,sweep,key]);
  const result=read?.key===key?read:undefined;
  return <details className="data-trust" onToggle={e=>setExpanded(e.currentTarget.open)}><summary>London CISD v1 · EURUSD</summary>
    {expanded&&<><p>{clock(cutoff,'Europe/London')} London · {clock(cutoff,'Asia/Kolkata')} IST</p>
    <label><Input type="checkbox" checked={sweep} onChange={e=>setSweep(e.target.checked)}/> Require confirmed M1 swing sweep and reclaim</label>
    {result?.error?<p role="alert">{result.error}</p>:!result?.data?<p role="status">Checking closed bars…</p>:<>
      <p>Exact UTC M15 SMT · EURUSD / GBPUSD · M1 trigger and FVG retest · 10:00–10:15 London</p>
      {result.data.candidates.length===0&&<p>No CISD candidate confirmed by this cutoff.</p>}
      {result.data.candidates.map(c=><section key={c.trigger}><h4>{clock(c.trigger,'Europe/London')} · {c.direction} · {c.state}</h4>
        <p>{c.reason}</p>{c.reference!==undefined&&<p>Reference {clock(c.reference,'Europe/London')} · {price(c.reference_points!)}</p>}
        {c.confirmed_at!==undefined&&<p>Trigger candle available {clock(c.confirmed_at,'Europe/London')}</p>}
        {c.smt&&<p>M15 SMT {c.smt.id} · confirmed {clock(c.smt.confirmed_at,'Europe/London')} · available {clock(c.smt.available_at,'Europe/London')}</p>}
        {c.sweep&&<p>M1 swing {clock(c.sweep.pivot,'Europe/London')} · {price(c.sweep.level_points)}</p>}
        {c.zone_points&&<p>FVG {c.zone_points.map(price).join(' – ')} · available {clock(c.zone_at!,'Europe/London')}</p>}
        {c.decision_at!==undefined&&<p>Decision {clock(c.decision_at,'Europe/London')} London · {clock(c.decision_at,'Asia/Kolkata')} IST</p>}
        {c.decision_open==null&&<p>No observed decision candle to bookmark.</p>}
        {c.decision_open!=null&&!cutoffs.includes(c.decision_at??cutoff)&&<p>This replay has no checkpoint at the decision cutoff.</p>}
        <button className="small-tool" disabled={c.decision_open==null||!cutoffs.includes(c.decision_at??cutoff)} onClick={()=>decide(c.decision_open,c.decision_at??cutoff,
          ['London CISD v1',new Date(c.trigger*1000).toISOString(),c.direction,c.state,c.reason,c.reference_points!=null?'reference '+price(c.reference_points):'',c.zone_points?'FVG '+c.zone_points.map(price).join('–'):'','sweep '+(sweep?'required':'optional'),c.smt?.id,'1:2 planned'].filter(Boolean).join(' · '),c.direction??'',c.state==='MATCHED')}>
          {c.state==='MATCHED'?'Review eligible plan or pass':'Review reason to pass'}</button></section>)}
      <p>{result.data.execution}</p><LondonRange session={session} cutoff={cutoff} sweep={sweep}/><details><summary>Frozen archive references</summary>
        {[...result.data.primary_pins,...result.data.peer_pins].map(p=><p key={p.id}>{p.id} · {p.sha256}</p>)}</details>
    </>}</>}</details>;
}
