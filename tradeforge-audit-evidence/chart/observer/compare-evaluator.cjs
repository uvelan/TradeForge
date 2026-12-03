const a=require('./evaluator-observations.json');
const counts={};
for(const r of a){
  const v=r.value;if(!v.variant)continue;
  const c=counts[r.topic+'-'+v.variant]??={cutoffs:0,markers:0,comparedTails:0,lineCounts:0};
  c.cutoffs++;
  if(!v.packet)throw Error('Missing packet '+r.topic+' '+v.cutoff);
  const visible=v.drawn.markers;
  if(r.topic==='swings'){
    const actual=new Set(visible.map(x=>[x.text,x.time,x.price].join('|')));
    const expected=Object.entries(v.packet.series).flatMap(([title,x])=>x.tail.map(p=>[title,p.pivot_time??p.time,p.value].join('|')));
    const total=Object.values(v.packet.series).reduce((n,x)=>n+x.count,0);
    if(total!==visible.length||!expected.every(x=>actual.has(x)))throw Error('Swing markers mismatch '+v.cutoff);
    c.markers+=visible.length;c.comparedTails+=expected.length;
  }else{
    for(const [title,x] of Object.entries(v.packet.series)){
      const s=v.drawn.chart.flat().find(x=>x.title===title);
      if(s.n!==x.count||JSON.stringify(s.tail.map(p=>[p.time,p.value]))!==JSON.stringify(x.tail.slice(-2).map(p=>[p.time,p.value])))throw Error('Line mismatch '+title+' '+v.cutoff);
      c.lineCounts++;
    }
  }
}
process.stdout.write(JSON.stringify(counts,null,2)+'\n');
