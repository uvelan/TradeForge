import {useEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {CandlestickChart,ChevronLeft,Maximize2,Minimize2,Pause,Play,Radio,RotateCcw,X} from 'lucide-react';
import {api} from './api';
import {PaperPlot,px,words,type Lane,type Point} from './PaperPlot';
import {Explain} from './MethodLibrary';
import './paperCharts.css';

type Frame={mode:'PAPER'|'SYNTHETIC';view:'SNAPSHOT'|'RESUME'|'REPLAY';cursor:string|null;
  at_ms:number;order_authority:false;state:string;events:Point[];lanes:Lane[]};
type Cut={demo:boolean;event?:string;receipt?:string};
const clock=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',day:'numeric',month:'short',year:'numeric',
  hourCycle:'h23',hour:'2-digit',minute:'2-digit',second:'2-digit'});
const time=(stamp:number)=>clock.format(stamp)+' IST';
const money=(v:number|null,c:string)=>v==null?'—':(v/100).toLocaleString('en-IN',{style:'currency',currency:c});
const rr=(v:number|null)=>v==null?'—':(v/10000).toFixed(2)+'R';
const key=(value:string)=>/^[a-f0-9]{64}$/.test(value);
function merge(old:Frame|undefined,data:Frame,cut:Cut){
  if(data.mode!==(cut.demo?'SYNTHETIC':'PAPER')||data.order_authority!==false||
    (!!(cut.receipt||cut.event)!==(data.view==='REPLAY'))||!Number.isSafeInteger(data.at_ms)||
    (data.cursor!==null&&!key(data.cursor))||data.lanes.length>4||
    new Set(data.lanes.map(l=>l.identity)).size!==data.lanes.length||
    data.lanes.some(l=>!key(l.identity)||![100,100000].includes(l.scale)||!Array.isArray(l.bars)||
      !Array.isArray(l.markers)||!Array.isArray(l.zones)||!Array.isArray(l.shadow)||
      l.bars.some((b,i)=>b.start_ms>=b.end_ms||(i>0&&l.bars[i-1].end_ms>b.start_ms)))||
    data.events.some((e,i)=>!key(e.receipt)||!key(e.id)||e.at_ms>data.at_ms||(i>0&&e.at_ms<data.events[i-1].at_ms)))
    throw Error();
  if(data.view==='RESUME'){
    if(!old||data.at_ms<old.at_ms||old.mode!==data.mode)throw Error();
    const kept=new Map(data.lanes.flatMap(l=>l.markers.map(m=>[m.id,m] as const)));
    const combined=new Map(old.events.filter(e=>kept.has(e.id)).map(e=>[e.id,kept.get(e.id)!]));
    for(const row of data.events)combined.set(row.id,row);
    return {...data,events:Array.from(combined.values()).slice(-200)};
  }
  return data;
}

function Tile({lane:l,ask,shadow,large,pick,toggle,stale,fixed}:{lane:Lane;ask:boolean;shadow:boolean;
  large:boolean;pick:(p:Point)=>void;toggle:()=>void;stale:boolean;fixed:boolean}){
  const summary=[
    ['Risk',money(stale?null:l.open_risk,l.currency)],['Realized',money(l.realized,l.currency)],
    ['Open P&L',money(stale?null:l.unrealized,l.currency)],['Plan → net',rr(l.planned_rr_bps)+' → '+rr(l.effective_rr_bps)],
    ['Attempts',l.attempts+' / '+l.max_attempts],['Wins',l.wins+' / '+l.win_target],
  ];
  return <article aria-label={l.symbol+' '+l.venue+' paper chart'} className="pb-tile">
    <div className="pb-row">
      <h3>{l.symbol}</h3><span className="pb-venue">{l.venue}</span>
      <span className="pb-muted">{l.source}</span>
      <span className="pb-stage" data-warn={!fixed&&(!l.fresh||stale)}>{words(l.status)}</span>
      <button type="button" aria-label={(large?'Show all charts':'Expand '+l.symbol+' '+l.venue)}
        onClick={toggle}>{large?<Minimize2 size={15}/>:<Maximize2 size={15}/>}</button>
    </div>
    <div className="pb-row pb-book">
      <strong>{px(l.bid,l.scale)}</strong><span> / {px(l.ask,l.scale)}</span>
      <span className="pb-muted">{words(l.strategy)} · M1</span>
      <small>{stale?'Disconnected':l.age_ms===null?'Unpriced':
        (fixed?'At cut · ':l.fresh?'Age · ':'Stale · ')+(l.age_ms/1000).toFixed(1)+'s'}</small>
    </div>
    <PaperPlot lane={l} ask={ask} shadow={shadow} large={large} pick={pick}/>
    <div className="pb-row pb-levels">
      <span>Entry {px(l.entry,l.scale)}</span><span>Stop {px(l.stop,l.scale)}</span><span>Target {px(l.target,l.scale)}</span>
      <span>Qty {l.quantity}</span>
    </div>
    {!!l.zones.length&&ask&&<small>Setup zones use bid prices.</small>}
    <dl className="pb-metrics">{summary.map(([label,value])=><div key={label}>
      <dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {l.reason&&<p className="pb-reason">{words(l.reason)}</p>}
    {large&&<>
      <p>{l.observed_ms?time(l.observed_ms):'No quote in this window'} · {l.targets} target exits</p>
      <p>{l.peers.length?l.peers.length+' peer observations':'No peer evidence for this rule'}
        {shadow&&!l.shadow.length?' · No shadow alternatives recorded':''}</p>
      <div className="pb-row">{l.markers.map(m=><button type="button" key={m.id}
        onClick={()=>pick(m)}>{words(m.stage)} {m.price!=null?px(m.price,l.scale):''}</button>)}</div>
    </>}
  </article>;
}

function Board({initial,close}:{initial:Cut;close:()=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const [cut,move]=useState(initial);
  const [frame,render]=useState<Frame>();
  const [focus,select]=useState<string>();
  const [ask,quote]=useState(false);
  const [shadow,alternatives]=useState(false);
  const [paused,pause]=useState(false);
  const [error,fail]=useState(false);
  const [chosen,choose]=useState<string>();
  const pinned=!!(cut.event||cut.receipt);
  const fixed=cut.demo||paused||pinned;
  function navigate(next:Cut,point?:Point){
    choose(point?.id);pause(false);fail(false);render(undefined);move(next);
  }
  function pick(point:Point){
    navigate({demo:cut.demo,receipt:point.receipt},point);
  }
  useEffect(()=>{dialog.current?.showModal();},[]);
  useEffect(()=>{
    if(paused)return;
    let live=true, timer:number, latest:Frame|undefined;
    async function load(){
      const params=new URLSearchParams({demo:String(cut.demo)});
      if(cut.receipt)params.set('receipt',cut.receipt);
      if(cut.event)params.set('event',cut.event);
      if(latest?.cursor)params.set('after',latest.cursor);
      try{
        const data=await api.get<Frame>('/markets/paper-charts?'+params,{signal:AbortSignal.timeout(8000)});
        if(!live)return;
        latest=merge(latest,data,cut);
        render(latest);fail(false);
      }catch{if(live){latest=undefined;fail(true);}}
      if(live&&!fixed)timer=window.setTimeout(load,2000);
    }
    timer=window.setTimeout(()=>void load(),0);
    return ()=>{live=false;window.clearTimeout(timer);};
  },[cut,paused,fixed]);
  const focused=frame?.lanes.find(l=>l.identity===focus);
  const lanes=focused?[focused]:frame?.lanes??[];
  const events=frame?.events.filter(e=>!focused||e.identity===focused.identity)??[];
  const currentMarkers=new Map(lanes.flatMap(l=>l.markers.map(m=>[m.id,m] as const)));
  const selected=events.find(e=>e.id===chosen||!!cut.event&&e.event_key===cut.event);
  const switchTo=(demo:boolean)=>{select(undefined);navigate({demo});};
  return <dialog className="pb-board" ref={dialog} onClose={close} aria-label="Paper charts"
    onKeyDown={e=>{if(e.key==='Escape')e.stopPropagation();}}>
    <header className="pb-row">
      <CandlestickChart size={22}/><h2>Paper charts</h2>
      <strong className="pb-mode">{cut.demo?'Synthetic demo':'Paper only'}</strong>
      <button type="button" className="pb-close" aria-label="Close paper charts" onClick={()=>dialog.current?.close()}><X size={18}/></button>
    </header>
    <div className="pb-row pb-tools">
      <button type="button" aria-pressed={!cut.demo&&!pinned} onClick={()=>switchTo(false)}><Radio size={15}/>Follow paper</button>
      <button type="button" aria-pressed={cut.demo} onClick={()=>switchTo(true)}>Four-symbol demo</button>
      {!cut.demo&&!pinned&&<button type="button" disabled={!frame} onClick={()=>pause(!paused)}>
        {paused?<Play size={14}/>:<Pause size={14}/>}{paused?'Resume view':'Freeze view'}</button>}
      {pinned&&<button type="button" onClick={()=>switchTo(cut.demo)}><ChevronLeft size={15}/>Back to latest</button>}
      <div className="pb-row pb-side" role="group" aria-label="Candle price">
        <button type="button" aria-pressed={!ask} onClick={()=>quote(false)}>Bid</button>
        <button type="button" aria-pressed={ask} onClick={()=>quote(true)}>Ask</button>
      </div>
      <label><input type="checkbox" checked={shadow} onChange={e=>alternatives(e.target.checked)}/>Shadow</label>
    </div>
    {error&&<div role="alert">Chart evidence unavailable. {frame?'The last view is stale.':'No verified chart for this selection.'}
      <button type="button" onClick={()=>navigate({...cut})}>Retry</button></div>}
    {!frame&&!error&&<p role="status">Checking local chart evidence…</p>}
    {frame&&<>
      <div className="pb-row pb-status">
        <span>{error?'Disconnected':pinned?'Receipt replay':paused?'Frozen view':cut.demo?'Simulated history':words(frame.state)}</span>
        <span>{time(frame.at_ms)}</span>
        <span>{frame.lanes.length} / 4 slots</span>
        {shadow&&!lanes.some(l=>l.shadow.length>0)&&<span>No shadow alternatives recorded</span>}
      </div>
      {!frame.lanes.length?<section className="pb-start">
        <h3>No paper slots to display</h3>
        <p>Set up observation and the paper worker under Data and practice. Or explore four simulated instruments.</p>
        <button type="button" onClick={()=>switchTo(true)}>Open simulated charts</button></section>:
      <div className="pb-body">
        <main className="pb-panels" data-large={!!focused||lanes.length===1}>
          {lanes.map(l=><Tile key={l.identity} lane={l} shadow={shadow} ask={ask} fixed={fixed}
            large={!!focused} stale={error} pick={pick} toggle={()=>select(focused?undefined:l.identity)}/>)}
        </main>
        <aside className="pb-trace" aria-label="Chart events">
          <h3>Decision history</h3>
          <p>{pinned?'Showing all actions recorded in the selected worker cycle.':'Select an event to rewind to its recorded evidence.'}</p>
          {selected&&<section className="pb-context">
            <strong>{selected.symbol} · {words(selected.stage)}</strong><p>{time(selected.at_ms)}</p>
            {selected.reason&&<p>{words(selected.reason)}</p>}
            {!!selected.deliveries.length&&<small>Delivery when recorded</small>}
            {selected.deliveries.map(d=><small key={d.channel}>{words(d.channel)} · {words(d.state)}</small>)}
            {selected.lesson&&<Explain id={selected.lesson} event={selected.event_key??undefined} label="Explain this stage"/>}
            <details><summary>Receipt</summary><code>{selected.receipt}</code></details>
          </section>}
          {!events.length&&<p>No recorded decisions in this window.</p>}
          {[...events].reverse().map(e=>{
            const lane=lanes.find(l=>l.identity===e.identity);
            const deliveries=(currentMarkers.get(e.id)??e).deliveries.filter(d=>!['DISABLED','FILTERED'].includes(d.state));
            return <button type="button" key={e.id} aria-pressed={selected?.id===e.id} onClick={()=>pick(e)}>
              <span><strong>{e.symbol}</strong> · {words(e.stage)}</span>
              {e.price!==null&&lane&&<span>{px(e.price,lane.scale)}</span>}
              <small>{time(e.at_ms)}</small>
              {!!deliveries.length&&<small>{deliveries.map(d=>words(d.channel)+' '+words(d.state)).join(' · ')}</small>}
            </button>;
          })}
        </aside>
      </div>}
      <footer>E entry · R reduction · X exit · Dashed vertical line for a gap · Hollow candle in progress.
        Realized results include posted fees. Open P&amp;L uses the closing side before exit costs.
        Freezing or replaying a view leaves the paper worker unchanged.</footer>
    </>}
  </dialog>;
}

export function ChartButton({event,label='Paper charts'}:{event?:string;label?:string}){
  const [opened,toggle]=useState(false);
  return <><button type="button" className="small-tool pb-launch" onClick={()=>toggle(true)}>
    {event?<RotateCcw size={14}/>:<CandlestickChart size={15}/>}{label}</button>
    {opened&&createPortal(<Board initial={{event,demo:false}} close={()=>toggle(false)}/>,document.body)}
  </>;
}
