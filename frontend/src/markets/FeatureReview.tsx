import {useState} from 'react';
import {ModePicker,PricePlot,usePriceMode} from '../PriceView';
import {api} from '../api';
import {price, root, stamp, type Venue} from './model';
import './featureReview.css';

type Member={identity:string;symbol:string;scale:number;venue:Venue};
type Point={identity:string|null;venue:Venue|null;symbol:string|null;age_ms:number|null;
  receipt_lag_ms:number|null;available_bars:number;reasons:string[]};
type QuoteBar={open:number;high:number;low:number;close:number};
type Bar={start_ms:number;end_ms:number;bid:QuoteBar;ask:QuoteBar;closed:true};
type Result={ready:boolean;reasons:string[];frame:string;lookback:number;bars:Bar[];primary:Point;peers:Point[];
  order_authority:false;features:null|{bid_sma:number;ask_sma:number;spread:number}};
type Evidence={id:string;at_ms:number;assessment:Result;legs:{identity:string;scale?:number;seq:number}[];
  request:{revision:string;primary:string;peers:string[];frame:string;lookback:number};order_authority:false};
const fields:Record<string,number>={M1:1,M2:2,M3:3,M5:5,M10:10,M15:15,M30:30,H1:60,H4:240};
const human=(s:string)=>s.toLowerCase().replaceAll('_',' ');
const base=root+'/features';
const valid=(data:Evidence)=>data.order_authority===false&&data.assessment.order_authority===false&&
  data.assessment.bars.every(b=>b.closed&&b.end_ms<=data.at_ms);

function Trace({bars,scale,venue}:{bars:Bar[];scale:number;venue:Venue}){
  const [side,choose]=useState<'bid'|'ask'>('bid');
  const mode=usePriceMode('features.'+venue,bars.every(b=>Number.isFinite(b[side].open)), 'Line');
  const prices=bars.flatMap(b=>[b.bid.close,b.ask.close]);
  const low=Math.min(...prices),high=Math.max(...prices);
  const x=(i:number)=>10+380*i/Math.max(1,bars.length-1);
  const y=(v:number)=>98-88*(v-low)/Math.max(1,high-low);
  return <figure className="fr-trace">
    <figcaption>Closed {bars.length===1?'bar':'bars'} · <b>Bid</b> and <em>ask</em> · {venue==='FX'?'UTC':'IST'}</figcaption>
    <div className="md-inline"><ModePicker control={mode}/>
      {mode.prefs.mode!=='Line'&&<select aria-label="Quote side" value={side} onChange={e=>choose(e.target.value==='bid'?'bid':'ask')}>
        <option value="bid">Bid</option><option value="ask">Ask</option>
      </select>}
    </div>
    {mode.prefs.mode==='Line'?<svg viewBox="0 0 400 110" role="img" aria-label="Closing prices of the available bars">
      {[10,54,98].map(n=><path key={n} d={'M10 '+n+' H390'} stroke="#304450"/>)}
      {(['ask','bid'] as const).map(side=><g key={side} color={side==='ask'?'#ffbe79':'#7bdecb'}>
        <polyline points={bars.map((b,i)=>x(i)+','+y(b[side].close)).join(' ')}
          stroke="currentColor" fill="none" strokeWidth="2"/>
        {bars.map((b,i)=><circle key={b.start_ms} cx={x(i)} cy={y(b[side].close)}
          fill="currentColor" r={bars.length>40?1:2.8}>
          <title>{stamp(venue,b.end_ms,true)} · {side} {price(b[side].close,scale)}</title></circle>)}
      </g>)}
    </svg>:<PricePlot label={side} prefs={mode.prefs} digits={Math.log10(scale)}
      format={t=>stamp(venue,t,true)} bars={bars.map(b=>({time:b.end_ms,open:b[side].open/scale,
        high:b[side].high/scale,low:b[side].low/scale,close:b[side].close/scale}))}/>}
    <details><summary>Inspect closing prices</summary>
      <ol>{bars.map(b=><li key={b.start_ms}>{stamp(venue,b.end_ms,true)} · {price(b.bid.close,scale)} / {price(b.ask.close,scale)}</li>)}</ol>
    </details>
  </figure>;
}

function Assessment({data}:{data:Evidence}){
  const result=data.assessment,scale=data.legs[0].scale;
  return <section aria-label="Saved readiness result">
    <h4>{result.ready?'History ready at cutoff':'Waiting at cutoff'} · {result.frame}</h4>
    <p>Research only · {stamp('NSE',data.at_ms,true)} IST · {result.lookback} closed bars requested</p>
    {result.reasons.length>0&&<p className="fr-blocked">{result.reasons.map(human).join(' · ')}</p>}
    {[result.primary,...result.peers].map((point,i)=><div key={i} className="fr-leg">
      <b>{i?'Peer':'Primary'} · {point.venue} {point.symbol??'Unknown'}</b>
      <span>{point.available_bars} bars · sequence {data.legs[i].seq}</span>
      <span>Quote age {point.age_ms==null?'unknown':point.age_ms+' ms'} ·
        Receipt lag {point.receipt_lag_ms==null?'unknown':point.receipt_lag_ms+' ms'}</span>
      {!!point.reasons.length&&<span>{point.reasons.map(human).join(' · ')}</span>}
    </div>)}
    {scale&&result.features&&<p>Mean closing bid {price(result.features.bid_sma,scale)} ·
      Mean closing ask {price(result.features.ask_sma,scale)} · Spread {price(result.features.spread,scale)}</p>}
    {scale&&!!result.bars.length&&result.primary.venue&&<Trace bars={result.bars} scale={scale} venue={result.primary.venue}/>}
    <small>Saved assessment <code>{data.id}</code></small>
  </section>;
}

export function SavedFeatures({id}:{id:string}){
  const [data,show]=useState<Evidence>();
  const [failed,fail]=useState(false);
  async function load(){
    fail(false);show(undefined);
    try{
      const result=await api.get<Evidence>(base+'/'+id);
      if(!valid(result)||result.id!==id)throw Error();
      show(result);
    }catch{fail(true);}
  }
  return <div className="feature-review">
    <button onClick={()=>void load()}>Open saved bar evidence</button>
    {failed&&<p role="alert">This assessment could not be verified.</p>}
    {data?.id===id&&<Assessment data={data}/>}
  </div>;
}

function Lesson(){
  const [step,select]=useState(0);
  return <details data-lesson="capture.readiness.v1">
    <summary>Why wait for another symbol? · simulated</summary>
    <p>A method needs two closed one-minute bars from both instruments. Both start at 09:15 IST.
      The second minute ends at 09:17. Source overlap takes another two seconds.</p>
    <div className="md-inline">{['09:17:01','09:17:03','09:17:04','09:17:15'].map((s,i)=>
      <button key={s} aria-pressed={step===i} onClick={()=>select(i)}>{s}</button>)}</div>
    <p aria-live="polite">{['Waiting for overlap. The second bar is still provisional.',
      'The primary is ready but the peer has only one closed bar.',
      'Both now have two aligned bars. Fresh quotes make the history usable for research.',
      'No new quote for eleven seconds. A stale price blocks the next decision.'][step]}</p>
  </details>;
}

export function FeatureReview({members,revision}:{members:Member[];revision:string}){
  const [primary,choose]=useState(members[0]?.identity??'');
  const [peers,compare]=useState<string[]>([]);
  const [frame,period]=useState('M1');
  const [lookback,count]=useState('5');
  const [busy,lock]=useState(false);
  const [error,fail]=useState(false);
  const [data,show]=useState<Evidence>();
  const limit=Math.min(200,Math.floor(10080/fields[frame])-1);
  async function review(){
    lock(true);fail(false);show(undefined);
    const request={revision,primary,peers,frame,lookback:Number(lookback)};
    try{
      const result=await api.post<Evidence>(base+'/check',request);
      if(!valid(result)||result.request.revision!==revision||result.request.primary!==primary||
        result.request.frame!==frame||result.request.lookback!==request.lookback||
        result.request.peers.join()!==peers.join())throw Error();
      show(result);
    }catch{fail(true);}
    finally{lock(false);}
  }
  return <details className="feature-review">
    <summary>Check closed bars and comparison symbols</summary>
    <p>Use saved observations only. Each check saves the evidence visible now and adds it to the activity inbox.
      Readiness cannot approve a trade.</p>
    {members.length>0?<fieldset disabled={busy} onChange={()=>{show(undefined);fail(false);}}>
      <div className="ic-fields">
        <label>Primary instrument<select value={primary} onChange={e=>{choose(e.target.value);compare([]);}}>
          {members.map(m=><option key={m.identity} value={m.identity}>{m.venue} · {m.symbol}</option>)}</select></label>
        <label>Bar length<select value={frame} onChange={e=>period(e.target.value)}>
          {Object.keys(fields).map(f=><option key={f}>{f}</option>)}</select></label>
        <label>Closed bars required<input type="number" min={1} max={limit} value={lookback}
          onChange={e=>count(e.target.value)}/></label>
      </div>
      {members.filter(m=>m.identity!==primary).map(m=><label key={m.identity} className="mx-check">
        <input type="checkbox" checked={peers.includes(m.identity)} onChange={e=>compare(e.target.checked?
          peers.concat(m.identity):peers.filter(k=>k!==m.identity))}/>Require {m.venue} · {m.symbol} as a peer</label>)}
      <button disabled={!Number.isInteger(Number(lookback))||Number(lookback)<1||Number(lookback)>limit}
        onClick={()=>void review()}>Save readiness check</button>
      <small>Use 1–{limit} bars for {frame}.</small>
    </fieldset>:<p>No capture plan is available yet.</p>}
    {error&&<p role="alert">Could not verify the current plan. Reload observation status and try again.</p>}
    {data&&<Assessment data={data}/>}
    <Lesson/>
  </details>;
}
