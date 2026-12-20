import {useId,useMemo,useRef,useState,type ReactNode} from 'react';
import {CandlestickChart,ChartLine,Settings2} from 'lucide-react';
import {useCandleColors} from './candleColors';
import {chartTypes,hasCandles,projectPrices,type ChartPreferences,type ChartType,type PriceBar} from './priceProjection';
import './priceView.css';

export function usePriceMode(scope:string,ohlc=true,initial:ChartType=ohlc?'Candlestick':'Line'){
  const key='tf.price.v1.'+scope;
  const [saved,store]=useState<{key:string;p:ChartPreferences}>();
  const prefs=useMemo(()=>{
    if(saved?.key===key)return saved.p;
    const fallback:ChartPreferences={mode:initial,box:0,reversal:3};
    try{
      const p=JSON.parse(localStorage.getItem(key)??'null');
      if(chartTypes.includes(p?.mode)&&Number.isFinite(p.box)&&p.box>=0&&Number.isInteger(p.reversal)&&p.reversal>=1&&p.reversal<=10)return p as ChartPreferences;
    }catch{/* Storage can be disabled. */}
    return fallback;
  },[key,initial,saved]);
  const [failed,setFailed]=useState(false);
  function change(patch:Partial<ChartPreferences>){
    const p={...prefs,...patch};store({key,p});
    try{localStorage.setItem(key,JSON.stringify(p));setFailed(false);}catch{setFailed(true);}
  }
  const mode=!ohlc&&prefs.mode==='Candlestick'?'Line':prefs.mode;
  return {prefs:{...prefs,mode},ohlc,change,failed};
}
type Control=ReturnType<typeof usePriceMode>;
export function ModePicker({control,compact=false}:{control:Control;compact?:boolean}){
  const {prefs,change,ohlc,failed}=control;
  const synthetic=prefs.mode==='Renko'||prefs.mode==='Point & Figure';
  const dialog=useRef<HTMLDialogElement>(null);
  return <span className="pv-mode" data-compact={compact}>
    <label title={ohlc?'Chart type':'Load open, high, low and close history for candles.'}>
      {prefs.mode==='Line'?<ChartLine size={15}/>:<CandlestickChart size={15}/>}
      <select aria-label="Chart type" value={prefs.mode} onChange={e=>{
        const mode=e.target.value as ChartType;
        change({mode});
        if(!ohlc&&!prefs.box&&mode!=='Line')dialog.current?.showModal();
      }}>{chartTypes.map(t=><option key={t} value={t} disabled={!ohlc&&t==='Candlestick'}>{t}{!ohlc&&t==='Candlestick'?' · OHLC required':''}</option>)}</select>
    </label>
    {synthetic&&<button type="button" title="Box settings" aria-label="Box settings" onClick={()=>dialog.current?.showModal()}><Settings2 size={14}/></button>}
    {failed&&<small role="status">Unsaved</small>}
    <dialog ref={dialog} aria-label="Box settings" className="pv-box">
      <strong>{prefs.mode} settings</strong>
      <label>Box size in price units<input type="number" min="0" step="any" value={prefs.box||''} placeholder={ohlc?'Auto · initial ATR(14)':'Enter a positive size'} onChange={e=>change({box:Math.max(0,Number(e.target.value))})}/></label>
      {prefs.mode==='Point & Figure'&&<label>Reversal boxes<select value={prefs.reversal} onChange={e=>change({reversal:+e.target.value})}>{Array.from({length:10},(_,i)=><option key={i}>{i+1}</option>)}</select></label>}
      <p>Uses completed closes. Synthetic levels are for research. Trade plans and fills use source prices.</p>
      <button type="button" onClick={()=>dialog.current?.close()}>Done</button>
    </dialog>
  </span>;
}

export type Overlay={label:string;values:(number|null)[];color:string;pane?:boolean;markers?:boolean};
export function PricePlot({bars,digits,prefs,label,format,overlays=[],onPrice,windowSize=100,focusTime,onTime,marks=[],profile=[],drawings=[],sourceFallback=false}:{
  bars:PriceBar[];digits:number;prefs:ChartPreferences;label:string;format?:(n:number)=>string;overlays?:Overlay[];
  onPrice?:(b:PriceBar,price:number)=>void;windowSize?:number;focusTime?:number;onTime?:(t?:number)=>void;sourceFallback?:boolean;
  marks?:{time:number;label:string}[];profile?:{price:number;volume:number}[];drawings?:{a:number;b:number;start:number;end:number;tool:string}[];
}){
  const colors=useCandleColors(),clip=useId();
  const [cursor,seek]=useState<number>(),[zoom,setZoom]=useState(windowSize),[back,pan]=useState(0);
  const [rowY,setRowY]=useState<number>();
  const columns=prefs.mode==='Point & Figure';
  const synthetic=prefs.mode==='Renko'||prefs.mode==='Point & Figure';
  const projection=useMemo(()=>synthetic?projectPrices(bars,prefs,digits):null,[bars,prefs,digits,synthetic]);
  const fallback=sourceFallback&&projection&&!projection.blocks.length&&bars.length&&bars.every(hasCandles);
  const plot=fallback?null:projection;
  const length=plot?(plot.blocks.at(-1)?.column??-1)+1:bars.length;
  const end=Math.max(Math.min(length,zoom),length-back),start=Math.max(0,end-zoom);
  const data=bars.slice(start,end),blocks=plot?.blocks.filter(b=>b.column>=start&&b.column<end);
  const points=blocks?blocks.flatMap(b=>columns?[b.to-plot!.box/2,b.to+plot!.box/2]:[b.from,b.to]):data.flatMap(b=>prefs.mode==='Line'?[b.close]:[b.low!,b.high!]);
  if(!plot)for(const line of overlays)if(!line.pane)for(const v of line.values.slice(start,end))if(v!=null)points.push(v);
  if(!points.length)return <div className="pv-message" role="status">{plot?.reason||'No prices for this interval.'}</div>;
  const hi=Math.max(...points),lo=Math.min(...points);
  const span=hi-lo||10**-digits;
  const step=808/(end-start);
  const x=(i:number)=>8+(i+.5)*step,y=(p:number)=>18+(hi-p)*220/span;
  const at=format??(v=>new Date(v).toISOString().slice(0,16).replace('T',' '));
  const synced=focusTime==null?-1:blocks?(blocks.find(b=>b.time===focusTime)?.column??-1)-start:data.findIndex(b=>b.time===focusTime);
  const idx=Math.min(end-start-1,Math.max(0,cursor??(synced>=0?synced:end-start-1)));
  const indexed=new Map(blocks?.map(b=>[b.column,b]));
  // Each X/O in a column may have a different source candle.
  function sourceAt(i:number,py?:number){
    let selected=indexed.get(i+start);
    if(columns&&selected&&blocks){
      for(const b of blocks){
        if(b.column!==i+start)continue;
        if(py==null?b.time===focusTime:Math.abs(y(b.to)-py)<Math.abs(y(selected.to)-py))selected=b;
      }
    }
    return selected;
  }
  const block=sourceAt(idx,rowY),focus=block??data[idx];
  const cross=x(idx);
  const panes=overlays.filter(o=>o.pane);
  const position=(e:React.PointerEvent<SVGSVGElement>|React.MouseEvent<SVGSVGElement>)=>Math.max(0,Math.min(end-start-1,Math.floor(((e.clientX-e.currentTarget.getBoundingClientRect().left)*910/e.currentTarget.getBoundingClientRect().width-8)/step)));
  function move(i?:number,py?:number){
    seek(i);setRowY(py);onTime?.(i==null?undefined:(sourceAt(i,py)??data[i])?.time);
  }
  const path=(values:(number|null)[],yy:(v:number)=>number)=>values.map((v,i)=>v==null?'':((!i||values[i-1]==null||data[i]?.gap)?'M':'L')+x(i)+' '+yy(v)).join(' ');
  const minZoom=sourceFallback?2:10;
  const blocked=[start===0,zoom>=Math.min(500,length),end-start<=minZoom,end===length];
  return <div className="pv-plot" data-synthetic={!!plot}>
    {!!fallback&&<p className="pv-fallback" role="status">Showing source candles for {prefs.mode}. {projection?.reason}</p>}
    <div className="pv-info">
      <span className="pv-value">{plot?'Synthetic · '+prefs.mode+' · '+plot.box.toFixed(digits)+' · ':''}{focus&&at(focus.time)} · {plot?'Source ':''}{focus?.close.toFixed(digits)} {block&&' → '+block.to.toFixed(digits)}{!plot&&data[idx]?.partial&&' · Partial'}</span>
      <div>{([['‹',()=>pan(Math.min(Math.max(0,length-zoom),back+Math.ceil(zoom/2)))],['−',()=>setZoom(Math.min(500,zoom*2))],['+',()=>setZoom(Math.max(minZoom,Math.floor((sourceFallback?end-start:zoom)/2)))],['›',()=>pan(Math.max(0,back-Math.ceil(zoom/2)))]] as const).map(([t,fn],i)=><button key={t} type="button" disabled={sourceFallback&&blocked[i]} aria-label={['Earlier prices','Zoom out','Zoom in','Later prices'][i]} onClick={()=>{move();fn();}}>{t}</button>)}</div>
    </div>
    <svg viewBox="0 0 910 266" role="img" aria-label={label+' · '+(fallback?'Candlestick':prefs.mode)} preserveAspectRatio="none" tabIndex={0}
      onKeyDown={e=>{if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();move(Math.max(0,Math.min(end-start-1,idx+(e.key==='ArrowLeft'?-1:1))));}if(e.key==='Enter'&&!plot)onPrice?.(data[idx],data[idx].close);}}
      onPointerMove={e=>{
        const rect=e.currentTarget.getBoundingClientRect();
        move(position(e),columns?(e.clientY-rect.top)*266/rect.height:undefined);
      }} onPointerLeave={()=>move()} onClick={e=>{
        const rect=e.currentTarget.getBoundingClientRect(),py=(e.clientY-rect.top)*266/rect.height;
        if(!plot&&py>=18&&py<=238)onPrice?.(data[position(e)],+(hi-(py-18)*span/220).toFixed(digits));
      }}>
      <defs><clipPath id={clip}><rect width="820" height="250"/></clipPath></defs>
      {[0,.25,.5,.75,1].map(n=><g key={n}><path d={'M0 '+(18+220*n)+'h820'} stroke="var(--tf-border-subtle)"/><text textAnchor="end" x={907} y={22+220*n}>{(hi-span*n).toFixed(digits)}</text></g>)}
      <g clipPath={'url(#'+clip+')'}>
      {blocks?blocks.map((b,i)=>{
        const cx=x(b.column-start),up=b.to>b.from,c=up?colors.up:colors.down;
        const h=Math.max(1,Math.abs(y(b.to)-y(b.from))),top=columns?y(b.to)-h/2:Math.min(y(b.to),y(b.from));
        const w=Math.min(step*.43,columns?Math.max(1.4,h*.6):17);
        return prefs.mode==='Renko'?<rect key={i} x={cx-w} y={top} width={w*2} height={h} fill={c}/>:up?
          <path key={i} d={'M'+(cx-w)+' '+top+'l'+w*2+' '+h+'m0 '+(-h)+'l'+(-2*w)+' '+h} stroke={c} strokeWidth={1.6}/>:
          <ellipse key={i} cx={cx} cy={top+h/2} rx={w} ry={h*.46} fill="none" stroke={c} strokeWidth={1.6}/>;
      }):prefs.mode==='Line'?<>
        <path d={path(data.map(b=>b.close),y)} stroke={colors.up} vectorEffect="non-scaling-stroke" strokeWidth={1.6} fill="none"/>
        {data.map((b,i)=>(!i||b.gap)&&(i===data.length-1||data[i+1].gap)?
          <circle key={i} cx={x(i)} cy={y(b.close)} r={4} fill={colors.up}/>:null)}
      </>:
      data.map((b,i)=>{
        const c=b.close>=b.open!?colors.up:colors.down,w=Math.min(22,step*.7);
        return <g key={i} opacity={b.partial?.5:1}><path d={'M'+x(i)+' '+y(b.high!)+'V'+y(b.low!)} stroke={c}/><rect x={x(i)-w/2} width={w} y={y(Math.max(b.open!,b.close))} height={Math.max(1,Math.abs(y(b.close)-y(b.open!)))} fill={c}/></g>;
      })}
      {!plot&&overlays.filter(o=>!o.pane).map(o=>o.markers?
        <g key={o.label}>{o.values.slice(start,end).map((v,i)=>v==null?null:<circle key={i} cx={x(i)} cy={y(v)} r={4} fill={o.color}><title>{o.label}</title></circle>)}</g>:
        <path key={o.label} d={path(o.values.slice(start,end),y)} fill="none" stroke={o.color} strokeWidth="1.7"/>)}
      {!plot&&marks.map((m,i)=>{const j=data.findIndex(b=>b.time>=m.time);return j<0||m.time<data[0].time?null:<g key={i}><title>{m.label}</title><path d={'M'+x(j)+' 0v240'} stroke="#f0b458" strokeDasharray="3 5"/><circle cx={x(j)} cy={233} r={5} fill="#f0b458"/></g>})}
      {!plot&&profile.map((v,i)=>{const w=120*v.volume/Math.max(1,...profile.map(p=>p.volume));return <rect key={i} x={820-w} y={y(v.price)-5} width={w} height={5} fill="#689ffd" opacity=".45"><title>{v.price} · {v.volume}</title></rect>})}
      {!plot&&drawings.map((d,i)=>{
        const x1=x(bars.findIndex(b=>b.time===d.start)-start),x2=x(bars.findIndex(b=>b.time===d.end)-start);
        if(d.tool==='Rectangle')return <rect key={i} x={Math.min(x1,x2)} y={y(Math.max(d.a,d.b))} width={Math.abs(x2-x1)} height={Math.abs(y(d.a)-y(d.b))} stroke="#75b5ff" fill="#75b5ff26"/>;
        if(d.tool==='Fibonacci')return <g key={i}>{[0,.236,.382,.5,.618,.786,1].map(n=><path key={n} d={'M'+x1+' '+y(d.a+(d.b-d.a)*n)+'H'+x2} stroke="#75b5ff"/>)}</g>;
        return <line key={i} x1={d.tool==='Level'?0:x1} x2={d.tool==='Level'?820:x2} y1={y(d.a)} y2={y(d.b)} stroke="#75b5ff" strokeWidth="2"/>;
      })}
      <path d={'M'+cross+' 0v248'} stroke="var(--tf-text-muted)" strokeDasharray="3 4"/>
      {block&&cursor!=null&&<path d={'M0 '+y(block.to)+'h820'} stroke="var(--tf-text-muted)" strokeDasharray="3 4"/>}
      </g>
      {(end-start===1?[0]:end-start<5?[0,1]:[0,.5,1]).map(p=>{
        const j=Math.round((end-start-1)*p),v=indexed.get(start+j)??data[j];
        return v&&<text key={p} textAnchor={p===0?'start':p===1?'end':'middle'} x={x(j)} y="262">{at(v.time)}</text>;
      })}
    </svg>
    {!plot&&panes.map(o=>{
      const vs=o.values.slice(start,end),ns=vs.filter((v):v is number=>v!=null);
      if(!ns.length)return null;
      const min=Math.min(...ns),max=Math.max(...ns);
      return <div className="pv-study" key={o.label}><span>{o.label} · {vs[idx]?.toFixed(2)??'—'}</span>
        <svg viewBox="0 0 910 65" preserveAspectRatio="none" role="img" aria-label={o.label}><path d={path(vs,n=>62-(n-min)*58/(max-min||1))} stroke={o.color} fill="none" strokeWidth="2"/></svg></div>;
    })}
  </div>;
}

export function PriceView({bars,scope,digits=2,label,children,format,marks,overlays,profile,sourceFallback}:{
  bars:PriceBar[];scope:string;digits?:number;label:string;children?:ReactNode;format?:(v:number)=>string;marks?:{time:number;label:string}[];
  overlays?:Overlay[];profile?:{price:number;volume:number}[];sourceFallback?:boolean
}){
  const control=usePriceMode(scope,bars.length>0&&bars.every(hasCandles));
  const native=children&&control.prefs.mode===(control.ohlc?'Candlestick':'Line');
  return <div className="pv-view">
    <div className="pv-head"><strong>{label}</strong><ModePicker control={control}/></div>
    {native?children:<PricePlot key={sourceFallback?control.prefs.mode:undefined}
      {...{bars,digits,label,format,marks,overlays,profile,sourceFallback}} prefs={control.prefs}/>}
  </div>;
}
