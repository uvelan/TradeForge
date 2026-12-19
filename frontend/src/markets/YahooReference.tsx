import {PriceView} from '../PriceView';
import {price,stamp,type Venue} from './model';

export type YahooQuote={
  provider:'Yahoo Finance';symbol:string;venue:Venue;ticker:string;last:number;previous:number|null;
  status:'LIVE'|'DELAYED'|'STALE'|'MARKET CLOSED';observed:number;received:number;
  delay_minutes:number;stale_at:number;live_until:number;session_end:number|null;
  candles?:[number,number,number,number,number][];
  gap_minutes:number;points:[number,number][];error:string|null;reference_only:true;
};
export type Reference=YahooQuote|{status:'UNAVAILABLE';provider:'Yahoo Finance';error:string};

export function referenceStatus(quote:YahooQuote,clock:number){
  if(quote.status==='MARKET CLOSED'||quote.session_end!=null&&clock>=quote.session_end)return 'MARKET CLOSED';
  if(quote.observed>clock+5000||quote.error||quote.status==='STALE'||clock>=quote.stale_at||clock-quote.received>60000)return 'STALE';
  if(quote.venue==='BSE'||quote.status==='DELAYED'||clock>=quote.live_until)return 'DELAYED';
  return 'LIVE';
}

function age(ms:number){
  const seconds=Math.max(0,Math.floor(ms/1000));
  if(seconds<60)return seconds+'s';
  if(seconds<3600)return Math.floor(seconds/60)+'m '+seconds%60+'s';
  if(seconds<86400)return Math.floor(seconds/3600)+'h '+Math.floor(seconds/60)%60+'m';
  return Math.floor(seconds/86400)+'d '+Math.floor(seconds/3600)%24+'h';
}

function MinutePlot({quote}:{quote:YahooQuote}){
  const {points,venue,ticker}=quote;
  if(!points.length)return <p>No completed minute prices for this quote.</p>;
  const first=points[0][0],end=points.at(-1)![0];
  const values=points.map(p=>p[1]);
  const low=Math.min(...values),high=Math.max(...values);
  const x=(t:number)=>3+(t-first)/Math.max(end-first,60000)*594;
  const y=(v:number)=>high===low?44:82-(v-low)/(high-low)*76;
  const line=points.map(([t,v],i)=>
    (i&&t-points[i-1][0]===60000?'L':'M')+x(t).toFixed(2)+' '+y(v).toFixed(2)).join(' ');
  if(quote.candles?.length===points.length){
    const bars=quote.candles.map(([time,o,h,l,c],i)=>({time,open:o/100,high:h/100,low:l/100,close:c/100,
      gap:i>0&&time-points[i-1][0]>60000}));
    return <PriceView scope={venue+ticker+".reference"} label="Completed minutes · reference" bars={bars} format={t=>stamp(venue,t,true)}/>;
  }
  return <PriceView scope={venue+ticker+".reference"} label="Minute closes · reference" bars={points.map(([time,c])=>({time,close:c/100}))} format={t=>stamp(venue,t,true)}><figure>
    <svg viewBox="0 0 600 88" preserveAspectRatio="none" role="img" aria-label={ticker+' Yahoo Finance minute closes'}>
      {[6,44,82].map(n=><path key={n} d={'M0 '+n+'h600'} stroke="currentColor" opacity=".16"/>)}
      <path d={line} stroke="currentColor" fill="none" strokeWidth="2" vectorEffect="non-scaling-stroke"/>
      <circle cx={x(end)} cy={y(values.at(-1)!)} r="2.4" fill="currentColor"/>
    </svg>
    <figcaption>{points.length} minute closes · {stamp(venue,first).slice(0,5)} – {stamp(venue,end).slice(0,5)} IST
      {' '}· Close range ₹{price(low,100)} – ₹{price(high,100)}
    </figcaption>
  </figure></PriceView>;
}

export function YahooReference({quote,clock}:{quote:YahooQuote;clock:number}){
  const status=referenceStatus(quote,clock);
  const change=quote.previous?(quote.last/quote.previous-1)*100:null;
  return <section className="tf-yahoo" aria-label={quote.ticker+' Yahoo reference price'}>
    <div className="tf-feed-line">
      <strong>{quote.ticker} · Yahoo Finance · Fallback</strong>
      <span className="tf-quote-state" data-state={status} role="status">{status}</span>
      {quote.venue==='BSE'&&<span data-warning="true">15 min exchange delay</span>}
    </div>
    <div className="tf-feed-line">
      <strong className="tf-reference-last">₹{price(quote.last,100)}</strong>
      {change!=null&&<span>{change>0?'+':''}{change.toFixed(2)}% vs previous close</span>}
      <span>Last price · <time dateTime={new Date(quote.observed).toISOString()}>{stamp(quote.venue,quote.observed,true)} IST</time> · {age(clock-quote.observed)} ago</span>
    </div>
    {quote.error&&<p data-warning="true">Refresh failed · {quote.error}. Showing the last verified price.</p>}
    <details>
      <summary>Minute reference · {quote.points.length} closes
        {quote.gap_minutes>0&&<span data-warning="true"> · {quote.gap_minutes} missing {quote.gap_minutes===1?'minute':'minutes'}</span>}
      </summary>
      <MinutePlot quote={quote}/>
    </details>
    <p>Reference only. Bid, ask and depth are unavailable. Broker recordings, paper fills and alerts exclude this price.</p>
  </section>;
}
