import {useEffect,useState} from 'react';
import {api} from './api';
import {SelectControl} from './FormControls';
import {patternName} from './MidnightLearning';
import './midnightRegime.css';

export type Regime={
  name:string;direction:string|null;sessions:number;efficiency:number|null;activity:number|null;volatility:number|null;
  action:string;prior:{observations:number;closed:number;days:number;wins:number;net_r:number;mean_r:number|null;adverse:boolean};
};
type Stats={observations:number;orders:number;stale:number;closed:number;wins:number;net_r:number|null;win_pct:number|null;mean_r:number|null;max_drawdown_r:number|null};
type Report={sessions:number;complete:number;last:string|null;next_session:string;control:Stats;regime:Stats;
  environments:{name:string;control:Stats;regime:Stats}[];
  patterns:(Stats&{name:string;pattern:string;days:number;replay:string|null})[]};
const labels:Record<string,string>={unknown:'Unknown',ranging:'Ranging',trending:'Trending',low_liquidity:'Low liquidity',volatile:'Volatile'};
const brokers:Record<string,string>={'brokers-mt5':'MetaQuotes Demo',exness:'Exness Standard',dukascopy:'Dukascopy'};
const fmt=(n:number|null,suffix:string,precision=2)=>n==null?'—':n.toFixed(precision)+suffix;
const pct=(s:Stats)=>fmt(s.win_pct,'%',1);

export function RegimeEvidence({value:r}:{value:Regime}){
  const prior=r.prior;
  return <section className="regime-evidence" aria-label="Regime evidence">
    <strong>{labels[r.name]}{r.direction?' · '+r.direction+' over one hour':''}</strong>
    <p>Tick activity {fmt(r.activity,'×')} · Volatility {fmt(r.volatility,'×')}<br/>
      Compared with {r.sessions} earlier sessions at the same New York time</p>
    <p>Directional efficiency · {r.efficiency===null?'Unavailable':fmt(r.efficiency*100,'%',1)}</p>
    <p>Earlier trades for this setup and regime · {prior.wins} wins in {prior.closed} closes over {prior.days} days · {fmt(prior.mean_r,'R')} per close</p>
    <strong>{r.action==='retain'?'Retained by the regime filter':r.action==='risk_block'?'Blocked by earlier checks':'Skipped · '+r.action.replaceAll('_',' ').toLowerCase()}</strong>
    <details><summary>How the filter learns</summary>
      <p>Low liquidity means fewer than half the usual ticks or a stale or wide quote. Volatile hours have at least 1.5 times the usual movement. Trending hours retain at least 45% of their price path as a net move.</p>
      <p>Low liquidity or insufficient market data blocks entry. After eight distinct days with closed trades, a setup is skipped if fewer than one third won and total R is negative. Only earlier resolved Phase 5 outcomes for this broker and pair count.</p>
    </details>
  </section>;
}

function Comparison({name,s}:{name:string;s:Stats}){
  return <tr><th>{name}</th><td>{s.orders}</td><td>{s.stale}</td><td>{s.closed}</td><td>{s.wins}</td><td>{pct(s)}</td>
    <td>{fmt(s.max_drawdown_r,'R')}</td><td>{fmt(s.net_r,'R')}</td></tr>;
}

export function RegimePerformance({pair,label,close}:{pair:string;label?:string;close:()=>void}){
  const [feed,setFeed]=useState(label?.startsWith('Exness')?'exness':label?.startsWith('Dukascopy')?'dukascopy':'brokers-mt5');
  const [symbol,setSymbol]=useState(pair);
  const [scope,setScope]=useState('historical');
  const [name,setName]=useState('');
  const [revision,reload]=useState(0);
  const [state,setState]=useState<{key:string;data?:Report;error?:string}>();
  const path='/midnight-regime/performance?'+new URLSearchParams({broker:feed,symbol,scope});
  const key=path+'#'+revision;
  useEffect(()=>{
    let active=true;
    api.get<Report>(path).then(data=>{if(active)setState({key,data});}).catch(e=>{if(active)setState({key,error:e.message});});
    return ()=>{active=false;};
  },[path,key]);
  const data=state?.key===key?state.data:undefined;
  return <section className="midnight-replay midnight-learning terminal-suite regime-report" aria-label="Regime performance">
    <header className="midnight-heading"><h1>Regime performance</h1><button onClick={close}>Return to replay</button></header>
    <div className="midnight-toolbar">
      <label>Broker<SelectControl value={feed} onChange={e=>{setFeed(e.target.value);setName('');}}>
        {Object.entries(brokers).map(([id,n])=><option key={id} value={id}>{n}</option>)}</SelectControl></label>
      <label>Pair<SelectControl value={symbol} onChange={e=>{setSymbol(e.target.value);setName('');}}><option>AUDUSD</option><option>GBPUSD</option></SelectControl></label>
      <label>Sample<SelectControl value={scope} onChange={e=>{setScope(e.target.value);setName('');}}>
        <option value="historical">Historical replay</option><option value="prospective">Independent forward</option></SelectControl></label>
      <button onClick={()=>reload(i=>i+1)}>Refresh</button>
    </div>
    {state?.key===key&&state.error?<p role="alert">{state.error}</p>:!data?<p role="status">Loading the verified ledger…</p>:
      !data.sessions?<p role="status">No independent sessions scored yet. Next New York session · {data.next_session}</p>:<>
      <p role="status"><strong>{data.sessions.toLocaleString('en-US')} sessions through {data.last}</strong> · {data.complete.toLocaleString('en-US')} with complete intraday coverage</p>
      <div className="learning-scroll"><table aria-label="Policy comparison"><thead><tr>
        {['Policy','Orders','Stale','Closed','Wins','Win rate','Drawdown','Net R'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody><Comparison name="Phase 5 control" s={data.control}/><Comparison name="Phase 8 regime filter" s={data.regime}/></tbody></table></div>
      <h2>Where setups occurred</h2>
      <div className="learning-scroll"><table aria-label="Regime comparison"><thead><tr>
        {['Regime','Setups','Control orders','Retained orders','Control R','Phase 8 R'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{data.environments.map(r=><tr key={r.name}><th>{labels[r.name]}</th><td>{r.control.observations.toLocaleString('en-US')}</td>
          <td>{r.control.orders}</td><td>{r.regime.orders}</td><td>{fmt(r.control.net_r,'R')}</td><td>{fmt(r.regime.net_r,'R')}</td></tr>)}</tbody></table></div>
      <div className="midnight-heading"><h2>Setup history · Phase 5 control</h2>
        <label>Regime<SelectControl value={name} onChange={e=>setName(e.target.value)}><option value="">All regimes</option>
          {data.environments.map(r=><option key={r.name} value={r.name}>{labels[r.name]}</option>)}</SelectControl></label></div>
      <p>Sorted by days with closed trades. The filter needs eight such days before using returns. Broker results can include the same market move.</p>
      <div className="learning-scroll"><table aria-label="Setup history by regime"><thead><tr>
        {['Setup','Regime','Orders','Days','Closed','Wins','Win rate','Mean R','Net R'].map(h=><th key={h}>{h}</th>)}</tr></thead>
        <tbody>{data.patterns.filter(r=>!name||r.name===name).map(r=><tr key={r.name+'/'+r.pattern}>
          <td>{r.replay?<a href={r.replay} target="_blank" rel="noopener">{patternName(r.pattern)} ↗</a>:patternName(r.pattern)}</td>
          <td>{labels[r.name]}</td><td>{r.orders}</td><td>{r.days}</td><td>{r.closed}</td><td>{r.wins}</td><td>{pct(r)}</td>
          <td>{fmt(r.mean_r,'R')}</td><td>{fmt(r.net_r,'R')}</td></tr>)}</tbody></table></div>
    </>}
  </section>;
}
