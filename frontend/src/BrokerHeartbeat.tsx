import {useEffect, useState} from 'react';
import {api} from './api';
import {mt5Disabled} from './providerMode';
import './brokerHeartbeat.css';

type Reading = {
  symbol:string; connection:'CONNECTED'|'DISCONNECTED'|'UNKNOWN';
  freshness:'FRESH'|'STALE'|'UNKNOWN'; reason?:string; observed_ms:number|null;
  sample_age_ms?:number; ttl_ms:number; quote_age_ms?:number|null;
  quote_limit_ms:number; clock_lead_ms?:number; history_unavailable?:boolean;
};
type Received = {sample:Reading; started:number};
const clock = (ms:number)=>new Date(ms).toISOString().slice(11,19);
function quoteAge(ms:number){
  const minutes=Math.floor(ms/60000);
  if(minutes>=60)return Math.floor(minutes/60)+'h '+(minutes%60)+'m';
  if(minutes)return minutes+'m '+Math.floor(ms/1000%60)+'s';
  return (ms/1000).toFixed(1)+'s';
}
const labels:Record<string,string> = {
  CONNECTED:'Connected', DISCONNECTED:'Disconnected', UNKNOWN:'Unknown',
  FRESH:'Fresh', STALE:'Stale', TERMINAL_BUSY:'Terminal busy', STARTING:'Checking',
  UNVERIFIED_QUOTE_CLOCK:'Unverified broker clock', FUTURE_QUOTE:'Clock mismatch',
  NO_FEED_IDENTITY:'Feed unavailable', BROKER_DISCONNECTED:'Broker disconnected',
  HEARTBEAT_EXPIRED:'Heartbeat expired', UNSTABLE_FEED:'Feed changed',
  NO_TERMINAL_STATUS:'Status unavailable', QUOTE_UNAVAILABLE:'Quote unavailable',
  PROBE_UNAVAILABLE:'Probe unavailable', TERMINAL_UNAVAILABLE:'Terminal unavailable',
  PROBE_TIMEOUT:'Probe timed out'
};

export function BrokerHeartbeat({symbol}:{symbol:string}) {
  const [reading, setReading] = useState<Received>();
  const [now, setNow] = useState(Date.now);
  const [failed, setFailed] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [history, setHistory] = useState<Reading[]>();
  const path = '/market/mt5/heartbeat';
  const query = '?symbol='+encodeURIComponent(symbol);
  useEffect(()=>{
    if(mt5Disabled)return;
    let active=true, timer:number;
    const interval=window.setInterval(()=>setNow(Date.now()),500);
    async function poll(){
      const started=Date.now();
      let delay=2000;
      try {
        const sample=await api.get<Reading>(path+query,{signal:AbortSignal.timeout(4000)});
        if(!active)return;
        if(sample.symbol!==symbol)throw Error('Mismatched instrument');
        setReading({sample,started});setNow(Date.now());setFailed(false);
        if(sample.reason==='STARTING')delay=500;
      } catch {
        if(active){setReading(undefined);setFailed(true);}
      }
      if(active)timer=window.setTimeout(poll,delay);
    }
    void poll();
    return ()=>{active=false;window.clearTimeout(timer);window.clearInterval(interval);};
  },[query,symbol]);

  const current = reading?.sample.symbol===symbol ? reading : undefined;
  const observed = current?.sample.observed_ms;
  useEffect(()=>{
    if(!expanded||mt5Disabled)return;
    let active=true;
    api.get<Reading[]>(path+'/history'+query+'&limit=8',{signal:AbortSignal.timeout(4000)})
      .then(rows=>{if(active)setHistory(rows.filter(r=>r.symbol===symbol));})
      .catch(()=>{if(active)setHistory(undefined);});
    return ()=>{active=false;};
  },[expanded,observed,query,symbol]);

  if(mt5Disabled)return null;
  // Count request transit time conservatively. A stalled browser must not
  // freeze either a positive connection status or a fresh quote on screen.
  const elapsed=current?now-current.started:0;
  const expired=current&&(elapsed<0||(current.sample.sample_age_ms??0)+elapsed>current.sample.ttl_ms);
  const sample=expired?undefined:current?.sample;
  const connection=sample?.connection??'UNKNOWN';
  const age=sample?.quote_age_ms!=null?sample.quote_age_ms+elapsed:null;
  const freshness=sample&&age!=null&&age>=0
    ? age>sample.quote_limit_ms?'STALE':sample.freshness : 'UNKNOWN';
  const reason=failed?'Monitor unavailable':expired?'Heartbeat expired':sample?.reason?labels[sample.reason]:!sample?'Checking':'';
  return <section className="broker-heartbeat" aria-label="MT5 broker heartbeat">
    <div>
      <span>MT5 connection <b data-state={connection}>{labels[connection]}</b></span>
      <span>{symbol} quote <b data-state={freshness}>{labels[freshness]}</b> {age!=null&&'· '+quoteAge(age)}</span>
      {observed!=null&&<span>Checked {clock(observed)} UTC</span>}
      {reason&&connection!=='DISCONNECTED'&&<span>{sample?.clock_lead_ms
        ?'Tick '+(sample.clock_lead_ms/1000).toFixed(3)+'s ahead of PC at check':reason}</span>}
      {sample?.history_unavailable&&<span>History unavailable</span>}
      <button type="button" aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}>Heartbeat history</button>
    </div>
    {expanded&&<>
      <p>Live terminal status is checked every 2 seconds. The Midnight quote limit is 5 seconds even when connected. Samples are kept locally for 7 days.</p>
      {!history?.length?<p>No recent samples available.</p>:
        <table aria-label="Recent MT5 samples"><thead><tr><th>UTC</th><th>Connection</th><th>Quote</th><th>Age</th></tr></thead>
          <tbody>{history.filter(r=>r.symbol===symbol).map((r,i)=><tr key={i}>
            <td>{r.observed_ms!=null&&clock(r.observed_ms)}</td><td>{labels[r.connection]}</td>
            <td>{labels[r.freshness]}</td><td>{r.clock_lead_ms?r.clock_lead_ms+' ms ahead':r.quote_age_ms==null?'—':r.quote_age_ms+' ms'}</td>
          </tr>)}</tbody></table>}
    </>}
  </section>;
}
