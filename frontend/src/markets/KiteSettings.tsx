import {useEffect, useRef, useState} from 'react';
import {Check, Copy, ExternalLink, LockKeyhole, RefreshCw} from 'lucide-react';
import {api} from '../api';
import {root, stamp, useAction} from './model';
import {clearKiteReturn, kiteReturn, notifyKiteChange} from './kiteCallback';
import './kiteSettings.css';

type Venue = 'NSE' | 'BSE';
const labels = {
  available:'Quote available', no_quote:'No quote returned', disabled:'Exchange disabled',
  denied:'Data permission denied', unknown:'Check required',
};
export type KiteStatus = {
  source:'windows'|'session'|'environment'|'unreadable'|null;
  can_remember:boolean; can_login:boolean; session:boolean; expired:boolean; connection:string|null;
  expires_at:number|null; checked_at:number|null;
  venues:Partial<Record<Venue,keyof typeof labels>>;
};
export function kiteLabel(info:KiteStatus,venue:Venue) {
  if (info.session) return labels[info.venues[venue]??'unknown'];
  if (info.expired) return 'Session expired';
  if (info.source==='unreadable') return 'Storage error';
  return info.can_login?'Sign in required':'Not configured';
}

export function KiteSettings({info,refresh}:{info?:KiteStatus; refresh:()=>void}) {
  const {run,busy,error}=useAction();
  const [editing,edit]=useState(false);
  const [removing,remove]=useState(false);
  const [notice,notify]=useState(kiteReturn);
  const [copied,copy]=useState(false);
  const form=useRef<HTMLFormElement>(null);
  const url=location.origin+'/';
  const base=root+'/kite';
  useEffect(()=>{clearKiteReturn();},[]);
  if(!info)return <p role="status">Reading Kite settings…</p>;
  const managed=info.source==='environment';
  const showForm=!managed&&(!info.source||editing||info.source==='unreadable');
  const action=(work:()=>Promise<void>)=>run(async()=>{
    notify(undefined);
    try { await work(); } finally {refresh();notifyKiteChange();}
  });

  function save() {
    const data=new FormData(form.current!);
    form.current!.reset();
    return action(async()=>{
      await api.post(base+'/credentials',{
        api_key:data.get('key'),api_secret:data.get('secret'),
        user_id:String(data.get('client')).trim().toUpperCase(),remember:data.has('remember'),
      });
      edit(false);
    });
  }
  function signIn() {
    return action(async()=>{
      const {url}=await api.post<{url:string}>(base+'/login',{});
      const target=new URL(url);
      if(target.origin!=='https://kite.zerodha.com'||target.pathname!=='/connect/login')
        throw Error('Invalid Kite sign-in address.');
      location.assign(target.href);
    });
  }

  return <section className="kite-settings" aria-label="Kite Connect">
    <div className="kite-connection">
      <h3>Kite Connect</h3>
      <p>One Zerodha login covers both exchanges. Kite access is read-only.</p>
      <dl aria-label="Exchange connection status">
        {(['NSE','BSE'] as const).map(venue=><div key={venue}>
          <dt>{venue}</dt>
          <dd data-result={info.session?info.venues[venue]:'off'}>{kiteLabel(info,venue)}</dd>
        </div>)}
      </dl>
      {info.session&&<>
        <p>{info.checked_at?'Last check at '+stamp('NSE',info.checked_at,true)+' IST. ':''}
          Checks use RELIANCE quotes and expire after five minutes. Prices may be from the last trading session.</p>
        {info.expires_at&&<p>Session expires by {stamp('NSE',info.expires_at,true)} IST.</p>}
        <div className="kite-actions">
          <button className="md-primary" disabled={busy} onClick={()=>action(async()=>{await api.post(base+'/check',{});})}>
            <RefreshCw size={15} aria-hidden/>Check connection</button>
          <button disabled={busy} onClick={()=>action(async()=>{await api.post(base+'/disconnect',{});})}>Disconnect</button>
        </div>
        <small>Disconnect ends access in this app. It does not revoke the session at Zerodha.</small>
      </>}
      {Object.values(info.venues).includes('denied')&&<p role="alert">Check your paid Kite Connect market data subscription.</p>}
      {busy&&<p role="status">Contacting the server…</p>}
      {notice==='Connected'&&info.session&&<p role="status">Signed in to Kite.</p>}
      {notice&&notice!=='Connected'&&<p role="alert">{notice}</p>}
      {error&&<p role="alert">{error}</p>}
    </div>
    <div className="kite-access">
      <h4>{showForm?'Set up Kite':'API credentials'}</h4>
      <p>Use this redirect URL in your <a href="https://developers.kite.trade/apps" target="_blank" rel="noreferrer">Kite developer app</a>. Live quotes require a paid Connect plan.</p>
      <div className="kite-url">
        <code>{url}</code>
        <button aria-label="Copy redirect URL" title="Copy redirect URL" disabled={busy} onClick={()=>run(async()=>{
          try {await navigator.clipboard.writeText(url);copy(true);}
          catch {throw Error('Select and copy the redirect URL manually.');}
        })}>{copied?<Check size={15}/>:<Copy size={15}/>} {copied?'Copied':'Copy'}</button>
      </div>
      {info.source==='unreadable'&&<p role="alert">Windows could not open the saved credentials. Enter them again or remove them.</p>}
      {showForm?<form ref={form} method="post" autoComplete="off" onSubmit={e=>{e.preventDefault();void save();}}>
        <fieldset disabled={busy}>
          <div className="md-grid">
            <label>Zerodha client ID<input name="client" required pattern="[A-Za-z0-9]{3,32}" placeholder="AB1234" autoComplete="off" spellCheck={false}/></label>
            <label>API key<input name="key" type="password" required minLength={4} maxLength={128} autoComplete="off"/></label>
          </div>
          <label>API secret<input name="secret" type="password" required minLength={6} maxLength={256} autoComplete="new-password"/></label>
          {info.can_remember&&<label className="kite-remember">
            <input name="remember" type="checkbox" defaultChecked={info.source==='windows'}/>Remember on this Windows account
          </label>}
          <small>{info.can_remember?'Windows encrypts saved credentials. Leave this unchecked to keep them in memory until restart.':'Credentials stay in server memory until restart.'} Access tokens are never saved to disk.</small>
          {editing&&<p>Saving replaces your previous credentials and disconnects the current session.</p>}
          <div className="kite-actions">
            <button className="md-primary" type="submit"><LockKeyhole size={15} aria-hidden/>Save credentials</button>
            {editing&&<button type="button" onClick={()=>edit(false)}>Cancel</button>}
          </div>
        </fieldset>
      </form>:<>
        <p>{managed?'Managed by server environment variables.':info.source==='windows'?'Encrypted for this Windows account.':'Stored in memory for this server session.'}</p>
        <div className="kite-actions">
          {info.can_login&&<button className={info.session?'':'md-primary'} disabled={busy} onClick={signIn}>
            <ExternalLink size={15} aria-hidden/>{info.session?'Sign in again':'Sign in at Kite'}</button>}
          {!managed&&<button disabled={busy} onClick={()=>{edit(true);remove(false);}}>Replace credentials</button>}
        </div>
        {info.can_login&&!info.session&&<small>Complete sign-in and two-factor verification at Zerodha. You’ll return here automatically.</small>}
        {managed&&!info.can_login&&!info.session&&<p>Restart the server with a valid Kite access token or the API key, secret and client ID. Clear the Kite environment variables to configure them here.</p>}
      </>}
      {!managed&&info.source&&!editing&&(removing?<div className="kite-actions">
        <span>Disconnect and remove these credentials?</span>
        <button disabled={busy} className="md-warn" onClick={()=>action(async()=>{
          await api.post(base+'/forget',{});remove(false);
        })}>Confirm removal</button>
        <button disabled={busy} onClick={()=>remove(false)}>Cancel</button>
      </div>:<button className="kite-forget" disabled={busy} onClick={()=>remove(true)}>Remove credentials</button>)}
    </div>
  </section>;
}
