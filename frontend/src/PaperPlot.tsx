import {PriceView} from './PriceView';
import {useRef,useState,useEffect} from 'react';

type Candle={open:number;close:number;high:number;low:number};
type Bar={start_ms:number;end_ms:number;bid:Candle;ask:Candle;closed:boolean;count:number;gap?:boolean};
export type Point={id:string;receipt:string;identity:string;venue:string;symbol:string;at_ms:number;
  stage:string;reason:string|null;price:number|null;quantity:number|null;event_key:string|null;
  deliveries:{channel:string;state:string}[];lesson:string|null};
export type Lane={
  identity:string;venue:string;symbol:string;source:string;currency:string;scale:number;strategy:string;
  status:string;reason:string|null;fresh:boolean;age_ms:number|null;bid:number|null;ask:number|null;
  observed_ms:number|null;bars:Bar[];markers:Point[];zones:{low:number;high:number;start_ms:number;end_ms:number}[];
  peers:unknown[];shadow:Point[];entry:number|null;stop:number|null;target:number|null;
  planned_rr_bps:number|null;effective_rr_bps:number|null;open_risk:number|null;realized:number|null;
  unrealized:number|null;quantity:number;wins:number;attempts:number;targets:number;
  win_target:number;max_attempts:number;session_id:string;receipt:string
};
export const words=(s:string)=>s.toLowerCase().replaceAll('_',' ');
export const minute=new Intl.DateTimeFormat('en-GB',{timeZone:'Asia/Kolkata',hourCycle:'h23',
  hour:'2-digit',minute:'2-digit'});
export const px=(v:number|null,scale:number)=>v==null?'—':(v/scale).toFixed(Math.log10(scale));
const colors={rise:'#4bd5bd',fall:'#fc847c',entry:'#88b9ff',target:'#4bd5bd',stop:'#fc847c',other:'#dcb683'};
const glyph:Record<string,string>={OPEN:'E',CLOSED:'X',REDUCED:'R',PARTIAL_ENTRY:'P',REJECTED:'!',BLOCKED:'!'};

export function PaperPlot({lane,ask,shadow,large,pick}:{lane:Lane;ask:boolean;shadow:boolean;large:boolean;pick:(p:Point)=>void}){
  const host=useRef<HTMLDivElement>(null);
  const [w,width]=useState(440);
  const [cursor,hover]=useState<number>();
  const populated=lane.bars.length>0;
  useEffect(()=>{
    if(!host.current)return;
    const resize=new ResizeObserver(entries=>width(Math.max(220,Math.floor(entries[0].contentRect.width))));
    resize.observe(host.current);
    return ()=>resize.disconnect();
  },[populated]);
  const height=large?Math.min(420,Math.max(240,w*.44)):166;
  const side=ask?'ask':'bid';
  const bars=lane.bars.slice(-Math.max(12,Math.floor((w-80)/7)));
  if(!bars.length)return <div className="pb-empty-plot">No verified M1 candles for this cut.</div>;
  const first=bars[0].start_ms,last=bars[bars.length-1].end_ms;
  const levels=([['Entry',lane.entry,colors.entry],['Stop',lane.stop,colors.stop],['Target',lane.target,colors.target]] as const)
    .filter(([,price])=>price!=null);
  const marks=[...lane.markers,...(shadow?lane.shadow:[])].filter(m=>glyph[m.stage]&&
    bars.some(b=>b.start_ms<=m.at_ms&&m.at_ms<b.end_ms));
  const zones=lane.zones.filter(z=>z.end_ms>=first&&z.start_ms<last);
  const prices=[...bars.flatMap(b=>[b[side].low,b[side].high]),...levels.map(([,v])=>v!),
    ...zones.flatMap(z=>[z.low,z.high]),...marks.flatMap(m=>m.price==null?[]:[m.price])];
  const low=Math.min(...prices),high=Math.max(...prices);
  const range=Math.max(4,high-low),min=(high+low-range)/2;
  const right=w-70,top=19,bottom=height-27;
  const space=(right-8)/bars.length;
  const body=Math.max(2,Math.min(space*.62,13));
  const x=(i:number)=>8+(i+.5)*space;
  const at=(stamp:number)=>{
    const index=bars.findIndex(b=>stamp<b.end_ms);
    return x(index<0?bars.length-1:index);
  };
  const y=(price:number)=>bottom-(price-min)/range*(bottom-top);
  const selected=bars.find(b=>b.start_ms===cursor);
  const ohlc=(selected??bars.at(-1)!)[side];
  const labels=Array.from(new Set([0,Math.floor((bars.length-1)/2),bars.length-1]));
  return <PriceView scope={"paper."+lane.identity} label={lane.symbol+" · "+(ask?"Ask":"Bid")} digits={Math.log10(lane.scale)} bars={lane.bars.map(b=>{const p=ask?b.ask:b.bid;return {time:b.start_ms,open:p.open/lane.scale,high:p.high/lane.scale,low:p.low/lane.scale,close:p.close/lane.scale,partial:!b.closed,gap:b.gap}})}><div className="pb-plot" ref={host}>
    <div className="pb-prices">
      <span>{selected?minute.format(selected.start_ms):ask?'ASK':'BID'}</span>
      {(['open','high','low','close'] as const).map(k=><span key={k}>{k[0].toUpperCase()} <b>{px(ohlc[k],lane.scale)}</b></span>)}
    </div>
    <svg width="100%" height={height} role="img" tabIndex={0}
      aria-label={lane.symbol+' M1 '+side+' chart. Use arrow keys to inspect candles.'}
      onPointerMove={e=>{
        const i=Math.floor((e.clientX-e.currentTarget.getBoundingClientRect().left-8)/space);
        hover(bars[i]?.start_ms);
      }} onPointerLeave={()=>hover(undefined)}
      onKeyDown={e=>{
        if(!['ArrowLeft','ArrowRight'].includes(e.key))return;
        e.preventDefault();e.stopPropagation();
        const i=selected?bars.indexOf(selected):bars.length-1;
        hover(bars[Math.min(bars.length-1,Math.max(0,i+(e.key==='ArrowLeft'?-1:1)))].start_ms);
      }} onBlur={()=>hover(undefined)}>
      {Array.from({length:large?6:4},(_,i)=>{
        const price=min+range*i/(large?5:3);
        return <g key={i}><line x1="8" x2={right} y1={y(price)} y2={y(price)} className="pb-gridline"/>
          <text x={w-3} y={y(price)+4} textAnchor="end">{px(price,lane.scale)}</text></g>;
      })}
      {zones.map((z,i)=><rect key={i} x={at(z.start_ms)} y={y(z.high)} width={Math.max(1,at(z.end_ms)-at(z.start_ms))}
        height={Math.max(1,y(z.low)-y(z.high))} fill="#c3a1f822" stroke="#c3a1f888" strokeDasharray="3 4"/>)}
      {labels.map((i,n)=><text key={i} y={height-5} x={n===0?8:i===bars.length-1?right:x(i)}
        textAnchor={n===0?'start':i===bars.length-1?'end':'middle'}>{minute.format(bars[i].start_ms)}</text>)}
      {bars.map((b,i)=>{
        const c=b[side],color=c.close>=c.open?colors.rise:colors.fall;
        return <g key={b.start_ms}>
          {(b.gap||i>0&&b.start_ms>bars[i-1].end_ms)&&<line stroke={colors.other} strokeDasharray="2 4"
            x1={x(i)-space/2} x2={x(i)-space/2} y1={top} y2={bottom}/>}
          <line stroke={color} x1={x(i)} x2={x(i)} y1={y(c.high)} y2={y(c.low)}/>
          <rect x={x(i)-body/2} y={y(Math.max(c.open,c.close))} width={body}
            height={Math.max(1.4,Math.abs(y(c.open)-y(c.close)))} stroke={b.gap?colors.other:color}
            strokeDasharray={b.gap?'2 2':undefined} fill={b.closed&&!b.gap?color:'transparent'}/>
        </g>;
      })}
      {levels.map(([label,price,color])=><g key={label}>
        <line x1={8} x2={right} y1={y(price!)} y2={y(price!)} stroke={color} strokeDasharray="5 3" opacity=".8"/>
        <title>{label+' '+px(price,lane.scale)}</title>
      </g>)}
      {selected&&<line x1={at(selected.start_ms)} x2={at(selected.start_ms)} y1={4} y2={bottom+4}
        stroke="#b9c6d8" strokeDasharray="3 3"/>}
      {marks.map(m=>{
        const row=bars.find(b=>b.start_ms<=m.at_ms&&b.end_ms>m.at_ms);
        const yy=y(m.price??row?.[side].close??ohlc.close);
        return <g key={m.id} transform={'translate('+at(m.at_ms)+' '+yy+')'} className="pb-marker"
          onClick={()=>pick(m)}><title>{words(m.stage)+' · '+px(m.price,lane.scale)}</title>
          <circle r="8.5" fill={lane.shadow.includes(m)?'#ceadff':m.stage==='OPEN'?colors.entry:colors.other}/>
          <text y="3.5" textAnchor="middle">{glyph[m.stage]}</text></g>;
      })}
    </svg>
  </div></PriceView>;
}
