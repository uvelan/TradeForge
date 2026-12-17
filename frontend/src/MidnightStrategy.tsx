import {BrokerHeartbeat} from './BrokerHeartbeat';
import {MidnightBatch} from './MidnightBatch';
import {Input, SelectControl} from './FormControls';
import {useEffect,useRef,useState} from 'react';
import {api} from './api';
import {Badge,Notice} from './components';
import type {AnyDefinition,MidnightDefinition,RecordVersion} from './strategyTypes';
import type {Plan,StrategyPlanEvidence,StrategyPlanReference} from './types';
import {MidnightCalendarEvidence,type CalendarEvidence} from './MidnightCalendarEvidence';

type Variant=MidnightDefinition['variant'];
export type StrategyCase={
  id:string;branch:string;arm:number;decision?:number;inspect_at?:number;strategy_replay?:string;
  external_levels?:{source:string;price:number|null;status:string;known:number;boundary:number|null}[];
  checkpoints?:{at:number;calendar:string;stale:boolean;wide:boolean;quote:{age_ms:number;spread:number}|null}[];
  earliest_confirmation?:number;
  breach?:{at:number;price:number;close:number;points:number;closed_beyond:boolean};
  first_blocker?:string|null; events:{at:number;state:string;reason?:string}[];
  gates?:Record<string,string>;steps?:Record<string,string>;context:Record<string,number>;
  scan_quote?:{spread:number;age_ms:number};bias_bars?:{c:number;t:number}[];
  hypothesis?:{level?:string;price?:number;stand_aside:string;bias?:string};
  sweep?:{extreme:number;reclaimed:boolean;at?:number};reaction?:Gap&{at?:number;expires?:number};entry_gap?:Gap;
  mss?:{at:number;broken:number};volume?:{value:number;median:number|null};
  impulse?:{passed:boolean;body:number;median_body:number};plan?:{
    entry:number;stop:number;target?:number;risk:number;planned_R?:number;target_source?:string;
    size?:{units:number;risk_usd:number};
  };calendar_evidence?:CalendarEvidence;
};
type Gap={lo:number;hi:number;known:number};
type Session={run_id:string;symbol:string;day:string;variant:Variant;version:number};
type SessionSummary={m15_contexts?:{at:number;side:string;gate:string;expires:number}[];feed:string;complete:boolean;first_missing:number|null;bars_3m:number;bars_15m:number;quotes:number;previous_fx_day?:{h:number;l:number}|null};
type Run=Session&{cases:StrategyCase[];summary:SessionSummary;authority:string;input_kind:string;recorded_input_kind?:string;
  effective_configuration:{commission_usd_per_unit:number;slippage_points:number;latency_ms:number}};

type DecisionFrame={cutoff:number;feed:string;coverage:{first_missing:number|null};cases:StrategyCase[];calendar_status:CalendarEvidence};
const variants={strict:'Owner strict',baseline:'Chart baseline',sequential:'Sequential v2',external:'External v3',context:'Context First v4'};
const scale=(n:number)=> (n/100000).toFixed(5);
const clock=(t:number,zone:string)=>new Intl.DateTimeFormat('en-GB',{timeZone:zone,hour:'2-digit',minute:'2-digit',second:'2-digit'}).format(t*1000);
function inspectionTime(c:StrategyCase){
  const blocker=c.first_blocker&&c.events.find(e=>e.reason===c.first_blocker);
  return c.inspect_at??c.decision??(blocker?blocker.at:c.arm);
}
export function inputLabel(kind:string|undefined){
  if(kind==='fixture')return 'Synthetic fixture';
  if(kind==='historical')return 'Historical quotes';
  return 'Unrecognized input manifest';
}
function sessionTimes(at:number){
  return clock(at,'America/New_York')+' NY · '+clock(at,'Asia/Kolkata')+' IST';
}
function MidnightDiagnostics({summary,cases}:{summary:SessionSummary;cases:StrategyCase[]}){
  const prior=summary.previous_fx_day;
  const counts=new Map<string,number>();
  for(const c of cases){
    if(c.first_blocker) counts.set(c.first_blocker,(counts.get(c.first_blocker)??0)+1);
  }
  const armed=cases.filter(c=>c.events.some(e=>e.state==='armed')).length;
  const qualified=cases.filter(c=>c.events.some(e=>e.state==='qualified')).length;
  return <>
    {prior!==undefined&&<p>{prior ? 'Prior NY day high '+scale(prior.h)+' · Low '+scale(prior.l) : 'Prior NY day levels unavailable · Incomplete quote history'}</p>}
    {summary.m15_contexts&&<details><summary>M15 context · {summary.m15_contexts.filter(c=>c.gate==='PASS').length} of {summary.m15_contexts.length} passed news and spread checks</summary>
      <ul>{summary.m15_contexts.map(c=><li key={c.at+c.side}>{sessionTimes(c.at)} · {c.side.toUpperCase()} · {fmt(c.gate)}</li>)}</ul>
    </details>}
    {cases.length>0&&<p>{cases.length} candidates · {armed} armed · {qualified} qualified</p>}
    {counts.size>0&&<details><summary>Why setups stopped</summary>
      <ul>{[...counts].sort((a,b)=>b[1]-a[1]).map(([reason,count])=><li key={reason}>{fmt(reason)} · {count}</li>)}</ul>
    </details>}
  </>;
}

function SessionCoverage({run}:{run:Run}){
  const {summary, effective_configuration:costs}=run;
  const state=summary.quotes===0?'No quotes available':summary.complete?'Complete coverage':'Partial coverage';
  return <section className="strategy-coverage" aria-label="Completed session coverage">
    <h3>{state}</h3>
    {run.cases.length===0&&<p>{summary.complete?'No qualifying setup in this session.':summary.quotes===0?'The evaluator had no quotes to inspect.':'The evaluator stopped at the first missing M3 bar. No setup was observed before that gap.'}</p>}
    <dl>
      <div><dt>Source</dt><dd>{summary.feed}</dd></div>
      <div><dt>M3 bars</dt><dd>{summary.bars_3m}</dd></div>
      <div><dt>M15 bars</dt><dd>{summary.bars_15m}</dd></div>
      <div><dt>Session quotes</dt><dd>{summary.quotes.toLocaleString('en-US')}</dd></div>
      {summary.first_missing!=null&&<div><dt>First missing M3 bar</dt><dd>{sessionTimes(summary.first_missing)}</dd></div>}
    </dl>
    <MidnightDiagnostics summary={summary} cases={run.cases}/>
    <p>Modeled costs · Bid/ask spread · {costs.commission_usd_per_unit} USD commission per unit · {costs.slippage_points} points extra slippage · {costs.latency_ms} ms activation</p>
  </section>;
}
const gap=(g:Gap)=>scale(g.lo)+' – '+scale(g.hi);
const fmt=(s:string)=>s.replaceAll('_',' ');
const draftPath=(ref:StrategyPlanReference)=>'/midnight-strategy-plan/draft?'+new URLSearchParams({run_id:ref.run_id,case_id:ref.case_id,at:String(ref.at)});
type Draft={plan:Plan;strategy_evidence:StrategyPlanEvidence};

export function StrategyPlanSource({evidence,operator,verifiedKind}:{evidence:StrategyPlanEvidence;operator?:Plan;verifiedKind?:string}){
  return <section className="strategy-origin" aria-label="Strategy plan evidence">
    <h3>Original strategy levels</h3><p>{inputLabel(verifiedKind??evidence.input_kind)} · {variants[evidence.variant]} · v{evidence.version} · {evidence.case_id}</p>
    <p>Entry {scale(evidence.entry)} · Stop {scale(evidence.stop)} · Target {scale(evidence.target)} · {evidence.planned_R.toFixed(3)}R</p>
    {evidence.thesis&&<><p><strong>Structural invalidation</strong> · {evidence.thesis.invalidation}</p><p><strong>Management</strong> · {evidence.thesis.management}</p></>}
    {(verifiedKind&&verifiedKind!==evidence.input_kind||evidence.recorded_input_kind&&evidence.recorded_input_kind!==evidence.input_kind)&&
      <p>Originally recorded as {inputLabel(evidence.recorded_input_kind??evidence.input_kind)}.</p>}
    {operator&&<p>Saved operator levels · Entry {operator.entry} · Stop {operator.stop} · Target {operator.target}</p>}
    <a href={evidence.replay}>Reopen strategy decision candle</a>
  </section>;
}

export function StrategyDraftSource({reference}:{reference:StrategyPlanReference}){
  const [evidence,setEvidence]=useState<StrategyPlanEvidence>();
  const [error,setError]=useState('');
  const path=draftPath(reference);
  useEffect(()=>{let live=true;setEvidence(undefined);setError('');
    api.get<Draft>(path).then(x=>{if(live)setEvidence(x.strategy_evidence);}).catch(e=>{if(live)setError(e.message);});
    return()=>{live=false;};
  },[path]);
  return evidence?<StrategyPlanSource evidence={evidence}/>:<p role="status">{error||'Loading original strategy levels…'}</p>;
}

export function MidnightStrategyEditor({definition,record,busy,onChange,onSave}:{
  definition:MidnightDefinition;record?:RecordVersion<AnyDefinition>;busy:boolean;
  onChange:(d:MidnightDefinition)=>void;onSave:()=>void;
}){
  function change(settings:Partial<Pick<MidnightDefinition,'variant'|'calendar_mode'>>){
    const {effective_configuration:_,input_pin:__,...source}=definition;
    onChange({...source,...settings});
  }
  return <section className="card strategy-block" aria-label="Midnight FVG strategy editor">
    <div className="strategy-heading"><h2>Midnight FVG</h2><Badge tone="neutral">Research strategy</Badge></div>
    <fieldset className="strategy-edit-fields" disabled={busy||record?.status==='ARCHIVED'}>
      <div className="strategy-fields"><label>Strategy name<Input maxLength={100} value={definition.name} onChange={e=>onChange({...definition,name:e.target.value})}/></label>
        <label>Workflow<SelectControl value={definition.variant} onChange={e=>change({variant:e.target.value as Variant})}>
          <option value="strict">Owner strict · structural target</option><option value="sequential">Sequential v2 · sweep, M15, M3</option><option value="external">External v3 · D1 and H4 targets</option><option value="context">Context First v4 · M15, sweep, M3</option><option value="baseline">Chart baseline · fixed 2R</option>
        </SelectControl></label>
        <label>Calendar input<SelectControl value={definition.calendar_mode} onChange={e=>change({calendar_mode:e.target.value as MidnightDefinition['calendar_mode']})}>
          <option value="archived">Archived calendar</option><option value="absent">Absent-calendar control</option>
        </SelectControl></label></div>
      <p>New York midnight anchor · 02:00–05:00 NY · H1 bias · M15 context · M3 trigger</p>
      {(definition.variant==='sequential'||definition.variant==='external')&&<p>A liquidity sweep must be followed by a full M15 gap rejection and then an M3 structure break on a later candle.</p>}
      {definition.variant==='context'&&<p>First confirm an M15 gap rejection. Allow one sweep in the next 15 minutes, then require a later M3 structure break.</p>}
      <p>{(definition.variant==='external'||definition.variant==='context')?'Target the nearest untouched prior-day or H4 extreme beyond the midnight range. Reject a missing target or reward below 1.5R.':definition.variant!=='baseline'?'Structural stop and nearest eligible opposing target.':'Frozen structural stop and fixed 2R target.'}</p>
      {definition.effective_configuration&&<details><summary>Frozen settings and input identity</summary>
        <pre>{JSON.stringify({method:definition.method,configuration:definition.effective_configuration,inputs:definition.input_pin},null,2)}</pre></details>}
      <div className="strategy-actions"><button className="btn btn-primary" type="button" onClick={onSave}>{record?'Save revision':'Save strategy'}</button>
        {record&&<span>Saved v{record.version} · {variants[(record.definition as MidnightDefinition).variant]}</span>}</div>
    </fieldset>
  </section>;
}

export function MidnightStrategyChecks({decision:c}:{decision:StrategyCase}){
  const gate=c.gates??{},steps=c.steps??{};
  const first=c.first_blocker??c.events.find(e=>e.reason&&e.state!=='closed')?.reason;
  const list=[
    ['Calendar',gate.calendar],
    ...(c.checkpoints ? c.checkpoints.map(check=>[
      'Quote at '+clock(check.at,'America/New_York')+' NY',
      [check.stale?'STALE':'',check.wide?'WIDE':''].filter(Boolean).join(' + ')||'PASS',
      (check.quote?check.quote.spread+' points · '+check.quote.age_ms+' ms old':'Missing quote')+' · Calendar '+fmt(check.calendar)
    ]) : [['Fresh spread',gate.spread,c.scan_quote&&c.scan_quote.spread+' points · '+c.scan_quote.age_ms+' ms old']]),
    ['Session references',steps.context,Object.entries(c.context).map(([k,v])=>fmt(k)+' '+scale(v)).join(' · ')],
    ['Completed H1 bias',gate.bias,c.bias_bars?.map(b=>scale(b.c)).join(' → ')],
    ['Pre-trigger hypothesis',steps.hypothesis,c.hypothesis&&[c.hypothesis.bias,c.hypothesis.level,c.hypothesis.price!=null?scale(c.hypothesis.price):null].filter(Boolean).join(' · ')],
    ...(c.reaction?.expires&&c.reaction.at?[['M15 context before sweep',gate.reaction,gap(c.reaction)+' · '+sessionTimes(c.reaction.at)+' · Valid for 15 minutes']]:[]),
    ['Sweep and reclaim',gate.sweep,c.sweep&&[scale(c.sweep.extreme),c.sweep.reclaimed?'reclaimed':'not reclaimed',c.sweep.at&&sessionTimes(c.sweep.at)].filter(Boolean).join(' · ')],
    ...(c.earliest_confirmation?[['Earliest M3 confirmation',sessionTimes(c.earliest_confirmation),'Must precede 05:00 NY']]:[]),
    ...(c.breach?[['Sweep invalidation',c.breach.closed_beyond?'Closed beyond extreme':'Wick only',
      sessionTimes(c.breach.at)+' · '+c.breach.points+' points beyond · Bid '+scale(c.breach.price)+' · Close '+scale(c.breach.close)]]:[]),
    ...(!c.reaction?.expires?[['Directional M15 reaction',gate.reaction,c.reaction&&(gap(c.reaction)+(c.reaction.at?' · '+sessionTimes(c.reaction.at):''))]]:[]),
    ['M3 structure break',steps.mss,c.mss&&('Broke '+scale(c.mss.broken)+' · '+sessionTimes(c.mss.at))],
    ['Tick volume',gate.volume??steps.volume,c.volume&&c.volume.value+' ticks · median '+(c.volume.median??'unavailable')],
    ['Displacement',gate.displacement??steps.displacement,c.impulse&&c.impulse.body+' points · median '+c.impulse.median_body],
    ['Distinct M3 gap',steps.entry_gap,c.entry_gap&&gap(c.entry_gap)],
    ...(gate.invalidation?[['Sweep boundary',gate.invalidation]]:[]),
    ['Proposed limit',gate.plan??steps.plan,c.plan&&scale(c.plan.entry)],
    ['Thesis invalidation',undefined,c.hypothesis?.stand_aside],
    ['Protective stop',undefined,c.plan&&scale(c.plan.stop)],
    ...(c.external_levels??[]).map(level=>[fmt(level.source).toUpperCase(),fmt(level.status),[
      level.price===null?'No verified price':scale(level.price), 'Closed '+sessionTimes(level.known),
      level.boundary===null?'Incomplete coverage':'Range edge '+scale(level.boundary)
    ].join(' · ')]),
    ['Target',undefined,c.plan?.target!=null&&scale(c.plan.target)+' · '+fmt(c.plan.target_source??'fixed 2R')],
    ['Reward / risk',undefined,c.plan?.planned_R!=null&&c.plan.planned_R.toFixed(4)+'R'],
    ['Sizing',steps.size,c.plan?.size&&c.plan.size.units+' units · USD '+c.plan.size.risk_usd],
    ['Management',steps.management],['Execution',c.events.at(-1)?.state]
  ];
  return <section aria-label="Strategy decision checks"><h3>{first?'First blocker · '+first:'Decision · '+(c.events.at(-1)?.state??'pending')}</h3>
    <div className="table-scroll"><table><thead><tr><th>Check</th><th>Rule result</th><th>Cutoff evidence</th></tr></thead>
      <tbody>{list.map(([label,status,detail])=><tr key={String(label)}><th scope="row">{label}</th><td>{status??'—'}</td><td>{detail||'—'}</td></tr>)}</tbody>
    </table></div></section>;
}

function Decision({path,run,candidate,onPlan}:{path:string;run:Run;candidate:StrategyCase;onPlan?:(p:Plan)=>void}){
  const at=inspectionTime(candidate);
  const [frame,setFrame]=useState<DecisionFrame>(),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  useEffect(()=>{let live=true;
    api.get<DecisionFrame>(path+'/'+run.run_id+'/replay?at='+at+'&case='+candidate.id)
      .then(f=>{if(live)setFrame(f);}).catch(e=>{if(live)setError(e.message);});
    return()=>{live=false;};
  },[path,run.run_id,at,candidate.id]);
  const c=frame?.cases.find(x=>x.id===candidate.id);
  const replay=candidate.strategy_replay?new URL(candidate.strategy_replay,location.origin):undefined;
  replay?.searchParams.set('at',String(at));
  async function draft(){
    if(!onPlan)return;setBusy(true);setError('');
    try{onPlan((await api.get<Draft>(draftPath({run_id:run.run_id,case_id:candidate.id,at}))).plan);}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  return <section className="strategy-block" aria-label="Inspected strategy decision">
    <div className="strategy-heading"><h3>{candidate.branch.toUpperCase()} · {clock(at,'America/New_York')} NY · {clock(at,'Asia/Kolkata')} IST</h3>
      {replay&&<a href={replay.pathname+replay.search}>Open decision candle in Market Terminal</a>}</div>
    {error&&<Notice tone="red">{error}</Notice>}
    {c&&frame?<><p>{frame.feed} · {frame.coverage.first_missing==null?'Continuous coverage to cutoff':'Missing coverage at '+sessionTimes(frame.coverage.first_missing)} · bid/ask spread · 1 ms activation · zero modeled commission and extra slippage</p>
      {run.variant!=='baseline'&&<MidnightCalendarEvidence status={c.calendar_evidence??frame.calendar_status} label="Decision calendar"/>}
      <MidnightStrategyChecks decision={c}/>
      {onPlan&&c.decision===at&&c.events.some(e=>e.state==='qualified')&&<button className="btn btn-primary" disabled={busy} onClick={()=>void draft()}>Create Trade Plan</button>}
      <details><summary>Run and case identity</summary><p>Strategy v{run.version} · {run.authority}</p><code>{run.run_id}</code><p>Case {c.id} · cutoff {at}</p></details>
    </>:!error&&<p role="status">Loading decision candle…</p>}
  </section>;
}

type LiveObservation={
  mode:'live';day:string;symbol:string;version:number;variant:Variant;phase:'before_session'|'in_session'|'session_closed';
  quote:{as_of:string;bid:number;ask:number};observed_at:string;cutoff:number;feed:string;
  summary:SessionSummary&{calendar:string;calendar_at_cutoff?:CalendarEvidence};cases:StrategyCase[];
};
const livePhases={before_session:'Before the 02:00 NY entry window',in_session:'Entry window open',session_closed:'Entry window closed at 05:00 NY'};

function nyToday(){
  return new Intl.DateTimeFormat('en-CA',{timeZone:'America/New_York',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
}

function LiveMidnight({strategyId,version,symbol}:{strategyId:string;version:number;symbol:string}){
  const [result,setResult]=useState<LiveObservation>(),[error,setError]=useState('');
  useEffect(()=>{
    let active=true,timer:ReturnType<typeof setTimeout>;
    async function refresh(){
      try{
        const query=new URLSearchParams({version:String(version),symbol});
        const next=await api.get<LiveObservation>('/strategies/v1/'+strategyId+'/midnight-live?'+query);
        if(active){setResult(next);setError('');}
      }catch(e){if(active){setResult(undefined);setError((e as Error).message);}}
      if(active)timer=setTimeout(refresh,3000);
    }
    void refresh();
    return ()=>{active=false;clearTimeout(timer);};
  },[strategyId,version,symbol]);
  return <section aria-label="Live Midnight monitor">
    <h3>Live MT5 · {symbol}</h3>
    <BrokerHeartbeat key={symbol} symbol={symbol}/>
    {error?<Notice tone="red">{error} · Retrying</Notice>:!result?<p role="status">Waiting for MT5…</p>:<>
      <p>{result.feed} · {result.day} · {variants[result.variant]} · v{result.version}</p>
      <p>Bid {result.quote.bid.toFixed(5)} · Ask {result.quote.ask.toFixed(5)} · Tick <time dateTime={result.quote.as_of}>{new Date(result.quote.as_of).toISOString().slice(11,23)} UTC</time></p>
      <p>{livePhases[result.phase]} · Evaluated through {sessionTimes(result.cutoff)}</p>
      <p>{result.summary.bars_3m} completed M3 bars · {result.summary.quotes.toLocaleString('en-US')} session quotes</p>
      <MidnightDiagnostics summary={result.summary} cases={result.cases}/>
      {result.summary.first_missing!=null&&<p>First missing M3 bar · {sessionTimes(result.summary.first_missing)}</p>}
      {result.variant!=='baseline'&&<p>Calendar at session open · {result.summary.calendar}</p>}
      {result.summary.calendar_at_cutoff&&<MidnightCalendarEvidence status={result.summary.calendar_at_cutoff} label="Calendar at evaluation cutoff"/>}
      {result.cases.map(c=><details key={c.id}><summary>{c.branch.toUpperCase()} · {sessionTimes(c.arm)} · {c.first_blocker??c.events.at(-1)?.state}</summary>
        <MidnightStrategyChecks decision={c}/></details>)}
    </>}
  </section>;
}

export function MidnightStrategyEvaluation({record,onPlan}:{record:RecordVersion<MidnightDefinition>;onPlan?:(p:Plan)=>void}){
  const path='/strategies/v1/'+record.strategy_id+'/midnight-runs';
  const [pair,setPair]=useState('GBPUSD'),[day,setDay]=useState('2026-06-12');
  const [run,setRun]=useState<Run>(),[selected,select]=useState('');
  const [live,setLive]=useState(false);
  function startLive(){
    ++request.current;setBusy(false);setRun(undefined);select('');setError('');setDay(nyToday());setLive(true);
  }
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const [cursors,setCursors]=useState<string[]>([]),[revision,refresh]=useState(0);
  const [history,setHistory]=useState<{key:string;items:Session[];next_cursor?:string|null;error?:string}>();
  const query=new URLSearchParams({version:String(record.version),paged:'true',limit:'50'});
  const cursor=cursors.at(-1);
  if(cursor)query.set('cursor',cursor);
  const historyUrl=path+'?'+query;
  const key=historyUrl+'#'+revision;
  const page=history?.key===key?history:undefined;
  const request=useRef(0);
  useEffect(()=>()=>{request.current++;},[path,record.version]);
  useEffect(()=>{
    let current=true;
    api.get<{items:Session[];next_cursor:string|null}>(historyUrl)
      .then(result=>{if(current)setHistory({key,...result});})
      .catch(e=>{if(current)setHistory({key,items:[],error:e.message});});
    return()=>{current=false;};
  },[historyUrl,key]);
  function changePage(next:string[]){
    setLive(false);setCursors(next);setRun(undefined);select('');setError('');
  }
  async function evaluate(id?:string){
    if(!id&&day===nyToday()){startLive();return;}
    setLive(false);
    const attempt=++request.current;
    setBusy(true);setError('');setRun(undefined);select('');
    try{
      const result=id?await api.get<Run>(path+'/'+id):await api.post<Run>(path,{version:record.version,symbol:pair,day});
      if(attempt!==request.current)return;
      if(id){setPair(result.symbol);setDay(result.day);}
      else{setCursors([]);refresh(n=>n+1);}
      setRun(result);
    }catch(e){if(attempt===request.current)setError((e as Error).message);}
    finally{if(attempt===request.current)setBusy(false);}
  }
  const c=run?.cases.find(x=>x.id===selected);
  return <section className="card strategy-block" aria-label="Midnight strategy evaluation">
    <div className="strategy-heading"><h2>Evaluate saved strategy</h2><span>v{record.version} · {variants[record.definition.variant]}</span></div>
    <div className="strategy-fields"><label>Run instrument<SelectControl value={pair} onChange={e=>setPair(e.target.value)}><option>GBPUSD</option><option>AUDUSD</option></SelectControl></label>
      <label>New York session<Input type="date" min="2025-12-01" max={nyToday()} value={live?nyToday():day} onChange={e=>{setLive(false);setDay(e.target.value);}}/></label>
      <button className="btn btn-primary" disabled={busy||!day||live} onClick={()=>void evaluate()}>Run saved strategy</button>
      <button className="btn" onClick={()=>live?setLive(false):startLive()}>{live?'Stop live MT5':'Start live MT5'}</button></div>
    {!live&&<MidnightBatch key={path+record.version} strategy={record.strategy_id} version={record.version} initial={day} open={id=>{refresh(n=>n+1);void evaluate(id)}}/>}
    {live&&<LiveMidnight key={pair} strategyId={record.strategy_id} version={record.version} symbol={pair}/>}
    {error&&<Notice tone="red">{error}</Notice>}{busy&&<p role="status">Loading strategy run…</p>}
    <section aria-label="Saved run history">
      {!page&&<p role="status">Loading saved runs…</p>}
      {page?.error&&<><Notice tone="red">{page.error}</Notice><button className="btn" onClick={()=>refresh(n=>n+1)}>Retry saved runs</button></>}
      {page&&!page.error&&(page.items.length>0?<label>Saved runs<SelectControl value={run?.run_id??''} disabled={busy} onChange={e=>{if(e.target.value)void evaluate(e.target.value);}}>
        <option value="">Choose a run</option>
        {run&&!page.items.some(r=>r.run_id===run.run_id)&&<option value={run.run_id}>{run.day} · {run.symbol} · current run</option>}
        {page.items.map(r=><option value={r.run_id} key={r.run_id}>{r.day} · {r.symbol} · {r.run_id.slice(0,12)}</option>)}
      </SelectControl></label>:<p>No saved runs for this version.</p>)}
      {(cursors.length>0||Boolean(page?.items.length))&&<nav aria-label="Saved run pages" className="strategy-actions">
        <button className="btn" disabled={busy||cursors.length===0} onClick={()=>changePage(cursors.slice(0,-1))}>Newer runs</button>
        <span role="status">Page {cursors.length+1}{page&&!page.error&&!page.next_cursor?' · End of saved runs':''}</span>
        <button className="btn" disabled={busy||!page?.next_cursor} onClick={()=>{if(page?.next_cursor)changePage([...cursors,page.next_cursor]);}}>Older runs</button>
      </nav>}
    </section>
    {run&&<><h3>{run.symbol} · {run.day} · {c?'Decision inspection':run.cases.length+' candidates'}</h3><p>{inputLabel(run.input_kind)} · {run.authority}</p>
      {run.recorded_input_kind&&run.recorded_input_kind!==run.input_kind&&<p>Originally recorded as {inputLabel(run.recorded_input_kind)}.</p>}
      {!c&&<SessionCoverage run={run}/>}
      {run.cases.length>0&&<label>Inspect decision<SelectControl value={selected} onChange={e=>select(e.target.value)}>
        <option value="">Session overview</option>{run.cases.map(item=><option key={item.id} value={item.id}>{clock(inspectionTime(item),'America/New_York')} NY · {item.branch} · {item.id}</option>)}</SelectControl></label>}
      {c&&<Decision key={run.run_id+c.id} path={path} run={run} candidate={c} onPlan={onPlan}/>}</>}
  </section>;
}
