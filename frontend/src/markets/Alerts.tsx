import { useEffect, useRef, useState } from 'react';
import { Bell, BellOff } from 'lucide-react';
import { useData } from '../useResearchData';
import { api } from '../api';
import type { Scope, Capture } from './model';
import { root, scale, price, stamp, useAction } from './model';
import './priceAlerts.css';

type Rule={id:string;symbol:string;edge:string;level:number;status:string;observed:number;price:number;revision:string};
const path=root+'/alerts';

function Threshold({symbol,factor,rule,busy,save,cancel}:{
  symbol:string;factor:number;rule?:Rule;busy:boolean;
  save:(edge:string,level:string,reset:()=>void)=>void;cancel?:()=>void;
}) {
  const [level,change]=useState(rule?price(rule.level,factor):''),[edge,side]=useState(rule?.edge??'ABOVE');
  const decimals=Math.log10(factor);
  return <form className="md-inline" onSubmit={event=>{
    event.preventDefault();
    if(!busy)save(edge,level,()=>change(''));
  }}>
    <label>{symbol}<select value={edge} onChange={e=>side(e.target.value)}>
      <option value="ABOVE">At or above</option><option value="BELOW">At or below</option>
    </select></label>
    <label>Price<input inputMode="decimal" required value={level} maxLength={14}
      placeholder={(0).toFixed(decimals)} pattern={'[0-9]{1,8}([.][0-9]{1,'+decimals+'})?'}
      title={'Use up to '+decimals+' decimal places'} onChange={e=>change(e.target.value)}/></label>
    <button className="md-primary" disabled={busy||!level}>{rule?'Save threshold':'Arm'}</button>
    {cancel&&<button type="button" disabled={busy} onClick={cancel}>Discard</button>}
  </form>;
}

export function Alerts({scope,capture}:{scope:Scope;capture:Capture}) {
  const [revision,refresh]=useState(0),[editing,edit]=useState<Rule>();
  const [desktop,enable]=useState(false),[notice,setNotice]=useState('');
  const seen=useRef(new Set<string>());
  const {busy,error,run}=useAction();
  const session=capture.id, live=capture.state==='RUNNING'&&capture.server_ms<capture.deadline;
  const {venue,symbol}=scope;
  const feed=useData<Rule[]>(path+'?session='+session,revision,live);
  const rows=feed?.data;
  useEffect(()=>{
    if(!rows)return;
    for(const row of rows){
      if(row.status!=='FIRED'||seen.current.has(row.id))continue;
      seen.current.add(row.id);
      // The last capture poll can finish before its final FIRED row arrives.
      if(!desktop||row.observed>=capture.deadline||Math.abs(capture.server_ms-row.observed)>10000)continue;
      if(Notification.permission!=='granted'){
        enable(false);setNotice('Desktop notifications are blocked. You can still review alerts here.');break;
      }
      try{
        const factor=scale(venue,row.symbol);
        new Notification('TradeForge · '+venue+' · '+row.symbol,{
          body:price(row.price,factor)+(row.edge==='ABOVE'?' ≥ ':' ≤ ')+price(row.level,factor),tag:row.id});
      }catch{enable(false);setNotice('Desktop notifications are unavailable in this browser.');break;}
    }
  },[rows,desktop,venue,capture.deadline,capture.server_ms]);

  function submit(url:string,body:unknown,success?:()=>void){
    void run(async()=>{
      try{await api.post(url,body);success?.();}
      finally{refresh(n=>n+1);}
    });
  }
  const pending=rows?.filter(row=>row.status==='FIRED').length;
  return <details className="price-alerts">
    <summary>Price alerts{pending!==undefined&&' · '+pending+' awaiting review'}</summary>
    <p>Each alert fires once on a fresh {venue==='FX'?'bid':'last price'} and expires when recording ends.
      {venue!=='FX'&&' Thresholds require a saved exchange schedule and an open session.'}
      {live&&' Keep this feed open for desktop notifications.'}</p>
    {live&&<div className="md-title">
      <Threshold key={symbol} symbol={symbol} factor={scale(venue,symbol)} busy={busy}
        save={(edge,price,reset)=>submit(path,{session,symbol,edge,price},reset)}/>
      {'Notification' in window&&<button disabled={busy||!rows} aria-pressed={desktop} onClick={()=>run(async()=>{
        setNotice('');
        if(desktop){enable(false);return;}
        const allowed=await Notification.requestPermission()==='granted';
        enable(allowed);
        if(!allowed)setNotice('Desktop permission was not granted. You can still review alerts here.');
      })}>{desktop?<Bell size={15}/>:<BellOff size={15}/>} Desktop alerts</button>}
    </div>}
    {notice&&<p role="status">{notice}</p>}
    {(error||feed?.error)&&<p role="alert">{error||feed?.error}</p>}
    {!feed&&<p role="status">Loading alerts…</p>}
    {rows?.length===0&&<p>No thresholds saved for this recording.</p>}
    {rows&&rows.length>=200&&<p>All active and unacknowledged alerts are shown, plus up to 200 completed rules.</p>}
    <div className="mx-scroll" aria-live="polite">
      {rows?.map(r=>{
        const factor=scale(venue,r.symbol);
        const active=live&&['ARMED','PAUSED'].includes(r.status);
        const action=(name:string)=><button disabled={busy} onClick={()=>submit(path+'/'+r.id+'/'+name.toLowerCase(),{},
          ()=>{if(editing?.id===r.id)edit(undefined);})}>{name}</button>;
        return <div key={r.id} className="price-rule">
          <div>
            <strong>{r.symbol} {r.edge==='ABOVE'?'≥':'≤'} {price(r.level,factor)}</strong>
            <span data-status={r.status}>{r.status.toLowerCase()}</span>
            {r.observed!=null&&<small>Triggered at {price(r.price,factor)} · {stamp(venue,r.observed,true)} {venue==='FX'?'UTC':'IST'}</small>}
          </div>
          {active&&editing?.id===r.id?
            <Threshold symbol={r.symbol} factor={factor} rule={editing} busy={busy} cancel={()=>edit(undefined)}
              save={(edge,price)=>submit(path+'/'+r.id+'/edit',{session,symbol:r.symbol,edge,price,revision:editing.revision},()=>edit(undefined))}/>:
            <div className="md-inline">
              {active&&<>
                <button disabled={busy} onClick={()=>edit(r)}>Edit</button>
                {action(r.status==='ARMED'?'Pause':'Resume')}{action('Cancel')}
              </>}
              {r.status==='FIRED'&&action('Acknowledge')}
              {['ACKNOWLEDGED','CANCELLED','EXPIRED'].includes(r.status)&&action('Delete')}
            </div>}
        </div>;
      })}
    </div>
  </details>;
}
