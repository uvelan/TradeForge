import {expect,test} from '@playwright/test';
for(const [equal,companion] of [[false,false],[false,true],[true,true]])test('blind playback follows arrivals equal='+equal+' companion='+companion,async({page})=>{
 const api='/research/api';
 const seeded=await (await page.request.post(api+'/test/saved-mt5-fixture?companion='+companion+'&late_ninth=true&equal_receipts='+equal)).json();
 const symbol=seeded.symbol,end=1796819460;
 let recovered:string|undefined;
 if(!equal){
  await page.request.post(api+'/test/saved-mt5-fixture?late_ninth=true&same_day=true');
  await page.addInitScript(({symbol,companion})=>{
   for(const [key,value] of Object.entries({page:'terminal',source:'MT5_SAVED',timeframe:'M1',
    'forex-symbol':symbol,'chart-comparison':companion?'GBPUSD':'none'}))
    localStorage.setItem('tradeforge.workspace.'+key,value);
  },{symbol,companion});
  await page.goto('/');
  const form=page.getByRole('form',{name:'Saved archive range'});
  await form.getByLabel('From UTC',{exact:true}).fill('2026-12-09');
  await form.getByLabel('From time (UTC)').fill('10:20');
  await form.getByLabel('Until UTC (exclusive)').fill('2026-12-09');
  await form.getByLabel('Until time (UTC)').fill('10:31');
  await form.getByText('Load saved range').click();
  const post=()=>page.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
  const quick=post();
  await page.getByRole('button',{name:'Bar replay',exact:true}).click();
  const rejected=await quick;
  expect(rejected.status()).toBe(409);
  expect(rejected.headers()['x-replay-error']).toBe('NON_PREFIX_RECEIPTS');
  const freeze=post();
  await page.getByRole('button',{name:'Freeze this range'}).click();
  const result=await freeze;
  expect(result.status(),await result.text()).toBe(201);
  expect(result.request().postDataJSON()).toEqual({...rejected.request().postDataJSON(),window_bars:5000});
  const session=await result.json();
  expect(session.market.partitions.map((p:any)=>p.id)).toEqual([seeded.id]);
  recovered=session.id;
  const controls=page.getByRole('region',{name:'Historical replay'});
  await controls.getByRole('slider').press('End');
  await expect(controls.locator('output')).toContainText('10:31:00.000Z');
  await controls.getByRole('button',{name:'Save replay position'}).click();
  await expect(controls.getByText('Replay position saved')).toBeVisible();
 }
 const r=await page.request.post(api+'/replay/sessions',{data:{symbol,source:'MT5_SAVED',timeframe:'M1',start:end-660,end,window_bars:5000,
  views:companion?[{view:'comparison',symbol:'GBPUSD',timeframe:'M1'}]:[]}});
 expect(r.status(),await r.text()).toBe(201);
 const session=recovered?await (await page.request.get(api+'/replay/sessions/'+recovered)).json():await r.json();
 const snap=await page.request.post(api+'/chart-snapshots',{data:{symbol,source:'MT5_SAVED',timeframe:'M1',cutoff:1796812260,
  chart_cutoff_native:end,clock_replay_session_id:session.id,decision_replay:{session_id:session.id,position:9,view:'primary',time:1796819340},
  replay_lanes:companion?['primary','comparison']:['primary'],png:'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNgAAAAAgABSK+kcQAAAABJRU5ErkJggg=='}});
 expect(snap.status(),await snap.text()).toBe(201);
 const plan={symbol,timeframe:'M1',direction:'BUY',strategy:'Arrival playback',session:'LONDON',
  ...Object.fromEntries(['context','observation','evidence','hypothesis','setup','trigger','invalidation','management'].map(k=>[k,'Recorded '+k])),
  entry:'1.12',stop:'1.11',target:'1.14',equity_usd:'10000',risk_percent:'0.5',pip_value_per_lot_usd:'10',
  snapshot_id:(await snap.json()).id,knowledge_cutoff_utc:'2026-12-09T10:31:00.000Z'};
 const posted=await page.request.post(api+'/trades',{data:plan});expect(posted.status()).toBe(201);
 const id=(await posted.json()).id;
 expect((await page.request.post(api+'/trades/'+id+'/decline',{data:{reason:'Arrival-order review'}})).ok()).toBe(true);
 const url=api+'/learning/reviews/'+id+'/1',review=await (await page.request.get(url)).json();
 expect(review.prompt.lanes[0].bars).toHaveLength(10);
 await page.addInitScript(()=>{
  const charts=new Set<any>();
  (window as any).workspaceProbe={chart:(factory:Function)=>(...args:unknown[])=>{
   const c=factory(...args);charts.add(c);const remove=c.remove.bind(c);c.remove=()=>{charts.delete(c);return remove()};return c;
  }};
  (window as any).prices=()=>[...charts].flatMap(c=>c.panes().flatMap((p:any)=>p.getSeries()
   .filter((s:any)=>s.seriesType()==='Candlestick').map((s:any)=>s.data().map(({time,open,high,low,close}:any)=>({time,open,high,low,close})))));
  (window as any).plotted=()=>[...charts].flatMap(c=>c.panes().flatMap((p:any)=>p.getSeries().filter((s:any)=>s.seriesType()==='Candlestick').map((s:any)=>s.data().map((b:any)=>b.time))));
 });
 await page.goto('/?practice&trade='+id+'&v=1');
 const controls=page.getByRole('region',{name:'Historical replay'}),states=[];
 async function read(label:string){
  const output=await controls.locator('output').innerText();
  const cutoff=Date.parse(output.match(/\d{4}-\d{2}-\d{2}T[^ ]+/)![0])/1000;
  const expected=review.prompt.lanes.map((lane:any)=>lane.bars.filter((b:any)=>b.available_at<=cutoff).map((b:any)=>b.time));
  await expect.poll(()=>page.evaluate(()=>(window as any).plotted())).toEqual(expected);
  const prices=review.prompt.lanes.map((lane:any)=>lane.bars.filter((b:any)=>b.available_at<=cutoff)
    .map(({time,open,high,low,close}:any)=>({time,open,high,low,close})));
  await expect.poll(()=>page.evaluate(()=>(window as any).prices())).toEqual(prices);
  const fresh=await (await page.request.get(url)).json();
  expect(fresh.prompt_hash).toBe(review.prompt_hash);
  const steps=await (await page.request.get(api+'/test/review-step-count/'+id)).json();
  expect(steps.count).toBe(0);
  const state={label,output,cutoff,review_steps:steps.count,plotted:await page.evaluate(()=>(window as any).plotted())};
  states.push(state);console.log('ARRIVAL_STATE',JSON.stringify({equal,...state}));return state;
 }
 await expect.poll(()=>page.evaluate(()=>(window as any).plotted())).toContainEqual(seeded.bars.map((b:any)=>b.time));
 const initial=await read('initial');
 await expect.soft(controls.locator('output')).toContainText('10:31:00.000Z');
 await controls.getByRole('button',{name:'Restart',exact:true}).click();
 await read('restart');
 for(let n=0;n<7;n++){
  await controls.getByRole('button',{name:'Next candle',exact:true}).click();
  await read('forward '+(n+1));
 }
 const eight=await read('10:28');
 await expect.soft(controls.locator('output')).toContainText('10:28:00.000Z');
 await expect.poll(()=>page.evaluate(()=>(window as any).plotted())).toContainEqual(seeded.bars.slice(0,8).map((b:any)=>b.time));
 await controls.getByRole('button',{name:'Next candle',exact:true}).click();
 const tenThirty=await read('10:30');
 await expect.soft(controls.locator('output')).toContainText('10:30:00.000Z');
 await expect.poll(()=>page.evaluate(()=>(window as any).plotted())).toContainEqual((equal?seeded.bars.slice(0,8):[...seeded.bars.slice(0,8),seeded.bars[9]]).map((b:any)=>b.time));
 await controls.getByRole('button',{name:'Next candle',exact:true}).click();
 await read('final');
 await expect.soft(controls.locator('output')).toContainText('10:31:00.000Z');
 await expect.poll(()=>page.evaluate(()=>(window as any).plotted())).toContainEqual(seeded.bars.map((b:any)=>b.time));
 await controls.getByRole('button',{name:'Previous candle',exact:true}).click();
 await read('rewind');
 await controls.getByLabel('Jump to UTC').fill('2026-12-09T10:30');
 await controls.getByRole('button',{name:'Seek',exact:true}).click();
 await read('seek');
 await controls.getByRole('button',{name:'Next candle',exact:true}).click();
 const final=await read('final after rewind');
 const unchanged=await (await page.request.get(url)).json();
 expect(unchanged.phase).toBe('BLIND');expect(unchanged.prompt_hash).toBe(review.prompt_hash);
 const assessment=await page.request.post(url+'/assess',{data:{prompt_hash:review.prompt_hash,assessment:'Assess the unchanged evidence after navigation'}});
 expect(assessment.status(),await assessment.text()).toBe(200);
 expect((await (await page.request.get(api+'/test/review-step-count/'+id)).json()).count).toBe(1);
 const assessed=await assessment.json();expect(assessed.prompt).toEqual(review.prompt);
 console.log('ARRIVAL_PLAYBACK',JSON.stringify({equal,companion,partition:seeded,session:session.id,review,states,assessed}));
 expect(final.output).toBe(initial.output);
 expect(final.plotted).toEqual(initial.plotted);
});
