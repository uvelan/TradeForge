import {useEffect, useState} from 'react';
import {LockKeyhole, RefreshCw} from 'lucide-react';
import {api} from '../api';
import {useData} from '../useResearchData';
import {root, stamp, useAction} from './model';
import './kiteSettings.css';

type Status = {
  source:'windows'|'session'|'environment'|'unreadable'|null;
  can_remember:boolean;
  configured:boolean;
  checked_at:number|null;
  venues:Partial<Record<'NSE'|'BSE','available'|'no_quote'>>;
  quotes?:Partial<Record<'NSE'|'BSE',{price_paise:number;traded_at:number|null;ahead_ms:number}>>;
};
const base = root+'/upstox';

export function UpstoxSettings(){
  const [revision,setRevision]=useState(0);
  const refresh=()=>setRevision(n=>n+1);
  const result=useData<Status>(base+'/status',revision);
  const info=result?.data;
  const [editing,edit]=useState(false);
  const [removing,remove]=useState(false);
  const {run,busy,error}=useAction();

  useEffect(()=>{
    window.addEventListener('focus',refresh);
    return ()=>window.removeEventListener('focus',refresh);
  },[]);
  useEffect(()=>{
    if(!info?.checked_at)return;
    const timer=window.setTimeout(refresh,Math.max(1000,info.checked_at+300000-Date.now()));
    return ()=>window.clearTimeout(timer);
  },[info?.checked_at]);

  if(result?.error)return <p role="alert">Upstox settings unavailable. {result.error} <button onClick={refresh}>Retry</button></p>;
  if(!info)return <p role="status">Reading Upstox settings…</p>;
  const managed=info.source==='environment';
  const showForm=!managed&&(!info.configured||editing);
  function action(endpoint:string,body:unknown={}){
    return run(async()=>{
      try {
        await api.post(base+'/'+endpoint,body);
        edit(false);
        remove(false);
      } finally {refresh();}
    });
  }

  return <section className="kite-settings" aria-label="Upstox">
    <div className="kite-connection">
      <h3>Upstox</h3>
      <p>One read-only token covers NSE and BSE quotes, history and company data.</p>
      <dl aria-label="Upstox exchange connection status">
        {(['NSE','BSE'] as const).map(venue=>{
          const state=info.venues[venue];
          const quote=info.quotes?.[venue];
          return <div key={venue}>
            <dt>{venue}</dt>
            <dd data-result={info.configured?state:'off'}>
              {info.source==='unreadable'?'Storage error':!info.configured?'Not configured':
                state==='available'?'Quote available':state==='no_quote'?'No quote returned':'Check required'}
              {quote&&<> · ₹{(quote.price_paise/100).toLocaleString('en-IN',{minimumFractionDigits:2})}
                {quote.traded_at&&<small>Last trade {stamp(venue,quote.traded_at,true)} IST</small>}
                {quote.ahead_ms>0&&<small>Quote time is {(quote.ahead_ms/1000).toFixed(2)} s ahead of the server clock.</small>}
              </>}
            </dd>
          </div>;
        })}
      </dl>
      {info.configured&&<>
        <p>{info.checked_at?'Last check at '+stamp('NSE',info.checked_at,true)+' IST. ':''}
          Checks use RELIANCE quotes and expire after five minutes. Prices may be from the last trading session.</p>
        <div className="kite-actions">
          <button className="md-primary" disabled={busy||editing} onClick={()=>action('check')}>
            <RefreshCw size={15} aria-hidden/>Check Upstox connection</button>
        </div>
      </>}
      {busy&&<p role="status">Contacting the server…</p>}
      {error&&<p role="alert">{error}</p>}
    </div>
    <div className="kite-access">
      <h4>{showForm?'How to get an Upstox Analytics Token':'Upstox access'}</h4>
      {showForm&&<ol className="upstox-steps">
        <li>Sign in to <a href="https://account.upstox.com/developer/apps" target="_blank" rel="noreferrer">Upstox Developer Apps</a> and open <strong>Analytics</strong>.</li>
        <li>Reuse your active token if you have one. Generating a new token revokes the current one.
          To create one, select <strong>Generate Token</strong>, then <strong>Confirm</strong>.</li>
        <li>Use the <strong>copy icon</strong> beside the shortened token to copy the full value.</li>
        <li>Paste it below, select <strong>Save Upstox token</strong>, then <strong>Check Upstox connection</strong>.</li>
      </ol>}
      {info.source==='unreadable'&&<p role="alert">Windows could not open the saved token. Enter it again or remove it.</p>}
      {showForm?<form method="post" autoComplete="off" onSubmit={event=>{
        event.preventDefault();
        const form=event.currentTarget;
        const data=new FormData(form);
        form.reset();
        void action('credentials',{token:String(data.get('token')).trim(),remember:data.has('remember')});
      }}>
        <fieldset disabled={busy}>
          <label>Upstox Analytics Token<input name="token" type="password" autoComplete="new-password"
            required minLength={12} maxLength={4096} spellCheck={false}/></label>
          {info.can_remember&&<label className="kite-remember">
            <input name="remember" type="checkbox" defaultChecked={info.source==='windows'}/>Remember on this Windows account
          </label>}
          <small>{info.can_remember?'Windows encrypts the saved token. Leave unchecked to keep it in memory until restart.':'The token stays in server memory until restart.'}</small>
          {editing&&<p>Saving replaces your previous token.</p>}
          <div className="kite-actions">
            <button type="submit" className="md-primary"><LockKeyhole size={15} aria-hidden/>Save Upstox token</button>
            {editing&&<button type="button" onClick={()=>edit(false)}>Cancel</button>}
          </div>
        </fieldset>
      </form>:<>
        <p>{managed?'Managed by the server environment.':info.source==='windows'?'Encrypted for this Windows account.':'Stored in memory for this server session.'}</p>
        {!managed&&<button disabled={busy} onClick={()=>{edit(true);remove(false);}}>Replace token</button>}
      </>}
      {!managed&&info.source&&!editing&&(removing?<div className="kite-actions">
        <span>Disconnect Upstox and remove the local token? The token stays active at Upstox.</span>
        <button disabled={busy} className="md-warn" onClick={()=>action('forget')}>Confirm removal</button>
        <button disabled={busy} onClick={()=>remove(false)}>Cancel</button>
      </div>:<div><button className="kite-forget" disabled={busy} onClick={()=>remove(true)}>Remove Upstox token</button></div>)}
    </div>
  </section>;
}
