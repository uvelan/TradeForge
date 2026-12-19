import {useEffect,useState} from 'react';
import {api} from './api';
import './candidateTrials.css';

const url='/markets/candidates';
type Attempt={id:string;version:string;family:string;role:string;status:string;reason:string;side:string|null;
  grammar:Record<string,string|string[]>;without:string[];definition:string;duplicate_of?:string};
type Detail={mode:string;order_authority:false;input_pin:string;symbol:string;status:string;reason?:string;
  min_rr_bps:number;parent:string;implementation:string;matched:boolean|null;peer?:string;
  result:{order_authority:false;context:{at_ms:number;cutoff_ms:number;trend:string;session:string;
    volatility:string;activity:string;peer:string;spread_ticks:number;min_move_ticks:number;max_spread_ticks:number};
    trials:Attempt[]}};
type History={order_authority:false;incomplete:boolean;items:{symbol:string;at_ms:number;id:string;count:number;
  status:string}[];next?:string};
const words=(s:string)=>s.toLowerCase().replaceAll('_',' ');
const clock=(ms:number)=>new Date(ms).toLocaleString('en-GB',{timeZone:'Asia/Kolkata'})+' IST';
const fields=(x:string|string[])=>Array.isArray(x)?x.map(words).join(', ')||'None':words(x);

function Results({detail:d}:{detail:Detail}){
  const {trials,context:c}=d.result;
  const [filter,select]=useState('ALL');
  const rows=trials.filter(t=>filter==='ALL'||t.status===filter);
  return <section className="ct">
    <small>{d.mode==='SYNTHETIC'?'Synthetic example':'Recorded paper input'} · M1 · {clock(c.at_ms)}</small>
    <h3>{d.symbol} · {trials.length} offline trials</h3>
    <p>Bar closed {clock(c.cutoff_ms)} · First observation {words(d.status)}{d.reason?' · '+words(d.reason):''}</p>
    <div className="ct-context">{[['Direction',c.trend],['Range',c.volatility],['Quote activity',c.activity],
      [d.peer??'Peer',c.peer]].map(([label,value])=><div key={label}><small>{label}</small><br/>{words(value)}</div>)}</div>
    <p>Spread {c.spread_ticks} ticks. Optional filters test a maximum spread of {c.max_spread_ticks} ticks,
      movement of at least {c.min_move_ticks} ticks and an aligned peer. Upcoming event evidence is unknown.</p>
    <p className="ml-context">The same input is tested with each filter and combination. The paper risk checks
      remain separate, including a minimum reward of {d.min_rr_bps/10000} per unit of risk.</p>
    {d.matched===null&&<p role="alert">Implementation changed. Showing stored results only.</p>}
    <div className="ml-tags">{['ALL','SIGNAL','NO_SIGNAL','REJECTED','UNAVAILABLE'].map(code=>
      <button type="button" key={code} aria-pressed={filter===code} onClick={()=>select(code)}>
        {words(code)} · {code==='ALL'?trials.length:trials.filter(t=>t.status===code).length}</button>)}</div>
    {!rows.length&&<p>No trials in this group.</p>}
    {rows.map(t=><details key={t.id}>
      <summary><strong>{t.version}</strong><span data-state={t.status}>{words(t.side??t.status)}</span></summary>
      <p>{words(t.role)} · {words(t.reason)}</p>
      {Object.entries(t.grammar).map(([key,value])=><div className="ct-pair" key={key}>
        <small>{words(key)}</small><span>{fields(value)}</span></div>)}
      {!!t.without.length&&<p>Remove one filter to compare with {t.without.map(id=>
        trials.find(x=>x.id===id)?.version??'unavailable').join(', ')}.</p>}
      <small>Definition {t.definition.slice(0,12)} · Trial {t.id.slice(0,12)}</small>
    </details>)}
    <p>{d.mode==='SYNTHETIC'?'Synthetic input':d.matched?'Replayed successfully':'Archived evidence'} ·
      Input {d.input_pin.slice(0,12)} · Opportunity {d.parent.slice(0,12)} · Code {d.implementation.slice(0,12)}</p>
  </section>;
}

function useStudy<T>(path:string){
  const [reply,set]=useState<{path:string;data?:T}>();
  useEffect(()=>{
    if(!path)return;
    const ctl=new AbortController();
    api.get<T>(url+path,{signal:ctl.signal}).then(data=>{if(!ctl.signal.aborted)set({path,data});})
      .catch(()=>{if(!ctl.signal.aborted)set({path});});
    return ()=>ctl.abort();
  },[path]);
  return path&&reply?.path===path?reply:undefined;
}

export function CandidateTrials(){
  const [source,set]=useState('FX');
  const [peer,include]=useState(true);
  const [key,pick]=useState('');
  const [pages,page]=useState<string[]>([]);
  const [refresh,bump]=useState(0);
  const history=source==='History';
  const query=history?(key?'/'+key:''):'/example?market='+source+'&peer='+peer;
  const result=useStudy<Detail>(query);
  const index=useStudy<History>(history?'?refresh='+refresh+(pages.length?'&before='+pages.at(-1):''):'');
  const health=useStudy<{states:Record<string,string>}>(history?'/health?refresh='+refresh:'');
  const data=result?.data;
  return <>
    <h3>Agent trials</h3>
    <p>Research only. These comparisons cannot change a strategy or submit an order.</p>
    <div className="ml-tags">
      {['FX','INDIA','History'].map(s=><button type="button" key={s}
        aria-pressed={source===s} onClick={()=>{set(s);pick('');page([]);bump(n=>n+1);}}>
        {s==='History'?'Trial history':s==='FX'?'FX example':'India example'}</button>)}
      {!history&&<button type="button" aria-pressed={peer} onClick={()=>include(!peer)}>{peer?'Remove peer':'Restore peer'}</button>}
    </div>
    {history&&!key&&<>
      {(!health?.data||!Object.keys(health.data.states).length)&&<p>Research worker status unavailable.</p>}
      {health?.data&&Object.values(health.data.states).includes('CHECK_EVIDENCE')&&<p role="alert">Check paper evidence. Some trials are delayed.</p>}
      {index&&!index.data&&<p role="alert">Unable to verify trial history.</p>}
      {index?.data?.incomplete&&<p role="alert">At least one paper snapshot was unavailable for research.</p>}
      {index?.data?.items.length===0&&<p>No trials recorded. The paper monitor supplies completed bars when running.</p>}
      {index?.data?.items.map(row=><button type="button" key={row.id} className="ml-row" onClick={()=>pick(row.id)}>
        <b>{row.symbol} · {row.count} trials</b><span>{words(row.status)}</span><small>{clock(row.at_ms)}</small></button>)}
      {pages.length>0&&<button type="button" onClick={()=>page(pages.slice(0,-1))}>Newer trials</button>}
      {index?.data?.next&&<button type="button" onClick={()=>page([...pages,index.data!.next!])}>Older trials</button>}
    </>}
    {key&&<button type="button" onClick={()=>pick('')}>Back to trials</button>}
    {query&&(!result?<p>Checking inputs…</p>:data&&data.order_authority===false&&data.result.order_authority===false&&
      data.mode===(history?'RESEARCH':'SYNTHETIC')?<Results key={query} detail={data}/>:
      <p role="alert">No verified comparison available for this input.</p>)}
  </>;
}
