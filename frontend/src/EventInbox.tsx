import {Bell, ChevronLeft, ChevronRight, X} from 'lucide-react';
import {useEffect, useRef, useState, type FormEvent} from 'react';
import {api} from './api';
import './eventInbox.css';
import {SavedFeatures} from './markets/FeatureReview';
import {Explain} from './MethodLibrary';
import {ChartButton} from './PaperCharts';

const root='/markets/events';
const words=(s:string)=>s.toLowerCase().replaceAll('_',' ');
const time=new Intl.DateTimeFormat('en-IN',{timeZone:'Asia/Kolkata',day:'2-digit',month:'short',
  year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
type Delivery={id:string;channel:string;attempts:number;state:string;reason?:string};
type Item={seq:number;key:string;stage:string;at_ms:number;severity:string;symbol?:string;venue?:string;
  mode:string;reason?:string;lesson?:string;deliveries:Delivery[]};
type Page={items:Item[];latest:number;through:number};
type Preferences={revision:number;desktop:boolean;mobile:boolean;binding:string|null;
  stages:string[];symbols:string[];severities:string[]};
type Recipient={revision:string;state:string;enabled:boolean;supported:boolean};
type Claim={event:Item;id:string;token:string;count:number};
const pageSize=20;

async function notify(){
  if(!('Notification' in window)||Notification.permission!=='granted')return;
  const job=await api.post<Claim|null>(root+'/desktop/next',{});
  if(!job)return;
  const {token,event}=job;
  const check=await api.post<{valid:boolean}>(root+'/desktop/verify',{token});
  if(!check.valid)return;
  let reason:string|undefined;
  if(!('Notification' in window))reason='UNAVAILABLE';
  else if(Notification.permission!=='granted')reason='PERMISSION_DENIED';
  else try{
    new Notification('TradeForge · '+event.mode,{
      tag:job.id,body:words(event.stage)+(job.count>1?' × '+job.count:'')+' · '+event.severity,
    });
  }catch{reason='DELIVERY_FAILED';}
  await api.post(root+'/desktop/complete',{token,success:!reason,reason});
}

function Settings({changed}:{changed:()=>void}){
  const [prefs,set]=useState<Preferences>();
  const [mobile,store]=useState<Recipient>();
  const [error,fail]=useState('');
  const [notice,inform]=useState('');
  const [busy,lock]=useState(false);
  const [request,reload]=useState(0);
  useEffect(()=>{
    let live=true;
    fail('');set(undefined);store(undefined);
    void Promise.all([api.get<Preferences>(root+'/preferences'),api.get<Recipient>(root+'/mobile')])
      .then(([p,m])=>{if(live){set(p);store(m);}})
      .catch(()=>{if(live)fail('Cannot read delivery preferences. Check the local service.');});
    return ()=>{live=false;};
  },[request]);
  async function save(e:FormEvent<HTMLFormElement>){
    e.preventDefault();
    if(!prefs||busy)return;
    const form=new FormData(e.currentTarget);
    const list=(name:string)=>String(form.get(name)??'').toUpperCase().split(/[,\s]+/).filter(Boolean);
    inform('');fail('');lock(true);
    try{
      const desktop=form.has('desktop');
      if(desktop&&(!('Notification' in window)||await Notification.requestPermission()!=='granted')){
        fail('Allow browser notifications or turn off Desktop to save.');return;
      }
      const saved=await api.post<Preferences>(root+'/preferences',{
        revision:prefs.revision,desktop,mobile:form.has('mobile'),binding:prefs.binding,
        stages:list('stages'),symbols:list('symbols'),severities:form.getAll('severity'),
      });
      set(saved);inform('Preferences saved. New events will use this selection.');changed();
    }catch{fail('Preferences were not confirmed. Reload and check the selection.');}
    finally{lock(false);}
  }
  async function recipient(form?:HTMLFormElement){
    if(!mobile||busy)return;
    const details=form&&new FormData(form);
    form?.reset();
    inform('');fail('');lock(true);
    try{
      await api.post(root+'/mobile/'+(details?'save':'forget'),details?{
        revision:mobile.revision,bot_token:details.get('token'),chat_id:details.get('chat'),consent:true,
      }:{revision:mobile.revision});
      inform(details?'Recipient saved. Select Mobile and save preferences to enable delivery.':'Recipient removed.');
      reload(n=>n+1);changed();
    }catch{fail('Recipient change not confirmed. Check Windows protection and reload.');}
    finally{lock(false);}
  }
  return <div className="ev-settings">
    <p>Every event stays in this local inbox. Optional channels receive the mode, severity and stage.
      Filters apply to those channels only. Empty filters include everything.</p>
    {error&&<p role="alert">{error}</p>}
    {notice&&<p role="status">{notice}</p>}
    {prefs&&mobile&&<>
      {prefs.desktop&&(!('Notification' in window)||Notification.permission!=='granted')&&
        <p role="alert">Desktop is enabled. This tab needs browser permission to receive notifications.</p>}
      <form key={prefs.revision} onSubmit={save}>
        <fieldset disabled={busy}>
          <label><input type="checkbox" name="desktop" defaultChecked={prefs.desktop}/>Desktop · while a trusted tab is open</label>
          <label><input type="checkbox" name="mobile" defaultChecked={prefs.mobile}
            disabled={!prefs.binding||mobile.state!=='READY'}/>Mobile · send to my saved Telegram chat</label>
          <label>Stages<input type="text" name="stages" placeholder="RESERVED, CLOSED, FEED_GAP" defaultValue={prefs.stages.join(', ')}/></label>
          <label>Symbols<input type="text" name="symbols" placeholder="EURUSD, INFY" defaultValue={prefs.symbols.join(', ')}/></label>
          <div className="ev-line">{['INFO','WARNING','CRITICAL'].map(s=><label key={s}>
            <input type="checkbox" name="severity" value={s} defaultChecked={prefs.severities.includes(s)}/>{words(s)}</label>)}</div>
          <small>Saving supersedes pending deliveries under the previous preferences.</small>
          <button className="ev-primary">Save delivery preferences</button>
        </fieldset>
      </form>
      <details><summary>Telegram recipient · {words(mobile.state)}</summary>
        {mobile.supported?<><p>Stored with Windows user protection for this profile. Saving a recipient disables mobile delivery until you enable it again.</p>
          <form autoComplete="off" onSubmit={e=>{e.preventDefault();void recipient(e.currentTarget);}}>
            <fieldset disabled={busy}>
              <label>Bot token<input name="token" required type="password" autoComplete="new-password"/></label>
              <label>Private chat ID<input name="chat" type="password" inputMode="numeric" required autoComplete="new-password"/></label>
              <label><input type="checkbox" required/>Store this recipient on this device</label>
              <button>Save recipient</button>
              {mobile.state!=='DISABLED'&&<button type="button" onClick={()=>void recipient()}>Forget recipient</button>}
            </fieldset>
          </form></>:<p>Mobile setup needs Windows user protection.</p>}
      </details>
    </>}
    <button disabled={busy} onClick={()=>{reload(n=>n+1);inform('');}}>Reload preferences</button>
  </div>;
}

function Timeline(){
  const [end,pin]=useState<number>();
  const [replay,rewind]=useState(false);
  const [page,show]=useState<Page>();
  const [offline,fail]=useState(false);
  const [retry,refresh]=useState(0);
  useEffect(()=>{
    let live=true,timer:number;
    show(undefined);fail(false);
    async function poll(){
      try{
        const query=end===undefined?'recent=true':'after='+Math.max(0,end-pageSize)+(replay?'&through='+end:'');
        const data=await api.get<Page>(root+'?'+query+'&limit='+Math.min(end??pageSize,pageSize));
        const through=end??data.through;
        const after=Math.max(0,through-pageSize);
        if((replay&&data.through!==through)||data.latest<through||
          data.items.length!==through-after||data.items.some((r,i)=>r.seq!==after+i+1))throw Error();
        if(live){show({...data,through});fail(false);}
      }catch{if(live)fail(true);}
      if(live&&!replay)timer=window.setTimeout(poll,4000);
    }
    void poll();
    return ()=>{live=false;window.clearTimeout(timer);};
  },[end,retry,replay]);
  function follow(){pin(undefined);rewind(false);}
  return <>
    <div className="ev-line">
      <b>{end===undefined?'Following latest':(replay?'Replaying through #':'Activity through #')+end}</b>
      <button disabled={!page||page.through<=pageSize} onClick={()=>page&&pin(page.through-pageSize)}><ChevronLeft size={14}/>Older</button>
      <button disabled={!page||end===undefined||end>=page.latest}
        onClick={()=>page&&pin(Math.min(page.through+pageSize,page.latest))}>Newer<ChevronRight size={14}/></button>
      {end!==undefined&&<button onClick={follow}>Follow latest</button>}
    </div>
    {offline&&<p role="alert">Timeline unavailable. Displayed events may be stale.
      <button onClick={()=>{follow();refresh(n=>n+1);}}>Reload latest</button></p>}
    {page&&!page.items.length&&<p>No events recorded yet. New paper decisions, filing changes and recording interruptions appear here.</p>}
    {!page&&!offline&&<p>Reading local events…</p>}
    {page&&(end===undefined||page.through===end)&&[...page.items].reverse().map(item=>
      <article key={item.key} data-severity={item.severity}>
        <div className="ev-line"><strong>#{item.seq} · {words(item.stage)}</strong><span>{item.mode}</span><span>{item.severity}</span></div>
        <p>{[item.venue,item.symbol].filter(Boolean).join(' ')} {time.format(item.at_ms)} IST</p>
        {item.reason&&<p>{words(item.reason)}</p>}
        {!replay&&<div className="ev-channels">{item.deliveries.map(d=>
          <span key={d.channel} data-state={d.state}>{words(d.channel)} · {words(d.state)}
            {d.attempts>0?' ('+d.attempts+')':''}{d.reason?' · '+words(d.reason):''}</span>)}</div>}
        <details><summary>Event evidence</summary>
          <p>Stage <code>{item.stage}</code> · Lesson {item.lesson??'not linked'}</p>
          <code>{item.key}</code>
          {item.lesson&&<Explain id={item.lesson} event={item.key} label="Explain this decision"/>}
          {item.lesson==='capture.readiness.v1'&&<SavedFeatures id={item.key}/>}
          {item.mode==='PAPER'&&item.symbol&&<ChartButton event={item.key} label="View chart at this receipt"/>}
          <button onClick={()=>{pin(item.seq);rewind(true);}}>Replay through this event</button>
        </details>
      </article>)}
    <details data-lesson="events.delivery.v1"><summary>Why did a delivery fail?</summary>
      <p>Example · A paper fill creates event 41. The network drops. Reopen the inbox to find the same fill,
        with its delivery waiting or failed. Retrying a message cannot repeat the fill.
        Choose Replay through this event to hide later outcomes and current delivery status.</p>
    </details>
  </>;
}

export function EventInbox(){
  const ref=useRef<HTMLDialogElement>(null);
  const [opened,open]=useState(false);
  const [settings,configure]=useState(false);
  const [version,changed]=useState(0);
  useEffect(()=>{
    let live=true,timer:number;
    async function poll(){
      let next=30000;
      try{
        const prefs=await api.get<Preferences>(root+'/preferences');
        if(live&&prefs.desktop){await notify();next=3000;}
      }catch{ /* Retry independently from the trading and recording UI. */ }
      if(live)timer=window.setTimeout(poll,next);
    }
    void poll();
    return ()=>{live=false;window.clearTimeout(timer);};
  },[version]);
  return <>
    <button className="icon-btn ev-launch" aria-label="Open activity inbox" title="Activity inbox"
      onClick={()=>{configure(false);open(true);ref.current?.showModal();}}><Bell size={17}/></button>
    <dialog ref={ref} className="ev-panel" aria-label="Activity inbox" onClose={()=>open(false)}>
      {opened&&<>
        <div className="ev-header"><h2>Activity inbox</h2>
          <button aria-label="Close activity inbox" onClick={()=>ref.current?.close()}><X size={18}/></button></div>
        <div className="ev-line ev-tabs">
          <button aria-pressed={!settings} onClick={()=>configure(false)}>Timeline</button>
          <button aria-pressed={settings} onClick={()=>configure(true)}>Delivery settings</button>
        </div>
        {settings?<Settings changed={()=>changed(v=>v+1)}/>:<Timeline/>}
      </>}
    </dialog>
  </>;
}
