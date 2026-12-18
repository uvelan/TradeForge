import {useId, useState} from 'react';
import {api} from '../api';
import {root, type Venue} from './model';
import './archiveCoverage.css';

type Selection = {
  kind:'INDIA'|'FX'; start:string; end:string; registry_id:string|null;
  assets:{venue:Venue; symbol:string; isin:string}[];
  fx:{symbol:string; start:string; end:string; first_hour:number; last_hour:number}|null;
};
type Row = {
  venue:Venue; symbol:string; isin:string|null; provider:string; timeframe:'M1'|'D1'|'HOUR';
  day:string; hour?:number|null; status:string; first:string|null; last:string|null;
  missing:number|null; missing_unit:string; queueable:boolean; publication_delay_ms:number|null;
  permitted_use:string; reason:string;
};
type Preview = {preview:string; queueable:number; rows:Row[]; counts:Record<string,number>};
type Job = {job:string; complete:boolean; counts:{status:string;n:number}[]};
type Props = {selection:Selection; run:(fn:()=>Promise<void>)=>Promise<void>; queued:(job:Job)=>void};

const size = 12;
const format = (value:string) => value.replaceAll('_',' ').toLowerCase();

export function ArchiveCoverage({selection, run, queued}:Props) {
  const [data,show] = useState<Preview>();
  const [allowed,allow] = useState(false);
  const [offset,move] = useState(0);
  const [onlyGaps,filter] = useState(false);
  const [message,inform] = useState('');
  const [explaining,explain] = useState(false);
  const lesson = useId();
  const {start,end,assets,kind} = selection;
  const india = kind==='INDIA';
  const provider = india?'Upstox':'Dukascopy';
  const rows = data?.rows.filter(r=>!onlyGaps||r.queueable) ?? [];
  const check = () => run(async()=>{
    show(undefined);allow(false);move(0);filter(false);inform('Checking saved evidence…');
    try {
      show(await api.post<Preview>(root+'/archive/coverage',selection));
      inform('');
    } catch(err) {
      inform(err instanceof Error ? err.message : 'Could not read saved coverage.');
    }
  });
  const queue = () => run(async()=>{
    if (!allowed || !data?.queueable) return;
    allow(false);inform('Rechecking the gaps…');
    try {
      const job = await api.post<Job>(root+'/archive/coverage/queue',{
        selection,preview:data.preview,confirm:true,
      });
      queued(job);show(undefined);
      const {counts}=job;
      const needsReview=counts.some(c=>['FAILED','PARTIAL','CANCELLED'].includes(c.status));
      const progress=counts.map(c=>c.n+' '+format(c.status)).join(', ');
      inform('Download pages · '+progress+'. '+(needsReview
        ? 'Check progress for details. Review the gaps before choosing Resume.'
        : job.complete?'This job has already finished.':'Use Check progress below to review this job.'));
    } catch(err) {
      show(undefined);
      inform((err instanceof Error ? err.message : 'Queue unavailable.')+' Check coverage again.');
    }
  });
  return <section className="archive-coverage" aria-label="History coverage">
    <div className="md-title">
      <h4>Saved history</h4>
      <button disabled={!start||!end||assets.length>12} onClick={check}>Check coverage</button>
    </div>
    <p>Check up to 90 completed days {india?'for 1–12 listings with an ISIN (IST)':'in the selected UTC hours'}.
      This reads local evidence only.</p>
    <button aria-expanded={explaining} aria-controls={lesson} onClick={()=>explain(!explaining)}>
      How are gaps counted?
    </button>
    <div id={lesson} hidden={!explaining} data-lesson="archive.coverage.v1">
      <h5>Worked example · {india?'Indian cash':'Forex'} · simulated</h5>
      {india?<p>A session has 375 scheduled minutes. One matching Upstox revision has 370 of them.
        That leaves 5 missing minutes. A request fetches the whole session. A closed day adds no gap,
        and a daily candle cannot supply those minutes.</p>
        :<p>Three open hours start at 08:00, 09:00 and 10:00 UTC. Dukascopy imports claim the first and last.
          Only 09:00 is missing. A claim alone cannot prove that every quote arrived.</p>}
      <p>Try it without downloading. Check coverage, open a row, then select Only eligible gaps.
        A disputed record or unknown calendar needs review before a request can proceed.</p>
    </div>
    {assets.length>12&&<p role="alert">Choose up to 12 listings for this check.</p>}
    {message&&<p role="status">{message}</p>}
    {data&&<>
      <div className="md-title">
        <strong role="status">{data.queueable} eligible {data.queueable===1?'gap':'gaps'} · {data.rows.length} records</strong>
        <label className="mx-check"><input type="checkbox" checked={onlyGaps} onChange={e=>{
          filter(e.target.checked);move(0);
        }}/>Only eligible gaps</label>
      </div>
      <div className="ac-counts">{Object.entries(data.counts).map(([name,count])=>
        <span key={name}>{count} {format(name)}</span>)}</div>
      {!rows.length&&<p>{onlyGaps?'No eligible gaps for this selection.':'No stored records returned.'}</p>}
      {rows.slice(offset,offset+size).map((r,i)=>
        <details key={offset+i+':'+r.symbol+':'+r.day+':'+r.timeframe+':'+r.hour}>
          <summary>
            <span className="ac-summary">
              <b>{r.symbol} · {r.venue}</b>
              <span>{r.day}{r.hour!=null?' '+String(r.hour).padStart(2,'0')+':00 UTC':''}</span>
              <span>{r.provider} · {r.timeframe}</span>
              <span className={r.queueable?'md-warn':''}>{format(r.status)}{r.queueable?' · eligible':''}</span>
            </span>
          </summary>
          <p>{r.reason}</p>
          <dl>
            {r.isin&&<><dt>ISIN</dt><dd>{r.isin}</dd></>}
            <dt>First observed</dt><dd>{r.first??'Unknown'}</dd>
            <dt>Last observed</dt><dd>{r.last??'Unknown'}</dd>
            <dt>Missing</dt><dd>{r.missing==null?'Unknown':r.missing+' '+r.missing_unit}</dd>
            <dt>Publication delay</dt><dd>{r.publication_delay_ms==null?'Unknown':r.publication_delay_ms+' ms'}</dd>
            <dt>Permitted use</dt><dd>{r.permitted_use}</dd>
          </dl>
        </details>)}
      {rows.length>size&&<div className="md-inline">
        <button disabled={!offset} onClick={()=>move(offset-size)}>Previous records</button>
        <span>{offset+1}–{Math.min(rows.length,offset+size)} of {rows.length}</span>
        <button disabled={offset+size>=rows.length} onClick={()=>move(offset+size)}>Next records</button>
      </div>}
      {data.queueable>0&&<>
        <p>One batch covers all {data.queueable} eligible gaps across every page. It uses {provider} only.
          Daily continuation and fallback are off.</p>
        <label className="mx-check"><input type="checkbox" checked={allowed}
          onChange={e=>allow(e.target.checked)}/>I have permission to download this history from {provider}.</label>
        <button className="md-primary" disabled={!allowed} onClick={queue}>Queue missing history</button>
      </>}
    </>}
  </section>;
}
