import {PriceView} from '../PriceView';
import {useStudies} from '../StudiesPicker';
import {useCandleColors} from '../candleColors';
import { useId, useMemo, useState } from 'react';
import { useData } from '../useResearchData';
import { api } from '../api';
import { readDeskSetting, root, price, saveDeskSetting, stamp, useAction } from './model';
import type { Day, Bar, Scope } from './model';

type Point = { time: number; value: number };
type Drawing = { tool: string; a: Point; b: Point; cutoff: number; frame: number };
type Profile = { frame: number; zoom: number; layers: string[] };
const baseline: Profile = { frame: 1, zoom: 80, layers: ['EMA','VWAP'] };
const tones = ['#65b5ff','#ebbf72','#a890ed'];
function restore<T>(key: string, fallback: T): T {
  try { return JSON.parse(readDeskSetting(key) || 'null') ?? fallback; } catch { return fallback; }
}
function origin(day:Day,t:number) {
  return day.segments?.find(([a,b])=>a<=t&&t<b)?.[0]??day.start;
}
function group(bars: Bar[], frame: number, day:Day) {
  const out: (Bar & {count?:number})[] = [];
  let prev = 0;
  for (const [t,o,h,l,c,v] of bars) {
    const last = out.at(-1);
    const slot = (ms: number) => Math.floor((ms-origin(day,ms))/(frame*60000));
    if (last && t-prev===60000 && slot(t)===slot(last[0])) {
      last.count=(last.count??1)+1;
      last[2]=Math.max(last[2],h); last[3]=Math.min(last[3],l); last[4]=c; last[5]+=v;
    } else out.push([t,o,h,l,c,v]);
    prev=t;
  }
  return out;
}
function indicators(bars: Bar[], anchor: number) {
  let volume=0, weighted=0, ema=0, gain=0, loss=0, atr=0, fast=0, slow=0;
  return bars.map(([time,,high,low,c,v],i) => {
    const prev=bars[i-1]?.[4] ?? c;
    const delta=c-prev;
    const tr=Math.max(high-low,Math.abs(prev-high),Math.abs(prev-low));
    if (time >= anchor) { volume+=v; weighted+=(high+low+c)*v/3; }
    ema=i ? ema+(c-ema)*2/21 : c;
    fast=i ? fast+(c-fast)*2/13 : c;
    slow=i ? slow+(c-slow)*2/27 : c;
    gain=i<=14 ? gain+Math.max(delta,0)/14 : (gain*13+Math.max(delta,0))/14;
    loss=i<=14 ? loss+Math.max(-delta,0)/14 : (loss*13+Math.max(-delta,0))/14;
    atr=i<14 ? atr+tr/14 : (atr*13+tr)/14;
    return { EMA:i>=19?ema:null,VWAP:volume?weighted/volume:null, RSI:i>=14?(gain+loss?100*gain/(gain+loss):50):null,
      ATR:i>=13?atr:null,MACD:i>=25?fast-slow:null };
  });
}

export function Chart({ day,index,pane }: { day: Day; index: number;pane?:string }) {
  const colors = useCandleColors();
  const clip = 'view' + useId().replace(/[^a-z0-9]/gi,'');
  const legacyProfile='tf.chart.profile'+(pane?'.'+pane:'');
  const profile=legacyProfile+'.'+day.venue;
  const [config,set] = useState(() => restore(profile,restore(legacyProfile,pane?{...baseline,frame:5}:baseline)));
  const [tool,select] = useState('Inspect');
  const [hover,point] = useState<number>();
  const [draft,place] = useState<Point>();
  const store = 'tf.draw.' + day.id + '.' + day.symbol+(pane?'.'+pane:'');
  const [marks,draw] = useState(() => restore<Drawing[]>(store,[]));
  const [unsaved,setUnsaved]=useState(false);
  function saveSetting(key:string,value:string) {
    if(!saveDeskSetting(key,value))setUnsaved(true);
  }
  const [anchor,anchorAt] = useState(()=>Number(readDeskSetting(store+'.anchor'))||0);
  function saveAnchor(time:number){anchorAt(time);saveSetting(store+'.anchor',String(time));}
  const {frame,zoom,layers} = config;
  const active = (name:string) => layers.includes(name);
  const prefix = useMemo(() => day.bars.slice(0,index+1),[day,index]);
  const bars = useMemo(() => group(prefix,frame,day),[prefix,frame,day]);
  const complete=(b:Bar & {count?:number},n:number)=>(b.count??1)===n&&(b[0]-origin(day,b[0]))%(60000*n)===0
    &&!day.incomplete?.some(t=>b[0]<=t&&t<b[0]+n*60000)
    &&!(day.basis==='LIVE'&&b[0]+60000*n>prefix.at(-1)![0]);
  const prices=bars.map(([time,o,h,l,c,volume],i)=>({
    time,open:o/day.scale,high:h/day.scale,low:l/day.scale,close:c/day.scale,volume,
    partial:!complete(bars[i],frame),gap:i>0&&time-bars[i-1][0]>frame*60000
  }));
  const volume=bars.some(b=>b[5]>0)?day.basis==='TRADE'?'trade':'proxy':'none';
  const studies=useStudies(prices,profile+'.'+day.symbol,day.venue,volume);
  const values = indicators(bars,anchor<=(prefix.at(-1)?.[0]??0)?anchor:0);
  const visible = bars.slice(-zoom), offset=bars.length-visible.length;
  if (!visible.length) return <p>Waiting for usable prices…</p>;
  const hi = Math.max(...visible.map(b=>b[2])), lo = Math.min(...visible.map(b=>b[3]));
  const span = Math.max(1,hi-lo), peak=Math.max(1,...visible.map(b=>b[5]));
  const step = 822/Math.max(12,visible.length);
  const x=(i:number)=>14+(i+.5)*step, y=(v:number)=>20+310*(hi-v)/span;
  const bins=Array<number>(22).fill(0);
  for (const b of visible) bins[Math.min(21,Math.floor((b[4]-lo)/span*22))]+=b[5];
  const i=hover===undefined?visible.length-1:Math.min(visible.length-1,hover);
  const recent=bars.slice(Math.max(0,offset+i-20),offset+i+1);
  const travel=recent.slice(1).reduce((sum,b,j)=>sum+Math.abs(b[4]-recent[j][4]),0);
  const move=recent.at(-1)![4]-recent[0][4];
  const regime=recent.length<21?'Warm-up':travel&&Math.abs(move)/travel>=.4?
    (move>0?'Directional up':'Directional down'):'Range / mixed';
  const focus=visible[i], read=values[i+offset];
  const fixed=(v:number|null)=>price(v,day.scale);
  const save=(next:Drawing[])=>{draw(next);saveSetting(store,JSON.stringify(next));};
  const line=(k:'EMA'|'VWAP')=>visible.map((b,n)=>{
    const v=values[offset+n][k];
    return v==null?'':(n===0||values[offset+n-1][k]==null||b[0]-visible[n-1][0]>frame*60000?'M':'L')+x(n)+' '+y(v);
  }).join(' ');
  function mark(b:Point){
    if(tool==='Inspect')return;
    if(tool==='Anchor VWAP'){saveAnchor(b.time);select('Inspect');return;}
    if(!draft&&tool!=='Level'){place(b);return;}
    if(draft && (b.time<=draft.time || draft.time>prefix[index][0]))return;
    save([...marks.slice(-79),{tool,a:draft??b,b,cutoff:prefix[index][0],frame}]);place(undefined);select('Inspect');
  }
  const locate=(time:number)=>visible.findIndex(b=>b[0]===time);
  return <div className="mx-chart">
    {unsaved&&<p role="status">Chart changes could not be saved in this browser.</p>}
    <div className="md-inline">
      {[1,3,5,10,15,30,60].map(n=><button key={n} aria-pressed={frame===n} onClick={()=>{place(undefined);set({...config,frame:n});}}>{n===60?'1h':n+'m'}</button>)}
      {['EMA','VWAP','Profile','FVG'].map(k=><button key={k} aria-pressed={active(k)}
        onClick={()=>set({...config,layers:active(k)?layers.filter(t=>t!==k):[...layers,k]})}>{k}</button>)}
      <select value={tool} aria-label="Chart tool" onChange={e=>{select(e.target.value);place(undefined);}}>
        {['Inspect','Level','Trend','Ray','Fibonacci','Anchor VWAP'].map(k=><option key={k}>{k}</option>)}
      </select>
      <button onClick={()=>{if(draft)place(undefined);else save(marks.slice(0,-1));}}>Undo</button>
      <button onClick={()=>saveAnchor(0)}>Reset anchor</button>
      <button onClick={()=>saveSetting(profile,JSON.stringify(config))}>Save layout</button>
      {studies.picker}
    </div>
    {studies.error&&<small>{studies.error}</small>}
    <div className="md-readout"><strong>{day.symbol} · {day.provider} · through {stamp(day.venue,prefix.at(-1)![0],true)}</strong><span>{stamp(day.venue,focus[0])}</span>
      {['O','H','L','C'].map((k,n)=><span key={k}>{k} {fixed(focus[n+1])}</span>)}
      {!complete(focus,frame)&&<strong>Partial · display only</strong>}<span>Vol {focus[5].toLocaleString('en-IN')}</span><span>RSI 14 · {read.RSI?.toFixed(1)??'—'}</span>
      <span>ATR 14 · {fixed(read.ATR)}</span><span>EMA 20 · {fixed(read.EMA)}</span><span>VWAP · {fixed(read.VWAP)}</span><span>MACD 12/26 · {fixed(read.MACD)}</span><span>20-bar regime · {regime}</span>
    </div>
    <PriceView scope={profile+"."+day.symbol} label={day.symbol+" · "+frame+"m"} digits={Math.log10(day.scale)}
      format={t=>stamp(day.venue,t,true)} bars={prices} overlays={studies.lines} profile={studies.profile}>
    <div className="mx-plot"><svg className="md-chart" role="img" aria-label={day.symbol+' candle chart'} viewBox="0 0 960 425"
      tabIndex={0} onKeyDown={e=>{
        if(e.key==='ArrowRight'||e.key==='ArrowLeft'){
          e.preventDefault();point(Math.min(visible.length-1,Math.max(0,i+(e.key==='ArrowRight'?1:-1))));
        }
        if(e.key==='Enter'){e.preventDefault();mark({time:focus[0],value:focus[4]});}
        if(e.key==='Escape'){place(undefined);point(undefined);select('Inspect');}
      }} onBlur={()=>point(undefined)}
      onPointerLeave={()=>point(undefined)} onPointerMove={e=>{
        const rect=e.currentTarget.getBoundingClientRect();
        point(Math.max(0,Math.floor(((e.clientX-rect.left)*960/rect.width-14)/step)));
      }} onClick={e=>{
        const rect=e.currentTarget.getBoundingClientRect();
        const ix=Math.floor(((e.clientX-rect.left)*960/rect.width-14)/step);
        const h=(e.clientY-rect.top)*425/rect.height;
        if(!visible[ix]||h<20||h>330||tool==='Inspect')return;
        const b={time:visible[ix][0],value:Math.round(hi-(h-20)*span/310)};
        mark(b);
      }}>
      <defs><clipPath id={clip}><rect x="12" y="10" width="826" height="326"/></clipPath></defs>
      {[0,.25,.5,.75,1].map(v=><g key={v}><path d={'M12 '+(20+310*v)+' H838'} stroke="var(--tf-border-subtle)"/>
        <text x={846} y={25+310*v}>{fixed(hi-v*span)}</text></g>)}
      <g clipPath={'url(#'+clip+')'}>
      {active('Profile')&&bins.map((v,n)=>{
        const w=v*140/Math.max(1,...bins);return <rect key={n} x={838-w} y={330-(n+1)*310/22} width={w} height={13} fill="#46759a" opacity=".38"/>;
      })}
      {visible.map(([t,o,h,l,c],n)=>{
        const color=c>=o?colors.up:colors.down, width=Math.min(25,step*.68);
        const gap=n>0&&t-visible[n-1][0]>60000*frame;
        const ref=visible[n-2];
        const fvg=ref&&[ref,visible[n-1],visible[n]].every(b=>complete(b,frame))&&t-ref[0]===120000*frame&&(l>ref[2]||h<ref[3]);
        return <g key={t} opacity={complete(visible[n],frame)?1:0.52}>
          {gap&&<path d={'M'+(x(n)-step/2)+' 10 v325'} stroke="#fbb659" strokeDasharray="4 4"/>}
          {active('FVG')&&fvg&&<rect x={x(n-2)} y={y(l>ref[2]?l:ref[3])} width={step*3}
             height={Math.abs(y(l>ref[2]?l:ref[3])-y(l>ref[2]?ref[2]:h))} fill={color} opacity=".2"/>}
          <line x1={x(n)} x2={x(n)} y1={y(h)} y2={y(l)} stroke={color}/>
          <rect x={x(n)-width/2} width={width} y={Math.min(y(c),y(o))} height={Math.max(1.4,Math.abs(y(o)-y(c)))} fill={color}/>
        </g>;
      })}
      {(['EMA','VWAP'] as const).map((k,j)=>active(k)&&<path key={k} d={line(k)} fill="none" stroke={tones[j]} strokeWidth="1.7"/>)}
      {studies.lines.filter(l=>!l.pane).map(l=>{
        const vs=l.values.slice(offset);
        return l.markers?<g key={l.label}>{vs.map((v,n)=>v==null?null:<circle key={n} cx={x(n)} cy={y(v*day.scale)} r={4} fill={l.color}/>)}</g>:
          <path key={l.label} fill="none" stroke={l.color} strokeWidth="1.8" d={vs.map((v,n)=>v==null?'':(vs[n-1]==null||prices[n+offset].gap?'M':'L')+x(n)+' '+y(v*day.scale)).join(' ')}/>;
      })}
      {studies.profile?.map((b,n)=>{
        const w=140*b.volume/Math.max(1,...studies.profile!.map(p=>p.volume));
        return <rect key={n} x={838-w} y={y(b.price*day.scale)} width={w} height={5} fill="#65b5ff" opacity=".5"/>;
      })}
      {marks.map(({a,b,tool:k,cutoff,frame:createdFrame},j)=>{
        if(cutoff>prefix[index][0]||createdFrame!==frame)return null;
        const from=locate(a.time),to=locate(b.time);
        if(from<0||to<0)return null;
        const sy=y(a.value),ey=y(b.value);
        if(k==='Fibonacci')return <g key={j}>{[0,.236,.382,.5,.618,.786,1].map(f=>{
          const yy=ey+(sy-ey)*f;return <g key={f}><line x1={x(from)} x2="835" y1={yy} y2={yy} stroke="#ab8fea"/>
            <text x={x(from)} y={yy-3}>{Math.round(f*1000)/10}%</text></g>;
        })}</g>;
        return <line key={j} x1={k==='Level'?10:x(from)} y1={sy} x2={k==='Trend'?x(to):835}
          y2={k==='Ray'?sy+(ey-sy)*(835-x(from))/(x(to)-x(from)):ey} stroke="#e7b375" strokeWidth={2}/>;
      })}
      {draft&&locate(draft.time)>=0&&<circle cx={x(locate(draft.time))} cy={y(draft.value)} r={5} fill="white"/>}
      {hover!==undefined&&<path d={'M'+x(i)+' 10 V330 M10 '+y(focus[4])+' H838'} stroke="#90a9b9" strokeDasharray="4 4"/>}
      </g>
      {visible.map((b,n)=><g key={b[0]}><rect x={x(n)-step*.31} width={step*.62} y={390-b[5]*47/peak}
        opacity=".55" height={b[5]*47/peak} fill={b[4]>=b[1]?colors.up:colors.down}/>
        {n%Math.ceil(97/step)===0&&<text x={x(n)-7} y={414}>{stamp(day.venue,b[0]).slice(0,5)}</text>}</g>)}
    </svg></div>
    {studies.lines.map(l=>{
      const vs=l.values.slice(offset),values=vs.filter((v):v is number=>v!=null);
      const low=Math.min(...values),range=Math.max(...values)-low||1;
      return <div className="pv-study" key={l.label}>{l.label} · {vs[i]?.toFixed(3)??'—'}
        {l.pane&&!!values.length&&<svg viewBox="0 0 960 60" preserveAspectRatio="none" aria-label={l.label}>
          <path d={vs.map((v,n)=>v==null?'':(vs[n-1]==null||prices[n+offset].gap?'M':'L')+x(n)+' '+(56-52*(v-low)/range)).join(' ')} fill="none" stroke={l.color} strokeWidth="2"/>
        </svg>}
      </div>;
    })}
    </PriceView>
    <div className="md-inline"><label>Visible bars<input type="range" min={20} max={180} step={10} value={zoom}
      onChange={e=>set({...config,zoom:Number(e.target.value)})}/></label>
      {[1,5,15,60].map(n=>{
        const series=group(prefix,n,day);
        const closed=series.filter(b=>complete(b,n));
        const m=indicators(closed,0).at(-1);
        return <span key={n}>{n}m · {m?.EMA!=null?(closed.at(-1)![4]>m.EMA?'Above':'Below'):'—'} EMA20</span>;
      })}
    </div>
    <small>{draft?'Select a later endpoint. ':''}Use arrows on the chart to inspect, Enter to mark a close and Escape to cancel. Blue EMA20 · gold weighted typical price · profile bins use bar closes.
      {day.basis==='INDEX'?' Volume combines constituent stocks.':day.basis!=='TRADE'?' Volume may represent observations or tick activity.':''} Last interval can be partial.</small>
  </div>;
}

type PaperAccount={id:string;cursor:number;session:string;status:string;rules:{manual_paper?:boolean};
  pending:string[];positions:Record<string,{quantity:number;stop:number;manual_exit?:number}>};

function PaperControls({id,symbol,venue}:{id:string;symbol:string;venue:Scope["venue"]}) {
  const [revision,bump]=useState(0),[stop,edit]=useState(''),[notice,note]=useState('');
  const accounts=useData<PaperAccount[]>(root+'/forward?venue='+venue,revision,true);
  const {run,busy,error}=useAction();
  function stage(a:PaperAccount,action:string) {
    return run(async()=>{
      note('');
      await api.post(root+'/forward/'+a.id+'/instruction',{session:id,cursor:a.cursor,symbol,action,
        stop_paise:action==='TIGHTEN'?Number(stop):null});
      bump(n=>n+1);note(action==='CANCEL'?'Entry cancelled.':action+' staged for a later eligible quote.');
    });
  }
  return <div>
    {accounts?.data?.filter(a=>a.session===id&&a.status==='RUNNING'&&a.rules.manual_paper).map(a=>{
      const pos=a.positions[symbol];
      return <fieldset key={a.id} disabled={busy} className="md-inline">
        <legend>Paper only · {a.id.slice(0,8)} · {symbol} · sequence {a.cursor}</legend>
        {pos?<><span>{pos.quantity} shares · stop {price(pos.stop,100)}</span>
          <label>New stop in paise<input type="number" min={1} value={stop} onChange={e=>edit(e.target.value)}/></label>
          <button disabled={!stop||!!pos.manual_exit} onClick={()=>stage(a,'TIGHTEN')}>Tighten paper stop</button>
          <button disabled={!!pos.manual_exit} onClick={()=>stage(a,'EXIT')}>Exit paper position</button></>:
          a.pending.includes(symbol)?<button onClick={()=>stage(a,'CANCEL')}>Cancel paper entry</button>:
          <><button onClick={()=>stage(a,'BUY')}>Stage paper long</button>
          <button onClick={()=>stage(a,'SELL')}>Stage paper short</button></>}
      </fieldset>;
    })}
    {notice&&<p role="status">{notice}</p>}{(error||accounts?.error)&&<p role="alert">{error||accounts?.error}</p>}
  </div>;
}

export function LiveChart({ scope,id }: { scope: Scope; id:string }) {
  const data=useData<Day & {current:string;flagged:boolean;depth?:{buy_qty:number;sell_qty:number}}>(
    root+'/live/'+id+'?symbol='+encodeURIComponent(scope.symbol),0,true);
  const d=data?.data;
  if(!d?.bars.length)return <p>{data?.error || 'Awaiting usable quotes…'}</p>;
  return <><small>{d.current} · rolling 4,096 observations · partial edges
    {d.flagged?' · interruptions detected':''}{d.depth?' · best bid / ask size '+d.depth.buy_qty+' / '+d.depth.sell_qty:''}</small>
    {scope.venue!=='FX'&&d.current==='RUNNING'&&<PaperControls key={id+scope.symbol} id={id} symbol={scope.symbol} venue={scope.venue}/>}
    <Chart key={id+scope.symbol} day={d} index={d.bars.length-1}/></>;
}
