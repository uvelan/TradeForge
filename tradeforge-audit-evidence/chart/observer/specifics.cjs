const dir='./';
const n=require(dir+'numerical-observations.json');
const mismatches=[];
const unknown=[];
for(const {topic,value:v} of n){
 if(topic==='completed') continue;
 if(!v.packet){unknown.push([topic,v.cutoff,v.variant,v.drawn.chart.flat().length]); continue;}
 if(v.packet.render==='markers')continue;
 for(const [name,trace] of Object.entries(v.packet.series)){
  const chart=v.drawn.chart.flat().find(x=>x.title===name);
  if(chart?.n!==trace.count || JSON.stringify(chart.tail.map(p=>[p.time,p.value]))!==JSON.stringify(trace.tail.slice(-2).map(p=>[p.time,p.value])))mismatches.push([topic,v.cutoff,v.variant,name,trace.count,chart?.n]);
 }
}
console.log({mismatches,unknown});
const e=require(dir+'events-observations.json');
for(const [topic,windows,pick] of [
 ['fair_value_gap',['08:05','08:10','08:15','08:20','08:25'],['formations','revisions']],
 ['candle_range_theory',['09:00','09:35'],['crt_formations','crt_sweeps']],
 ['market_structure',['08:45','08:50','08:55','09:05','09:25','09:35','09:40','09:45'],['pivots','breaks']],
 ['liquidity_sweeps',['08:15','08:25','08:55'],['pools','sweeps']],
 ['order_blocks',['10:45','11:15','11:35'],['ob_formations','ob_revisions']]]){
 for(const {value:v} of e.filter(r=>r.topic===topic&&windows.includes(r.value.cutoff.slice(11,16)))){
   const out=Object.fromEntries(pick.map(k=>[k,v.packet?.fields?.[k]?.tail?.slice(-1)]));
   console.log(topic,v.variant,v.cutoff.slice(11,16),JSON.stringify(out));
 }
}
for(const {topic,value:v} of e.filter(r=>r.topic.startsWith('session')))console.log(topic,v.cutoff.slice(11,16),Object.entries(v.packet?.series??{}).map(([name,x])=>[name,x.tail.at(-1)]));

