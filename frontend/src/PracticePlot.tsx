import {PriceView} from './PriceView';
import {useState} from 'react';

export type Bar={at_ms:number;open:number;high:number;low:number;close:number;volume?:number};
export type Plot={symbol:string;bars:Bar[];decimals:number;peer?:Bar[];peer_symbol?:string|null;
  adjusted_bars?:Bar[];zone?:{low:number;high:number};levels:{label:string;price:number}[]};
export const instant=(ms:number)=>new Date(ms).toLocaleString('en-GB',{timeZone:'Asia/Kolkata',
  day:'2-digit',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})+' IST';

function Candles({symbol,bars,decimals,levels,zone,compact}:{compact?:boolean}&Plot){
  if(!bars.length)return <p className="ml-context">No completed bars available for {symbol} at this step.</p>;
  const fmt=(v:number)=>v.toFixed(decimals);
  const prices=[...bars.flatMap(b=>[b.high,b.low]),...levels.map(v=>v.price),...(zone?[zone.high,zone.low]:[])];
  const top=Math.max(...prices), bottom=Math.min(...prices),span=Math.max(top-bottom,10**-decimals);
  const high=top+span*.14,low=bottom-span*.14;
  const h=compact?112:180;
  const y=(p:number)=>8+h*(high-p)/(high-low);
  const n=Math.max(bars.length,4);
  const w=480/n,body=Math.min(w*.54,27);
  const last=bars.at(-1)!;
  const value=bars.length===1?fmt(last.close):fmt(bars[0].open)+' → '+fmt(last.close);
  return <PriceView scope={"practice."+symbol} label={symbol} digits={decimals} format={instant} bars={bars.map(b=>({...b,time:b.at_ms}))}><figure className="lp-plot">
    <figcaption><b>{symbol}</b><span>{value}</span></figcaption>
    <svg viewBox={'0 0 578 '+(h+23)} role="img" aria-label={symbol+' · '+bars.length+' bars · '+value}>
      {[0,.5,1].map(f=>{
        const p=high-f*(high-low);
        return <g key={f}><path d={'M8 '+y(p)+'h480'} stroke="#364955" strokeDasharray="2 5"/>
          <text x={573} y={y(p)+5} textAnchor="end">{fmt(p)}</text></g>;
      })}
      {zone&&<rect x="8" width="480" y={y(zone.high)} height={Math.max(1,y(zone.low)-y(zone.high))}
        fill="#3ac8ad" fillOpacity=".18" stroke="#4aa995" strokeDasharray="4 4"/>}
      {bars.map((b,i)=>{
        const x=8+(i+.5)*w,color=b.close>=b.open?'#54d5ba':'#ff8a83';
        return <g key={b.at_ms+'-'+i} fill={color} stroke={color}>
          <title>{instant(b.at_ms)} · O {fmt(b.open)} H {fmt(b.high)} L {fmt(b.low)} C {fmt(b.close)}</title>
          <line x1={x} x2={x} y1={y(b.high)} y2={y(b.low)} strokeWidth="1.6"/>
          <rect x={x-body/2} y={y(Math.max(b.open,b.close))} width={body}
            height={Math.max(2,Math.abs(y(b.open)-y(b.close)))} rx="1.5"/>
        </g>;
      })}
      {levels.map((l,i)=><line key={i} x1={8} x2={488} y1={y(l.price)} y2={y(l.price)}
        stroke={i%2?'#c2a9ff':'#f3c275'} strokeDasharray="7 4" strokeWidth="1.6"/>)}
    </svg>
    <div className="lp-axis"><span>{instant(bars[0].at_ms)}</span>{bars.length>1&&<span>{instant(last.at_ms)}</span>}</div>
    {!!levels.length&&<div className="lp-lines">{levels.map((l,i)=><span key={i}>{l.label} {fmt(l.price)}</span>)}</div>}
    {zone&&<p>Zone {fmt(zone.low)} – {fmt(zone.high)}</p>}
    <details><summary>Inspect {symbol} prices</summary>
      {bars.map((b,i)=><p key={i}>{instant(b.at_ms)} · Open {fmt(b.open)} · High {fmt(b.high)} · Low {fmt(b.low)} · Close {fmt(b.close)}
        {b.volume!=null?' · Volume '+b.volume:''}</p>)}
    </details>
  </figure></PriceView>;
}

export function PracticePlot({data}:{data:Plot}){
  const [adjusted,toggle]=useState(false);
  const useAdjusted=adjusted&&!!data.adjusted_bars?.length;
  return <>
    {!!data.adjusted_bars?.length&&<div className="ml-tags">
      <button type="button" aria-pressed={!adjusted} onClick={()=>toggle(false)}>Raw prices</button>
      <button type="button" aria-pressed={adjusted} onClick={()=>toggle(true)}>Split-adjusted prices</button>
    </div>}
    <Candles {...data} bars={useAdjusted?data.adjusted_bars!:data.bars} levels={useAdjusted?[]:data.levels}
      zone={useAdjusted?undefined:data.zone}/>
    {!!data.peer?.length&&<Candles symbol={data.peer_symbol??'Peer'} bars={data.peer} levels={[]} decimals={data.decimals} compact/>}
  </>;
}
