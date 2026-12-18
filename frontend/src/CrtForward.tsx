import {useEffect, useRef, useState} from 'react';
import {api} from './api';
import {Notice} from './components';
import {ResearchTable, type ResearchRow} from './CrtResearch';
import {SelectControl} from './FormControls';
import {mt5Disabled} from './providerMode';

type Feed = ResearchRow & {
  next_day:string;
  due:string;
  pending:null|{reason:string;retry_at:number};
};
type Snapshot = {
  run?:string; runs:string[]; first_day:string; registered?:string; stopped?:string;
  policy_changed?:boolean; feeds?:{mt5:Feed;exness:Feed};
};
const path='/three-candle-crt/forward';
const utc=(value:string)=>new Date(value).toISOString().slice(0,16).replace('T',' ')+' UTC';

function save(snapshot:Snapshot){
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([JSON.stringify(snapshot,null,2)],{type:'application/json'}));
  a.download='EURUSD-forward-'+snapshot.run+'.json';
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}

function FeedStatus({name,feed,running}:{name:string;feed:Feed;running:boolean}){
  const last=feed.cases.at(-1);
  return <div>
    <strong>{name}</strong>
    <p>{last?last.session+' · '+last.status.replaceAll('_',' '):'No scored sessions yet'}</p>
    {running&&<p className="muted">Next FX day {feed.next_day} · {feed.pending?
      feed.pending.reason+' Retry after '+utc(new Date(feed.pending.retry_at*1000).toISOString()):
      'Eligible after '+utc(feed.due)}</p>}
  </div>;
}

export function CrtForward(){
  const [data,setData]=useState<Snapshot>();
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const generation=useRef(0);
  async function update(action:'start'|'stop'|'read',run?:string){
    const id=++generation.current;
    setBusy(true);
    try{
      const result=action==='read'?
        await api.get<Snapshot>(path+(run?'?run='+encodeURIComponent(run):'')):
        await api.post<Snapshot>(path+'/'+action,action==='stop'?{run}:{});
      if(id===generation.current){setData(result);setError('');}
    }catch(e){
      if(id===generation.current)setError(e instanceof Error?e.message:String(e));
    }finally{
      if(id===generation.current)setBusy(false);
    }
  }
  useEffect(()=>{void update('read');return ()=>{generation.current++;};},[]);
  useEffect(()=>{
    if(busy||!data?.run||data.stopped)return;
    const timer=setTimeout(()=>void update('read'),60000);
    return ()=>clearTimeout(timer);
  },[data,busy]);
  const current=data?.run===data?.runs[0];
  const active=!!data?.run&&!data.stopped;
  const running=active&&!data?.policy_changed&&!mt5Disabled&&!error;
  const state=error?'Status unavailable · Last saved view':
    data?.stopped?'Stopped '+utc(data.stopped):active?running?'Monitoring':'Paused':'Ready to register';
  return <div className="crt-research">
    <h3>EURUSD · New York forward test</h3>
    <p>Paper only. No broker orders. Each feed uses its own GBPUSD quotes for session SMT.
      H4 and H1 reclaims · daily sweep required · first sweep from 07:00 New York · intrabar break · broken level retest · 2R target.</p>
    <p className="muted">Recorded bid/ask spread + 0.5 pip per closed trade. The backend checks completed days after 17:10 New York and catches up on restart. Exness archives can arrive later.</p>
    {mt5Disabled&&<Notice>The offline launcher pauses capture. Use the connected app for both feeds.</Notice>}
    {error&&<Notice tone="red">{error}</Notice>}
    {active&&data?.policy_changed&&<Notice>Strategy code changed. Scoring is paused. Keep the existing evidence and start a separate test after stopping this one.</Notice>}
    {data&&<p role="status">{state} ·
      {' '}First FX day {data.first_day}{data.registered&&' · Registered '+utc(data.registered)}</p>}
    <div className="strategy-actions">
      {data&&current&&!active&&<button type="button" className="btn btn-primary" disabled={busy||mt5Disabled||!!error}
        onClick={()=>void update('start')}>{data.run?'Start new paper test':'Start paper test'}</button>}
      {active&&<button type="button" className="small-tool" disabled={busy} onClick={()=>void update('stop',data.run)}>Stop paper test</button>}
      <button type="button" className="small-tool" disabled={busy} onClick={()=>void update('read')}>Refresh latest</button>
      {data?.run&&<button type="button" className="small-tool" disabled={busy||!!error} onClick={()=>save(data)}>Download forward evidence</button>}
      {data&&data.runs.length>1&&<label>Registered tests<SelectControl value={data.run} disabled={busy}
        onChange={e=>void update('read',e.target.value)}>
        {data.runs.map((r,i)=><option key={r} value={r}>{r.slice(0,8)} · {r.slice(9,15)} UTC{i===0?' · Latest':''}</option>)}
      </SelectControl></label>}
    </div>
    {data?.feeds&&<>
      <div className="strategy-fields">
        <FeedStatus name="MetaQuotes Demo" feed={data.feeds.mt5} running={running}/>
        <FeedStatus name="Exness Standard" feed={data.feeds.exness} running={running}/>
      </div>
      <ResearchTable key={data.run} title="EURUSD · Forward results" timing costs
        rows={{'MetaQuotes Demo':data.feeds.mt5,'Exness Standard':data.feeds.exness}}/>
    </>}
  </div>;
}
