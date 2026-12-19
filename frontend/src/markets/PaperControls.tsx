import {useEffect, useRef, useState} from 'react';
import {api} from '../api';
import {root, type Venue} from './model';
import './paperControls.css';
import {ActivationControls} from '../ActivationHistory';

type SymbolRef={identity:string;symbol:string;venue:Venue};
type Evaluation={cutoff_ms:number;receipt:string;lane_receipt:string;features:number;calculations:number;
  side:'BUY'|'SELL'|null;reason:string;members:{version:string;disposition:string}[]};
type Lane=SymbolRef&{currency:string;status:string;reason:string|null;attempts:number;wins:number;
  evaluation?:Evaluation|null;
  targets:number;net:number;quantity:number;win_target:number;max_attempts:number};
type Policy={win_target:number;max_attempts:number;retry_ms:number;min_rr_bps:number;usd_cents:number;inr_paise:number};
type Snapshot={mode:'PAPER';order_authority:false;revision:string;plan:string|null;registry_id:string|null;
  state:'OFF'|'RUNNING'|'PAUSED'|'EMERGENCY';health:string;configured:boolean;
  available:SymbolRef[];lanes:Lane[];policy:Policy|null};
type Change={action:'PAUSE'|'RESUME'|'EMERGENCY'}|
  {action:'ENABLE'|'REBIND';identities:string[];consent:true;policy?:Policy};
type Send=(request:Change)=>void;

const path=root+'/paper-controls';
const labels={OFF:'Off',RUNNING:'Running',PAUSED:'Paused',EMERGENCY:'Emergency stop active'};
const human=(code:string)=>code.toLowerCase().replaceAll('_',' ');
const money=(minor:number,currency:string)=>(minor/100).toLocaleString(currency==='USD'?'en-US':'en-IN',
  {style:'currency',currency,minimumFractionDigits:2,maximumFractionDigits:2});
const fields=[
  ['win_target','Wins per session','1',0,1,100],
  ['max_attempts','Attempts per session','3',0,1,100],
  ['retry_ms','Retry delay (seconds)','60',3,0,86400000],
  ['min_rr_bps','Minimum reward per unit of risk','1.5',4,1,1000000],
  ['usd_cents','FX capital (USD)','10000',2,10000,1e10],
  ['inr_paise','Cash capital (INR)','100000',2,10000,1e10],
] as const;

// Convert typed digits exactly. Reject exponent notation, hidden rounding and empty fields.
function scaled(value:string,places:number){
  const [whole,part='']=value.split('.');
  if(!/^\d+(\.\d+)?$/.test(value)||part.length>places)return NaN;
  return Number(whole+part.padEnd(places,'0'));
}
const token=(v:unknown)=>typeof v==='string'&&/^[\w-]{1,128}$/.test(v);
const validPolicy=(p:Policy)=>fields.every(([key,,,,min,max])=>
  Number.isSafeInteger(p[key])&&p[key]>=min&&p[key]<=max)&&p.win_target<=p.max_attempts;
function instrument(row:SymbolRef){
  return token(row.identity)&&['FX','NSE','BSE'].includes(row.venue)&&typeof row.symbol==='string'&&
    /^[A-Z0-9][A-Z0-9&.-]{0,19}$/.test(row.symbol);
}
function validEvaluation(v:Evaluation){
  return [v.receipt,v.lane_receipt].every(s=>/^[a-f0-9]{64}$/.test(s))&&
    [v.cutoff_ms,v.features,v.calculations].every(Number.isSafeInteger)&&
    v.cutoff_ms>0&&v.cutoff_ms<8640000000000000&&v.features>=1&&v.features<=4&&
    v.calculations===2*v.features&&token(v.reason)&&[null,'BUY','SELL'].includes(v.side)&&
    Array.isArray(v.members)&&v.members.length===1&&v.members.every(m=>token(m.version)&&token(m.disposition));
}
function verify(s:Snapshot){
  if(s.mode!=='PAPER'||s.order_authority!==false||!token(s.revision)||!Object.hasOwn(labels,s.state)||
    !token(s.health)||!(s.plan===null||token(s.plan))||!(s.registry_id===null||token(s.registry_id))||
    s.configured!==(s.state!=='OFF')||!(s.configured?s.policy&&validPolicy(s.policy):s.policy===null)||
    ![s.available,s.lanes].every(list=>Array.isArray(list)&&list.length<=4&&list.every(instrument)&&
      new Set(list.map(r=>r.identity)).size===list.length)||
    !s.lanes.every(l=>l.currency===(l.venue==='FX'?'USD':'INR')&&token(l.status)&&(l.reason===null||token(l.reason))&&
      [l.attempts,l.wins,l.targets,l.net,l.quantity,l.win_target,l.max_attempts].every(Number.isSafeInteger)&&
      (l.evaluation==null||validEvaluation(l.evaluation))&&
      l.attempts>=0&&l.wins>=0&&l.targets>=0&&l.win_target>0&&l.max_attempts>=l.win_target))throw Error();
  return s;
}

function Setup({data,busy,send}:{data:Snapshot;busy:boolean;send:Send}){
  const [ids,select]=useState<string[]>([]);
  const [values,edit]=useState(()=>Object.fromEntries(fields.map(([key,,initial])=>[key,String(initial)])));
  const [consent,confirm]=useState(false);
  const policy=Object.fromEntries(fields.map(([key,,,places])=>[key,scaled(values[key],places)])) as Policy;
  const rebind=data.configured;
  const ready=ids.length>0&&ids.length<=4&&(rebind||validPolicy(policy));
  if(!data.plan||!data.registry_id||!data.available.length)return <p>
    Start continuous observation with a verified instrument set to select paper symbols.</p>;
  return <fieldset disabled={busy}>
    <legend>{rebind?'Change paper symbols':'Select paper symbols'} ({ids.length} of 4)</legend>
    <div className="pc-symbols">{data.available.map(m=><label key={m.identity} className="mx-check">
      <input type="checkbox" checked={ids.includes(m.identity)} onChange={e=>{
        select(e.target.checked?[...ids,m.identity]:ids.filter(v=>v!==m.identity));confirm(false);
      }}/>{m.venue} {m.symbol}</label>)}</div>
    {rebind?<p>Changing symbols keeps the saved limits and balances. The session stays paused until you resume.</p>:<>
      <div className="pc-fields">{fields.map(([key,label,,places,min,max])=>{
        const invalid=!(policy[key]>=min&&policy[key]<=max);
        return <label key={key}>{label}
          <input type="text" inputMode={places?'decimal':'numeric'} maxLength={15} value={values[key]}
            aria-invalid={invalid} onChange={e=>{edit({...values,[key]:e.target.value});confirm(false);}}/>
          {invalid&&<span>Use {min/10**places} to {max/10**places}{places?' with up to '+places+' decimal places':' in whole numbers'}.</span>}
        </label>;
      })}</div>
      {policy.win_target>policy.max_attempts&&<p role="alert">Allow at least one attempt per requested win.</p>}
      <p>These starting balances and limits are permanent for this profile. A win requires a profitable final
        close after costs. Reaching the goal stops new entries for that symbol until the next session.</p>
    </>}
    <label className="mx-check pc-consent"><input type="checkbox" checked={consent} disabled={!ready}
      onChange={e=>confirm(e.target.checked)}/>
      I approve automatic paper simulation for the selected symbols under these limits.</label>
    <button type="button" className="md-primary" disabled={!ready||!consent} onClick={()=>{
      if(ready&&consent){
        confirm(false);
        send({action:rebind?'REBIND':'ENABLE',identities:ids,consent:true,...(rebind?{}:{policy})});
      }
    }}>{rebind?'Save paper symbols':'Enable paper trading'}</button>
  </fieldset>;
}

function Comparison({value:v}:{value:Evaluation}){
  const stamp=new Date(v.cutoff_ms).toISOString().slice(0,16).replace('T',' ');
  return <details className="pc-comparison">
    <summary>Last strategy check · {v.side ? human(v.side)+' signal' : human(v.reason)}</summary>
    <p>{stamp} UTC · 1 min candle</p>
    {v.members.map(m=><p key={m.version}>{m.version} · {m.disposition==='WINNER'?
      'Selected for risk checks':human(m.disposition)}</p>)}
    <p>Batch of {v.features} {v.features===1?'instrument':'instruments'} · {v.calculations} calculations.
      Only the pinned paper rule runs here. See strategy compatibility in the Journal for exclusions.</p>
    <p>Batch <code>{v.receipt.slice(0,12)}</code> · Symbol <code>{v.lane_receipt.slice(0,12)}</code></p>
  </details>;
}

function Positions({lanes}:{lanes:Lane[]}){
  return <ul className="pc-ledger" aria-label="Paper results by symbol">{lanes.map(l=>
    <li key={l.identity}>
      <div><strong>{l.symbol}</strong> {l.venue}<span>{human(l.status)}</span></div>
      <dl>
        <div><dt>Position</dt><dd>{l.quantity.toLocaleString('en-US')}</dd></div>
        <div><dt>Net closed</dt><dd className={l.net<0?'mx-down':l.net>0?'mx-up':''}>{money(l.net,l.currency)}</dd></div>
        <div><dt>Wins</dt><dd>{l.wins} / {l.win_target}</dd></div>
        <div><dt>Attempts</dt><dd>{l.attempts} / {l.max_attempts}</dd></div>
        <div><dt>Target hits</dt><dd>{l.targets}</dd></div>
      </dl>
      {l.reason&&<span className="pc-reason">{human(l.reason)}</span>}
        {l.evaluation&&<Comparison value={l.evaluation}/>}
    </li>)}</ul>;
}

function Controls({data,busy,send}:{data:Snapshot;busy:boolean;send:Send}){
  const {state,policy,lanes}=data;
  const flat=lanes.every(l=>l.quantity===0);
  const emergency=state==='EMERGENCY';
  const canResume=!!data.plan&&!!data.registry_id&&data.health==='MONITORING'&&(!emergency||flat);
  const scope=JSON.stringify([data.revision,state,data.plan,data.registry_id,data.available]);
  return <>
    <div className="pc-command" data-state={state}>
      <div role="status"><strong>{labels[state]}</strong>Worker {human(data.health)}</div>
      {data.configured&&<div className="pc-actions">
        {(state==='RUNNING'||(emergency&&flat))&&<button type="button" disabled={busy}
          onClick={()=>send({action:'PAUSE'})}>Pause paper trading</button>}
        {(state==='PAUSED'||emergency)&&<button type="button" disabled={busy||!canResume}
          onClick={()=>send({action:'RESUME'})}>Resume paper trading</button>}
        {!emergency&&<button type="button" className="pc-stop" disabled={busy}
          onClick={()=>send({action:'EMERGENCY'})}>Emergency stop</button>}
      </div>}
    </div>
    {data.configured&&<p>{emergency?(flat?
      'Positions are flat. Resume with the saved limits, or pause to change symbols.':
      'Exits are pending. Each position needs an executable quote before it can close.'):
      'Pause cancels pending entries and keeps exits active. Emergency stop requests exits at the next executable quotes and stays in effect across restarts.'}</p>}
    {data.configured&&!data.plan&&<p className="pc-reason">Observation stopped. Restore the feed to manage pending exits.</p>}
    {data.plan&&data.health==='CHECK_OBSERVATION'&&<p className="pc-reason">Check the observation plan.
      To change symbols, pause with all positions flat and save the selection again.</p>}
    {!!lanes.length&&<Positions lanes={lanes}/>}
    {policy&&<p className="pc-policy">
      Starting capital {money(policy.usd_cents,'USD')} and {money(policy.inr_paise,'INR')}.
      {' '}Minimum reward {policy.min_rr_bps/10000} per unit of risk. Retry after {policy.retry_ms/1000} seconds.
      {' '}Win goal {policy.win_target} in up to {policy.max_attempts} attempts per symbol.
    </p>}
    <p>Simulated size is 1,000 FX units or one share. Risk limits are 1% per trade, 2% per day and 5% drawdown.</p>
    {(state==='OFF'||(state==='PAUSED'&&flat))&&<Setup key={scope} data={data} busy={busy} send={send}/>}
    {state==='PAUSED'&&!flat&&<p>Wait until positions are flat before changing symbols.</p>}
    {data.configured&&<ActivationControls/>}
  </>;
}

function Panel(){
  const [data,show]=useState<Snapshot>();
  const [busy,lock]=useState(false);
  const [error,fail]=useState('');
  const [reload,refresh]=useState(0);
  const generation=useRef(0);
  const writing=useRef(false);
  const afterWrite=useRef(false);
  useEffect(()=>{
    if(busy)return;
    const id=++generation.current;
    let timer:number;
    async function read(){
      try{
        const next=verify(await api.get<Snapshot>(path,{signal:AbortSignal.timeout(10000)}));
        if(id===generation.current){show(next);fail('');}
      }catch{
        if(id===generation.current){show(undefined);fail('Paper status unavailable. Check the local backend and refresh.');}
      }finally{
        if(id===generation.current)timer=window.setTimeout(read,4000);
      }
    }
    if(afterWrite.current){
      afterWrite.current=false;
      timer=window.setTimeout(read,4000);
    }else void read();
    return ()=>{window.clearTimeout(timer);if(id===generation.current)generation.current++;};
  },[busy,reload]);

  async function send(change:Change){
    if(!data||busy||writing.current)return;
    const action=change.action;
    const binding=action==='ENABLE'||action==='REBIND';
    const id=++generation.current;
    writing.current=true;
    lock(true);fail('');
    try{
      const next=verify(await api.post<Snapshot>(path,{...change,revision:data.revision,
        ...(binding?{plan:data.plan,registry_id:data.registry_id}:{})},{signal:AbortSignal.timeout(15000)}));
      const expected=action==='EMERGENCY'?'EMERGENCY':action==='PAUSE'||action==='REBIND'?'PAUSED':'RUNNING';
      if(next.state!==expected||next.revision===data.revision||
        (binding&&(next.plan!==data.plan||next.registry_id!==data.registry_id||
          next.lanes.length!==change.identities.length||next.lanes.some(l=>!change.identities.includes(l.identity))))||
        (change.action==='ENABLE'&&fields.some(([key])=>next.policy?.[key]!==change.policy?.[key])))throw Error();
      if(id===generation.current)show(next);
    }catch{
      if(id===generation.current){show(undefined);fail('Change unconfirmed. Refresh paper status and review the current settings.');}
    }finally{
      writing.current=false;
      afterWrite.current=true;
      if(id===generation.current)lock(false);
    }
  }
  return <>
    <p>Paper simulation runs separately from observation. It never sends broker orders.</p>
    {error&&<p role="alert">{error}</p>}
    {data?<Controls data={data} busy={busy} send={send}/>:!error&&<p role="status">Checking paper status…</p>}
    <button type="button" disabled={busy} onClick={()=>{
      generation.current++;show(undefined);fail('');refresh(n=>n+1);
    }}>Refresh paper status</button>
  </>;
}

export function PaperControls(){
  const [open,toggle]=useState(false);
  return <details className="paper-controls" onToggle={e=>{
    if(e.target===e.currentTarget)toggle(e.currentTarget.open);
  }}>
    <summary>Paper trading controls</summary>
    {open&&<Panel/>}
  </details>;
}
