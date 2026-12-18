import {useEffect, useRef, useState} from 'react';
import {api} from '../api';
import {root, stamp, type Venue} from './model';
import './rollingCapture.css';
import {FeatureReview} from './FeatureReview';

type Binding={id:string;day:string;instruments:{provider:string;venue:Venue;symbol:string}[]};
type Group={venue:Venue;provider:string;stream_id:string;seq:number;segments:number;state:string;
  gaps:number;generation:number;watermarks:Record<string,number>;
  members:{symbol:string;identity:string;scale:number}[]};
type Snapshot={enabled:boolean;revision:string;registry_id:string|null;server_ms:number;follow_dates:boolean;
  order_authority:false;groups:Group[]};
type Observation={seq:number;kind:'GAP'|'QUOTE'|'REVISION';identity:string;reason?:string;received_ms:number;
  observed_ms:number;bid:number|null;ask:number|null;previous_seq?:number;late:boolean};
type Page={stream_id:string;after:number;events:Observation[];order_authority:false};
const path=root+'/rolling';
const label=(s:string)=>s.replaceAll('_',' ').toLowerCase();

function Review({group}:{group:Group}){
  const [page,show]=useState<Page>();
  const [busy,lock]=useState(false);
  const [error,fail]=useState(false);
  const count=12;
  async function load(after:number){
    lock(true);fail(false);
    try{
      const data=await api.get<Page>(path+'/'+group.stream_id+'?after='+after+'&limit='+count);
      if(data.stream_id!==group.stream_id||data.after!==after||data.order_authority!==false||
        data.events.some((r,i)=>r.seq!==after+i+1||!group.members.some(m=>m.identity===r.identity)))throw Error();
      show(data);
    }catch{show(undefined);fail(true);}
    finally{lock(false);}
  }
  return <>
    <div className="md-inline">
      <button disabled={busy||!group.seq} onClick={()=>void load(Math.max(0,group.seq-count))}>Inspect recent events</button>
      {page&&<>
        <button disabled={busy||!page.after} onClick={()=>void load(Math.max(0,page.after-count))}>Earlier</button>
        <button disabled={busy||page.after+page.events.length>=group.seq}
          onClick={()=>void load(page.after+page.events.length)}>Later</button>
      </>}
    </div>
    {error&&<p role="alert">Could not verify this event sequence.</p>}
    {page&&<ol className="rc-events" start={page.after+1}>{page.events.map(row=>{
      const m=group.members.find(m=>m.identity===row.identity)!;
      const price=(v:number|null)=>v===null?'unknown':(v/m.scale).toFixed(Math.log10(m.scale));
      return <li key={row.seq}><b>{m.symbol}</b> · {label(row.kind)} {row.previous_seq&&'of #'+row.previous_seq}
        {row.late?' · late':''} · {row.kind==='GAP'?label(row.reason??'unknown'):'Bid '+price(row.bid)+' / Ask '+price(row.ask)}
        <small>Observed {stamp(group.venue,row.observed_ms,true)} · Received {stamp(group.venue,row.received_ms,true)}</small>
      </li>;
    })}</ol>}
  </>;
}

function Exercise(){
  const [step,advance]=useState(0);
  return <details data-lesson="capture.rotation.v1">
    <summary>Try a restart with overlapping ticks · simulated</summary>
    <p>Each segment holds two observations. Both ticks at 10:00:00 have the same price and different occurrence numbers.</p>
    <div className="rc-track" aria-hidden="true">
      {['#1 · 1.1000','#2 · 1.1000','#3 · 1.1001','#4 · gap'].map((s,i)=>
        <span key={s} className={i<(step===0?2:step+1)?'seen':''}>{s}</span>)}
    </div>
    <p aria-live="polite">{['Segment 1 is full. Both ticks count. The position stays open.',
      'Restart reads tick #2 again. The stored occurrence matches, so the sequence stays at 2.',
      'Segment 2 starts with tick #3. The open position and the pending order are unchanged.',
      'The provider disconnects. Event #4 records the gap. No price or fill is invented.'][step]}</p>
    <div className="md-inline">
      <button disabled={step===0} onClick={()=>advance(step-1)}>Previous step</button>
      <button onClick={()=>advance((step+1)%4)}>{['Restart stream','Receive next tick','Disconnect feed','Repeat exercise'][step]}</button>
    </div>
  </details>;
}

export function RollingCapture({registry}:{registry?:Binding}){
  const [opened,open]=useState(false);
  const [data,show]=useState<Snapshot>();
  const [busy,lock]=useState(false);
  const [consent,permit]=useState('');
  const [follow,carry]=useState(false);
  const [error,fail]=useState('');
  const [attempt,reload]=useState(0);
  const active=useRef(0);
  useEffect(()=>{
    if(!opened||busy)return;
    const id=++active.current;
    let timer:number;
    async function read(){
      try{
        const next=await api.get<Snapshot>(path);
        if(id!==active.current)return;
        if(next.order_authority!==false)throw Error();
        show(next);
        if(next.enabled)timer=window.setTimeout(read,4000);
      }catch{
        if(id===active.current){show(undefined);fail('Status unavailable. Check the local backend and reload.');}
      }
    }
    void read();
    return ()=>{active.current++;window.clearTimeout(timer);};
  },[opened,busy,attempt]);
  const scope=registry&&data?registry.id+data.revision:'';
  useEffect(()=>{carry(false);permit('');},[scope]);
  async function change(){
    if(!data||busy||(!data.enabled&&(!registry||scope!==consent)))return;
    active.current++;lock(true);permit('');fail('');
    try{
      const next=await api.post<Snapshot>(path,data.enabled?{action:'STOP',revision:data.revision}:
        {action:'START',revision:data.revision,registry_id:registry!.id,consent:true,follow_dates:follow});
      if(next.order_authority!==false||next.enabled===data.enabled||
        (next.enabled&&(next.registry_id!==registry?.id||next.follow_dates!==follow)))throw Error();
      show(next);
    }catch{
      show(undefined);
      fail('Change not confirmed. Check for another recording, changed session hours or an unsupported provider. Reload before retrying.');
    }finally{lock(false);}
  }
  return <details className="rolling-capture" onToggle={e=>{
    if(e.target!==e.currentTarget)return;
    open(e.currentTarget.open);permit('');carry(false);show(undefined);fail('');
  }}>
    <summary>Continuous observation · up to four instruments</summary>
    <p>Records quotes only. The interactive backend can keep collecting with this page closed.
      The headless supervisor cannot open provider sessions.</p>
      <button disabled={busy} onClick={()=>{fail('');permit('');carry(false);reload(attempt+1);}}>Reload observation status</button>
    {error&&<p role="alert">{error}</p>}
    {data&&<>
      <h4>{data.enabled?'Observation requested':'Observation off'}</h4>
      {data.enabled?<><p>{data.follow_dates?'Later dates can reuse revalidated mappings.':'Saved dates only.'}</p>
        <button disabled={busy} onClick={()=>void change()}>Stop continuous observation</button></>
        :registry?<fieldset disabled={busy}>
          <p>Start with {registry.day} · {registry.instruments.map(i=>i.provider+' '+i.venue+' '+i.symbol).join(', ')}</p>
          <p>Use MT5, Kite or Upstox. Each day needs verified hours and a matching instrument set.
            Stop the current plan before changing its sources.</p>
          <label className="mx-check"><input type="checkbox" checked={follow}
            onChange={e=>{carry(e.target.checked);permit('');}}/>On days without a saved set, recheck the same
            mappings against the dated listings and calendar for observation only.</label>
          <label className="mx-check"><input type="checkbox" checked={consent===scope}
            onChange={e=>permit(e.target.checked?scope:'')}/>I permit read-only provider access and local recording,
            including after this profile restarts, until I stop it.</label>
          <button disabled={consent!==scope} onClick={()=>void change()}>Start continuous observation</button>
        </fieldset>:<p>Load or save an instrument day above to start.</p>}
      {data.groups.map(g=><article key={g.stream_id}>
        <h4>{g.venue} · {g.provider} · {label(g.state)}</h4>
        {g.state==='LOGIN_REQUIRED'&&<p>Verify the provider login and venue access. Stop and restart the entire plan to reconnect.</p>}
        {g.state==='RECONFIRM_PROFILE'&&<p>This profile changed. Review the bindings before stopping and confirming a new plan.</p>}
        <small>{g.seq} events · {g.segments} segments · {g.gaps} gaps · Worker generation {g.generation} · {g.venue==='FX'?'UTC':'IST'}</small>
        {g.members.map(m=>{
          const mark=g.watermarks[m.identity];
          return <p key={m.identity}><b>{m.symbol}</b> · {mark==null?'No observed price':
            'Last observed '+stamp(g.venue,mark,true)+(data.server_ms-mark>10000?' · stale':'')}</p>;
        })}
        <Review group={g}/>
      </article>)}
      <FeatureReview key={data.revision} revision={data.revision}
        members={data.groups.flatMap(g=>g.members.map(m=>({...m,venue:g.venue})))}/>
    </>}
    <Exercise/>
  </details>;
}
