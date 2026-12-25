import { useState } from 'react';
import { api } from '../api';
import { useData } from '../useResearchData';
import { root, useAction } from './model';

type State={calendar?:{reference:string;start:string;end:string;closed:boolean};skip:string;next_due?:string;schedule:{venue:string;research_provider?:string|null;enabled:boolean;refresh_external?:boolean;annual?:boolean;assets?:{symbol:string}[]};
  jobs:{id:string;day:string;phase:string;skip?:string;failures:string}[]};
export function Routine({venue,symbol,isin}:{venue:string;symbol:string;isin:string}) {
  const [postOpen,refreshOpen]=useState(false),[daily,reviewDaily]=useState(true);
  const [coach,enableCoach]=useState(false);
  const [source,setSource]=useState<{venue:string;provider:string}>();
  const [revision,bump]=useState(0),[external,optIn]=useState(false),[annual,toggle]=useState(false);
  const {busy,error,run}=useAction();
  const result=useData<State>(root+'/schedule?venue='+venue,revision);
  const config=result?.data?.schedule;
  const provider=source?.venue===venue?source.provider:config?.venue===venue?config.research_provider??'':'';
  const valid=/^IN[A-Z0-9]{9}[0-9]$/.test(isin);
  const save=(enabled:boolean)=>run(async()=>{
    await api.post(root+'/schedule',{venue,enabled,post_open:postOpen,learning_review:daily,coach:enabled&&coach,refresh_external:enabled&&external,
      research_provider:enabled&&provider?provider:null,
      annual:enabled&&external&&valid&&annual,assets:enabled&&external&&valid?[{venue,symbol,isin}]:[]});
    bump(v=>v+1);
  });
  return <details><summary>Daily research schedule · {config?.enabled?'On':'Off'}</summary>
    <p>Runs locally while the server is open. Watchlist 30 minutes before a verified opening, normally 08:45 IST. Daily and rolling seven-day review from 18:00 IST. One schedule per exchange.</p>
    {result?.data&&<p>{result.data.calendar?.reference} · {result.data.skip||
      (result.data.calendar?.start+'–'+result.data.calendar?.end+' IST')} · Next window {result.data.next_due??'unverified'}</p>}
    {config?.enabled&&<p>Current sources · {config.refresh_external?'Network and saved data':'Saved data'} · {config.assets?.map(a=>a.symbol).join(', ')||'No issuer refresh'}{config.annual?' · annual statements':''}</p>}
    <fieldset disabled={busy}>
      <label>Previous session review for premarket watchlist
        <select value={provider} onChange={e=>setSource({venue,provider:e.target.value})}>
          <option value="">Off</option>
          <option value="UPSTOX">Saved Upstox minutes</option>
          <option value={'KITE_'+venue}>Saved Kite minutes · {venue}</option>
        </select>
      </label>
      <label className="mx-check"><input type="checkbox" checked={external} onChange={e=>optIn(e.target.checked)}/>
        Refresh exchange hours and available activity reports{valid?' plus '+symbol+' company evidence':''}</label>
      {external&&venue==='NSE'&&valid&&<label className="mx-check"><input type="checkbox" checked={annual} onChange={e=>toggle(e.target.checked)}/>Use FMP for annual ratios</label>}
      <label className="mx-check"><input type="checkbox" checked={postOpen} onChange={e=>refreshOpen(e.target.checked)}/>Refresh from an active recording six minutes after opening</label>
      <label className="mx-check"><input type="checkbox" checked={daily} onChange={e=>reviewDaily(e.target.checked)}/>Calendar-day learning review</label>
      <label className="mx-check"><input type="checkbox" checked={coach} onChange={e=>enableCoach(e.target.checked)}/>Review paper mistakes and notes with local Ollama</label>
      <button disabled={external&&!!isin&&!valid} onClick={()=>save(true)}>Save and enable for {venue}</button>
      <button disabled={!config?.enabled} onClick={()=>save(false)}>Disable schedule</button>
      <button onClick={()=>bump(v=>v+1)}>Refresh receipts</button>
    </fieldset>
    {(error||result?.error)&&<p role="alert">{error||result?.error}</p>}
    {result?.data?.jobs.map(j=><p key={j.id}><a download href={'/research/api/markets/reports/'+j.id}>{j.day} · {j.phase}</a>
      {j.skip&&' · '+j.skip}{j.failures!=='{}'&&' · source issues '+j.failures}</p>)}
  </details>;
}
