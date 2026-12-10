export type SmtClock = {
  clock_domain?: 'MT5_BROKER_LABEL';
  confirmed_at_utc?: number|null;
  confirmed_at?: number|null;
  knowledge_available_at_utc?: number|null;
  observed_at_utc?: number|null;
  chart_times_utc?: Record<string,number|null>;
  provenance?: {authority?:string};
};

export function smtInstant(event:SmtClock,label:number|null|undefined,status?:string) {
  if(label==null)return null;
  if(status==='SMT_SOURCE_CORRECTED'||(event.clock_domain!=='MT5_BROKER_LABEL'&&event.provenance?.authority!=='VERIFIED_MT5_CAPTURE'))return label;
  return event.chart_times_utc?.[label]??(label===event.confirmed_at?event.confirmed_at_utc:null)??null;
}

export function smtTime(event:SmtClock,label:number|null|undefined,format=(ms:number)=>new Date(ms).toISOString(),status?:string) {
  if(label==null)return '—';
  const utc=smtInstant(event,label,status);
  return utc==null?new Date(label*1000).toISOString().slice(0,-1)+' broker time (UTC unverified)':format(utc*1000);
}
