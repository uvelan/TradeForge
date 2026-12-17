type Estimate={days:number;probability:number|null;background:number|null;weak:boolean};
export type Forecast={liquidity:Estimate;continuation:Estimate;entry_score:number|null;supported:boolean;above_average:boolean};
const percentage=(n:number|null)=>n===null?'Insufficient history':(100*n).toFixed(1)+'%';

function Detail({name,value}:{name:string;value:Estimate}){
  return <p><strong>{name} · {percentage(value.probability)}</strong><br/>
    {value.days} comparable sessions{value.background!==null&&' · Baseline '+percentage(value.background)}
  </p>;
}
export function MidnightContinuation({forecast,reason}:{forecast:Forecast;reason?:string}){
  return <section aria-label="Continuation forecast">
    <strong>{reason?'Skipped · '+reason.toLowerCase().replaceAll('_',' '):'Entry review'}</strong>
    <Detail name="Usable pullback" value={forecast.liquidity}/>
    <Detail name="Continuation after touch" value={forecast.continuation}/>
    <p>Entry score · {forecast.entry_score===null?'Insufficient history':(forecast.entry_score*100).toFixed(1)+' / 100'}</p>
    <details><summary>How to read this forecast</summary>
      <p>A usable pullback reaches the entry side within three minutes before a stale or wide quote. Continuation measures a 0.5R move within 15 minutes of that touch, before a stop or a close through the gap.</p>
      <p>The score multiplies the two estimates. It measures price behavior and does not estimate the chance of a winning trade. Only earlier sessions for this broker and pair contribute.</p>
    </details>
  </section>;
}
