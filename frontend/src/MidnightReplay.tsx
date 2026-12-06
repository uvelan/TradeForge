import {useEffect, useState} from 'react';
import {api} from './api';
import {CandleChart, Select, type ChartLevel} from './components';
import type {Drawing} from './Drawings';
import type {Candle} from './types';
import './midnightReplay.css';

type Zone={side:string;lo:number;hi:number;known:number;sources:number[]};
type Event={at:number;state:string;reason?:string;net_R?:number;ms?:number;price?:number;side?:string;quote?:{row:number;bid:number;ask:number;ms:number}};
type Plan={entry:number;stop:number;target:number;risk:number;planned_R:number};
type Case={id:string;branch:string;arm:number;decision?:number;zone?:Zone;entry_gap?:Zone;
  swing:{known:number;t:number;price:number};mss?:{at:number;broken:number;bar:{t:number}};volume?:{value:number;median:number;passed:boolean};
  context:Record<string,number>;gates?:Record<string,string>;hypothesis?:unknown;plan?:Plan;events:Event[];
  operator?:{kind:string;journal_id:string;plan?:Plan};operator_events?:Event[]};
type Frame={start:number;end:number;cutoff:number;candles:Candle[];cases:Case[];coverage:{midnight:number|null;first_missing:number|null;zones:Zone[]};
  feed:string;partition:string;availability:string;calendar:string};
// Owner-provided drawings for post-session comparison only. Never sent to the evaluator.
const referenceMarks=[
  {label:'FP Markets · GBP short',pair:'GBPUSD',levels:[134059,134108,133961]},
  {label:'OANDA · AUD short',pair:'AUDUSD',levels:[70360,70400,70280]},
  {label:'OANDA · AUD reversal long',pair:'AUDUSD',levels:[70252,70212,70355]},
];
const price=(n:number)=>(n/100000).toFixed(5);
function clock(t:number,zone:string){return new Intl.DateTimeFormat('en-GB',{timeZone:zone,hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}).format(t*1000);}
export function MidnightJournalLink({value}:{value:string}){
  return /^\/\?midnight=(AUDUSD|GBPUSD)\/\d{4}-\d{2}-\d{2}\/(strict|baseline)&case=[0-9a-f]{20}&at=\d+$/.test(value)
    ? <a href={value}>Reopen decision candle</a> : <>{value}</>;
}
export function MidnightReplay({onClose}:{onClose:()=>void}){
  const initial=new URLSearchParams(location.search);
  const [initPair,initDay,initVariant]=(initial.get('midnight')??'GBPUSD/2026-06-12/strict').split('/');
  const [pair,setPair]=useState(initPair),[day,setDay]=useState(initDay),[variant,setVariant]=useState(initVariant);
  const [at,setAt]=useState<number|undefined>(Number(initial.get('at'))||undefined);
  const [selected,setSelected]=useState(initial.get('case')??'');
  const [tf,setTf]=useState(initial.get('tf')==='15'?'15':'3');
  const [reference,setReference]=useState('');
  const [show,setShow]=useState(true),[revision,refresh]=useState(0);
  const [loaded,setLoaded]=useState<{key:string;data?:Frame;error?:string}>();
  const [actionError,setActionError]=useState(''),[saving,setSaving]=useState(false);
  const [manual,setManual]=useState<number[]|null>(null);
  const [equity,setEquity]=useState('10000'),[risk,setRisk]=useState('0.5');
  const path='/midnight/'+[pair,day,variant].map(encodeURIComponent).join('/');
  const query=path+'?frame_minutes='+tf+(at===undefined?'':'&at='+at);
  useEffect(()=>{let current=true; api.get<Frame>(query).then(data=>{if(current)setLoaded({key:query,data});})
    .catch(e=>{if(current)setLoaded({key:query,error:e.message});});return()=>{current=false;};},[query,revision]);
  const current=loaded?.key===query;
  const previous=loaded?.key.split('?')[0]===path?loaded.data:undefined;
  const frame=current?loaded?.data:previous&&at!==undefined?{...previous,cutoff:at,
    candles:previous.candles.filter(b=>(b.available_at??Infinity)<=at),cases:[],
    coverage:{midnight:null,first_missing:null,zones:[]}}:undefined;
  const cases=frame?.cases??[];
  const c=selected?cases.find(c=>c.id===selected):cases.at(-1);
  const cutoff=frame?.cutoff??at;
  useEffect(()=>{const url=new URL(location.href);url.searchParams.set('midnight',[pair,day,variant].join('/'));
    if(at!==undefined)url.searchParams.set('at',String(at));else url.searchParams.delete('at');
    if(selected)url.searchParams.set('case',selected);else url.searchParams.delete('case');
    url.searchParams.set('tf',tf);history.replaceState(null,'',url);
  },[pair,day,variant,at,selected,tf]);
  function reset(){setReference('');setAt(undefined);setSelected('');setManual(null);setActionError('');}
  function move(t:number){setAt(t);setManual(null);setActionError('');}
  const levels:ChartLevel[]=[];
  function level(id:string,n:number|undefined,label:string,color:string){if(n!==undefined)levels.push({id,price:n/100000,label,color});}
  if(frame?.coverage.midnight!=null)level('midnight',frame.coverage.midnight,'NY midnight','#9aa8bf');
  if(c){
    level('pivot',c.swing.price,c.mss?'MSS · broken swing':'Frozen swing','#d5a6ff');
    if(c.plan?.target){level('entry',c.plan.entry,'Entry','#74baff');level('stop',c.plan.stop,'Stop','#ef8996');level('target',c.plan.target,'Target','#63ccb2');}
  }
  const referenceAvailable=Boolean(frame&&day==='2026-06-12'&&frame.cutoff>=frame.end+60);
  const mark=referenceAvailable?referenceMarks.find(x=>x.label===reference&&x.pair===pair):undefined;
  mark?.levels.forEach((n,i)=>level('reference'+i,n,'Marked '+['entry','stop','target'][i],'#e9c378'));
  manual?.forEach((n,i)=>level('manual'+i,n,'Manual '+['entry','stop','target'][i],'#e9c378'));
  const drawings:Drawing[]=[];
  function drawing(id:string,kind:Drawing['kind'],label:string,color:string,anchors:{time:number;price:string}[]){
    drawings.push({id,kind,label,color,anchors,visible:true,locked:true,created_at:0,updated_at:0});
  }
  function paint(z:Zone,label:string,color:string){drawing(label+z.known,'rectangle',label,color,[
    {time:z.sources[2],price:price(z.lo)},{time:Math.max(z.sources[2],frame?.candles.at(-1)?.time??z.sources[2]),price:price(z.hi)}]);}
  if(c?.zone)paint(c.zone,'15m FVG','#ab93f9');
  else if(frame?.coverage.zones.at(-1))paint(frame.coverage.zones.at(-1)!,'15m FVG','#ab93f9');
  if(c?.entry_gap)paint(c.entry_gap,'3m FVG','#55c9c5');
  if(c?.mss)drawing('mss','vertical','MSS close','#c998ee',[{time:c.mss.bar.t,price:price(c.swing.price)}]);
  for(const e of c?.events??[])if(e.state==='filled'&&e.price)drawing('retest','text','Retest / fill','#6cd8b2',[{time:Math.floor(e.at/(Number(tf)*60))*Number(tf)*60,price:price(e.price)}]);
  async function act(kind:'pass'|'paper'){
    if(!c||!frame)return;setSaving(true);setActionError('');
    try{await api.post(path,{kind,case:c.id,at:frame.cutoff,levels:kind==='paper'?manual:null,equity:Number(equity),risk_pct:Number(risk)});refresh(n=>n+1);}
    catch(e){setActionError((e as Error).message);}finally{setSaving(false);}
  }
  const ready=c?.decision===cutoff&&c?.events.some(e=>e.state==='qualified');
  return <section className="midnight-replay terminal-suite" aria-label="Midnight FVG replay" data-ready={Boolean(current&&frame)} data-cutoff={frame?.cutoff}>
    <header className="terminal-suite-header"><h1>Midnight FVG</h1><button className="small-tool" onClick={onClose}>Return to workspace chart</button></header>
    <div className="midnight-toolbar"><label>Instrument<Select label="Replay instrument" value={pair} options={['GBPUSD','AUDUSD']} onChange={p=>{reset();setPair(p);}}/></label>
    <label>NY session<input type="date" value={day} min="2025-12-01" max="2026-11-30" onChange={e=>{reset();setDay(e.target.value);}}/></label>
    <label>Workflow<select value={variant} onChange={e=>{reset();setVariant(e.target.value);}}><option value="strict">Owner strict · structural target</option><option value="baseline">Chart baseline · 2R</option></select></label>
    <label>Timeframe<Select label="Replay timeframe" value={tf} options={['3','15']} onChange={setTf}/></label>
    <button className="small-tool" aria-pressed={show} onClick={()=>setShow(x=>!x)}>Evidence overlays</button></div>
    {loaded?.key===query&&loaded.error?<p role="alert">{loaded.error}</p>:!frame?<p role="status">Loading pinned quotes…</p>:<>
    <div className="midnight-grid"><section className="midnight-plot" aria-label="Playbook chart">
    <header><strong>{pair} · M{tf}</strong><span>{day} · {clock(frame.cutoff,'America/New_York')} NY · {clock(frame.cutoff,'Asia/Kolkata')} IST</span></header>
    <CandleChart candles={frame.candles} symbol={pair} timeframe={'M'+tf} height={420} precision={5} levels={show?levels:[]} drawings={show?drawings:[]}
      drawMode={manual!==null&&manual.length<3} onAddLevel={p=>{if(manual&&manual.length<3)setManual([...manual,Math.round(p*1e5)]);}}/>
    <div className="midnight-transport"><button aria-label="Previous candle" disabled={frame.cutoff<=frame.start+180} onClick={()=>move(Math.max(frame.start+180,frame.cutoff-Number(tf)*60))}>←</button>
      <input type="range" aria-label="Replay cutoff" min={frame.start+180} max={frame.end+60} step={1} value={frame.cutoff} onChange={e=>move(Number(e.target.value))}/>
      <button aria-label="Next candle" disabled={frame.cutoff>=frame.end+60} onClick={()=>move(Math.min(frame.end+60,frame.cutoff+Number(tf)*60))}>→</button></div>
    {referenceAvailable&&<label>Post-session reference drawing<select aria-label="Post-session reference drawing" value={reference} onChange={e=>setReference(e.target.value)}><option value="">Choose a supplied plan</option>{referenceMarks.filter(x=>x.pair===pair).map(x=><option key={x.label}>{x.label}</option>)}</select></label>}
    {mark&&<p>Manual reference · Entry {price(mark.levels[0])} · Stop {price(mark.levels[1])} · Target {price(mark.levels[2])} · {Number((Math.abs(mark.levels[2]-mark.levels[0])/Math.abs(mark.levels[0]-mark.levels[1])).toFixed(3))}R</p>}
    <small>{frame.feed} · bid candles · {frame.availability}</small></section>
    <aside className="midnight-evidence" aria-label="Decision evidence"><h2>Decision evidence</h2>
    {variant==='strict'&&<p>NO TRADE · Archived news coverage unavailable</p>}
    {frame.coverage.first_missing!==null&&<p>Coverage interrupted at {clock(frame.coverage.first_missing,'America/New_York')} NY</p>}
    <label>Visible setup<select value={c?.id??''} onChange={e=>{setSelected(e.target.value);setManual(null);}}><option value="">Select a visible setup</option>
    {cases.map(x=><option value={x.id} key={x.id}>{clock(x.arm,'America/New_York')} · {x.branch}</option>)}</select></label>
    {!c?<p>No selected setup is knowable at this cutoff.</p>:<>
    <strong>{c.branch.toUpperCase()} · {c.id}</strong>
    <p>Frozen swing {price(c.swing.price)} · identified {clock(c.swing.known,'America/New_York')} NY</p>
    {c.volume&&<p>Breakout ticks {c.volume.value} · previous 20 median {c.volume.median??'unavailable'} · {c.volume.passed?'pass':'fail'}</p>}
    <ol>{c.events.map((e,i)=><li key={i}>{clock(e.at,'America/New_York')} · {e.state}{e.reason?' · '+e.reason:''}{e.net_R!=null?' · '+e.net_R.toFixed(3)+'R':''}</li>)}</ol>
    <details><summary>Source candles, gates and quotes</summary><pre>{JSON.stringify(c,null,2)}</pre></details>
    {c.operator?<p>Journal {c.operator.journal_id} · {c.operator.kind} {c.operator_events?.at(-1)?.state}</p>:<div className="midnight-actions">
    {ready&&<><label>Equity (USD)<input type="number" min="1" value={equity} onChange={e=>setEquity(e.target.value)}/></label>
    <label>Risk (%)<input type="number" min="0.01" max="2" step="0.01" value={risk} onChange={e=>setRisk(e.target.value)}/></label>
    <button onClick={()=>setManual(manual===null?[]:null)}>{manual===null?'Draw manual levels':'Use mechanical levels'}</button>
    {manual!==null&&manual.length<3&&<p>Pick {['entry','stop','target'][manual.length]} on the chart.</p>}
    <button disabled={saving||(manual!==null&&manual.length!==3)} onClick={()=>void act('paper')}>Place paper limit</button></>}
    <button disabled={saving} onClick={()=>void act('pass')}>Pass and journal</button></div>}
    {actionError&&<p role="alert">{actionError}</p>}</>}
    </aside></div></>}
  </section>;
}
