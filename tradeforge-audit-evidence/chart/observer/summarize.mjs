import fs from 'node:fs';
const dir='tradeforge-audit-evidence/chart/observer/';
for(const mode of ['numerical','events','prior','smt']){
 const rows=JSON.parse(fs.readFileSync(dir+mode+'-observations.json'));
 const groups=new Map();
 for(const {topic,value} of rows){
  if(!value.variant){console.log(mode,topic,value.id??'',value.error?.slice(0,420)??'');continue;}
  const key=topic+' '+value.variant;
  if(!groups.has(key))groups.set(key,[]);
  groups.get(key).push(value);
 }
 for(const [key,values] of groups){
  console.log(key,values.length,'receipts',values.filter(v=>v.packet?.status===200).length);
  if(mode==='numerical'){
   console.log(' ',values.map(v=>[v.cutoff.slice(11,16),Object.entries(v.packet?.series??{}).map(([k,x])=>k+' '+x.count+':'+x.tail.at(-1)?.value).join('/'),v.drawn.chart.flat().filter(x=>x.type==='Line').map(x=>x.title+' '+x.n).join('/')].join(' ')).join(' | '));
  }else{
   for(const v of values){
    const fields=v.packet?.fields??{};
    const relevant=Object.entries(fields).filter(([k,val])=>Object.hasOwn(val??{},'count')||k.startsWith('current')).map(([k,val])=>k+':'+(val?.count??val?.items?.length??'-'));
    const points=Object.entries(v.packet?.series??{}).map(([k,x])=>k+' '+x.count+':'+x.tail.at(-1)?.value+'/'+x.tail.at(-1)?.status);
    const rendered=v.drawn.chart.flat().filter(x=>x.type==='Line').map(x=>x.title+' '+x.n);
    console.log(' ',v.cutoff.slice(11,16),relevant.join(' '),points.join('/'),rendered.join('/'),v.packet?.events?.length??'',v.packet?.rules??'',v.drawn.legend?.split('\n').at(-1)??'');
   }
  }
 }
}
