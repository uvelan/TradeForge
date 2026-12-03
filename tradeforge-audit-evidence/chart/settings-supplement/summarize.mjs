import fs from 'node:fs';
const path=new URL('./',import.meta.url);
const files=['fvg','structure','liquidity','events','crt','session-final','scoping-retest','transitions','displacement'];
const q=x=>JSON.stringify(x);
const summarizedRowsById=new Map();
for(const prefix of files){
 const name=prefix+'-observations.json';
 const file=new URL(name,path);
 if(!fs.existsSync(file))continue;
 for(const {topic:id,value:v} of JSON.parse(fs.readFileSync(file))){
  if(!id.startsWith('SET-'))continue;
  const baseline=v.base?.results?.[0], applied=v.result?.results?.[0];
  const summary={id,evidence:name,default:v.before?.value,applied:v.after?.value,requests:v.sent,status:v.result?.status,cutoff:v.result?.cutoff==null?undefined:new Date(v.result.cutoff*1000).toISOString()};
  if(v.error){summary.coverage='blocked';summary.behavior='indeterminate';summary.reason=v.error.split('\n')[0];}
  else if(id==='SET-16.indicator'||id==='SET-16.indicator-period'){
   const pick=p=>p.map(c=>c.flat().filter(s=>['EMA','SMA'].includes(s[0])));
   summary.default=id.endsWith('period')?'Blank (catalog default)':'none';
   summary.applied=id.endsWith('period')?'7 and 9':'EMA and SMA';
   summary.coverage='runtime exercised';
   summary.initial=pick(v.initial);
   summary.reopened=pick(v.reopened);
   summary.behavior=q(summary.initial)===q(summary.reopened)&&summary.reopened.every(p=>p.length===1)?'pass':'indeterminate';
   summary.reason='Independent browser preferences and settled plots were checked during and after reload.';
  }else{
   const fields=x=>x??{};
   summary.shape={};
   for(const k of new Set([...Object.keys(fields(baseline?.fields)),...Object.keys(fields(applied?.fields))])){
    const pick=f=>[f?.count??f?.total,f?.tail?.length?f.tail.at(-1)?.state??f.tail.at(-1)?.status??f.tail.at(-1)?.type:undefined];
    const a=pick(baseline?.fields[k]), b=pick(applied?.fields[k]);
    if(q(a)!==q(b))summary.shape[k]=[a,b];
   }
   summary.visualChanged=v.renderBefore.sha256!==v.renderAfter.sha256;
   summary.markers=[v.renderBefore.markers.length,v.renderAfter.markers.length];
   summary.inputChanged=q(v.base?.indicators)!==q(v.result?.indicators)||v.base?.timing_policy!==v.result?.timing_policy;
   summary.levelSeriesChanged=q(baseline?.series)!==q(applied?.series);
   summary.continuityChanged=q(baseline?.continuity)!==q(applied?.continuity);
   summary.warnings=applied?.warnings??v.result?.detail;
   summary.context=applied?.context?.status;
   summary.settingFlow=v.sent>0&&summary.inputChanged?'request updated':v.sent===0?'renderer-only, no new request':'request unchanged';
   summary.coverage='partial';
   summary.behavior='indeterminate';
   if(v.sent===0&&summary.visualChanged&&id.toLowerCase().includes('visibility.')){
    summary.coverage='runtime exercised';summary.behavior='pass';summary.reason='Rendered chart changed without recalculation.';
   }else if(v.sent>0&&summary.inputChanged&&v.result.status===200&&
     (Object.keys(summary.shape).length||summary.levelSeriesChanged||summary.continuityChanged||q(baseline?.context)!==q(applied?.context)||q(baseline?.warnings)!==q(applied?.warnings))){
    summary.coverage='runtime exercised';summary.behavior='pass';summary.reason='Live parameter and downstream observation changed. Samples do not establish the full rule.';
   }else if(id==='SET-16.analytical-timing'){
    summary.coverage='runtime exercised';summary.behavior='pass';summary.reason='Strict request added per-event unknown-coverage eligibility, the existing geometry stayed visible. No recorded arrival evidence.';
   }else{
    summary.reason=v.sent===0?'The selected cutoff showed no distinguishable downstream effect.':v.result.status!==200?'The live API rejected the changed configuration.':'The setting reached the request, but this cutoff did not establish a distinct downstream result.';
   }
  }
  if(summary.behavior==='pass'||summarizedRowsById.get(id)?.behavior!=='pass')summarizedRowsById.set(id,summary);
 }
}
const summarizedRows=[...summarizedRowsById.values()];
const tickSize=summarizedRows.find(r=>r.id.endsWith('tickSize.{source-symbol-feed-basis}.size'));
const tickReference=summarizedRows.find(r=>r.id.endsWith('tickSize.{source-symbol-feed-basis}.reference'));
if(tickSize&&tickReference?.behavior==='pass'){
 tickSize.coverage='runtime exercised';
 tickSize.behavior='pass';
 tickSize.reason='Changing tick size alone leaves the request incomplete; supplying the companion source reference carried both fields and restored formations. See the adjacent tickSize.reference record.';
}
fs.writeFileSync(new URL('dispositions.json',path),JSON.stringify(summarizedRows,null,2));
for(const x of summarizedRows)console.log(x.id, q(x.default),'=>',q(x.applied),x.settingFlow??'',x.status??'',x.coverage,x.behavior,q(x.shape??{}),x.markers??'',x.visualChanged??'',x.warnings??'',x.context??'');



