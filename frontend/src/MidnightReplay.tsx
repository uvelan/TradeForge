import {MidnightMonitor} from './MidnightMonitor';
import {RegimeEvidence,RegimePerformance,type Regime} from './MidnightRegime';
import {MidnightContinuation,type Forecast} from './MidnightContinuation';
import {MidnightLearning,patternName} from './MidnightLearning';
import {BrokerHeartbeat} from './BrokerHeartbeat';
import {mt5Disabled} from './providerMode';
import {Input, SelectControl} from './FormControls';
import {useEffect, useState} from 'react';
import {api} from './api';
import {MidnightCalendarEvidence,type CalendarEvidence} from './MidnightCalendarEvidence';
import {CandleChart, Select, type ChartLevel} from './components';
import type {Drawing} from './Drawings';
import type {Candle} from './types';
import {inputLabel,MidnightStrategyChecks,type StrategyCase} from './MidnightStrategy';
import {studies as referenceMarks, sessionStart, price, planMetrics} from './midnightStudies';
import './midnightReplay.css';

type Zone={side:string;lo:number;hi:number;known:number;sources:number[]};
type Event={at:number;state:string;last_quote_ms?:number;max_age_ms?:number;reason?:string;net_R?:number;ms?:number;price?:number;side?:string;quote?:{row:number;bid:number;ask:number;ms:number}};
type Plan={entry:number;stop:number;target:number;risk:number;planned_R:number};
type Case={id:string;regime?:Regime;forecast?:Forecast;cohort?:{wide:boolean;sessions:number;wins:number;net:number;veto:boolean};discovery?:'box_break'|'structure'|'pivot_structure';quality?:{windows:number;clean_probability:number|null;fill_probability:number|null;similar_attempts:number;veto:boolean;ticks:number;spread:number;age_ms:number};learning?:{history:number;nearby:number;passed:number;orders:number;fills:number;closed:number;losses:number;mean_r:number|null;action:'retain'|'skip'|'additional'|'risk_block'};paths?:{pattern:string}[];prior_evidence?:{observations:number;closed:number;net_r:number|null};pattern?:string;branch:string;arm:number;decision?:number;zone?:Zone;entry_gap?:Zone;
  calendar_evidence?:CalendarEvidence;swing:{known:number;t:number;price:number};mss?:{at:number;broken:number;bar:{t:number}};volume?:{value:number;median:number;passed:boolean;slot_sessions?:number;slot_median?:number|null;relative?:number|null};
  context:Record<string,number>;gates?:Record<string,string>;hypothesis?:unknown;plan?:Plan;events:Event[];
  operator?:{kind:string;journal_id:string;plan?:Plan&{level_source?:string}};operator_events?:Event[];operator_error?:string};
type Frame={start:number;end:number;cutoff:number;candles:Candle[];cases:Case[];coverage:{midnight:number|null;first_missing:number|null;zones:Zone[];m1?:{original:boolean;complete:boolean;added_minutes:number;status:string};m15_contexts?:(Zone&{at:number;expires:number;gate:string})[]};
  strategy_run_id?:string;strategy_id?:string;version?:number;run?:{id:string};symbol?:string;day?:string;variant?:string;input_kind?:string;
  feed:string;partition:string;availability:string;calendar:string;calendar_status:CalendarEvidence};
function clock(t:number,zone:string){return new Intl.DateTimeFormat('en-GB',{timeZone:zone,hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(t*1000);}
export function MidnightJournalLink({value}:{value:string}){
  return /^\/\?midnight=(AUDUSD|GBPUSD)\/\d{4}-\d{2}-\d{2}\/(strict|baseline|sequential|external|context|normalized|reference|adaptive)&case=[0-9a-f]{20}&at=\d+(?:&run=[0-9a-f]{64})?$/.test(value)
    ? <a href={value}>Reopen decision candle</a> : <>{value}</>;
}
export function MidnightReplay({onClose}:{onClose:()=>void}){
  const initial=new URLSearchParams(location.search);
  const strategy=initial.get('strategy'), strategyRun=initial.get('strategy_run'), version=initial.get('version');
  const bound=Boolean(strategy||strategyRun||version);
  const [paperMonitor,setPaperMonitor]=useState(!bound&&initial.has('paperMonitor'));
  const [regimes,setRegimes]=useState(!bound&&initial.has('regimes'));
  const [learning,setLearning]=useState(!bound&&initial.has('learning'));
  const [autoSelect]=useState(!bound&&!initial.has('midnight'));
  const [initPair,initDay,initVariant]=(initial.get('midnight')??'GBPUSD/2026-06-12/strict').split('/');
  const [pair,setPair]=useState(initPair),[day,setDay]=useState(initDay),[variant,setVariant]=useState(initVariant);
  const [policy,setPolicy]=useState(()=>!bound&&initVariant==='adaptive'&&['filtered','learned','execution','forward','spread','continuation','regime'].includes(initial.get('policy')??'')?initial.get('policy')!:'baseline');
  const shadow=policy!=='baseline';
  const [at,setAt]=useState<number|undefined>(Number(initial.get('at'))||undefined);
  const [selected,setSelected]=useState(initial.get('case')??'');
  const [run,setRun]=useState(initial.get('run')??'');
  type ReplayInput={id:string;label:string;variant:string;calendar_sha256?:string|null;quote_manifest_sha256?:string;window?:{start:string;end:string}};
  const [runs,setRuns]=useState<ReplayInput[]>([]);
  const [runsLoaded,setRunsLoaded]=useState(false);
  useEffect(()=>{
    if(bound)return;
    const controller=new AbortController();
    api.get<ReplayInput[]>('/midnight/runs',{signal:controller.signal}).then(next=>{
      if(controller.signal.aborted)return;
      setRuns(next);setRunsLoaded(true);
      const preferred=autoSelect&&next.find(x=>x.variant==='adaptive'&&x.window&&x.window.start<='2026-06-12'&&x.window.end>='2026-06-12');
      if(preferred){setVariant('adaptive');setRun(preferred.id);}
    }).catch(()=>{if(!controller.signal.aborted)setRunsLoaded(true);});
    return ()=>{controller.abort();};
  },[bound,autoSelect]);
  const inputVersion=variant==='baseline'?'strict':variant;
  const inputs=runs.filter(r=>r.variant===inputVersion&&(!r.window||variant!=='baseline'));
  const selectedInput=inputs.find(r=>r.id===run);
  const range=selectedInput?.window;
  function changeWorkflow(next:string){
    reset();
    const nextInput=next==='baseline'?'strict':next;
    if(range&&next!=='baseline'){
      setRun(runs.find(r=>r.variant===nextInput&&r.window?.start===range.start&&r.window.end===range.end&&
        r.calendar_sha256===selectedInput?.calendar_sha256&&
        r.quote_manifest_sha256===selectedInput?.quote_manifest_sha256)?.id??'');
    }else if(range||inputVersion!==nextInput)setRun('');
    setPolicy('baseline');setVariant(next);
  }
  useEffect(()=>{
    if(!bound&&inputVersion!=='strict'&&!run){
      const preferred=runs.find(r=>r.variant===inputVersion&&r.calendar_sha256)??runs.find(r=>r.variant===inputVersion);
      if(preferred)setRun(preferred.id);
    }
  },[bound,inputVersion,run,runs]);
  const [tf,setTf]=useState(initial.get('tf')==='15'?'15':'3');
  const [reference,setReference]=useState(()=>!bound&&initDay==='2026-06-12'&&at===sessionStart+301*60
    ? referenceMarks.find(x=>x.pair===initPair&&x.id===initial.get('reference'))?.label??'' : '');
  const [monitorLive,setMonitorLive]=useState(false);
  const [compareModel,setCompareModel]=useState(false);
  const [show,setShow]=useState(true),[revision,refresh]=useState(0);
  const [loaded,setLoaded]=useState<{key:string;data?:Frame;error?:string}>();
  const [actionError,setActionError]=useState(''),[saving,setSaving]=useState(false);
  const [choiceView,setChoiceView]=useState<{id:string;source:'operator'|'mechanical'}>();
  const [manual,setManual]=useState<number[]|null>(null);
  const [equity,setEquity]=useState('10000'),[risk,setRisk]=useState('0.5');
  const path=(policy==='regime'?'/midnight-regime/':policy==='continuation'?'/midnight-continuation/':'/midnight/')+[pair,day,variant].map(encodeURIComponent).join('/');
  const boundPath='/strategies/v1/'+encodeURIComponent(strategy??'')+'/midnight-runs/'+encodeURIComponent(strategyRun??'')+'/replay';
  const query=bound?boundPath+'?frame_minutes='+tf+(at===undefined?'':'&at='+at)+(selected?'&case='+encodeURIComponent(selected):''):path+'?frame_minutes='+tf+(at===undefined?'':'&at='+at)+(run?'&run='+encodeURIComponent(run):'')+(shadow?'&policy='+policy:'');
  useEffect(()=>{const controller=new AbortController(); api.get<Frame>(query,{signal:controller.signal}).then(data=>{if(controller.signal.aborted)return;
    if(bound&&(data.strategy_id!==strategy||data.strategy_run_id!==strategyRun||String(data.version)!==version||
      data.run?.id!==run||data.symbol!==pair||data.day!==day||data.variant!==variant)){
      setLoaded({key:query,error:'The saved run does not match this replay link.'});return;
    }
    setLoaded({key:query,data});})
    .catch(e=>{if(!controller.signal.aborted)setLoaded({key:query,error:e.message});});return()=>{controller.abort();};},[query,revision,bound,strategy,strategyRun,version,run,pair,day,variant]);
  const current=loaded?.key===query;
  const previous=!bound&&loaded?.key.split('?')[0]===path && (new URLSearchParams(loaded.key.split('?')[1]).get('run')??'')===run?loaded.data:undefined;
  const frame=current?loaded?.data:previous&&at!==undefined?{...previous,cutoff:at,
    candles:previous.candles.filter(b=>(b.available_at??Infinity)<=at),cases:[],
    coverage:{midnight:null,first_missing:null,zones:[]}}:undefined;
  const cases=frame?.cases??[];
  const c=selected?cases.find(c=>c.id===selected):cases.at(-1);
  const cutoff=frame?.cutoff??at;
  const source=c && choiceView?.id===c.id ? choiceView.source : c?.operator?'operator':'mechanical';
  const operatorView=source==='operator';
  const saved=c?.operator;
  const visiblePlan=operatorView?saved?.kind==='paper' && !c?.operator_error?saved.plan:undefined:c?.plan;
  const visibleEvents=operatorView?c?.operator_events??[]:c?.events??[];
  const lastEvent=visibleEvents.at(-1);
  const sourceName=operatorView?'Operator':'Mechanical';
  const activeId=c?.id;
  useEffect(()=>{
    if(saved&&activeId)setChoiceView(old=>old?.id===activeId?old:{id:activeId,source:'operator'});
  },[saved?.journal_id,activeId]);
  const missing=operatorView && (c?.operator_error || (saved?.kind==='paper' && (!visiblePlan?.target || !c?.operator_events)
    ?'Saved execution evidence unavailable for this journal decision.':undefined));
  useEffect(()=>{
    const timer=window.setTimeout(()=>{
      const url=new URL(location.href);url.searchParams.set('midnight',[pair,day,variant].join('/'));
      if(at!==undefined)url.searchParams.set('at',String(at));else url.searchParams.delete('at');
      const drawingId=referenceMarks.find(x=>x.label===reference)?.id;
      if(drawingId&&at===sessionStart+301*60)url.searchParams.set('reference',drawingId);else url.searchParams.delete('reference');
      if(selected)url.searchParams.set('case',selected);else url.searchParams.delete('case');
      if(run)url.searchParams.set('run',run);else url.searchParams.delete('run');
      if(policy!=='baseline')url.searchParams.set('policy',policy);else url.searchParams.delete('policy');
      if(paperMonitor)url.searchParams.set('paperMonitor','1');else url.searchParams.delete('paperMonitor');
      if(regimes)url.searchParams.set('regimes','1');else url.searchParams.delete('regimes');
      if(learning)url.searchParams.set('learning','1');else url.searchParams.delete('learning');
      url.searchParams.set('tf',tf);history.replaceState(null,'',url);
    },150);
    return ()=>window.clearTimeout(timer);
  },[pair,day,variant,at,selected,tf,run,reference,learning,policy,regimes,paperMonitor]);
  function reset(){setMonitorLive(false);setChoiceView(undefined);setReference('');setAt(undefined);setSelected('');setManual(null);setActionError('');}
  function move(t:number){setAt(t);setManual(null);setActionError('');}
  const levels:ChartLevel[]=[];
  function level(id:string,n:number|undefined,label:string,color:string){if(n!==undefined)levels.push({id,price:n/100000,label,color});}
  if(frame?.coverage.midnight!=null)level('midnight',frame.coverage.midnight,'NY midnight','#9aa8bf');
  const referenceAvailable=Boolean(current&&frame&&day==='2026-06-12'&&frame.cutoff>=frame.end+60);
  const mark=referenceAvailable?referenceMarks.find(x=>x.label===reference&&x.pair===pair):undefined;
  const showModel=!mark||compareModel;
  if(c&&showModel){
    level('pivot',c.swing.price,c.mss?'MSS · broken swing':'Frozen swing','#d5a6ff');
    if(visiblePlan?.target){
      level('entry',visiblePlan.entry,sourceName+' entry','#74baff');
      level('stop',visiblePlan.stop,sourceName+' stop','#ef8996');
      level('target',visiblePlan.target,sourceName+' target','#63ccb2');
    }
  }
  mark?.levels.forEach((n,i)=>level('reference'+i,n,'Marked '+['entry','stop','target'][i],'#e9c378'));
  manual?.forEach((n,i)=>level('manual'+i,n,'Manual '+['entry','stop','target'][i],'#e9c378'));
  const drawings:Drawing[]=[];
  function drawing(id:string,kind:Drawing['kind'],label:string,color:string,anchors:{time:number;price:string}[]){
    drawings.push({id,kind,label,color,anchors,visible:true,locked:true,created_at:0,updated_at:0});
  }
  if(mark && tf==='3'){
    const point=(minute:number,n:number)=>({time:sessionStart+Math.floor(minute/3)*180,price:price(n)});
    mark.gaps.forEach(([from,to,high,low],i)=>drawing('ref-gap-'+i,'rectangle',i?'':'Ref 15m FVG',
      '#c899f8',[point(from,high),point(to,low)]));
    const [start,end,pivot,label]=mark.structure;
    drawing('ref-structure','trend',label,'#7db1ff',[point(start,pivot),point(end,pivot)]);
    const [entry,stop,target]=mark.levels;
    drawing('ref-plan','risk-reward','','#e9c378',
      [point(mark.plan[0],entry),point(mark.plan[1],stop),point(mark.plan[1],target)]);
  }
  function markerBar(event:Event){
    const width=Number(tf)*60;
    const bucket=Math.floor(event.at/width)*width;
    const bars=frame?.candles??[];
    for(let i=bars.length-1;i>=0;i--)if(bars[i].time<=bucket)return bars[i].time;
  }
  function paint(z:Zone,label:string,color:string){drawing(label+z.known,'rectangle',label,color,[
    {time:z.sources[2],price:price(z.lo)},{time:Math.max(z.sources[2],frame?.candles.at(-1)?.time??z.sources[2]),price:price(z.hi)}]);}
  if(showModel){
    if(c?.zone)paint(c.zone,'15m FVG','#ab93f9');
    else if(frame?.coverage.zones.at(-1))paint(frame.coverage.zones.at(-1)!,'15m FVG','#ab93f9');
    if(c?.entry_gap)paint(c.entry_gap,'3m FVG','#55c9c5');
    if(c?.mss)drawing('mss','vertical','MSS close','#c998ee',[{time:c.mss.bar.t,price:price(c.swing.price)}]);
  }
  for(const event of showModel?visibleEvents:[]){
    if(!event.price || (event.state!=='filled' && event.state!=='closed'))continue;
    const fill=event.state==='filled',bar=markerBar(event);
    if(bar===undefined)continue;
    drawings.push({id:fill?'fill':'exit',kind:'text',executionMarker:fill?'fill':'exit',label:sourceName+(fill?' fill':' exit'),
      color:fill?'#74baff':'#71dfba',anchors:[{time:bar,price:price(event.price)}],visible:true,locked:true,created_at:0,updated_at:0});
  }
  async function act(kind:'pass'|'paper'){
    if(!c||!frame||shadow)return;setSaving(true);setActionError('');
    try{await api.post(path+(run?'?run='+encodeURIComponent(run):''),{kind,case:c.id,at:frame.cutoff,levels:kind==='paper'?manual:null,equity:Number(equity),risk_pct:Number(risk)});setSelected(c.id);setManual(null);setChoiceView({id:c.id,source:'operator'});refresh(n=>n+1);}
    catch(e){setActionError((e as Error).message);}finally{setSaving(false);}
  }
  if((paperMonitor||regimes)&&run&&!selectedInput)return <section className="midnight-replay terminal-suite">
    {runsLoaded?<p role="alert">The linked broker archive is unavailable. Select a verified replay input.</p>:
      <p role="status">Loading the linked broker archive…</p>}
    <button onClick={()=>{setPaperMonitor(false);setRegimes(false);}}>Return to replay</button>
  </section>;
  if(paperMonitor)return <MidnightMonitor pair={pair} label={selectedInput?.label} close={()=>setPaperMonitor(false)}/>;
  if(regimes)return <RegimePerformance pair={pair} label={selectedInput?.label} close={()=>setRegimes(false)}/>;
  if(learning)return <MidnightLearning close={()=>setLearning(false)}/>;
  const protectedPlan=variant==='reference'||variant==='adaptive';
  const ready=c?.decision===cutoff&&c?.events.some(e=>e.state==='qualified');
  return <section className="midnight-replay terminal-suite" aria-label="Midnight FVG replay" data-ready={Boolean(current&&frame)} data-cutoff={frame?.cutoff}>
    <header className="midnight-heading"><h1>Midnight FVG</h1>{!bound&&<button className="small-tool" onClick={()=>setPaperMonitor(true)}>Paper validation</button>}{!bound&&<button className="small-tool" onClick={()=>setRegimes(true)}>Regime performance</button>}{!bound&&<button className="small-tool" onClick={()=>setLearning(true)}>Learning database</button>}<button className="small-tool" onClick={onClose}>Return to workspace chart</button></header>
    <div className="midnight-toolbar">{bound&&<p>Saved strategy v{version} · Historical simulation · Run <code>{strategyRun?.slice(0,12)}</code></p>}<label>Instrument<Select label="Replay instrument" disabled={bound} value={pair} options={['GBPUSD','AUDUSD']} onChange={p=>{reset();setPair(p);}}/></label>
    <label>NY session<Input type="date" disabled={bound} value={day} min={range?.start??'2025-12-01'} max={range?.end??'2026-11-30'} onChange={e=>{reset();setDay(e.target.value);}}/></label>
    <label>Workflow<SelectControl disabled={bound} value={variant} onChange={e=>changeWorkflow(e.target.value)}>{!bound&&runs.some(r=>r.variant==='adaptive')&&<option value="adaptive">Adaptive Midnight</option>}<optgroup label="Historical comparisons"><option value="strict">Owner strict · structural target</option><option value="sequential">Sequential v2 · sweep, M15, M3</option><option value="external">External v3 · D1 and H4</option><option value="context">Context First v4 · M15, sweep, M3</option>{!bound&&runs.some(r=>r.variant==='normalized')&&<option value="normalized">Midnight v5 · verified M1 and relative volume</option>}{!bound&&runs.some(r=>r.variant==='reference')&&<option value="reference">Midnight v6 · M15 retest and M3 reversal</option>}<option value="baseline">Chart baseline · 2R</option></optgroup></SelectControl></label>
    {bound?<label>Research inputs<output>{frame?inputLabel(frame.input_kind):'Loading inputs…'} · {run.slice(0,12)}</output></label>:<label>Research inputs<SelectControl aria-label="Research inputs" value={run} onChange={e=>{setSelected('');setManual(null);setRun(e.target.value);}}>{inputVersion==='strict'&&<option value="">Original v1 · no calendar</option>}{inputs.map(r=><option key={r.id} value={r.id}>{r.label}</option>)}</SelectControl></label>}
    {!bound&&variant==='adaptive'&&<label>Decision policy<SelectControl aria-label="Decision policy" value={policy} onChange={e=>{setManual(null);setChoiceView(undefined);setActionError('');setSelected('');setPolicy(e.target.value);}}>
      <option value="baseline">Original adaptive</option><option value="filtered">Learned filter</option><option value="learned">Learned filter + pivot setups</option><option value="execution">Execution quality</option><option value="forward">Phase 6 · Confirmation check</option><option value="spread">Phase 6 · Spread history</option><option value="continuation">Phase 7 · Continuation</option><option value="regime">Phase 8 · Market regime</option>
    </SelectControl></label>}
    <label>Timeframe<Select label="Replay timeframe" value={tf} options={['3','15']} onChange={setTf}/></label>
    <button className="small-tool" aria-pressed={show} onClick={()=>setShow(x=>!x)}>Evidence overlays</button></div>
    {policy==='regime'&&<p>Phase 8 · The last hour of closed candles determines the regime. Only earlier resolved sessions contribute to setup history.</p>}
    {policy==='continuation'&&<p>Phase 7 · Pullback and continuation forecasts use earlier sessions only. Historical replays are separate from independent forward validation.</p>}
    {policy==='spread'&&<p>Exploratory comparison · Uses earlier returns for this pair and broker at similar spread costs. Independent results are recorded separately.</p>}
    {policy==='forward'&&<p>Historical comparison · The last M3 close must hold the broken level and at least half the impulse body. Independent forward results are recorded separately.</p>}
    {shadow&&<p role="note">Research replay only · The learner uses earlier sessions for this broker and pair. Paper actions are disabled.</p>}
    {protectedPlan&&!mt5Disabled&&<div>
      <button className="small-tool" aria-expanded={monitorLive} onClick={()=>setMonitorLive(!monitorLive)}>
        {monitorLive?'Hide live MT5 heartbeat':'Monitor live MT5 heartbeat'}</button>
      {monitorLive&&<>
        <p>Current MT5 terminal · Separate from the historical replay</p>
        <BrokerHeartbeat symbol="GBPUSD"/><BrokerHeartbeat symbol="AUDUSD"/>
      </>}
    </div>}
    {loaded?.key===query&&loaded.error?<p role="alert">{loaded.error}</p>:!frame?<p role="status">Loading pinned quotes…</p>:<>
    <div className="midnight-grid"><section className="midnight-plot" aria-label="Playbook chart">
    <header><strong>{pair} · M{tf}</strong><span>{day} · {clock(frame.cutoff,'America/New_York')} NY · {clock(frame.cutoff,'Asia/Kolkata')} IST</span></header>
    <CandleChart candles={frame.candles} symbol={pair} timeframe={'M'+tf} height={420} precision={5} levels={show?levels:[]} drawings={show?drawings:[]}
      drawMode={manual!==null&&manual.length<3} onAddLevel={p=>{if(manual&&manual.length<3)setManual([...manual,Math.round(p*1e5)]);}}/>
    <div className="midnight-transport"><button aria-label="Previous candle" disabled={frame.cutoff<=frame.start+180} onClick={()=>move(Math.max(frame.start+180,frame.cutoff-Number(tf)*60))}>←</button>
      <Input type="range" aria-label="Replay cutoff" min={frame.start+180} max={frame.end+60} step={1} value={frame.cutoff} onChange={e=>move(Number(e.target.value))}/>
      <button aria-label="Next candle" disabled={frame.cutoff>=frame.end+60} onClick={()=>move(Math.min(frame.end+60,frame.cutoff+Number(tf)*60))}>→</button></div>
    {referenceAvailable&&<label>Post-session reference drawing<SelectControl aria-label="Post-session reference drawing" value={reference} onChange={e=>setReference(e.target.value)}><option value="">Choose a supplied plan</option>{referenceMarks.filter(x=>x.pair===pair).map(x=><option key={x.label}>{x.label}</option>)}</SelectControl></label>}
    {mark&&<div className="midnight-transport">
      <button aria-pressed={compareModel} disabled={!show} onClick={()=>setCompareModel(value=>!value)}>
        {compareModel?'Hide':'Show'} model overlays</button>
      <small>{tf==='3'?'Purple boxes show the marked 15m and 3m gaps.':'Switch to M3 for the marked gaps and trade box.'}</small>
    </div>}
    {mark&&<p>Manual reference · Entry {price(mark.levels[0])} · Stop {price(mark.levels[1])} · Target {price(mark.levels[2])} · {planMetrics(mark).multiple}R · <a className="midnight-study-link" href={'/?midnight-study='+mark.id} target="_blank" rel="noopener">View annotated chart</a></p>}
    <small>{frame.feed} · bid candles · {frame.availability}</small></section>
    <aside className="midnight-evidence" aria-label="Decision evidence"><h2>Decision evidence</h2>
    {current&&variant!=='baseline'&&<MidnightCalendarEvidence status={c?.calendar_evidence??frame.calendar_status} label={c?'Selected decision calendar':'Replay cutoff calendar'}/>}
    {protectedPlan&&<p>Historical connection unknown · This archive contains no broker heartbeats. The 5-second quote limit applies.</p>}
    {frame.coverage.first_missing!==null&&<p>Coverage interrupted at {clock(frame.coverage.first_missing,'America/New_York')} NY</p>}
    {frame.coverage.m1&&<p>Prior FX day · {frame.coverage.m1.complete?
      (frame.coverage.m1.original?'Complete from ticks':'Reconstructed with verified M1'):'Unavailable'} · {frame.coverage.m1.added_minutes} added minutes</p>}
    {current&&(variant==='context'||variant==='normalized')&&<details><summary>Completed M15 context · {frame.coverage.m15_contexts?.length??0}</summary>
      <ul>{frame.coverage.m15_contexts?.map(z=><li key={z.at+z.side}>{clock(z.at,'America/New_York')} NY · {z.side.toUpperCase()} · {price(z.lo)}–{price(z.hi)} · {z.gate.replaceAll('_',' ')}</li>)}</ul>
    </details>}
    <label>Visible setup<SelectControl value={c?.id??''} onChange={e=>{setSelected(e.target.value);setManual(null);}}><option value="">Select a visible setup</option>
    {cases.map(x=><option value={x.id} key={x.id}>{clock(x.pattern&&x.decision?x.decision:x.arm,'America/New_York')} · {x.branch}</option>)}</SelectControl></label>
    {!c?<p>No selected setup is knowable at this cutoff.</p>:<>
    <strong>{c.branch.toUpperCase()} · {c.id}</strong>
    {c.pattern&&c.decision&&<p>{c.discovery?{box_break:'Three-candle range break',structure:'Evening gap',pivot_structure:'Evening gap with pivot'}[c.discovery]:patternName(c.pattern)} · M3 gap confirmed at {clock(c.decision,'America/New_York')} NY · {c.events.some(e=>e.state==='qualified')?'Qualified':'Blocked by safeguards'}</p>}
    {c.paths&&c.paths.length>1&&<p>Combined checks · {c.paths.map(p=>patternName(p.pattern)).join(' + ')}</p>}
    {c.regime&&<RegimeEvidence value={c.regime}/>}
    {c.forecast&&<MidnightContinuation forecast={c.forecast} reason={c.gates?.continuation}/>}
    {c.cohort&&<section aria-label="Spread history"><strong>{c.cohort.veto?'Skipped for adverse spread history':'Spread history'}</strong>
      <p>Spread {c.cohort.wide?'at least':'below'} 10% of risk · {c.cohort.sessions} earlier sessions · {c.cohort.wins} wins · {c.cohort.net.toFixed(2)}R</p>
      <p>The filter requires eight prior sessions and considers up to ten. It skips setups when fewer than one third won and total return was negative.</p></section>}
    {c.quality&&<section aria-label="Execution quality forecast">
      <strong>{c.quality.veto?'Skipped for low quote continuity':'Execution quality forecast'}</strong>
      <p>Fresh quotes within the spread limit for 30 seconds · {c.quality.clean_probability==null?'Insufficient history':(100*c.quality.clean_probability).toFixed(1)+'%'} · {c.quality.windows.toLocaleString('en-US')} earlier windows</p>
      <p>Estimated fill probability · {c.quality.fill_probability==null?'Insufficient history':(100*c.quality.fill_probability).toFixed(1)+'%'} · {c.quality.similar_attempts} similar attempts</p>
      <p>{c.quality.ticks} ticks in the last minute · {c.quality.age_ms} ms quote age · {c.quality.spread} points spread</p>
      <details><summary>How execution is assessed</summary><p>The model compares quote frequency, age and spread for this broker and pair. With at least 100 matching windows it skips a setup if the upper estimate for 30-second quote continuity is below 25%. Fill estimates require 10 earlier orders and never authorize a trade.</p></details>
    </section>}
    {c.learning&&<section aria-label="Learned evidence">
      <strong>{c.gates?.regime?'Passed setup checks before regime review':c.gates?.continuation?'Passed setup checks before entry review':c.gates?.confirmation?'Skipped at confirmation':c.quality?.veto?'Passed setup checks before execution review':{retain:'Original setup retained',skip:'Skipped by learning policy',additional:c.discovery?'Additional setup':'Additional pivot setup',risk_block:'Blocked by risk checks'}[c.learning.action]}</strong>
      <p>{c.learning.history} earlier observations · {c.learning.passed} of {c.learning.nearby} nearest passed the risk checks</p>
      <p>Similar orders · {c.learning.fills} fills in {c.learning.orders} attempts</p>
      <p>Similar closed trades · {c.learning.losses} losses in {c.learning.closed}{c.learning.mean_r!=null&&' · '+c.learning.mean_r.toFixed(2)+'R average'}</p>
      <details><summary>How the filter decides</summary><p>The filter skips a setup when at least six similar trades closed, at least 75% lost and their average was −0.25R or worse. New pivot setups also require 50 earlier observations and three similar attempts.</p></details>
    </section>}
    {c.prior_evidence&&<p>Earlier sessions for this broker, pair, setup and direction · {c.prior_evidence.observations} observations · {c.prior_evidence.closed} closed{c.prior_evidence.net_r!=null&&' · '+c.prior_evidence.net_r.toFixed(2)+'R'} · Research only</p>}
    {saved||operatorView?<label>Execution view<SelectControl value={source} onChange={e=>setChoiceView({id:c.id,source:e.target.value as 'operator'|'mechanical'})}>
      <option value="operator">Saved operator decision</option><option value="mechanical">Mechanical comparison</option></SelectControl></label>:null}
    <p>{sourceName} execution{operatorView && saved?.kind==='paper'?
      ' · '+(saved.plan?.level_source==='operator'?'manually drawn levels':saved.plan?.level_source==='mechanical'?'accepted mechanical levels':'level source unavailable'):''}</p>
    {missing?<p role="status">{missing}</p>:operatorView&&!saved?<p>No saved operator instruction is visible at this cutoff.</p>:
      operatorView&&saved?.kind==='pass'?<p>Passed · no operator order or fill.</p>:
      operatorView&&lastEvent?.reason==='PAIR_BUSY'?<p>Pair busy · instruction saved; another operator order or position occupied the slot. No order or fill.</p>:
      operatorView&&saved?.kind==='paper'&&!lastEvent?<p>Instruction saved · awaiting activation.</p>:null}
    {visiblePlan?.target&&<p aria-label="Displayed execution plan">{c.pattern&&!c.events.some(e=>e.state==='qualified')?'Rejected plan · ':''}Entry {price(visiblePlan.entry)} · Stop {price(visiblePlan.stop)} · Target {price(visiblePlan.target)} · Planned {visiblePlan.planned_R.toFixed(3)}R</p>}
    <p>Frozen swing {price(c.swing.price)} · identified {clock(c.swing.known,'America/New_York')} NY</p>
    {c.volume&&<p>Breakout ticks {c.volume.value} · previous 20 median {c.volume.median??'unavailable'} · {c.volume.passed?'pass':'fail'}</p>}
    <ol aria-label={sourceName+' events'}>{visibleEvents.map((e,i)=><li key={i}>{clock(e.at,'America/New_York')}{e.ms!=null?'.'+String(e.ms%1000).padStart(3,'0'):''} · {e.state}{e.reason?' · '+e.reason:''}{e.last_quote_ms!=null&&e.max_age_ms!=null&&' · Last quote '+clock(Math.floor(e.last_quote_ms/1000),'America/New_York')+'.'+String(e.last_quote_ms%1000).padStart(3,'0')+' NY · '+e.max_age_ms+' ms maximum age'}{e.price!=null?' · '+price(e.price):''}{e.net_R!=null?' · '+e.net_R.toFixed(3)+'R':''}{e.price!=null && markerBar(e)!==Math.floor(e.at/(Number(tf)*60))*Number(tf)*60?' · marker on preceding candle':''}</li>)}</ol>
    {c.volume?.slot_sessions!==undefined&&<p>Same-time broker volume · {c.volume.slot_sessions} prior sessions · median {c.volume.slot_median??'unavailable'} · {c.volume.relative!=null?c.volume.relative.toFixed(2)+'×':'insufficient history'}</p>}
    {(bound||variant==='external'||variant==='context'||variant==='normalized'||protectedPlan)&&<MidnightStrategyChecks decision={c as StrategyCase}/>}
    <details><summary>Source candles, gates and quotes</summary><pre>{JSON.stringify(c,null,2)}</pre></details>
    {bound||shadow?null:c.operator?<p>Journal {c.operator.journal_id} · {c.operator.kind} {c.operator_events?.at(-1)?.state}</p>:<div className="midnight-actions">
    {ready&&<><label>Equity (USD)<Input type="number" min="1" value={equity} onChange={e=>setEquity(e.target.value)}/></label>
    <label>Risk (%)<Input type="number" min="0.01" max={protectedPlan?0.5:2} step="0.01" value={risk} onChange={e=>setRisk(e.target.value)}/></label>
    {!protectedPlan&&<button onClick={()=>setManual(manual===null?[]:null)}>{manual===null?'Draw manual levels':'Use mechanical levels'}</button>}
    {manual!==null&&manual.length<3&&<p>Pick {['entry','stop','target'][manual.length]} on the chart.</p>}
    <button disabled={saving||(manual!==null&&manual.length!==3)} onClick={()=>void act('paper')}>Place paper limit</button></>}
    <button disabled={saving} onClick={()=>void act('pass')}>Pass and journal</button></div>}
    {actionError&&<p role="alert">{actionError}</p>}</>}
    </aside></div></>}
  </section>;
}
