import {expect,test} from '@playwright/test';
for(const delay of [0,59,60]){
 const count=10,offset=0;
 test(`blind delayed archive at +${delay}s`,async({page})=>{
  const api='/research/api';
  const seeded=await (await page.request.post(api+'/test/saved-mt5-fixture?delayed=true')).json();
  const all=seeded.bars,end=1796819460,utc=1796812200+delay;
  const selected=delay<60?all.slice(0,-1):all;
  const replay=await (await page.request.post(api+'/replay/sessions',{data:{symbol:'EURUSD',source:'MT5_SAVED',timeframe:'M1',
    start:all[0].time,end,window_bars:5000}})).json();
  const saved=await page.request.post(api+'/chart-snapshots',{data:{symbol:'EURUSD',source:'MT5_SAVED',timeframe:'M1',
    cutoff:1796812260,chart_cutoff_native:end,clock_replay_session_id:replay.id,
    decision_replay:{session_id:replay.id,position:9,view:'primary',time:all.at(-1).time},replay_lanes:['primary'],
    png:'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNgAAAAAgABSK+kcQAAAABJRU5ErkJggg=='}});
  expect(saved.status(),await saved.text()).toBe(201);
  const plan={symbol:'EURUSD',timeframe:'M1',direction:'BUY',strategy:'Selected replay review',session:'LONDON',
    ...Object.fromEntries(['context','observation','evidence','hypothesis','setup','trigger','invalidation','management'].map(k=>[k,'Recorded '+k])),
    entry:'1.12',stop:'1.11',target:'1.14',equity_usd:'10000',risk_percent:'0.5',pip_value_per_lot_usd:'10',
    snapshot_id:(await saved.json()).id,knowledge_cutoff_utc:new Date(utc*1000).toISOString()};
  const posted=await page.request.post(api+'/trades',{data:plan});
  expect(posted.status(),await posted.text()).toBe(201);
  const id=(await posted.json()).id;

  expect((await page.request.post(api+'/trades/'+id+'/decline',{data:{reason:'Review the selected evidence'}})).ok()).toBe(true);
  const url=api+'/learning/reviews/'+id+'/1';
  const opened=await page.request.get(url), review=await opened.json();
  expect(opened.status(),JSON.stringify(review)).toBe(200);
  expect(review.prompt.lanes[0].bars.map((b:any)=>b.time)).toEqual(selected.map((b:any)=>b.time));
  await page.addInitScript(()=>{
    const charts=new Set<any>();
    (window as any).workspaceProbe={chart:(factory:Function)=>(...args:unknown[])=>{
      const chart=factory(...args);charts.add(chart);
      const remove=chart.remove.bind(chart);chart.remove=()=>{charts.delete(chart);return remove()};return chart;
    }};
    (window as any).selectedPlotted=()=>[...charts].flatMap(c=>c.panes().flatMap((p:any)=>
      p.getSeries().filter((s:any)=>s.seriesType()==='Candlestick').map((s:any)=>s.data().map((b:any)=>b.time))));
  });
  await page.goto('/?practice&trade='+id+'&v=1');
  await expect.poll(()=>page.evaluate(()=>(window as any).selectedPlotted())).toContainEqual(selected.map((b:any)=>b.time));
  const assessed=await page.request.post(url+'/assess',{data:{prompt_hash:review.prompt_hash,assessment:'Assess the complete frozen selection'}});
  expect(assessed.status(),await assessed.text()).toBe(200);
  await page.reload();
  expect((await (await page.request.get(url)).json()).prompt_hash).toBe(review.prompt_hash);
  console.log('DELAYED_BROWSER',JSON.stringify({delay,count,offset,partition:seeded,replay:replay.id,selected,review,assessed:await assessed.json()}));
 });
}
