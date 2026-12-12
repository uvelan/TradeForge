import {smtInstant} from './smtClock';
import type {SignalRecord} from './SignalExplorer';
import type {Scan} from './smtScans';

function field(value:string){
  // A source label can be user supplied. Keep spreadsheets from evaluating it.
  const safe=/^([=+@\-\t\r]|\s+[=+@\-])/.test(value)?"'"+value:value;
  return '"'+safe.replaceAll('"','""')+'"';
}

export function exportSignalPage(format:'csv'|'json',scan:Scan,items:SignalRecord[],page:number,total:number){
  if(format==='json')return JSON.stringify({schema:'tradeforge.smt-scan-page.v1',scan,page,total,items},null,2);
  const rows=[['event_key','revision','direction','state','primary','peer','timeframe','primary_feed','peer_feed','last_transition_utc']];
  for(const record of items){
    const {primary,comparison,timeframe}=record.provenance;
    const transition=smtInstant(record,record.transitions.find(t=>t.status===record.status)?.time,record.status);
    rows.push([record.event_key,record.strategy_revision?.id??'',record.direction,record.status,primary.symbol,comparison.symbol,timeframe,
      primary.feed_id,comparison.feed_id,transition==null?'':new Date(transition*1000).toISOString()]);
  }
  return rows.map(row=>row.map(field).join(',')).join('\r\n')+'\r\n';
}

export function downloadSignalPage(format:'csv'|'json',scan:Scan,items:SignalRecord[],page:number,total:number){
  const data=exportSignalPage(format,scan,items,page,total);
  const url=URL.createObjectURL(new Blob([data],{type:format==='csv'?'text/csv;charset=utf-8':'application/json'}));
  const link=document.createElement('a');
  link.href=url;link.download=`smt-scan-page-${page}.${format}`;link.click();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
}
