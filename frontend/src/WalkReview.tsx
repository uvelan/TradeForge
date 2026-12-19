import {useEffect,useState} from 'react';
import {ChevronLeft,ChevronRight,RotateCw} from 'lucide-react';
import {api} from './api';
import './walkReview.css';

const root='/markets/walk';
const examples={PASS:'Consistent gains',STRESS:'Higher trading costs',DRIFT:'Shrinking advantage',
  REPEATED:'Repeated opportunity',LATE:'Late evidence',UNKNOWN:'Incomplete history'};
const checks={PASS:'PASSED',STRESS:'STRESS_FAILED',DRIFT:'DRIFT',REPEATED:'DUPLICATE_PARENT',
  LATE:'LATE_SOURCE',UNKNOWN:'UNRESOLVED_PAIRS'};
const messages:Record<string,string>={
  DUPLICATE_PARENT:'The same opportunity appears more than once. Count it once before comparing returns.',
  NOT_HISTORICAL:'An outcome was unavailable at the review cutoff or its timestamps were out of order.',
  INVALID_HORIZON:'A trade has no valid time window for its outcome.',
  LATE_SOURCE:'An input arrived after the decision. Using it would give the rule hindsight.',
  LEDGER_ERROR:'The paper ledger did not reconcile. Check the underlying records first.',
  POLICY_CHANGED:'The registered conditions changed. Keep the original rule and collect fresh evidence.',
  UNRESOLVED_PAIRS:'At least one outcome is unresolved. An unknown return cannot count as zero.',
  INSUFFICIENT_EVIDENCE:'The scored periods need at least 100 resolved pairs.',
  INSUFFICIENT_SESSIONS:'The scored periods need at least 30 sessions.',
  INSUFFICIENT_SHADOW:'At least 20 scored sessions must consist entirely of shadow observations.',
  INSUFFICIENT_WINDOWS:'Each period needs at least five sessions with usable evidence.',
  DRAWDOWN_LIMIT:'The peak-to-trough loss exceeded 10R under normal or higher costs.',
  WINDOW_UNSTABLE:'At least one test failed to beat both the baseline and waiting.',
  HOLDOUT_FAILED:'The final holdout failed to beat both the baseline and waiting.',
  STRESS_FAILED:'Extra trading costs removed the advantage over the baseline or waiting in at least one period.',
  NONPOSITIVE_LOWER:'The lower bound against the baseline is zero or negative.',
  NO_ACTION_LOWER:'The lower bound against waiting is zero or negative.',
  DRIFT:'The holdout advantage fell below half the pooled advantage across the three earlier tests.',
};
const statuses={PASS:'Passed checks',FAIL:'Failed checks',UNKNOWN:'Insufficient evidence'};
type Status=keyof typeof statuses;
type Value=number|null;
type Band={
  first_session:string|null;last_session:string|null;train_first_session?:string|null;train_last_session?:string|null;
  resolved:number;sessions:number;shadow_sessions:number;traded:number;expectancy_bps:Value;baseline_bps:Value;
  improvement_bps:Value;stress_bps:Value;stress_improvement_bps:Value;drawdown_bps:Value;
  baseline_drawdown_bps:Value;stress_drawdown_bps:Value;worst_day_bps:Value;tail_bps:Value;
  turnover_bps:Value;no_trade_bps:Value;concentration_bps:Value;
};
type Report={
  policy:string;order_authority:false;promotion_authority:false;verdict:Status;reason:string;reasons:string[];
  as_of_ms:number;trials:number;submitted:number;purged:number;embargoed:number;unknown:number;
  resolved:number;sessions:number;shadow_sessions:number;development:Band|null;windows:Band[];holdout:Band|null;
  overall:Band|null;drift:boolean|null;lower_bps:Value;no_action_lower_bps:Value;uncertainty_bps:Value;
};
type Result={mode:'SYNTHETIC'|'FORWARD';order_authority:false;promotion_authority:false;
  report:Report;digest:string;matched:true|null;registered_ms?:number;venue?:string};
type Row={id:string;symbol:string;venue:string;at_ms:number;verdict:Status};
type Index={order_authority:false;items:Row[];next:string|null;state:'WAITING'|'RECORDED'|'CHECK_EVIDENCE'|'OFF'};
const count=(v:number)=>Number.isSafeInteger(v)&&v>=0;
const value=(v:Value)=>v===null||Number.isSafeInteger(v);
const hash=(v:string)=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v);
const time=(ms:number)=>new Date(ms).toLocaleString('en-GB',{timeZone:'Asia/Kolkata'})+' IST';
const unit=(v:Value)=>v==null?'Unavailable':(v/10000).toFixed(4)+'R';
const percent=(v:Value)=>v==null?'Unavailable':(v/100).toFixed(2)+'%';
const session=(v:string|null|undefined)=>v?.split(':')[1];
const dates=(a?:string|null,b?:string|null)=>a&&b?session(a)+' to '+session(b):'No sessions';

function validBand(b:Band){
  return [b.sessions,b.resolved,b.traded,b.shadow_sessions].every(count)&&b.traded<=b.resolved&&
    b.sessions<=b.resolved&&b.shadow_sessions<=b.sessions&&
    [b.first_session,b.last_session].every(v=>b.sessions?typeof v==='string'&&/^(FX|NSE|BSE):\d{4}-\d\d-\d\d$/.test(v):v===null)&&
    [b.expectancy_bps,b.baseline_bps,b.improvement_bps,b.stress_bps,b.stress_improvement_bps,b.drawdown_bps,
      b.baseline_drawdown_bps,b.stress_drawdown_bps,b.tail_bps,b.worst_day_bps,b.no_trade_bps,b.concentration_bps,
      b.turnover_bps].every(v=>b.resolved?Number.isSafeInteger(v):v===null);
}

function valid(result:Result,saved:boolean){
  const r=result.report;
  if(result.mode!==(saved?'FORWARD':'SYNTHETIC')||result.order_authority!==false||
    result.promotion_authority!==false||!hash(result.digest)||!(result.matched===true||saved&&result.matched===null)||
    r.order_authority!==false||r.promotion_authority!==false||r.policy!=='M1_WALK_FORWARD_V1'||
    typeof r.verdict!=='string'||!Object.hasOwn(statuses,r.verdict)||!Array.isArray(r.reasons)||
    r.reasons.some(k=>typeof k!=='string'||!Object.hasOwn(messages,k))||
    r.reason!==(r.reasons[0]??'PASSED')||(r.verdict==='PASS')!==!r.reasons.length||
    ![r.as_of_ms,r.trials,r.submitted,r.purged,r.embargoed,r.unknown,r.resolved,r.sessions,r.shadow_sessions].every(count)||
    r.trials<1||r.trials>32||r.submitted>2048||!Array.isArray(r.windows)||
    ![r.lower_bps,r.no_action_lower_bps,r.uncertainty_bps].every(value)||
    !(r.drift===null||typeof r.drift==='boolean'))return false;
  if(r.overall===null)return r.verdict!=='PASS'&&r.development===null&&r.windows.length===0&&r.holdout===null;
  const periods=[r.development,...r.windows,r.holdout];
  if(r.windows.length!==3||!validBand(r.overall)||!periods.every(b=>b&&validBand(b))||
     periods.slice(1).some((b,i)=>b!.train_first_session!==periods[i]!.first_session||
       b!.train_last_session!==periods[i]!.last_session)||
     r.resolved!==r.overall.resolved||r.sessions!==r.overall.sessions||r.shadow_sessions!==r.overall.shadow_sessions)return false;
  return r.verdict!=='PASS'||(r.drift===false&&r.unknown===0&&r.resolved>=100&&r.sessions>=30&&r.shadow_sessions>=20&&
    (r.lower_bps??0)>0&&(r.no_action_lower_bps??0)>0&&periods.every(b=>b!.sessions>=5)&&
    periods.slice(1).every(b=>[b!.expectancy_bps,b!.improvement_bps,b!.stress_bps,b!.stress_improvement_bps]
      .every(n=>n!==null&&n>0))&&Math.max(r.overall.drawdown_bps!,r.overall.stress_drawdown_bps!)<=100000);
}

function facts(rows:[string,string|number][]){
  return <dl className="wr-values">{rows.map(([label,n])=><div key={label}><dt>{label}</dt><dd>{n}</dd></div>)}</dl>;
}

const names=['Development','Test 1','Test 2','Test 3','Holdout'];
function Periods({bands,initialStress}:{bands:Band[];initialStress:boolean}){
  const [active,select]=useState(4);
  const [stress,toggle]=useState(initialStress);
  const span=Math.max(1,...bands.flatMap(b=>[Math.abs(b.improvement_bps??0),Math.abs(b.stress_improvement_bps??0)]));
  const chosen=bands[active];
  const edge=(b:Band)=>stress?b.stress_improvement_bps:b.improvement_bps;
  const net=(b:Band)=>stress?b.stress_bps:b.expectancy_bps;
  return <section aria-label="Review periods">
    <div className="wr-top">
      <h4>Average advantage over baseline</h4>
      <div className="wr-switch" role="group" aria-label="Cost assumption">
        <button type="button" aria-pressed={!stress} onClick={()=>toggle(false)}>Normal costs</button>
        <button type="button" aria-pressed={stress} onClick={()=>toggle(true)}>Extra cost</button>
      </div>
    </div>
    <p>{stress?'Each simulated trade pays its declared cost one more time. The baseline stays unchanged.':
      'Each bar compares the same opportunities after costs. Above the line means the proposed rule did better.'}</p>
    <div className="wr-plot" role="group" aria-label="Inspect each period">
      {bands.map((b,i)=>{
        const n=edge(b);
        return <button key={names[i]} type="button" aria-label={'Inspect '+names[i]+', '+unit(n)}
          aria-pressed={active===i} onClick={()=>select(i)}>
          <span>{i?names[i]:'Prep'}</span>
          <span className="wr-track" aria-hidden="true">
            {n!==null&&n!==0&&<span className={n<0?'wr-negative':''} style={{
              height:Math.max(1,Math.abs(n)*46/span)+'%',bottom:n<0?'auto':'50%',top:n<0?'50%':'auto'}}/>}
          </span>
          <span className="wr-label">{n==null?'—':unit(n)}</span>
        </button>;
      })}
    </div>
    <div className="wr-inspect" aria-live="polite">
      <strong>{names[active]}</strong> <span>{dates(chosen.first_session,chosen.last_session)}</span>
      <p>{active===0?'Preparation only. These pairs are excluded from the combined score.':
        (active===4?'The holdout is set aside for the final check. ':'The fixed rule is tested on later sessions. ')+
        'The prior reference ran from '+dates(chosen.train_first_session,chosen.train_last_session)+'.'}</p>
      {facts([['Rule average',unit(net(chosen))],['Baseline average',unit(chosen.baseline_bps)],
        ['Difference',unit(edge(chosen))],['Drawdown',unit(stress?chosen.stress_drawdown_bps:chosen.drawdown_bps)]])}
      <small>{chosen.resolved} pairs across {chosen.sessions} sessions, including {chosen.shadow_sessions} shadow sessions.
        The proposed rule traded {chosen.traded} times.</small>
    </div>
  </section>;
}

function Review({data,sample}:{data:Result;sample:string}){
  const r=data.report;
  const o=r.overall;
  const archived=data.matched===null;
  return <>
    <section className="wr-result" data-state={archived?'ARCHIVED':r.verdict} aria-live="polite">
      <small>{data.mode==='SYNTHETIC'?'Synthetic example':'Recorded review'} · {time(r.as_of_ms)}</small>
      <h4>{archived?'Archived result only':r.verdict==='PASS'?'Passed the research checks':
        r.verdict==='FAIL'?'Keep the current rule':'Insufficient evidence'}</h4>
      {archived&&<p role="alert">This record could not be reproduced with the current rules. Original verdict · {statuses[r.verdict]}.</p>}
      {!archived&&r.verdict==='PASS'&&<p>The proposed rule beat the baseline and waiting under these test conditions. The active rule stays unchanged.</p>}
      {r.reasons.map(k=><p key={k}>{messages[k]}</p>)}
    </section>
    {data.mode==='SYNTHETIC'?<p>The example uses invented outcomes from 40 NSE sessions. A three-tick movement filter
      skips one of four opportunities per session, including some profitable ones.
      Extra cost adds {sample==='STRESS'?'0.12R':'0.01R'} per trade.</p>:
      <p>Registered {time(data.registered_ms!)}. This study compares the original rule with a tighter
        {data.venue==='FX'?' 20-tick':' 3-tick'} minimum move. It covers only opportunities the original paper
        rule reserved, taking the first 12 distinct half-hour periods with reservations per eligible session
        across 150 sessions. Unused slots stay empty. Both rules use a simulated five-minute horizon.
        The paper ledger confirms settlement separately.</p>}
    {o&&r.development&&r.holdout&&<Periods bands={[r.development,...r.windows,r.holdout]} initialStress={r.reasons.includes('STRESS_FAILED')}/>}
    <p>One R is the estimated loss at the stop after costs. A difference of 0.10R means one tenth of that risk per opportunity.</p>
    {o&&<>
      <h4>Combined tests and holdout</h4>
      <p>{r.resolved} resolved pairs across {r.sessions} sessions, including {r.shadow_sessions} shadow sessions.</p>
      {facts([['Mean advantage',unit(o.improvement_bps)],['Lower vs baseline',unit(r.lower_bps)],
        ['Lower vs waiting',unit(r.no_action_lower_bps)],['Drawdown',unit(o.drawdown_bps)]])}
      <details><summary>Risk and trading activity</summary>
        {facts([['Average net',unit(o.expectancy_bps)],['Baseline average',unit(o.baseline_bps)],
          ['Baseline drawdown',unit(o.baseline_drawdown_bps)],['Extra-cost drawdown',unit(o.stress_drawdown_bps)],
          ['Worst session',unit(o.worst_day_bps)],['Worst 5% average',unit(o.tail_bps)],
          ['Traded pairs',percent(o.turnover_bps)],['Skipped pairs',percent(o.no_trade_bps)],
          ['Largest session share',percent(o.concentration_bps)]])}
        <p>Drawdown measures the largest drop from a previous peak in cumulative R. The largest session share
          tells you how many pairs came from a single session.</p>
      </details>
    </>}
    <details><summary>How the review works</summary>
      <p>Five consecutive groups keep sessions intact. Preparation supplies the first reference.
        Three later tests and one reserved holdout evaluate the same fixed rule against the original baseline and waiting.</p>
      <p>Each group needs five sessions. The four scored groups together need 100 resolved pairs,
        30 sessions and 20 fully observed shadow sessions. Any unresolved pair blocks a pass.</p>
      <p>Both lower bounds must be positive. The 95% check resamples whole sessions 8,192 times and adjusts for
        {' '}{r.trials} trials and two comparisons. Each scored period also needs positive results against both
        comparisons with normal and extra costs.</p>
      <p>Drawdown must stay within 10R under both cost assumptions. Drift blocks a pass if the holdout advantage
        falls below half the positive average advantage in the three tests pooled together.</p>
    </details>
    <details><summary>Evidence and timing</summary>
      <p>{r.submitted} submitted observations. {o?
        <>{r.purged} overlapped an earlier outcome. {r.embargoed} fell within the waiting period.
          {' '}{r.unknown} unresolved.</>:'No period measurements were computed.'}</p>
      <p>The next observation must follow the prior outcome by more than one minute and arrive after its publication.
        An input received after the decision cannot justify that decision.</p>
      <small>Review digest</small><code>{data.digest}</code>
    </details>
  </>;
}

type Example=keyof typeof examples;

function pageOK(page:Index){
  return page.order_authority===false&&['WAITING','RECORDED','OFF','CHECK_EVIDENCE'].includes(page.state)&&
    (page.next===null||hash(page.next))&&Array.isArray(page.items)&&page.items.length<=100&&
    page.items.every(item=>hash(item.id)&&count(item.at_ms)&&typeof item.symbol==='string'&&
      /^[A-Z0-9][A-Z0-9&.-]{0,19}$/.test(item.symbol)&&['FX','BSE','NSE'].includes(item.venue)&&
      Object.hasOwn(statuses,item.verdict));
}

function RecordView({sample,selected,pages,page,open}:{sample?:Example;selected?:Row;pages:string[];
  page:(cursors:string[])=>void;open:(row:Row)=>void}){
  const [reply,set]=useState<{data?:Result;index?:Index;failed?:boolean}>();
  const listing=!sample&&!selected;
  const path=listing?(pages.length?'?before='+pages.at(-1):''):selected?'/'+selected.id:'/example?case='+sample;
  useEffect(()=>{
    const controller=new AbortController();
    const opts={signal:controller.signal};
    async function read(){
      try{
        if(listing){
          const index=await api.get<Index>(root+path,opts);
          if(!pageOK(index)||index.next&&pages.includes(index.next))throw Error();
          if(!controller.signal.aborted)set({index});
        }else{
          const data=await api.get<Result>(root+path,opts);
          if(!valid(data,!!selected)||selected&&(selected.verdict!==data.report.verdict||selected.id!==data.digest||
            data.venue!==selected.venue||!count(data.registered_ms!)||data.registered_ms!>data.report.as_of_ms)||
            sample&&checks[sample]!==data.report.reason)throw Error();
          if(!controller.signal.aborted)set({data});
        }
      }catch{if(!controller.signal.aborted)set({failed:true});}
    }
    void read();
    return ()=>controller.abort();
  },[path,listing,selected,pages]);

  if(!reply)return <p role="status">Checking review evidence…</p>;
  if(reply.failed)return <p role="alert">Could not verify this review. Refresh and check the local service.</p>;
  if(reply.data)return <Review data={reply.data} sample={sample??''}/>;
  const index=reply.index!;
  return <>
    {index.state==='OFF'&&<p role="alert">Updates are off. Saved reviews remain available.</p>}
    {index.state==='CHECK_EVIDENCE'&&<p role="alert">Updates paused. Check the local evidence before relying on new results.</p>}
    {index.state==='WAITING'&&<p role="status">Waiting for a completed review.</p>}
    {!index.items.length&&<p>No saved reviews on this page. Explore a worked example while the system collects shadow observations.</p>}
    {index.items.map(row=><button type="button" className="ml-row" key={row.id} onClick={()=>open(row)}>
      <b>{row.venue} · {row.symbol}</b><span>{statuses[row.verdict]}</span><small>{time(row.at_ms)}</small>
    </button>)}
    <div className="ml-tags">
      {!!pages.length&&<button type="button" onClick={()=>page(pages.slice(0,-1))}><ChevronLeft size={14}/>Newer reviews</button>}
      {index.next&&<button type="button" onClick={()=>page([...pages,index.next!])}>Older reviews<ChevronRight size={14}/></button>}
    </div>
  </>;
}

export function WalkReview(){
  const [sample,choose]=useState<Example>('PASS');
  const [history,browse]=useState(false);
  const [selected,open]=useState<Row>();
  const [pages,page]=useState<string[]>([]);
  const [reload,bump]=useState(0);
  function switchView(saved:boolean){
    browse(saved);open(undefined);page([]);
  }
  return <section className="wr" aria-label="Walk-forward review">
    <h3>Walk-forward review</h3>
    <p>Test a fixed rule on later sessions. This review cannot place orders or activate a strategy.</p>
    <div className="wr-top">
      <div className="wr-switch" role="group" aria-label="Review source">
        <button type="button" aria-pressed={!history} onClick={()=>switchView(false)}>Worked examples</button>
        <button type="button" aria-pressed={history} onClick={()=>switchView(true)}>Saved reviews</button>
      </div>
      {!history&&<select aria-label="Walk-forward example" value={sample} onChange={e=>choose(e.target.value as Example)}>
        {Object.entries(examples).map(([id,title])=><option key={id} value={id}>{title}</option>)}
      </select>}
      {history&&selected&&<button type="button" onClick={()=>open(undefined)}><ChevronLeft size={14}/>Back to reviews</button>}
      <button type="button" aria-label="Refresh review" title="Refresh review" onClick={()=>bump(n=>n+1)}><RotateCw size={15}/></button>
    </div>
    {selected&&<h4>{selected.venue} · {selected.symbol}</h4>}
    <RecordView key={JSON.stringify([history,sample,selected?.id,pages,reload])}
      sample={history?undefined:sample} selected={selected} pages={pages} page={page} open={open}/>
  </section>;
}
