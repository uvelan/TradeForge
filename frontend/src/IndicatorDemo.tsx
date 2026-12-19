import {useEffect, useRef, useState} from 'react';
import {ChevronLeft, ChevronRight, Pause, Play, RotateCcw} from 'lucide-react';
import {api} from './api';
import './indicator-demo.css';

type Lesson = {id:string; revision:string};
type Bar = {time:number; open:number; high:number; low:number; close:number};
type Frame = Lesson & {
  step:number; cutoff:number; caption:string; mode:'SYNTHETIC'; order_authority:false;
  bars:Bar[];
  series:{name:string; points:{time:number; value:number}[]}[];
  markers:{time:number; label:string}[];
};
const stages = ['Setup','Waiting','Worked example','Follow-up'];
const colors = ['var(--tf-warn)','var(--tf-info)','#dcadff'];
const dashes = [undefined,'6 3','2 3'];
const iso = (seconds:number) => new Date(seconds*1000).toISOString();
const utc = (seconds:number) => iso(seconds).slice(0,19).replace('T',' ');
const short = (n:number) => String(Number(n.toFixed(3)));
const reading = (s:Frame['series'][number], time:number) => s.points.find(p=>p.time===time)?.value;

// Never display a cross-lesson response or draw a point detached from a visible bar.
function valid(f:Frame, lesson:Lesson, step:number){
  const label = (s:string) => typeof s==='string' && s.trim() && s.length<=320;
  const time = (n:number) => Number.isSafeInteger(n) && n>0 && n<1e10;
  const value = (n:number) => Number.isFinite(n) && Math.abs(n)<1e9;
  if(f.mode!=='SYNTHETIC' || f.order_authority!==false || f.id!==lesson.id || f.revision!==lesson.revision ||
    f.step!==step || !time(f.cutoff) || !label(f.caption) || !Array.isArray(f.bars) || !f.bars.length ||
    f.bars.length>120 || !Array.isArray(f.markers) || f.markers.length>3 ||
    !Array.isArray(f.series) || f.series.length>3) return false;
  const opens = new Set(f.bars.map(b=>b.time));
  return f.bars.every((b,i)=>time(b.time) && b.time<f.cutoff && (!i || b.time>f.bars[i-1].time) &&
    [b.low,b.open,b.close,b.high].every(value) && b.low>0 &&
    b.low<=Math.min(b.open,b.close) && b.high>=Math.max(b.open,b.close)) &&
    f.markers.every(m=>opens.has(m.time) && label(m.label)) &&
    new Set(f.series.map(s=>s.name)).size===f.series.length &&
    f.series.every(s=>label(s.name) && Array.isArray(s.points) && s.points.length && s.points.length<=opens.size &&
      s.points.every((p,i)=>opens.has(p.time) && value(p.value) && (!i || p.time>s.points[i-1].time)));
}

function scale(values:number[], top:number, bottom:number) {
  const lo = Math.min(...values), hi = Math.max(...values);
  const extent = hi===lo ? 1 : 0;
  const min = lo-extent, max = hi+extent;
  return {top,bottom,ticks:[max,(min+max)/2,min], y:(n:number)=>bottom-(n-min)*(bottom-top)/(max-min)};
}

function Plot({frame}:{frame:Frame}){
  const {id,bars,series,markers} = frame;
  const chart = useRef<SVGSVGElement>(null);
  const [width,resize] = useState(500);
  const [index,select] = useState(bars.length-1);
  useEffect(()=>{
    const observer = new ResizeObserver(([entry])=>resize(Math.max(220,Math.floor(entry.contentRect.width))));
    observer.observe(chart.current!);
    return ()=>observer.disconnect();
  },[]);
  const b = bars[index];
  const left = 14, right = width-58;
  const band = (right-left)/bars.length;
  const center = (i:number) => left+(i+.5)*band;
  const byTime = new Map(bars.map((bar,i)=>[bar.time,center(i)]));
  const body = Math.max(2,Math.min(22,band*.59));
  const values = series.flatMap(s=>s.points.map(p=>p.value));
  const bounded = ['indicator.rsi','indicator.adx','indicator.stochastic','indicator.stochrsi'].includes(id);
  const separate = bounded || ['indicator.macd','indicator.roc','indicator.atr','indicator.natr','indicator.cci'].includes(id);
  const top = markers.length>0 ? (band<20 && markers.length>1 ? 54 : 34) : 22;
  const price = scale([...bars.flatMap(c=>[c.low,c.high]), ...(separate ? [] : values)],top,top+142);
  const indicator = separate && values.length
    ? scale(bounded ? [0,100,...values] : [0,...values],price.bottom+42,price.bottom+126) : null;
  const study = indicator ?? price;
  const height = study.bottom+36;
  const dated = iso(bars[0].time).slice(0,10)!==iso(bars.at(-1)!.time).slice(0,10);
  const stamp = (time:number) => dated ? utc(time).slice(5,16) : utc(time).slice(11,16);
  const grid = (axis:ReturnType<typeof scale>) => axis.ticks.map(tick=>
    <g key={tick}>
      <line x1={left} x2={right} y1={axis.y(tick)} y2={axis.y(tick)} stroke="var(--tf-border-default)"/>
      <text x={right+6} y={axis.y(tick)+4}>{short(tick)}</text>
    </g>);
  return <>
    <svg ref={chart} className="idemo-plot" role="img" height={height} viewBox={'0 0 '+width+' '+height}
      aria-label={bars.length+' synthetic candle'+(bars.length===1?'':'s')+(indicator?' with separate indicator pane':'')+
        '. Bar open times in UTC. Use the candle slider or exact chart values for details.'}
      onClick={e=>{
        const x = (e.clientX-e.currentTarget.getBoundingClientRect().left)*width/e.currentTarget.clientWidth;
        select(Math.max(0,Math.min(bars.length-1,Math.floor((x-left)/band))));
      }}>
      {grid(price)}
      {indicator && <g>
        <text x={left} y={indicator.top-14}>{series.map(s=>s.name).join(' · ')}</text>
        {grid(indicator)}
      </g>}
      <line x1={center(index)} x2={center(index)} y1={top-8} y2={study.bottom+7}
        stroke="var(--tf-text-secondary)" strokeDasharray="3 3"/>
      {bars.map((bar,i)=>{
        const color = bar.close>bar.open?'var(--tf-bull)':bar.close<bar.open?'var(--tf-bear)':'currentColor';
        const open = price.y(bar.open), close = price.y(bar.close);
        return <g key={bar.time} stroke={color}>
          <line x1={center(i)} x2={center(i)} y1={price.y(bar.low)} y2={price.y(bar.high)} strokeWidth="1.5"/>
          <rect x={center(i)-body/2} width={body} y={Math.min(open,close)} height={Math.max(1,Math.abs(open-close))}
            fill={bar.close>bar.open?'var(--tf-bg-input)':color} strokeWidth="1.5"/>
        </g>;
      })}
      {series.map(({name,points},i)=><g key={name} fill={colors[i]}>
        {name==='Histogram' ? points.map(p=>
          <rect key={p.time} x={byTime.get(p.time)!-body/2} width={body} y={study.y(Math.max(0,p.value))}
            height={Math.max(1,Math.abs(study.y(p.value)-study.y(0)))}/>) :
          <polyline fill="none" stroke={colors[i]} strokeDasharray={dashes[i]} strokeWidth={2}
            points={points.map(p=>byTime.get(p.time)+','+study.y(p.value)).join(' ')}/>}
        {points.filter(p=>p.time===b.time || p===points.at(-1)).map(p=>
          <circle key={p.time} cx={byTime.get(p.time)} cy={study.y(p.value)} r={5-i}
            stroke="var(--tf-bg-input)" strokeWidth={1}/>)}
      </g>)}
      {markers.map((m,i)=>{
        const x = byTime.get(m.time)!;
        const y = 13+(band<20 ? (i%2)*19 : 0);
        return <g key={i}>
          <line x1={x} x2={x} y1={y} y2={top-3} stroke="var(--tf-accent)"/>
          <circle cx={x} cy={y} r={9} fill="var(--tf-accent)"/>
          <text x={x} y={y+4} textAnchor="middle" fill="var(--tf-text-on-accent)">{i+1}</text>
        </g>;
      })}
      <text x={left} y={height-10}>{stamp(bars[0].time)}</text>
      {bars.length>1 && <text x={right} y={height-10} textAnchor="end">{stamp(bars.at(-1)!.time)}</text>}
    </svg>
    <div className="idemo-readout">
      <label>Inspect candle {index+1} of {bars.length}
        <input type="range" aria-label="Inspect candle" aria-valuetext={'Candle '+(index+1)+' at '+utc(b.time)+' UTC'}
          min={1} max={bars.length} value={index+1} disabled={bars.length===1} onChange={e=>select(e.target.valueAsNumber-1)}/>
      </label>
      <div aria-live="polite" aria-atomic="true">
        <span>Opened {utc(b.time)} UTC</span>
        <div>O {b.open} · H {b.high} · L {b.low} · C {b.close}</div>
        <div className="idemo-key">{series.map((s,i)=>
          <span key={s.name} style={{color:colors[i]}}>{s.name} {shortOrBlank(reading(s,b.time))}</span>)}</div>
      </div>
    </div>
    {markers.length>0 && <ol className="idemo-events">{markers.map((m,i)=>
      <li key={i}>{m.label} · bar opened {stamp(m.time)} UTC</li>)}</ol>}
  </>;
}

function shortOrBlank(n:number|undefined){
  return n===undefined ? '—' : short(n);
}

function ExactValues({frame}:{frame:Frame}){
  return <details className="idemo-values">
    <summary>Exact chart values</summary>
    <div role="region" aria-label="Scrollable chart data" tabIndex={0}>
      <table>
        <caption>Closed candles and readings · — means no reading on that bar</caption>
        <thead><tr>
          {['Opened (UTC)','Open','High','Low','Close',...frame.series.map(s=>s.name),'Event'].map((name,i)=>
            <th key={i} scope="col">{name}</th>)}
        </tr></thead>
        <tbody>{frame.bars.map(b=><tr key={b.time}>
          <th scope="row">{utc(b.time)}</th>
          <td>{b.open}</td><td>{b.high}</td><td>{b.low}</td><td>{b.close}</td>
          {frame.series.map(s=><td key={s.name}>{reading(s,b.time)??'—'}</td>)}
          <td>{frame.markers.filter(m=>m.time===b.time).map(m=>m.label).join(', ')||'—'}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </details>;
}

function Playback({id,revision,owner}:Lesson & {owner:Document}){
  const [step,move] = useState(0);
  const [playing,play] = useState(false);
  const [result,setResult] = useState<Frame|'failed'>();
  const [visible,show] = useState(()=>!owner.hidden);
  const pending = useRef<AbortController|null>(null);
  useEffect(()=>{
    const visibility = ()=>{
      if(owner.hidden){pending.current?.abort();play(false);}
      show(!owner.hidden);
    };
    owner.addEventListener('visibilitychange',visibility);
    return ()=>owner.removeEventListener('visibilitychange',visibility);
  },[owner]);
  useEffect(()=>{
    if(!visible || owner.hidden || result) return;
    const controller = new AbortController();
    pending.current = controller;
    const query = new URLSearchParams({id,step:String(step),revision});
    api.get<Frame>('/markets/methods/indicator-demo?'+query,{signal:controller.signal}).then(f=>{
      if(controller.signal.aborted) return;
      if(!valid(f,{id,revision},step)) throw Error();
      setResult(f);
    }).catch(()=>{
      if(!controller.signal.aborted){play(false);setResult('failed');}
    });
    return ()=>controller.abort();
  },[id,revision,step,visible,result,owner]);
  useEffect(()=>{
    if(!playing || !result || result==='failed' || !visible) return;
    if(step===3){play(false);return;}
    const timer = window.setTimeout(()=>{
      if(!owner.hidden){setResult(undefined);move(step+1);}
    },4000);
    return ()=>window.clearTimeout(timer);
  },[playing,result,step,visible,owner]);
  const jump = (next:number,auto=false)=>{
    play(auto);
    if(next!==step){pending.current?.abort();setResult(undefined);move(next);}
  };
  const ready = result && result!=='failed' ? result : undefined;
  return <section aria-label="Synthetic indicator chart" className="idemo">
    <div className="idemo-stage">
      <strong>{stages[step]} · {step+1} of 4</strong>
      <small>Synthetic · No orders</small>
    </div>
    <div className="idemo-controls">
      <button type="button" disabled={!step} onClick={()=>jump(0)} aria-label="Restart chart">
        <RotateCcw aria-hidden size={15}/>Restart</button>
      <button type="button" disabled={!step} onClick={()=>jump(step-1)} aria-label="Previous chart step">
        <ChevronLeft aria-hidden size={15}/>Back</button>
      <button type="button" className="ml-accent" disabled={!ready && !playing}
        onClick={()=>playing?play(false):jump(step===3?0:step,true)} aria-label={playing?'Pause chart':step===3?'Replay chart':'Play chart'}>
        {playing?<Pause aria-hidden size={15}/>:<Play aria-hidden size={15}/>}
        {playing?'Pause':step===3?'Replay':'Play'}</button>
      <button type="button" disabled={!ready || step===3} onClick={()=>jump(step+1)} aria-label="Next chart step">
        Next<ChevronRight aria-hidden size={15}/></button>
    </div>
    {result==='failed' ? <div role="alert">
      This chart could not be verified. Retry or reopen the lesson.
      <button type="button" onClick={()=>setResult(undefined)}>Retry chart</button>
    </div> : ready ? <>
      <div role="status">
        <time dateTime={iso(ready.cutoff)}>Cutoff {utc(ready.cutoff)} UTC</time>
        <p>{ready.caption}</p>
      </div>
      <div onPointerDown={()=>play(false)} onKeyDown={()=>play(false)} onClick={()=>play(false)}>
        <Plot key={step} frame={ready}/>
        <small>Hollow candles rose, filled candles fell. A flat body means the open and close match.</small>
        <ExactValues frame={ready}/>
      </div>
    </> : <div role="status">Loading synthetic candles…</div>}
  </section>;
}

export function IndicatorDemo({id,revision}:Lesson){
  const [open,toggle] = useState<Document>();
  return <details className="idemo-panel" onToggle={e=>toggle(e.currentTarget.open?e.currentTarget.ownerDocument:undefined)}>
    <summary>Play indicator chart</summary>
    {open && <Playback key={id+revision} id={id} revision={revision} owner={open}/>}
  </details>;
}
