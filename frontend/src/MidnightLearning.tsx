import {useEffect, useState} from 'react';
import {api} from './api';
import {SelectControl} from './FormControls';

const feeds:Record<string,string>={'mt5:MetaQuotes-Demo':'MetaQuotes Demo','exness:standard':'Exness Standard','dukascopy:archived':'Dukascopy'};
const patterns:Record<string,string>={pivot_retest:'Pivot · M15 retest',pivot_range_reversal:'Pivot · range reversal',retest:'M15 retest',range_reversal:'Range reversal',simultaneous:'Simultaneous',sweep_first:'Sweep first',context_first:'Context first'};
export function patternName(key:string){return patterns[key]??key.replaceAll('_',' ');}
type Stats={windows?:number;observations:number;signals:number;rejected:number;unfilled:number;closed:number;net_r:number|null};
type Row={decision:number;symbol:string;feed:string;side:string;pattern:string;state:string;reason:string|null;net_r:number|null;replay:string};
type Report={summary:Stats;brokers:(Stats&{feed:string})[];rows:Row[]};
const ny=new Intl.DateTimeFormat('en-GB',{timeZone:'America/New_York',year:'numeric',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});
const count=(n:number)=>n.toLocaleString('en-US');
const result=(n:number|null)=>n===null?'—':n.toFixed(2)+'R';
const size=20;

export function MidnightLearning({close}:{close:()=>void}){
  const [filters,setFilters]=useState<Record<string,string>>({workflow:'reference',feed:'',symbol:'',state:''});
  const [offset,page]=useState(0);
  const [report,show]=useState<Report>();
  const [error,fail]=useState('');
  const params=new URLSearchParams(Object.entries(filters).filter(([,v])=>v));
  const path='/midnight/learning?'+params+'&offset='+offset+'&limit='+size;
  useEffect(()=>{
    let active=true;
    api.get<Report>(path).then(data=>{if(active)show(data);}).catch(e=>{if(active)fail(e.message);});
    return ()=>{active=false;};
  },[path]);
  function reset(){show(undefined);fail('');}
  function filter(key:string,label:string,choices:Record<string,string>){
    return <label>{label}<SelectControl value={filters[key]} onChange={e=>{
      reset();page(0);setFilters({...filters,[key]:e.target.value});
    }}>{Object.entries(choices).map(([value,name])=><option key={value} value={value}>{name}</option>)}</SelectControl></label>;
  }
  const s=report?.summary;
  return <section className="midnight-replay terminal-suite midnight-learning" aria-label="Learning database">
    <header className="midnight-heading"><h1>Midnight learning database</h1><button className="small-tool" onClick={close}>Return to replay</button></header>
    <div className="midnight-toolbar">
      {filter('workflow','Dataset',{reference:'Original observations',adaptive:'Adaptive replay',execution:'Execution quality'})}
      {filter('feed','Broker',{'':'All brokers',...feeds})}
      {filter('symbol','Pair',{'':'Both pairs',AUDUSD:'AUDUSD',GBPUSD:'GBPUSD'})}
      {filter('state','Outcome',{'':'All outcomes',rejected:'Rejected',unfilled:'Unfilled',closed:'Closed'})}
    </div>
    {error?<p role="alert">{error}</p>:!report||!s?<p role="status">Reading observations…</p>:<>
      <p role="status"><strong>{count(s.observations)} observations</strong> · {count(s.signals)} distinct signals by pair, time and direction</p>
      {s.windows!==undefined&&<p>{count(s.windows)} historical quote windows for the selected brokers and pairs · Counted separately from setups</p>}
      <p>These studies cover overlapping sessions. Only closed trades contribute to returns in units of initial risk (R).</p>
      {s.observations>0&&<>
        <div className="learning-scroll"><table aria-label="Outcomes by broker"><thead><tr><th>Broker</th><th>Observations</th><th>Rejected</th><th>Unfilled</th><th>Closed</th><th>Net R</th></tr></thead>
          <tbody>{report.brokers.map(b=><tr key={b.feed}><th>{feeds[b.feed]}</th><td>{count(b.observations)}</td><td>{count(b.rejected)}</td><td>{b.unfilled}</td><td>{b.closed}</td><td>{result(b.net_r)}</td></tr>)}</tbody></table></div>
        <div className="midnight-transport"><strong>Decisions · {count(offset+1)}–{count(offset+report.rows.length)} of {count(s.observations)}</strong>
          <button disabled={!offset} onClick={()=>{reset();page(offset-size);}}>Previous</button>
          <button disabled={offset+size>=s.observations} onClick={()=>{reset();page(offset+size);}}>Next</button></div>
        <div className="learning-scroll"><table aria-label="Decision history"><thead><tr><th>Replay · New York</th><th>Broker</th><th>Pair</th><th>Setup</th><th>Outcome</th><th>Reason</th><th>Net R</th></tr></thead>
          <tbody>{report.rows.map(r=><tr key={r.replay}><td><a href={r.replay} target="_blank" rel="noopener">{ny.format(r.decision*1000)} ↗</a></td>
            <td>{feeds[r.feed]}</td><td>{r.symbol} · {r.side}</td><td>{patternName(r.pattern)}</td><td>{r.state}</td><td>{r.reason?.replaceAll('_',' ').toLowerCase()??'—'}</td><td>{result(r.net_r)}</td></tr>)}</tbody></table></div>
      </>}
    </>}
  </section>;
}
