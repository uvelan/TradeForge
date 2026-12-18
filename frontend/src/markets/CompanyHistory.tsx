import {useRef, useState} from 'react';
import {api} from '../api';
import {root, stamp} from './model';
import './companyHistory.css';

type Fact = {
  id:string; key:string; source:string; kind:string; published:string; received_ms:number;
  active:boolean; replaces?:string; venue?:string; symbol?:string; isin?:string; start?:string; end?:string;
  sector?:string; index?:string; end_reason?:string; period?:string; frequency?:string; scope?:string;
  values?:Record<string,number|null>; action?:string; ex_date?:string; record_date?:string;
  payment_date?:string; cash_paise?:number; price_paise?:number; old_units?:number; new_units?:number;
  target_isin?:string;
};
type Snapshot = {issuer_id:string; day:string; at_ms:number; cursor:string; records:Fact[]; gaps:string[];
  evidence:'LOCAL_RESEARCH'; order_authority:false};
type Versions = {issuer_id:string; key:string; at_ms:number; cursor:string; records:Fact[]; order_authority:false};
type Import = {issuer_id:string;records:unknown[]};
type Receipt = {issuer_id:string;received_ms:number;added:number;ids:string[];order_authority:false};
const path=root+'/company-history';
const valid=/^[A-Z0-9][A-Z0-9._-]{2,39}$/;
const title=(value?:string)=>value?.toLowerCase().replaceAll('_',' ')||'Unknown';
const rupees=(n?:number|null)=>{
  if(n==null||!Number.isSafeInteger(n))return 'Unknown';
  const absolute=BigInt(Math.abs(n));
  return (n<0?'−':'')+'₹'+(absolute/100n).toLocaleString('en-IN')+'.'+String(absolute%100n).padStart(2,'0');
};
const ist=(ms:number)=>stamp('NSE',ms,true)+'.'+String(ms%1000).padStart(3,'0')+' IST';
function headline(row:Fact){
  switch(row.kind){
    case 'LISTING':return row.venue+' · '+row.symbol+' · '+row.isin;
    case 'ACTION':return title(row.action)+' · '+row.isin;
    case 'MEMBERSHIP':return row.index+' · '+row.venue+' · '+row.isin;
    case 'SECTOR':return row.sector;
    case 'FILING':return row.period+' · '+title(row.frequency)+' · '+title(row.scope);
    default:return row.key;
  }
}

function Facts({item}:{item:Fact}){
  return <div className="ch-facts">
    <span>Published {ist(Date.parse(item.published))}</span>
    <span>Received {ist(item.received_ms)}</span>
    {item.start&&<span>From {item.start} · {item.end?'until '+item.end+' (exclusive)':'no end recorded'}
      {item.end_reason?' · '+title(item.end_reason):''}</span>}
    {item.kind==='ACTION'&&<>
      <span>Ex-date {item.ex_date} · Record {item.record_date??'Unknown'} · Payment {item.payment_date??'Unknown'}</span>
      {item.cash_paise!=null&&<span>Cash per share {rupees(item.cash_paise)}</span>}
      {item.price_paise!=null&&<span>Price {rupees(item.price_paise)}</span>}
      {item.old_units!=null&&<span>{item.old_units} old units → {item.new_units??'Unknown'} new units</span>}
      {item.target_isin&&<span>Successor {item.target_isin}</span>}
    </>}
    {item.values&&<dl>{Object.entries(item.values).map(([field,value])=>
      <div key={field}><dt>{title(field)}</dt><dd>{rupees(value)}</dd></div>)}</dl>}
    <span>Source <code>{item.source}</code></span>
    <span>Record ID <code>{item.id}</code></span>
    {item.replaces&&<span>Replaces <code>{item.replaces}</code></span>}
  </div>;
}

function VersionHistory({snapshot,row}:{snapshot:Snapshot;row:Fact}){
  const [versions,set]=useState<Fact[]>();
  const [busy,lock]=useState(false);
  const [error,fail]=useState(false);
  async function load(){
    lock(true);fail(false);set(undefined);
    try{
      const params=new URLSearchParams({issuer_id:snapshot.issuer_id,key:row.key,
        at_ms:String(snapshot.at_ms),cursor:snapshot.cursor});
      const data=await api.get<Versions>(path+'/revisions?'+params);
      if(data.order_authority!==false||data.issuer_id!==snapshot.issuer_id||data.key!==row.key||
        data.cursor!==snapshot.cursor||data.at_ms!==snapshot.at_ms||data.records.at(-1)?.id!==row.id||
        data.records.some((r,i)=>r.key!==row.key||!known(r,snapshot.at_ms)||
          (r.replaces??undefined)!==data.records[i-1]?.id))throw Error();
      set(data.records);
    }catch{fail(true);}
    finally{lock(false);}
  }
  return <details className="ch-row">
    <summary>{title(row.kind)} · {headline(row)} · {row.active?'Active':'Outside effective interval'}</summary>
    <Facts item={row}/>
    <button disabled={busy} onClick={()=>void load()}>Inspect revisions</button>
    {error&&<p role="alert">Could not verify this revision history. Reload the cutoff.</p>}
    {versions&&<div className="ch-revisions"><b>{versions.length} versions known at this cutoff</b>
      {versions.filter(r=>r.id!==row.id).map(item=><div key={item.id}>
        <h5>{headline(item)}</h5><Facts item={item}/>
      </div>)}
    </div>}
  </details>;
}

function known(row:Fact,cutoff:number){
  return Number.isSafeInteger(row.received_ms)&&row.received_ms<=cutoff&&Date.parse(row.published)<=cutoff;
}

function FilingLesson(){
  const [stage,set]=useState(0);
  const amounts=[null,120000,120000,115000];
  return <details data-lesson="invest.revisions.v1" className="ch-lesson">
    <summary>Try a filing correction · simulated</summary>
    <p>Revenue was published at 09:00 and reached this system at 09:07 IST.
      A correction was published at 10:15 and arrived at 10:22. Choose a decision time.</p>
    <div className="md-inline">{['09:03','09:07','10:18','10:22'].map((label,i)=>
      <button key={label} aria-pressed={stage===i} onClick={()=>set(i)}>{label}</button>)}</div>
    <p aria-live="polite">Revenue known then · <strong>{rupees(amounts[stage])}</strong>
      {' · '}{['The original had not arrived.','The original is available.',
      'Only the original has arrived.','The correction reduces revenue by ₹50.00.'][stage]}</p>
  </details>;
}

export function CompanyHistory(){
  const [issuer,identify]=useState('');
  const [day,date]=useState('');
  const [cutoff,time]=useState('');
  const [data,show]=useState<Snapshot>();
  const [batch,stage]=useState<Import>();
  const [allowed,permit]=useState(false);
  const [receipt,saved]=useState<Receipt>();
  const [busy,lock]=useState(false);
  const [error,fail]=useState('');
  const file=useRef<HTMLInputElement>(null);
  async function inspect(){
    show(undefined);fail('');lock(true);
    try{
      const params=new URLSearchParams({issuer_id:issuer});
      if(day)params.set('day',day);
      const at=cutoff?Date.parse(cutoff+'+05:30'):undefined;
      if(at!=null)params.set('at_ms',String(at));
      const snapshot=await api.get<Snapshot>(path+'?'+params);
      if(snapshot.order_authority!==false||snapshot.evidence!=='LOCAL_RESEARCH'||
        snapshot.issuer_id!==issuer||(day&&snapshot.day!==day)||!Number.isSafeInteger(snapshot.at_ms)||
        !/^[a-f0-9]{64}$/.test(snapshot.cursor)||(at!=null&&snapshot.at_ms!==at)||
        snapshot.records.some(row=>!known(row,snapshot.at_ms)))throw Error();
      show(snapshot);
    }catch{fail('Could not verify company history. Check the issuer ID, date and knowledge cutoff.');}
    finally{lock(false);}
  }
  async function read(input?:File){
    fail('');permit(false);stage(undefined);saved(undefined);
    if(!input)return;
    lock(true);
    try{
      if(input.size>1_000_000)throw Error();
      const draft:Import=JSON.parse(await input.text());
      if(typeof draft.issuer_id!=='string'||!valid.test(draft.issuer_id)||!Array.isArray(draft.records)||
        !draft.records.length||draft.records.length>100)throw Error();
      stage({issuer_id:draft.issuer_id,records:draft.records});
    }catch{fail('Choose a JSON file under 1 MB with an issuer ID and 1–100 records.');}
    finally{lock(false);}
  }
  async function commit(){
    if(!allowed||!batch||busy)return;
    lock(true);fail('');permit(false);show(undefined);
    try{
      const result=await api.post<Receipt>(path+'/import',{...batch,permitted:true});
      if(result.order_authority!==false||result.issuer_id!==batch.issuer_id)throw Error();
      saved(result);identify(batch.issuer_id);stage(undefined);date('');time('');
      if(file.current)file.current.value='';
    }catch{fail('Import not confirmed. Review the source, dates, listing identity and replacement IDs before retrying.');}
    finally{lock(false);}
  }
  return <details className="company-history">
    <summary>Company history and corporate actions</summary>
    <p>Research only · Search the local record by issuer, even if its trading symbol changed.
      The knowledge cutoff limits what was published and received. The effective date selects the listing or membership period.</p>
    <fieldset disabled={busy}>
      <div className="ch-search">
        <label>Issuer ID<input value={issuer} maxLength={40} placeholder="From your evidence file"
          onChange={e=>{identify(e.target.value.toUpperCase().trim());show(undefined);fail('');}}/></label>
        <label>Effective date (IST)<input type="date" value={day}
          onChange={e=>{date(e.target.value);show(undefined);}}/></label>
        <label>Knowledge cutoff (IST)<input type="datetime-local" step="0.001" value={cutoff}
          onChange={e=>{time(e.target.value);show(undefined);}}/></label>
        <button className="md-primary" disabled={!valid.test(issuer)} onClick={()=>void inspect()}>Review evidence</button>
      </div>
      <small>Leave the cutoff blank for the current server time. The effective date defaults to the cutoff day.</small>
      <details>
        <summary>Import dated records</summary>
        <p>Choose a permitted local JSON file. Use only public source references without private links, tokens or credentials.
          Corrections keep earlier versions. Importing never posts to holdings.</p>
        <label>Company evidence file<input type="file" ref={file} accept=".json,application/json"
          onChange={e=>void read(e.target.files?.[0])}/></label>
        {batch&&<>
          <p>{batch.issuer_id} · {batch.records.length} records awaiting validation</p>
          <label className="mx-check"><input type="checkbox" checked={allowed}
            onChange={e=>permit(e.target.checked)}/>I have permission to store this evidence for local research.</label>
          <button disabled={!allowed} onClick={()=>void commit()}>Confirm local import</button>
        </>}
      </details>
    </fieldset>
    {receipt&&<p role="status">{receipt.issuer_id} · {receipt.added} new records · {ist(receipt.received_ms)}</p>}
    {error&&<p role="alert">{error}</p>}
    {data&&<div className="ch-evidence">
      <div className="md-title"><strong>{data.issuer_id} · {data.day}</strong>
        <span>Known at {ist(data.at_ms)}</span></div>
      <small>Snapshot <code>{data.cursor}</code></small>
      {data.gaps.length>0&&<p className="md-warn">Evidence gaps · {data.gaps.map(title).join(' · ')}</p>}
      {data.records.map(row=><VersionHistory key={row.id} snapshot={data} row={row}/>)}
    </div>}
    <FilingLesson/>
  </details>;
}
