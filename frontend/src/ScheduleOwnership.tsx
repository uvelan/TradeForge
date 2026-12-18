import {useEffect, useState} from 'react';
import {api} from './api';
import './scheduleOwnership.css';

type Owner='LEGACY'|'MANAGED';
type Job={
  venue:string; job:string; label:string; owner:Owner; enabled:boolean; transferable:boolean;
  next_ms:number|null; reason:string; catch_up:string; state:string;
  last:{at_ms:number; reason:string; state:string}|null;
};
type Snapshot={revision:string;jobs:Job[];managed:boolean};
const path='/operations/jobs';
const key=(j:Job)=>j.job+'.'+j.venue;
const title=(o:Owner)=>o==='LEGACY'?'Original scheduler':'Supervisor';
const next=(j:Job):Owner=>j.owner==='MANAGED'?'LEGACY':'MANAGED';
const readable=(s:string)=>s.replaceAll('_',' ').toLowerCase();

function time(job:Job,ms:number|null) {
  if(ms==null)return 'No time set';
  const zone=job.venue==='FX'?'America/New_York':['NSE','BSE'].includes(job.venue)?'Asia/Kolkata':'UTC';
  return new Intl.DateTimeFormat('en-GB',{timeZone:zone,year:'numeric',month:'short',day:'numeric',
    hour:'2-digit',minute:'2-digit',hourCycle:'h23',timeZoneName:'short'}).format(ms);
}

export function ScheduleOwnership(){
  const [snapshot,set]=useState<Snapshot>();
  const [error,fail]=useState('');
  const [busy,pending]=useState(false);
  const [message,inform]=useState('');
  const [selected,select]=useState('');
  const [reload,refresh]=useState(0);
  useEffect(()=>{
    const controller=new AbortController();
    set(undefined);fail('');select('');inform('');
    api.get<Snapshot>(path,{signal:controller.signal}).then(data=>{
      if(!controller.signal.aborted)set(data);
    }).catch(()=>{
      if(!controller.signal.aborted)fail('Cannot read schedule ownership. Check the local API and reload.');
    });
    return ()=>controller.abort();
  },[reload]);

  async function transfer(job:Job){
    if(!snapshot||snapshot.managed||!job.transferable||key(job)!==selected||busy)return;
    pending(true);fail('');inform('');
    try{
      const result=await api.post<Snapshot>(path,{
        revision:snapshot.revision,job:job.job,venue:job.venue,owner:next(job),
      });
      const saved=result.jobs.find(x=>key(x)===key(job));
      if(!saved||saved.owner!==next(job))throw Error('The new owner could not be verified.');
      set(result);
      inform(job.label+' · '+job.venue+' now belongs to '+title(saved.owner)+'.');
    }catch(e){
      set(undefined);
      fail((e instanceof Error?e.message:'Transfer not confirmed.')+' Reload owners before trying again.');
    }finally{select('');pending(false);}
  }
  return <section className="schedule-ownership" aria-label="Schedule ownership">
    <div className="ops-actions">
      <h3>Schedule ownership</h3>
      <button className="small-tool" disabled={busy} onClick={()=>refresh(n=>n+1)}>Reload owners</button>
    </div>
    <p>Each job has one owner. Review the saved settings and next run before transferring a job.
      The supervisor runs separately from this manual API. A transfer never installs a Windows task.</p>
    {error&&<p role="alert">{error}</p>}
    {message&&<p role="status">{message}</p>}
    {!snapshot&&!error&&<p role="status">Reading saved schedules…</p>}
    {snapshot&&<>
      <div className="so-head" aria-hidden="true">
        <span>Job and venue</span><span>Owner</span><span>Next check</span><span>Action</span>
      </div>
      {snapshot.jobs.map(job=>{
        const open=selected===key(job);
        const canChange=job.transferable&&!snapshot.managed;
        return <article key={key(job)} aria-label={job.label+' · '+job.venue} data-open={open}>
          <div className="so-job">
            <div><strong>{job.label}</strong><span>{job.venue} · {job.state==='EXTERNAL'?'Check Windows task':job.enabled?'Enabled':'Disabled'}</span></div>
            <div><b>{title(job.owner)}</b><span>{readable(job.state)}</span></div>
            <span>{time(job,job.next_ms)}</span>
            <button className="small-tool" disabled={busy} aria-expanded={open}
              onClick={()=>{select(open?'':key(job));inform('');}}>{open?'Close':canChange?'Review transfer':'View reason'}</button>
          </div>
          {open&&<div className="so-review">
            <p>{job.reason}</p>
            <p><b>Late start</b> · {job.catch_up}</p>
            {job.last&&<p><b>Last check</b> · {time(job,job.last.at_ms)} · {readable(job.last.state)} · {job.last.reason}</p>}
            {canChange&&<>
              {job.job==='MIDNIGHT'&&<p role="alert">
                {job.owner==='LEGACY'
                  ?'Supervisor mode replaces hourly Midnight capture and paper processing with a daily review of saved data. Verify every external task uses the updated launcher before switching.'
                  :'Restoring the original scheduler can resume its configured external capture and paper work. Check the Windows task first.'}
              </p>}
              <p>Move {job.label} for {job.venue} from {title(job.owner)} to {title(next(job))}?
                Check the new owner is available before leaving this profile unattended.</p>
              <button disabled={busy} className="btn btn-primary" onClick={()=>void transfer(job)}>
                {busy?'Saving…':'Confirm transfer to '+title(next(job))}</button>
            </>}
          </div>}
        </article>;
      })}
    </>}
    <details data-lesson="operations.ownership.v1">
      <summary>What happens after a late start?</summary>
      <p>Simulated example · A backup was due at 01:00 UTC. The service starts at 02:10 UTC.
        An enabled backup can catch up in its permitted window if no other owner completed it.
        The same restart cannot recreate a missed paper entry. Check the job’s late-start rule and the last receipt.</p>
    </details>
  </section>;
}
