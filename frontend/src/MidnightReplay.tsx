import {Input, SelectControl} from './FormControls';
import {useEffect, useState} from 'react';
import {api} from './api';
import {MidnightCalendarEvidence,type CalendarEvidence} from './MidnightCalendarEvidence';
import {CandleChart, Select, type ChartLevel} from './components';
import type {Drawing} from './Drawings';
import type {Candle} from './types';
import {inputLabel,MidnightStrategyChecks,type StrategyCase} from './MidnightStrategy';
import './midnightReplay.css';

type Zone={side:string;lo:number;hi:number;known:number;sources:number[]};
type Event={at:number;state:string;reason?:string;net_R?:number;ms?:number;price?:number;side?:string;quote?:{row:number;bid:number;ask:number;ms:number}};
type Plan={entry:number;stop:number;target:number;risk:number;planned_R:number};
type Case={id:string;branch:string;arm:number;decision?:number;zone?:Zone;entry_gap?:Zone;
  calendar_evidence?:CalendarEvidence;swing:{known:number;t:number;price:number};mss?:{at:number;broken:number;bar:{t:number}};volume?:{value:number;median:number;passed:boolean};
  context:Record<string,number>;gates?:Record<string,string>;hypothesis?:unknown;plan?:Plan;events:Event[];
  operator?:{kind:string;journal_id:string;plan?:Plan&{level_source?:string}};operator_events?:Event[];operator_error?:string};
type Frame={start:number;end:number;cutoff:number;candles:Candle[];cases:Case[];coverage:{midnight:number|null;first_missing:number|null;zones:Zone[]};
  strategy_run_id?:string;strategy_id?:string;version?:number;run?:{id:string};symbol?:string;day?:string;variant?:string;input_kind?:string;
  feed:string;partition:string;availability:string;calendar:string;calendar_status:CalendarEvidence};
// Owner-provided drawings for post-session comparison only. Never sent to the evaluator.
const referenceMarks=[
  {label:'FP Markets · GBP short',pair:'GBPUSD',levels:[134059,134108,133961]},
  {label:'OANDA · AUD short',pair:'AUDUSD',levels:[70360,70400,70280]},
  {label:'OANDA · AUD reversal long',pair:'AUDUSD',levels:[70252,70212,70355]},
];
const price=(n:number)=>(n/100000).toFixed(5);
function clock(t:number,zone:string){return new Intl.DateTimeFormat('en-GB',{timeZone:zone,hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(t*1000);}
export function MidnightJournalLink({value}:{value:string}){
  return /^\/\?midnight=(AUDUSD|GBPUSD)\/\d{4}-\d{2}-\d{2}\/(strict|baseline)&case=[0-9a-f]{20}&at=\d+(?:&run=[0-9a-f]{64})?$/.test(value)
    ? <a href={value}>Reopen decision candle</a> : <>{value}</>;
}
export function MidnightReplay({onClose}:{onClose:()=>void}){
  const initial=new URLSearchParams(location.search);
  const strategy=initial.get('strategy'), strategyRun=initial.get('strategy_run'), version=initial.get('version');
  const bound=Boolean(strategy||strategyRun||version);
  const [initPair,initDay,initVariant]=(initial.get('midnight')??'GBPUSD/2026-06-12/strict').split('/');
  const [pair,setPair]=useState(initPair),[day,setDay]=useState(initDay),[variant,setVariant]=useState(initVariant);
  const [at,setAt]=useState<number|undefined>(Number(initial.get('at'))||undefined);
  const [selected,setSelected]=useState(initial.get('case')??'');
  const [run,setRun]=useState(initial.get('run')??'');
  const [runs,setRuns]=useState<{id:string;label:string}[]>([]);
  useEffect(()=>{if(!bound)api.get<{id:string;label:string}[]>('/midnight/runs').then(setRuns).catch(()=>{});},[bound]);
  const [tf,setTf]=useState(initial.get('tf')==='15'?'15':'3');
  const [reference,setReference]=useState('');
  const [show,setShow]=useState(true),[revision,refresh]=useState(0);
  const [loaded,setLoaded]=useState<{key:string;data?:Frame;error?:string}>();
  const [actionError,setActionError]=useState(''),[saving,setSaving]=useState(false);
  const [choiceView,setChoiceView]=useState<{id:string;source:'operator'|'mechanical'}>();
  const [manual,setManual]=useState<number[]|null>(null);
  const [equity,setEquity]=useState('10000'),[risk,setRisk]=useState('0.5');
  const path='/midnight/'+[pair,day,variant].map(encodeURIComponent).join('/');
  const boundPath='/strategies/v1/'+encodeURIComponent(strategy??'')+'/midnight-runs/'+encodeURIComponent(strategyRun??'')+'/replay';
  const query=bound?boundPath+'?frame_minutes='+tf+(at===undefined?'':'&at='+at)+(selected?'&case='+encodeURIComponent(selected):''):path+'?frame_minutes='+tf+(at===undefined?'':'&at='+at)+(run?'&run='+encodeURIComponent(run):'');
  useEffect(()=>{let current=true; api.get<Frame>(query).then(data=>{if(!current)return;
    if(bound&&(data.strategy_id!==strategy||data.strategy_run_id!==strategyRun||String(data.version)!==version||
      data.run?.id!==run||data.symbol!==pair||data.day!==day||data.variant!==variant)){
      setLoaded({key:query,error:'The saved run does not match this replay link.'});return;
    }
    setLoaded({key:query,data});})
    .catch(e=>{if(current)setLoaded({key:query,error:e.message});});return()=>{current=false;};},[query,revision,bound,strategy,strategyRun,version,run,pair,day,variant]);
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
  useEffect(()=>{const url=new URL(location.href);url.searchParams.set('midnight',[pair,day,variant].join('/'));
    if(at!==undefined)url.searchParams.set('at',String(at));else url.searchParams.delete('at');
    if(selected)url.searchParams.set('case',selected);else url.searchParams.delete('case');
    if(run)url.searchParams.set('run',run);else url.searchParams.delete('run');
    url.searchParams.set('tf',tf);history.replaceState(null,'',url);
  },[pair,day,variant,at,selected,tf,run]);
  function reset(){setChoiceView(undefined);setReference('');setAt(undefined);setSelected('');setManual(null);setActionError('');}
  function move(t:number){setAt(t);setManual(null);setActionError('');}
  const levels:ChartLevel[]=[];
  function level(id:string,n:number|undefined,label:string,color:string){if(n!==undefined)levels.push({id,price:n/100000,label,color});}
  if(frame?.coverage.midnight!=null)level('midnight',frame.coverage.midnight,'NY midnight','#9aa8bf');
  if(c){
    level('pivot',c.swing.price,c.mss?'MSS · broken swing':'Frozen swing','#d5a6ff');
    if(visiblePlan?.target){
      level('entry',visiblePlan.entry,sourceName+' entry','#74baff');
      level('stop',visiblePlan.stop,sourceName+' stop','#ef8996');
      level('target',visiblePlan.target,sourceName+' target','#63ccb2');
    }
  }
  const referenceAvailable=Boolean(frame&&day==='2026-06-12'&&frame.cutoff>=frame.end+60);
  const mark=referenceAvailable?referenceMarks.find(x=>x.label===reference&&x.pair===pair):undefined;
  mark?.levels.forEach((n,i)=>level('reference'+i,n,'Marked '+['entry','stop','target'][i],'#e9c378'));
  manual?.forEach((n,i)=>level('manual'+i,n,'Manual '+['entry','stop','target'][i],'#e9c378'));
  const drawings:Drawing[]=[];
  function drawing(id:string,kind:Drawing['kind'],label:string,color:string,anchors:{time:number;price:string}[]){
    drawings.push({id,kind,label,color,anchors,visible:true,locked:true,created_at:0,updated_at:0});
  }
  function markerBar(event:Event){
    const width=Number(tf)*60;
    const bucket=Math.floor(event.at/width)*width;
    const bars=frame?.candles??[];
    for(let i=bars.length-1;i>=0;i--)if(bars[i].time<=bucket)return bars[i].time;
  }
  function paint(z:Zone,label:string,color:string){drawing(label+z.known,'rectangle',label,color,[
    {time:z.sources[2],price:price(z.lo)},{time:Math.max(z.sources[2],frame?.candles.at(-1)?.time??z.sources[2]),price:price(z.hi)}]);}
  if(c?.zone)paint(c.zone,'15m FVG','#ab93f9');
  else if(frame?.coverage.zones.at(-1))paint(frame.coverage.zones.at(-1)!,'15m FVG','#ab93f9');
  if(c?.entry_gap)paint(c.entry_gap,'3m FVG','#55c9c5');
  if(c?.mss)drawing('mss','vertical','MSS close','#c998ee',[{time:c.mss.bar.t,price:price(c.swing.price)}]);
  for(const event of visibleEvents){
    if(!event.price || (event.state!=='filled' && event.state!=='closed'))continue;
    const fill=event.state==='filled',bar=markerBar(event);
    if(bar===undefined)continue;
    drawings.push({id:fill?'fill':'exit',kind:'text',executionMarker:fill?'fill':'exit',label:sourceName+(fill?' fill':' exit'),
      color:fill?'#74baff':'#71dfba',anchors:[{time:bar,price:price(event.price)}],visible:true,locked:true,created_at:0,updated_at:0});
  }
  async function act(kind:'pass'|'paper'){
    if(!c||!frame)return;setSaving(true);setActionError('');
    try{await api.post(path+(run?'?run='+encodeURIComponent(run):''),{kind,case:c.id,at:frame.cutoff,levels:kind==='paper'?manual:null,equity:Number(equity),risk_pct:Number(risk)});setSelected(c.id);setManual(null);setChoiceView({id:c.id,source:'operator'});refresh(n=>n+1);}
    catch(e){setActionError((e as Error).message);}finally{setSaving(false);}
  }
  const ready=c?.decision===cutoff&&c?.events.some(e=>e.state==='qualified');
  return <section className="midnight-replay terminal-suite" aria-label="Midnight FVG replay" data-ready={Boolean(current&&frame)} data-cutoff={frame?.cutoff}>
    <header className="midnight-heading"><h1>Midnight FVG</h1><button className="small-tool" onClick={onClose}>Return to workspace chart</button></header>
    <div className="midnight-toolbar">{bound&&<p>Saved strategy v{version} · Historical simulation · Run <code>{strategyRun?.slice(0,12)}</code></p>}<label>Instrument<Select label="Replay instrument" disabled={bound} value={pair} options={['GBPUSD','AUDUSD']} onChange={p=>{reset();setPair(p);}}/></label>
    <label>NY session<Input type="date" disabled={bound} value={day} min="2025-12-01" max="2026-11-30" onChange={e=>{reset();setDay(e.target.value);}}/></label>
    <label>Workflow<SelectControl disabled={bound} value={variant} onChange={e=>{reset();setVariant(e.target.value);}}><option value="strict">Owner strict · structural target</option><option value="baseline">Chart baseline · 2R</option></SelectControl></label>
    {bound?<label>Research inputs<output>{frame?inputLabel(frame.input_kind):'Loading inputs…'} · {run.slice(0,12)}</output></label>:<label>Research inputs<SelectControl aria-label="Research inputs" value={run} onChange={e=>{setSelected('');setManual(null);setRun(e.target.value);}}><option value="">Original v1 · no calendar</option>{runs.map(r=><option key={r.id} value={r.id}>{r.label}</option>)}</SelectControl></label>}
    <label>Timeframe<Select label="Replay timeframe" value={tf} options={['3','15']} onChange={setTf}/></label>
    <button className="small-tool" aria-pressed={show} onClick={()=>setShow(x=>!x)}>Evidence overlays</button></div>
    {loaded?.key===query&&loaded.error?<p role="alert">{loaded.error}</p>:!frame?<p role="status">Loading pinned quotes…</p>:<>
    <div className="midnight-grid"><section className="midnight-plot" aria-label="Playbook chart">
    <header><strong>{pair} · M{tf}</strong><span>{day} · {clock(frame.cutoff,'America/New_York')} NY · {clock(frame.cutoff,'Asia/Kolkata')} IST</span></header>
    <CandleChart candles={frame.candles} symbol={pair} timeframe={'M'+tf} height={420} precision={5} levels={show?levels:[]} drawings={show?drawings:[]}
      drawMode={manual!==null&&manual.length<3} onAddLevel={p=>{if(manual&&manual.length<3)setManual([...manual,Math.round(p*1e5)]);}}/>
    <div className="midnight-transport"><button aria-label="Previous candle" disabled={frame.cutoff<=frame.start+180} onClick={()=>move(Math.max(frame.start+180,frame.cutoff-Number(tf)*60))}>←</button>
      <Input type="range" aria-label="Replay cutoff" min={frame.start+180} max={frame.end+60} step={1} value={frame.cutoff} onChange={e=>move(Number(e.target.value))}/>
      <button aria-label="Next candle" disabled={frame.cutoff>=frame.end+60} onClick={()=>move(Math.min(frame.end+60,frame.cutoff+Number(tf)*60))}>→</button></div>
    {referenceAvailable&&<label>Post-session reference drawing<SelectControl aria-label="Post-session reference drawing" value={reference} onChange={e=>setReference(e.target.value)}><option value="">Choose a supplied plan</option>{referenceMarks.filter(x=>x.pair===pair).map(x=><option key={x.label}>{x.label}</option>)}</SelectControl></label>}
    {mark&&<p>Manual reference · Entry {price(mark.levels[0])} · Stop {price(mark.levels[1])} · Target {price(mark.levels[2])} · {Number((Math.abs(mark.levels[2]-mark.levels[0])/Math.abs(mark.levels[0]-mark.levels[1])).toFixed(3))}R</p>}
    <small>{frame.feed} · bid candles · {frame.availability}</small></section>
    <aside className="midnight-evidence" aria-label="Decision evidence"><h2>Decision evidence</h2>
    {current&&variant==='strict'&&<MidnightCalendarEvidence status={c?.calendar_evidence??frame.calendar_status} label={c?'Selected decision calendar':'Replay cutoff calendar'}/>}
    {frame.coverage.first_missing!==null&&<p>Coverage interrupted at {clock(frame.coverage.first_missing,'America/New_York')} NY</p>}
    <label>Visible setup<SelectControl value={c?.id??''} onChange={e=>{setSelected(e.target.value);setManual(null);}}><option value="">Select a visible setup</option>
    {cases.map(x=><option value={x.id} key={x.id}>{clock(x.arm,'America/New_York')} · {x.branch}</option>)}</SelectControl></label>
    {!c?<p>No selected setup is knowable at this cutoff.</p>:<>
    <strong>{c.branch.toUpperCase()} · {c.id}</strong>
    {saved||operatorView?<label>Execution view<SelectControl value={source} onChange={e=>setChoiceView({id:c.id,source:e.target.value as 'operator'|'mechanical'})}>
      <option value="operator">Saved operator decision</option><option value="mechanical">Mechanical comparison</option></SelectControl></label>:null}
    <p>{sourceName} execution{operatorView && saved?.kind==='paper'?
      ' · '+(saved.plan?.level_source==='operator'?'manually drawn levels':saved.plan?.level_source==='mechanical'?'accepted mechanical levels':'level source unavailable'):''}</p>
    {missing?<p role="status">{missing}</p>:operatorView&&!saved?<p>No saved operator instruction is visible at this cutoff.</p>:
      operatorView&&saved?.kind==='pass'?<p>Passed · no operator order or fill.</p>:
      operatorView&&lastEvent?.reason==='PAIR_BUSY'?<p>Pair busy · instruction saved; another operator order or position occupied the slot. No order or fill.</p>:
      operatorView&&saved?.kind==='paper'&&!lastEvent?<p>Instruction saved · awaiting activation.</p>:null}
    {visiblePlan?.target&&<p aria-label="Displayed execution plan">Entry {price(visiblePlan.entry)} · Stop {price(visiblePlan.stop)} · Target {price(visiblePlan.target)} · Planned {visiblePlan.planned_R.toFixed(3)}R</p>}
    <p>Frozen swing {price(c.swing.price)} · identified {clock(c.swing.known,'America/New_York')} NY</p>
    {c.volume&&<p>Breakout ticks {c.volume.value} · previous 20 median {c.volume.median??'unavailable'} · {c.volume.passed?'pass':'fail'}</p>}
    <ol aria-label={sourceName+' events'}>{visibleEvents.map((e,i)=><li key={i}>{clock(e.at,'America/New_York')}{e.ms!=null?'.'+String(e.ms%1000).padStart(3,'0'):''} · {e.state}{e.reason?' · '+e.reason:''}{e.price!=null?' · '+price(e.price):''}{e.net_R!=null?' · '+e.net_R.toFixed(3)+'R':''}{e.price!=null && markerBar(e)!==Math.floor(e.at/(Number(tf)*60))*Number(tf)*60?' · marker on preceding candle':''}</li>)}</ol>
    {bound&&<MidnightStrategyChecks decision={c as StrategyCase}/>}
    <details><summary>Source candles, gates and quotes</summary><pre>{JSON.stringify(c,null,2)}</pre></details>
    {bound?null:c.operator?<p>Journal {c.operator.journal_id} · {c.operator.kind} {c.operator_events?.at(-1)?.state}</p>:<div className="midnight-actions">
    {ready&&<><label>Equity (USD)<Input type="number" min="1" value={equity} onChange={e=>setEquity(e.target.value)}/></label>
    <label>Risk (%)<Input type="number" min="0.01" max="2" step="0.01" value={risk} onChange={e=>setRisk(e.target.value)}/></label>
    <button onClick={()=>setManual(manual===null?[]:null)}>{manual===null?'Draw manual levels':'Use mechanical levels'}</button>
    {manual!==null&&manual.length<3&&<p>Pick {['entry','stop','target'][manual.length]} on the chart.</p>}
    <button disabled={saving||(manual!==null&&manual.length!==3)} onClick={()=>void act('paper')}>Place paper limit</button></>}
    <button disabled={saving} onClick={()=>void act('pass')}>Pass and journal</button></div>}
    {actionError&&<p role="alert">{actionError}</p>}</>}
    </aside></div></>}
  </section>;
}
