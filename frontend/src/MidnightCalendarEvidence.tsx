export type CalendarEvidence={
  as_of:number;status:'PASS'|'NEWS_BLACKOUT'|'UNKNOWN_CALENDAR';reason:string;covered:string[];missing:string[];
  events:{id:string;title:string;at:number;published:number;source:string}[];
  superseded?:{id:string;title:string;at:number;published:number;status:string}[];
  sources:{id:string;url:string}[];calendar_sha256:string|null; taxonomy:string|null;
};
export function MidnightCalendarEvidence({status,label}:{status:CalendarEvidence;label:string}){
  const at=new Date(status.as_of*1000).toISOString();
  return <section aria-label={label}>
    <strong>{label}</strong>
    <p>{status.status==='UNKNOWN_CALENDAR'&&!status.calendar_sha256?'NO TRADE · Archived news coverage unavailable':status.status}</p>
    <small>As of {at} · Covered currencies {status.covered.join(', ')||'none'}</small>
    <p>{status.reason}{status.missing.length?' · Missing '+status.missing.join(', '):''}</p>
    {!!status.events.length&&<ul>{status.events.map(e=><li key={e.id}>{e.title} · {new Date(e.at*1000).toISOString()} · {e.source}</li>)}</ul>}
    {!!status.superseded?.length&&<ul>{status.superseded.map(e=><li key={e.id}>{e.title} · {e.status==='cancelled'?'Cancelled':'Revised'} · {new Date(e.published*1000).toISOString()}</li>)}</ul>}
    {!!status.sources.length&&<details><summary>Calendar provenance</summary><ul>{status.sources.map(s=><li key={s.id}>
      {s.url.startsWith('https://')?<a href={s.url} target="_blank" rel="noreferrer">{s.id}</a>:s.id}</li>)}</ul>
      <code>{status.calendar_sha256}</code></details>}
  </section>;
}
