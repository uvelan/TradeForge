import { JournalLink } from './JournalLink';
import { ArchiveCoverage } from './ArchiveCoverage';
import { CompanyHistory } from './CompanyHistory';
import { Routine } from './Routine';
import { useState } from 'react';
import { api } from '../api';
import { readDeskSetting, root, saveDeskSetting, useAction } from './model';
import type { Scope } from './model';

type Progress={topics:string[];periods:Record<string,{competency:Record<string,{attempts:number;correct:number}>;practice:{topic:string;count:number;exercise:string}[];
  cases:{answer?:string;correct?:number;note:string;side:string;status:string;net:number|null;scale:number;currency:string;reason?:string;id:string;symbol:string;day:string;lesson:string;journal:string}[];
  outcomes:Record<string,{samples:number;mean_net:number;losses:number}>}>};
type Ranking={session:string;benchmark:string;index_intraday_pct:number|null;index_range_pct:number|null;
  sectors:Record<string,{mean_change:number;relative_pp:number;five_day_mean:number|null;five_day_sample:number;advances:number;n:number}>;
  macro:{source:string;title:string;published:string}[];warning:string;regime:{advances:number;declines:number;median_move:number};
  rows:{symbol:string;sector:string;status:string;reason?:string;live_relative?:number;invalidation?:number;estimated_unit_cost?:number;observed?:number;change:number|null;volume_ratio:number|null;news:number;baseline:number}[]};
type Evidence={archival?:boolean;latest_publication?:string;id?:string;job?:string;follow?:{enabled:number;through:string;reason?:string};rows?:{status:string;page?:number}[];unavailable?:Record<string,string>;complete?:boolean};
export function DataDesk({scope,preview,onCapture}:{scope:Scope;preview:boolean;onCapture:(id:string)=>void}) {
  const {venue,symbol}=scope;
  const cash=venue!=='FX';
  const [day,date]=useState(()=>new Date(Date.now()+(cash?19800000:0)).toISOString().slice(0,10));
  const [start,from]=useState(''),[isin,identify]=useState('');
  const [incremental,follow]=useState(false),[after,setAfter]=useState(-1);
  const jobKey='tf.archive.job.'+venue;
  const [job,setJob]=useState(()=>readDeskSetting(jobKey)??'');
  const [unsavedJob,setUnsavedJob]=useState(false);
  function rememberJob(id:string) {
    setAfter(-1);
    setJob(id);
    setUnsavedJob(!saveDeskSetting(jobKey,id));
  }
  const [issuers,setIssuers]=useState(''),[members,limitMembers]=useState(false);
  const [receipt,setReceipt]=useState('');
  const [registry,setRegistry]=useState(''),[annual,setAnnual]=useState(false);
  const [recover,permit]=useState(false);
  const [minutes,setMinutes]=useState(60);
  const [first,setFirst]=useState(0),[last,setLast]=useState(23);
  const [left,a]=useState(''),[right,b]=useState('');
  const [out,result]=useState<Evidence>(),[label,title]=useState('');
  const [review,show]=useState<Progress>(),[ranking,rank]=useState<Ranking>();
  const {busy,error,run}=useAction();
  function execute(name:string,path:string,body?:object){
    return run(async()=>{
      title(name);result(undefined);
      result(body?await api.post<Evidence>(root+path,body):await api.get<Evidence>(root+path));
    });
  }
  const ready=/^IN[A-Z0-9]{9}[0-9]$/.test(isin);
  const historyAssets=!cash?[]:issuers.trim()?issuers.trim().split(/\r?\n/).map(s=>{
    const [symbol,isin]=s.split(',');return {venue,symbol,isin};
  }):[{venue,symbol,isin}];
  const selection={
    kind:cash?'INDIA' as const:'FX' as const,start,end:day,assets:historyAssets,
    registry_id:cash&&registry?registry:null,
    fx:cash?null:{symbol,start,end:day,first_hour:first,last_hour:last},
  };
  return <section id="cash-data" tabIndex={-1}>
    {cash&&!preview&&<CompanyHistory/>}
    <div className="md-title"><h3>Data and practice · {venue} · {symbol}</h3>
      <label>Review date or last day<input type="date" value={day} onChange={e=>{date(e.target.value);show(undefined);}}/></label>
    </div>
    <fieldset disabled={busy}>
      {!preview&&<>
        <h4>Additional sources</h4>
        <p>{cash?'Upstox needs an access token and the correct equity ISIN. History uses completed dates from 2022 onward.':
          'Twelve Data needs a server key and feed access. Price-only ticks cannot fill orders. Dukascopy uses completed UTC hours.'}</p>
        <div className="md-inline">
          {cash&&<label>ISIN<input value={isin} maxLength={12} onChange={e=>identify(e.target.value.toUpperCase())}/></label>}
          <label>Recording minutes<input type="number" min={1} max={480} value={minutes} onChange={e=>setMinutes(Number(e.target.value))}/></label>
          <button disabled={cash&&!ready} onClick={()=>run(async()=>{
            const item=await api.post<{id:string}>(root+'/captures',{venue,symbols:[symbol],minutes,
              source:cash?'UPSTOX':'TWELVE_DATA',isins:cash?{[symbol]:isin}:{}});
            onCapture(item.id);
          })}>Record {cash?'Upstox snapshots':'Twelve Data stream'}</button>
          {cash&&<button disabled={!ready} onClick={()=>execute('Read-only quote checks','/feeds/check',{venue,symbol,isin})}>Check Kite and Upstox feeds</button>}
          {venue==='NSE'&&<button onClick={()=>execute('Annual ratios and retrospective earnings','/annual',{venue,symbol})}>Update annual ratios</button>}
          {venue==='BSE'&&<button disabled={!ready||!day} onClick={()=>execute('BSE daily equity · reference only','/archive/bse-day',{venue,symbol,isin,day})}>Read BSE daily bhavcopy</button>}
          {cash&&<button disabled={!ready} onClick={()=>execute('Company statements, news and actions','/company',{venue,symbol,isin})}>Update company evidence</button>}
        </div>
        <div className="md-inline">
          {cash&&<label className="mx-check"><input type="checkbox" checked={recover} onChange={e=>permit(e.target.checked)}/>Compare and recover missing days through Kite · 90 days maximum</label>}
          <label>First day<input type="date" value={start} onChange={e=>from(e.target.value)}/></label>
          {!cash&&<>
            <label>First UTC hour<input type="number" min="0" max="23" value={first} onChange={e=>setFirst(Number(e.target.value))}/></label>
            <label>Last UTC hour<input type="number" min="0" max="23" value={last} onChange={e=>setLast(Number(e.target.value))}/></label>
          </>}
          <button disabled={!start||!day||(cash?!ready:!['EURUSD','GBPUSD','USDJPY'].includes(symbol))}
            onClick={()=>execute('History import',cash?'/archive/india':'/archive/fx',
              cash?{venue,symbol,isin,start,end:day,recover,registry_id:registry||null}:{symbol,start,end:day,first_hour:first,last_hour:last})}>
            {cash?'Download M1 sessions':'Download Dukascopy hours'}</button>
        </div>
        <details><summary>{cash?'Resumable downloads and issuer watchlists':'Resumable downloads'}</summary>
          <label className="mx-check"><input type="checkbox" checked={incremental} onChange={e=>follow(e.target.checked)}/>
            Continue history through each completed day · explicit list, up to 12 instruments</label>
          <p>Runs locally while the server is open. Cancellation stops new pages. Existing receipts stay available.</p>
          {cash&&<><label>Dated listing evidence · JSON<input type="file" accept=".json" onChange={e=>{
            const file=e.target.files?.[0];if(!file)return;
            run(async()=>{if(file.size>8000000)throw Error('Use a register up to 8 MB.');
              const pin=await api.post<{id:string}>(root+'/archive/register',JSON.parse(await file.text()));
              setRegistry(pin.id);title('Listing register');result(pin);});
          }}/></label>
          <label>Register digest<input value={registry} onChange={e=>setRegistry(e.target.value.trim())}/></label>
          <details><summary>Download dated {venue} minute history</summary>
            <p>Uses every listed instrument in the register for its valid dates. Upstox access required.
              Choose the first and last completed days above. Review the register before starting a large download.</p>
            {venue==='NSE'&&<label>Optional NIFTY 500 membership receipt for each interval
              <input value={receipt} maxLength={64} onChange={e=>setReceipt(e.target.value.trim())}/></label>}
            <button disabled={!start||!day||!registry||recover||incremental} onClick={()=>run(async()=>{
              const data=await api.post<Evidence & {job:string}>(root+'/archive/cohort',{
                venue,start,end:day,registry_id:registry,membership_id:venue==='NSE'&&receipt?receipt:null});
              rememberJob(data.job);title('Dated history');result(data);
            })}>Queue dated register history</button>
            <p>Disable recovery and daily continuation for this fixed batch.</p>
          </details>
          <p>Use listings with venue, symbol, isin, HTTPS source, start and optional exclusive end. Split renames and delistings at their effective dates.
            Disable Kite recovery when downloading dated ISIN history. For all dated NIFTY 500 issuers, supply a complete register, enable membership and leave the issuer list blank.</p>
          {venue==='NSE'&&<label><input type="checkbox" checked={annual} onChange={e=>setAnnual(e.target.checked)}/>Include annual statements with issuer refresh</label>}
          <label>Issuer list, one SYMBOL,ISIN per line<textarea value={issuers} onChange={e=>setIssuers(e.target.value.toUpperCase())}/></label>
          {venue==='NSE'&&<label><input type="checkbox" checked={members} onChange={e=>limitMembers(e.target.checked)}/>Check reconstructed NIFTY 500 membership on the last day</label>}</>}
          <ArchiveCoverage key={JSON.stringify(selection)} selection={selection} run={run}
            queued={data=>{rememberJob(data.job);title('Download queue');result(data);}}/>
          <div className="md-inline">
            {(cash?['INDIA','ISSUERS']:['FX']).map(kind=><button key={kind} disabled={!day||(kind!=='ISSUERS'&&!start)} onClick={()=>run(async()=>{
              const assets=venue==='NSE'&&kind==='ISSUERS'&&members&&registry&&!issuers.trim()?[]:historyAssets;
              const data=await api.post<Evidence & {job:string}>(root+'/archive/queue',{kind,start:kind==='ISSUERS'?day:start,end:day,assets,
                incremental:kind!=='ISSUERS'&&incremental,registry_id:cash&&registry?registry:null,membership:venue==='NSE'&&members,annual:venue==='NSE'&&annual,recover,fx:cash?null:{symbol,start,end:day,first_hour:first,last_hour:last}});
              rememberJob(data.job);title('Download queue');result(data);
            })}>Queue {kind==='ISSUERS'?'issuer refresh':'history'}</button>)}
            {unsavedJob&&<p role="alert">Download queued. Copy the job ID before leaving because browser storage is unavailable.</p>}
            <label>Job ID<input value={job} onChange={e=>{setAfter(-1);setJob(e.target.value);setUnsavedJob(false);result(undefined);}}/></label>
            {['','cancel','resume'].map(action=><button key={action} disabled={!/^[a-f0-9]{64}$/.test(job)}
              onClick={()=>{setAfter(-1);execute('Download queue','/archive/queue/'+job+(action?'/'+action+'?venue='+venue:''),action?{}:undefined);}}>{action||'Check progress'}</button>)}
          </div>
        </details>
        <p>Large ranges can take time. Successful partitions persist independently. Reopen Replay after importing. For Dukascopy use the saved archive bridge.</p>
        {cash&&<div className="md-inline">
          <label>Import cited exchange calendar · JSON<input type="file" accept=".json" onChange={e=>{
            const file=e.target.files?.[0];if(!file)return;
            run(async()=>{
              if(file.size>1000000)throw Error('Use a calendar up to 1 MB.');
              const body=JSON.parse(await file.text());
              if(!Array.isArray(body?.days)||body.days.some((d:{venue:string})=>d?.venue!==venue))throw Error('Choose a calendar for '+venue);
              const saved=await api.post<Evidence>(root+'/calendar/import',body);
              title('Imported calendar');result(saved);
            });
          }}/></label>
          <button disabled={!day} onClick={()=>execute('Exchange hours','/calendar/sync?day='+day,{})}>Sync exchange hours</button>
          {venue==='NSE'&&<>
            <button onClick={()=>execute('NSE announcements · check publication and archive status','/nse/announcements',{})}>Refresh NSE announcements</button>
            <button disabled={!day} onClick={()=>execute('Delivery activity','/nse/activity?day='+day,{})}>Import delivery</button>
            <button onClick={()=>execute('Institutional activity','/nse/flows',{})}>Refresh FII/DII</button>
            <button onClick={()=>execute('Index membership intervals','/membership/sync',{})}>Sync membership</button>
            <button disabled={!day} onClick={()=>execute('Reconstructed membership','/membership?day='+day)}>Members on date</button>
          </>}
        </div>}
      </>}
      <details><summary>Cross-check two saved sessions</summary>
        <p>Use the full session identifiers from Replay or a downloaded report. Both must use the same instrument, day and price basis.</p>
        <div className="md-inline">
          <label>First ID<input value={left} onChange={e=>a(e.target.value.trim())}/></label>
          <label>Second ID<input value={right} onChange={e=>b(e.target.value.trim())}/></label>
          <button disabled={left.length!==64||right.length!==64} onClick={()=>execute('Price and volume differences','/archive/compare',{left,right})}>Compare providers</button>
        </div>
      </details>
      <div className="md-inline">
        {cash&&<button onClick={()=>run(async()=>{rank(undefined);rank(await api.get<Ranking>(root+'/premarket?venue='+venue));})}>Rank prior sessions</button>}
        <button disabled={!day} onClick={()=>run(async()=>{show(undefined);show(await api.get<Progress>(root+'/progress?venue='+venue+'&day='+day));})}>Daily and weekly coaching</button>
      </div>
    </fieldset>
    {!preview&&cash&&<Routine venue={venue} symbol={symbol} isin={isin}/>}
    {busy&&<p role="status">Processing the selected request…</p>}
    {error&&<p role="alert">{error}</p>}
    {out&&<article><h4>{label}</h4>
      {out.latest_publication&&<p>{out.archival?'Historical archive · not current news':'Exchange feed'} · Latest publication {out.latest_publication}</p>}
      {out.follow&&<p>Daily continuation {out.follow.enabled?'enabled':'paused'} · queued through {out.follow.through} · {out.follow.reason}</p>}
      {out.job===job&&out.rows&&<div className="md-inline">
        {[-100,100].map(delta=><button key={delta} disabled={busy||(delta<0?after<0:out.rows!.length<100)}
          onClick={()=>{const next=Math.max(-1,after+delta);setAfter(next);execute('Download queue','/archive/queue/'+job+'?after='+next);}}>
          {delta<0?'Previous pages':'Next pages'}</button>)}
      </div>}
      {out.rows&&<p>{out.rows.length} results · {out.complete?'All requested intervals complete':'Check missing or partial intervals'}</p>}
      {out.unavailable&&Object.keys(out.unavailable).length>0&&<p role="alert">Unavailable · {Object.keys(out.unavailable).join(', ')}</p>}
      {out.id&&<a download href={'/research/api/markets/reports/'+out.id}>Export evidence</a>}
      <pre className="mx-data">{JSON.stringify(out,null,2).slice(0,32000)}</pre>
    </article>}
    {ranking&&<article><h4>Previous session · {ranking.session??'No eligible data'}</h4>
      <p>{ranking.regime.advances} advances · {ranking.regime.declines} declines · median {ranking.regime.median_move??'—'}%</p>
      <p>{ranking.benchmark} · intraday {ranking.index_intraday_pct??'—'}% · range {ranking.index_range_pct??'—'}%</p>
      <details><summary>Sector breadth and recent macro releases</summary>
        {Object.entries(ranking.sectors).sort((a,b)=>b[1].mean_change-a[1].mean_change).map(([k,v])=>
          <p key={k}>{k} · {v.mean_change}% average · {v.advances}/{v.n} advancing · {v.relative_pp} pp vs median · five saved sessions {v.five_day_mean??"—"}% ({v.five_day_sample} stocks)</p>)}
        {ranking.macro.map((x,i)=><p key={i}><a href={x.source} target="_blank" rel="noreferrer">{x.title}</a> · {x.published}</p>)}
      </details>
      <p>{ranking.warning}</p>
      <div className="md-table"><table><thead><tr>{['Symbol','Sector','Change','Volume','Prior days','News','Review'].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{ranking.rows.slice(0,100).map(r=><tr key={r.symbol}><td>{r.symbol}</td><td>{r.sector}</td><td>{r.change==null?'—':r.change+'%'}</td><td>{r.volume_ratio??'—'}×</td><td>{r.baseline}</td><td>{r.news}</td><td>{r.status} · {r.reason}
            {r.observed&&<small> {new Date(r.observed).toISOString()} · volume {r.live_relative??'—'}× · cost {r.estimated_unit_cost} paise · invalidation {r.invalidation??'—'} paise</small>}</td></tr>)}</tbody>
      </table></div>
    </article>}
    {review&&<><p>Practice studies can overlap. Flags are prompts to investigate.</p>
      {Object.entries(review.periods).map(([period,v])=><article key={period}><h4>{period} · {venue}</h4>
        {!v.practice.length&&<p>No flagged decisions.</p>}
        {Object.entries(v.outcomes).map(([ccy,s])=><p key={ccy}>{s.samples} scenarios · {s.losses} losses · mean net {ccy} {s.mean_net}</p>)}
        {v.practice.map(x=><p key={x.topic}><strong>{x.topic} × {x.count}</strong> · {x.exercise}</p>)}
        {Object.entries(v.competency).map(([topic,s])=><p key={topic}>{topic} · recognized a relevant flag on {s.correct} of {s.attempts} first attempts</p>)}
        <details><summary>Review examples</summary>{v.cases.map(c=><article key={c.id}>
          <p>{c.day} · {c.symbol} · {c.side} · {c.reason||c.status} · {c.net==null?'Unpriced':c.currency+' '+c.net/c.scale} · {c.note}</p>
          {c.answer?<p>{c.answer} · {c.correct?'Recognized':'Review again'} · {c.lesson}</p>:<label>Which risk flag applies?
            <select value="" disabled={busy} onChange={e=>{
              const answer=e.target.value;
              run(async()=>{await api.post(root+'/practice/'+c.id+'?answer='+answer,{});
                show(await api.get<Progress>(root+'/progress?venue='+venue+'&day='+day));});
            }}><option value="">Record first attempt</option>{review.topics.map(k=><option key={k}>{k}</option>)}</select>
          </label>}<JournalLink id={c.journal}/>
        </article>)}</details>
      </article>)}</>}
  </section>;
}
