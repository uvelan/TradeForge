import {PriceView} from '../PriceView';
import {useEffect,useState} from 'react';
import {api} from '../api';
import {root,scale,stamp,price,type Venue,type Quote} from './model';
import {appendSample,defaults,policy,policyKey,savePolicy,type Sample} from './providerPolicy';
import {YahooReference,type Reference} from './YahooReference';
import './providers.css';

export function ProviderSettings({venue}:{venue:Venue}){
  const [current,set]=useState(()=>policy(venue));
  const [limit,edit]=useState(String(current.threshold));
  const [message,note]=useState('');
  return <form className="tf-providers" onSubmit={event=>{
    event.preventDefault();
    const next={...current,threshold:Number(limit)};
    note(savePolicy(venue,next)?'Saved for '+venue+' in this browser.':'Unable to save preferences in this browser.');
  }}>
    <h3>Market data priority · {venue}</h3>
    <p>Move a source up to try it first. Live monitoring retries both feeds and returns to the preferred source when fresh.</p>
    <div className="tf-priority">
      {(['live','daily','extended'] as const).map(k=>current[k].length>0&&<div key={k}>
        <strong>{{live:'Live quotes',daily:'Daily backtests',extended:'Extended history'}[k]}</strong>
        {current[k].map((name,i)=><div key={name}>
          <span>{i+1}. {name==='Yahoo'?'Yahoo Finance':name}</span>
          {i>0&&<button type="button" aria-label={'Move '+name+' up in '+k} onClick={()=>{
            const order=current[k].slice();
            [order[i],order[i-1]]=[order[i-1],order[i]];
            set({...current,[k]:order});note('');
          }}>Move up</button>}
        </div>)}
      </div>)}
    </div>
    {venue!=='FX'&&<label className="tf-yahoo-toggle">
      <input type="checkbox" checked={current.yahooFallback} onChange={e=>{
        set({...current,yahooFallback:e.target.checked});note('');
      }}/> Use Yahoo Finance when neither broker has a fresh quote
    </label>}
    {venue!=='FX'&&<p>Third source · Last price only. {venue==='BSE'?'BSE prices are delayed by 15 minutes.':'NSE freshness uses the reported price time.'}
      {' '}During trading, Yahoo refreshes about every 20 seconds. Broker checks continue automatically.</p>}
    <div className="tf-feed-line">
      <label>Midpoint alert above <input type="number" required min=".01" step=".01" max="10000"
        value={limit} onChange={e=>{edit(e.target.value);note('');}}/> {venue==='FX'?'pips':'basis points'}</label>
      <button type="submit">Save priority</button>
      <button type="button" onClick={()=>{const p=defaults(venue);set(p);edit(String(p.threshold));note('Save to apply defaults.');}}>Restore defaults</button>
      {message&&<span role="status">{message}</span>}
    </div>
    <p>{venue==='FX'?'Swissquote provides sampled quotes only. Extended history starts with the archive provider.':
      'Connect Kite below. Upstox requires TRADEFORGE_UPSTOX_ACCESS_TOKEN on the server and a matching equity listing.'}
      {' '}Recordings, saved evidence and broker actions stay on the selected feed.</p>
  </form>;
}

type Result={reference?:Reference|null;server_ms:number;providers:(Quote & {provider:string;midpoint?:number})[];
  selected:string|null;gap:number|null;unit:string;alert:boolean};

function Midpoints({samples,factor}:{samples:Sample[];factor:number}){
  const first=samples[0],last=samples.at(-1)!;
  const prices=samples.map(r=>r.midpoint);
  const low=Math.min(...prices),high=Math.max(...prices);
  const format=(v:number)=>(v/factor).toFixed(Math.log10(factor)+1);
  const points=samples.map(r=>[
    3+594*(r.observed-first.observed)/Math.max(1,last.observed-first.observed),
    high===low?44:82-76*(r.midpoint-low)/(high-low)
  ].join(',')).join(' ');
  return <PriceView scope={last.provider+".midpoint."+factor} label="Sampled midpoint" digits={Math.log10(factor)+1} bars={samples.map(s=>({time:s.observed,close:s.midpoint/factor}))}><figure>
    <svg viewBox="0 0 600 88" preserveAspectRatio="none" role="img" aria-label={last.provider+' sampled midpoint chart'}>
      {[6,44,82].map(y=><path key={y} d={'M0 '+y+'h600'} stroke="currentColor" opacity=".16"/>)}
      <polyline points={points} stroke="currentColor" fill="none" strokeWidth="2" vectorEffect="non-scaling-stroke"/>
      {samples.length===1&&<circle cx="3" cy="44" r="3" fill="currentColor"/>}
    </svg>
    <figcaption>{last.provider} · {samples.length} midpoint samples over {Math.round((last.observed-first.observed)/1000)}s · Low {format(low)} · High {format(high)}</figcaption>
  </figure></PriceView>;
}

export function QuoteMonitor({venue,symbol,brokerSymbol,compact=false}:{
  venue:Venue;symbol:string;brokerSymbol?:string;compact?:boolean;
}){
  const [settings,setSettings]=useState(()=>policy(venue));
  useEffect(()=>{
    function changed(event:StorageEvent){
      if(event.key===null||event.key===policyKey(venue))setSettings(policy(venue));
    }
    window.addEventListener('storage',changed);
    return ()=>window.removeEventListener('storage',changed);
  },[venue]);
  const [result,update]=useState<Result>();
  const [samples,plot]=useState<Sample[]>([]);
  const [error,fail]=useState(false);
  const [clock,tick]=useState(Date.now);
  const [retry,refresh]=useState(0);
  const [expanded,open]=useState(false);
  useEffect(()=>{
    const controller=new AbortController();
    let stopped=false,timer:number;
    update(undefined);
    plot([]);
    const interval=window.setInterval(()=>tick(Date.now()),1000);
    async function poll(){
      let delay=5000;
      if(!document.hidden){
        try{
          const data=await api.post<Result>(root+'/monitor',{venue,symbol,broker_symbol:brokerSymbol,
            priority:settings.live,threshold:settings.threshold,yahoo_fallback:settings.yahooFallback},
            {signal:AbortSignal.any([controller.signal,AbortSignal.timeout(venue==='FX'?12000:17000)])});
          if(stopped)return;
          const next=data.providers.find(row=>row.provider===data.selected);
          tick(Date.now());update(data);fail(false);
          plot(series=>appendSample(series,next&&next.midpoint!=null?
            {provider:next.provider,observed:next.observed,midpoint:next.midpoint}:undefined));
          if(!next&&!data.reference)delay=15000;
        }catch{
          if(stopped)return;
          update(undefined);plot([]);fail(true);delay=15000;
        }
      }
      timer=window.setTimeout(poll,delay);
    }
    void poll();
    return ()=>{stopped=true;controller.abort();window.clearTimeout(timer);window.clearInterval(interval);};
  },[venue,symbol,brokerSymbol,settings,retry]);
  const row=result?.providers.find(q=>q.provider===result.selected);
  const reference=venue!=='FX'&&settings.yahooFallback&&!row?result?.reference:null;
  const yahoo=reference&&reference.status!=='UNAVAILABLE'&&reference.reference_only&&
    reference.venue===venue&&reference.symbol===symbol?reference:null;
  const age=row?Math.max(0,clock-row.observed):Infinity;
  const fresh=row&&age<=10000;
  const comparable=result?.gap!=null&&result.providers.every(q=>clock-q.observed<=10000);
  const factor=scale(venue,symbol);
  const fallback=fresh&&row.provider!==settings.live[0];
  return <div className="tf-providers" data-compact={compact} aria-label={symbol+' quote monitor'}>
    {yahoo&&<YahooReference quote={yahoo} clock={clock}/>}
    {!yahoo&&<div className="tf-feed-line">
      <strong>{symbol} · {fresh?row.provider+(fallback?' · Fallback':''):error?'Connection lost':result?'No fresh quote':'Checking feeds…'}</strong>
      {reference?.status==='UNAVAILABLE'&&<span data-warning="true">Yahoo Finance · {reference.error}</span>}
      {fresh&&<>
        <span>Bid {price(row.bid,factor)}</span><span>Ask {price(row.ask,factor)}</span>
        <span>Mid {((row.midpoint??0)/factor).toFixed(Math.log10(factor)+1)}</span>
        <span title={stamp(venue,row.observed,true)}>{Math.floor(age/1000)}s ago</span>
      </>}
      {fresh&&comparable&&result?.gap!=null&&<span data-warning={result.alert}>{result.alert?'Price discrepancy · ':''}{result.gap.toFixed(2)} {result.unit}</span>}
      {compact&&<button type="button" aria-expanded={expanded} onClick={()=>open(v=>!v)}>Feed health</button>}
      {!fresh&&(result||error)&&<button type="button" onClick={()=>refresh(n=>n+1)}>Retry now</button>}
    </div>}
    {(!compact||expanded||fallback||!fresh)&&<div className="tf-feed-line tf-health">
      {result?.providers.map(q=><span key={q.provider}>{q.provider} · {q.quality==='Fresh'&&clock-q.observed>10000?'Stale':q.quality}
        {q.observed?' · '+stamp(venue,q.observed,true):''}</span>)}
      {result&&!yahoo&&!comparable&&<span>Comparison needs two fresh quotes within 5s.</span>}
      {yahoo?<span>Checking brokers automatically</span>:!fresh&&(result||error)&&<span>Retrying automatically</span>}
    </div>}
    {fresh&&samples.length>0&&(!compact||expanded||row.provider==='Swissquote')&&<Midpoints samples={samples} factor={factor}/>}
  </div>;
}
