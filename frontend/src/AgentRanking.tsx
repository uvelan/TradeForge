import {useEffect,useState} from 'react';
import {api} from './api';
import './agentRanking.css';

const root='/markets/selection';
const choices:Record<string,string>={CONCENTRATION:'FX exposure',INDIA:'Indian cash',CONFLICT:'Opposing signals',
  SPARSE:'Sparse history',OCCUPIED:'Occupied slot',HISTORY:'Ranking history'};
const words=(s:string)=>s.toLowerCase().replaceAll('_',' ');
const time=(ms:number)=>new Date(ms).toLocaleString('en-GB',{timeZone:'Asia/Kolkata'})+' IST';
const units=(n:number|null)=>n==null?'Unknown':(n/10000).toFixed(4)+'R';
type Choice={symbol:string;venue:string;group:string;version:string;side:string;reason:string;disposition:string;
  evidence:string;score_bps:number|null;quality:number;parent:string;issuer:string;definition:string};
type Score={resolved:number;sessions:number;unknown:number;purged:number;traded:number;
  score_bps:number|null;improvement_bps:number|null;
  expectancy_bps:number|null;uncertainty_bps:number|null;drawdown_bps:number|null;drawdown_penalty_bps:number|null;
  turnover_penalty_bps:number|null;baseline_bps:number|null;latest_ms:number|null;trial:string};
type Report={mode:string;order_authority:false;matched:boolean|null;at_ms:number;implementation:string;
  verdict:{reason:string;selected:Choice[];decisions:Choice[];max_slots:number;occupied:number;remaining:number;order_authority:false};
  sources:{symbol:string;reason:string|null;original:string;input:string;source:string}[];metrics:Record<string,Score>;
  alternatives:{symbol:string;version:string;reason:string}[]};
type Index={items:{id:string;symbols:string[];reason:string;at_ms:number}[];next?:string;order_authority:false};

function Decision({row:r,score:s}:{row:Choice;score:Score}){
  return <details>
    <summary><strong>{r.symbol} · {r.version}</strong>
      <span data-state={r.disposition}>{r.score_bps===null?words(r.reason):units(r.score_bps)} · {words(r.disposition)}</span></summary>
    <p>{r.side} · {r.venue} · {r.group} exposure · Data quality {r.quality} / 10,000</p>
    <p>{s.resolved} resolved observations over {s.sessions} sessions · {s.unknown} unknown · {s.purged} overlapping windows removed</p>
    <dl>{[['Average net',s.expectancy_bps],['Baseline net',s.baseline_bps],['Uncertainty',s.uncertainty_bps],
      ['Maximum drawdown',s.drawdown_bps],['Drawdown penalty',s.drawdown_penalty_bps],['Turnover penalty',s.turnover_penalty_bps],
      ['Net vs baseline',s.improvement_bps],['Research score',s.score_bps]]
      .map(([label,value])=><div key={label}><dt>{label}</dt><dd>{units(value as number|null)}</dd></div>)}</dl>
    {s.score_bps!=null&&<p>Average net {units(s.expectancy_bps)} − uncertainty {units(s.uncertainty_bps)}
      {' '}− drawdown cost {units(s.drawdown_penalty_bps)} − turnover cost {units(s.turnover_penalty_bps)}
      {' '}= {units(s.score_bps)}. {r.score_bps==null&&'Excluded from ranking.'}</p>}
    <p>Latest resolved horizon · {s.latest_ms?time(s.latest_ms):'None'}</p>
    <small>Opportunity {r.parent.slice(0,12)} · Trial {s.trial.slice(0,12)} · Evidence {r.evidence.slice(0,12)}</small>
  </details>;
}

type Explanation={mode:string;at_ms:number;order_authority:false;promotion_authority:false;digest:string;
  source_digest:string;claims:{id:string;text:string;citations:string[]}[]};

function Reasons({query,report}:{query:string;report:Report}){
  const [answer,set]=useState<Explanation|null>();
  useEffect(()=>{
    const controller=new AbortController();
    api.get<Explanation>('/markets/explanations?'+query,{signal:controller.signal}).then(e=>{
      const pins=new Set([report.implementation,...Object.keys(report.metrics),...report.sources.flatMap(s=>[s.input,s.source])]);
      if(e.mode!==report.mode||e.at_ms!==report.at_ms||e.order_authority!==false||e.promotion_authority!==false||
        !e.claims.length||!e.claims.every(c=>c.citations.length&&c.citations.every(pin=>pins.has(pin)&&/^[a-f0-9]{64}$/.test(pin))))throw Error();
      if(!controller.signal.aborted)set(e);
    }).catch(()=>{if(!controller.signal.aborted)set(null);});
    return ()=>controller.abort();
  },[query,report]);
  if(answer===null)return <p role="alert">Unable to verify the explanation.</p>;
  if(!answer)return <p>Checking citations…</p>;
  return <section className="ar-why" aria-label="Verified explanation">
    <p>Rebuilt from the ranking rules. Each reference identifies the evidence behind a statement.</p>
    {answer.claims.map(c=><article key={c.id}><p>{c.text}</p>
      <details><summary>Evidence · {words(c.id)} · {c.citations.length}</summary>
        {c.citations.map(pin=><code key={pin}>{pin}</code>)}
      </details>
    </article>)}
    <small>Ranking {answer.source_digest.slice(0,12)} · Explanation {answer.digest.slice(0,12)}</small>
  </section>;
}

function View({report:r,query}:{report:Report;query:string}){
  const v=r.verdict;
  const [expanded,toggle]=useState(false);
  return <section className="ct ar">
    <small>{r.mode==='SYNTHETIC'?'Illustrative inputs':'Paper decision replay'} · {time(r.at_ms)}</small>
    <div className="ml-example">
      <h3>{v.selected.length?'Shadow selection':v.reason==='NO_CANDIDATES'?'No candidate':'Abstain'}</h3>
      {v.selected.map(d=><p key={d.evidence}><strong>{d.venue} · {d.symbol} · {d.side}</strong>
        <br/>{d.version} · Score {units(d.score_bps)}</p>)}
      {!v.selected.length&&<p>{[...new Set(v.decisions.map(d=>words(d.reason==='QUALIFIED'?d.disposition:d.reason)))].join(' · ')||
        'No active signal at this cutoff.'}</p>}
      <small>Pool limit {v.max_slots} · Already occupied {v.occupied} · Remaining {v.remaining}</small>
    </div>
    {r.mode==='SYNTHETIC'&&<p>These invented returns illustrate the selection rules. They do not measure strategy performance.</p>}
    {r.matched===null&&<p role="alert">Rules changed. Displaying the original receipt only.</p>}
    {r.matched===true&&<button type="button" aria-expanded={expanded} onClick={()=>toggle(!expanded)}>
      {expanded?'Hide explanation':'Explain this decision'}</button>}
    {expanded&&<Reasons query={query} report={r}/>}
    <p>One R is the estimated loss at the stop after costs. The score subtracts uncertainty, drawdown and turnover
      penalties from average net R. The no-action score is zero.</p>
    <h4>Compared signals</h4>
    {v.decisions.map(d=><Decision key={d.evidence} row={d} score={r.metrics[d.evidence]}/>)}
    <details><summary>Other outcomes · {r.alternatives.length}</summary>
      {r.alternatives.map((x,i)=><p key={i+x.symbol+x.version}>{x.symbol} · {x.version} · {words(x.reason)}</p>)}
    </details>
    <details><summary>Inputs and limits</summary>
      {r.sources.map(s=><p key={s.input}>{s.symbol} · {words(s.original)} · {s.reason&&words(s.reason)+' · '}Input {s.input.slice(0,12)}</p>)}
      <p>At least 100 resolved pairs across 30 sessions, at most 10% unresolved, recent evidence and a score
        of at least 0.01R. One representative per half hour, then overlapping outcomes removed.</p>
      <p>Slots with positions or pending instructions stay reserved. The comparison allows one choice per currency
        or cash group. Quality reflects spread and freshness. No symbols are added to the approved watchlist.</p>
      <small>Implementation {r.implementation.slice(0,12)}</small>
    </details>
  </section>;
}

export function AgentRanking(){
  const [mode,change]=useState('CONCENTRATION');
  const [key,open]=useState('');
  const [pages,set]=useState<string[]>([]);
  const [refresh,bump]=useState(0);
  const listing=mode==='HISTORY'&&!key;
  const path=listing?'?page='+refresh+(pages.length?'&before='+pages.at(-1):''):
    key?'/'+key:'/example?case='+mode;
  const [reply,show]=useState<{path:string;page?:Index;report?:Report;warning?:boolean;error?:boolean}>();
  const data=reply?.path===path?reply:undefined;
  useEffect(()=>{
    const controller=new AbortController();
    const opts={signal:controller.signal};
    async function read(){
      try{
        if(listing){
          const [page,status]=await Promise.all([api.get<Index>(root+path,opts),api.get<{state:string}>(root+'/health',opts)]);
          if(page.order_authority!==false)throw Error();
          if(!controller.signal.aborted)show({path,page,warning:['OFF','CHECK_EVIDENCE'].includes(status.state)});
        }else{
          const report=await api.get<Report>(root+path,opts);
          if(report.order_authority!==false||report.verdict.order_authority!==false||
              report.mode!==(key?'SHADOW':'SYNTHETIC')||report.verdict.decisions.some(d=>!report.metrics[d.evidence]))throw Error();
          if(!controller.signal.aborted)show({path,report});
        }
      }catch{if(!controller.signal.aborted)show({path,error:true});}
    }
    void read();
    return ()=>controller.abort();
  },[listing,path,key]);
  return <>
    <h3>Evidence ranking</h3>
    <p>Compare paper signals in shadow. A selection cannot submit orders, replace a holding or change policy.</p>
    <div className="ml-tags">{Object.entries(choices).map(([id,title])=>
      <button type="button" key={id} aria-pressed={mode===id} onClick={()=>{change(id);open('');set([]);bump(n=>n+1);}}>
        {title}</button>)}</div>
    {key&&<button type="button" onClick={()=>open('')}>Back to rankings</button>}
    {!data?<p>Checking the evidence…</p>:data.error?<p role="alert">Unable to verify this selection.</p>:
      data.report?<View key={path} report={data.report} query={key?'key='+key:'case='+mode}/>:<>
        {data.warning&&<p role="alert">Ranking updates are unavailable. Check the local worker.</p>}
        {data.page?.items.length===0&&<p>No rankings yet. The shadow worker needs a new paper snapshot.</p>}
        {data.page?.items.map(r=><button type="button" key={r.id} className="ml-row" onClick={()=>open(r.id)}>
          <b>{r.symbols.join(' · ')}</b><span>{words(r.reason)}</span><small>{time(r.at_ms)}</small></button>)}
        {!!pages.length&&<button type="button" onClick={()=>set(pages.slice(0,-1))}>Newer rankings</button>}
        {data.page?.next&&<button type="button" onClick={()=>set([...pages,data.page!.next!])}>Older rankings</button>}
      </>}
  </>;
}
