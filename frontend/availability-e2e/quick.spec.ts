import {installProbe} from '../e2e/workspace-probe';
import {inflateRawSync} from 'node:zlib';
import {expect,test} from '@playwright/test';
import {openInspector} from '../e2e/inspector';
function manifest(bytes:Buffer){
 let at=0;
 while(bytes.readUInt32LE(at)===0x04034b50){
  const size=bytes.readUInt32LE(at+18),len=bytes.readUInt16LE(at+26),extra=bytes.readUInt16LE(at+28),start=at+30+len+extra;
  if(bytes.subarray(at+30,at+30+len).toString()==='manifest.json')return JSON.parse(inflateRawSync(bytes.subarray(start,start+size)).toString());
  at=start+size;
 }
 throw Error('Manifest missing');
}
for(const [attach,count] of [[false,10],[true,10],[true,9]] as const)test('quick delayed decisions attach='+attach+' count='+count,async({page})=>{
 const api='/research/api';
 await page.request.post(api+'/test/saved-mt5-fixture?delayed=true&same_day=true');
 await page.addInitScript(()=>{for(const [k,v] of Object.entries({page:'terminal',source:'MT5_SAVED',timeframe:'M1','forex-symbol':'EURUSD','chart-comparison':'none'}))localStorage.setItem('tradeforge.workspace.'+k,v)});
 await page.goto('/');
 const created=page.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
 await page.getByRole('button',{name:'Bar replay',exact:true}).click();
 const session=await (await created).json();
 const replay=page.getByRole('region',{name:'Historical replay'});
 await replay.getByRole('slider').press('End');
 const states=[];
 for(const [time,size] of [['10:30',9],['10:31',10]] as const){
  await replay.getByLabel('Jump to UTC').fill('2026-12-09T'+time);
  await replay.getByRole('button',{name:'Seek',exact:true}).click();
  states.push(await replay.locator('output').innerText());
  await expect.soft(replay.locator('output')).toContainText(size+' / 10');
 }
 await replay.getByRole('slider').press('End');
 const output=await replay.locator('output').innerText();
 await expect.soft(replay.locator('output')).toContainText('10:31:00.000Z');
 const inspector=await openInspector(page,'Evidence');
 const decision=await inspector.locator('.cutoff-readout').innerText();
 await expect.soft(inspector.locator('.cutoff-readout time')).toHaveAttribute('datetime','2026-12-09T10:31:00.000Z');
 await inspector.getByRole('button',{name:'Bookmark candle (E)'}).click();
 await expect(inspector.getByRole('status').filter({hasText:'Bookmarked EURUSD'})).toBeVisible();
 const bookmark=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.workspace.evidence-bookmarks.v1')!)[0]);
 expect(bookmark.utc_time).toBe(1796812140);
 await page.getByRole('button',{name:'Close Evidence settings'}).click();
 if(count===9)await replay.getByRole('button',{name:'Previous candle',exact:true}).click();
 const expectedUtc=count===10?1796812260:1796812140;
 let snapshot;
 if(attach){
  const saving=page.waitForResponse(r=>r.url().endsWith('/chart-snapshots')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'Save chart evidence',exact:true}).click();
  const r=await saving;
  snapshot={request:r.request().postDataJSON(),http:r.status(),response:await r.json()};
  console.log('QUICK_SNAPSHOT',JSON.stringify(snapshot));
  expect(r.status()).toBe(201);
  expect(snapshot.request).toMatchObject({cutoff:expectedUtc,chart_cutoff_native:expectedUtc+7200});
  snapshot.readback=await (await page.request.get(api+'/chart-snapshots/'+snapshot.response.id)).json();
 }
 const {draft,payload,saved,reopened,zip}=await savePlan(page);
 console.log('QUICK_DECISION',JSON.stringify({attach,session,states,output,decision,bookmark,snapshot,draft,payload,reopened,manifest:zip}));
 for(const value of [draft.knowledge_cutoff_utc,payload.knowledge_cutoff_utc,reopened.versions[0].plan.knowledge_cutoff_utc,zip.knowledge_cutoff_utc])
  expect(Date.parse(value)).toBe(expectedUtc*1000);
 if(attach){
  const id=saved.id;
  expect(reopened.versions[0].plan.snapshot_id).toBe(snapshot!.response.id);
  expect((await page.request.post(api+'/trades/'+id+'/decline',{data:{reason:'Review saved primary chart'}})).ok()).toBe(true);
  const url=api+'/learning/reviews/'+id+'/1';
  const review=await (await page.request.get(url)).json();
  const selected=session.market.candles.slice(0,count);
  expect(review.prompt.lanes).toHaveLength(1);
  expect(review.prompt.lanes[0].bars).toEqual(selected.map((b:any)=>expect.objectContaining({
    time:b.time,open:b.open,high:b.high,low:b.low,close:b.close,available_at:b.session_utc_available_at
  })));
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

  console.log('QUICK_CHART',JSON.stringify({count,id,session:session.id,snapshot:snapshot!.response.id,manifest:zip,review,assessed:await assessed.json()}));
 }
});

async function savePlan(page:import('@playwright/test').Page){
 const api='/research/api';
 await page.getByRole('button',{name:'Create trade plan',exact:true}).click();
 const draft=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.planner.draft.v1')!));
 const drawer=page.getByRole('dialog',{name:'Trade plan builder'});
 await drawer.getByRole('button',{name:/Fill example wording/}).click();
 for(const [k,v] of Object.entries({Entry:'1.12',Stop:'1.11',Target:'1.14'}))await drawer.getByLabel(k,{exact:true}).fill(v);
 const saving=page.waitForResponse(r=>r.url().endsWith('/trades')&&r.request().method()==='POST');
 await drawer.getByRole('button',{name:'Save plan',exact:true}).click();
 const posted=await saving;
 expect(posted.status()).toBe(201);
 const payload=posted.request().postDataJSON(),saved=await posted.json();
 const reopened=await (await page.request.get(api+'/trades/'+saved.id)).json();
 const pack=await page.request.post(api+'/ai/exports/'+saved.id);expect(pack.status()).toBe(201);
 const file=await page.request.get('/research'+(await pack.json()).download_url.replace(/^\/research/,''));
 const zip=manifest(await file.body());
 return {draft,payload,saved,reopened,zip};
}

const selections=[
 ...['quick','freeze'].flatMap(action=>[
  {name:'switch winter '+action,kind:'winter',action,switching:true},
  {name:'switch winter decoy '+action,kind:'winter',action,switching:true,decoy:true},
  {name:'switch summer '+action,kind:'summer',action,switching:true,decoy:true},
  {name:'reverse '+action,kind:'winter',action,switching:true,duka:true},
  {name:'limited MT5 '+action,kind:'winter',action,limited:true},
  {name:'limited Dukascopy '+action,kind:'winter',action,duka:true,limited:true},
  {name:'full Dukascopy '+action,kind:'winter',action,duka:true},
 ]),
 {name:'winter single',kind:'winter',action:'freeze'},
 {name:'winter decoy',kind:'winter',action:'freeze',decoy:true},
 {name:'winter bounded quick before receipt',kind:'winter',action:'quick',decoy:true,early:true},
 {name:'winter bounded quick at receipt',kind:'winter',action:'quick',decoy:true},
 {name:'summer decoy',kind:'summer',action:'freeze',decoy:true},
 {name:'Dukascopy UTC',kind:'winter',action:'freeze',duka:true},
];
for(const example of selections)test('UTC range '+example.name,async({page})=>{
 const {kind,action,decoy,early,duka,limited,switching}=example;
 const api='/research/api';
 const source=duka?'DUKASCOPY_SAVED':'MT5_SAVED',symbol=kind==='summer'?'GBPUSD':'EURUSD';
 const day=kind==='summer'?'2026-06-11':'2026-12-09';
 const start=Date.parse(day+'T10:20:00Z')/1000,end=start+(limited?600:660);
 const seed=await (await page.request.post(api+'/test/saved-mt5-fixture?'+new URLSearchParams({
  kind,delayed:'true',same_day:'true',decoy:String(!!decoy),before_receipt:String(!!early),utc_native:String(!!duka)
 }))).json();
 if(switching)await page.request.post(api+'/test/saved-mt5-fixture?delayed=true&same_day=true&kind='+kind+'&utc_native='+!duka);
 const expected=seed.bars.slice(0,early||limited?9:10).map(({time,open,high,low,close}:any)=>({time,open,high,low,close}));
 const utcCutoff=early||(limited&&action==='quick')?start+540:end;
 const displayed=new Date(utcCutoff*1000).toISOString();
 await page.addInitScript(({source,symbol})=>{
  for(const [k,v] of Object.entries({page:'terminal',source,timeframe:'M1','forex-symbol':symbol,'chart-comparison':'none'}))
   localStorage.setItem('tradeforge.workspace.'+k,v);
  const charts=new Set<any>();
  (window as any).workspaceProbe={chart:(factory:Function)=>(...args:unknown[])=>{
   const chart=factory(...args);charts.add(chart);
   const remove=chart.remove.bind(chart);chart.remove=()=>{charts.delete(chart);return remove()};return chart;
  }};
  (window as any).plotted=()=>[...charts].flatMap(c=>c.panes().flatMap((p:any)=>p.getSeries()
   .filter((series:any)=>series.seriesType()==='Candlestick').map((series:any)=>series.data()
   .map(({time,open,high,low,close}:any)=>({time,open,high,low,close})))));
 },{source:switching?(duka?'MT5_SAVED':'DUKASCOPY_SAVED'):source,symbol});
 await page.goto('/');
 const range=page.getByRole('form',{name:'Saved archive range'});
 await range.getByLabel('From UTC',{exact:true}).fill(day);
 await range.getByLabel('From time (UTC)',{exact:true}).fill('10:20');
 await range.getByLabel('Until UTC (exclusive)',{exact:true}).fill(day);
 await range.getByLabel('Until time (UTC)',{exact:true}).fill(limited?'10:30':'10:31');
 const barReplay=page.getByRole('button',{name:'Bar replay',exact:true});
 await expect(barReplay).toBeDisabled();
 if(!switching&&!early&&!decoy){
  const until=range.getByLabel('Until time (UTC)',{exact:true});
  await until.fill(limited?'10:31':'10:30');
  const previous=page.waitForResponse(r=>r.url().includes('/market/candles?')&&r.url().includes('end='+(start+(limited?660:600))));
  await range.getByText('Load saved range').click();
  await previous;
  if(!limited){
   const missing=page.waitForResponse(r=>r.url().includes('/market/candles?')&&r.url().includes('end='+(start-3600+600)));
   await range.getByLabel('From time (UTC)',{exact:true}).fill('09:20');
   await until.fill('09:30');
   await range.getByText('Load saved range').click();
   expect((await missing).status()).toBe(404);
   await expect(barReplay).toBeDisabled();
   await range.getByLabel('From time (UTC)',{exact:true}).fill('10:20');
  }
  if(limited&&duka){
   await range.getByText('Use recent archive').click();
   for(const field of await range.locator('input').all())await expect(field).toHaveValue('');
   await range.getByLabel('From UTC',{exact:true}).fill(day);
   await range.getByLabel('From time (UTC)',{exact:true}).fill('10:20');
   await range.getByLabel('Until UTC (exclusive)',{exact:true}).fill(day);
  }
  await until.fill('09:30');
  await expect(barReplay).toBeDisabled();
  await expect(range.getByText('Load saved range')).toBeDisabled();
  await until.fill(limited?'10:30':'10:31');
  await expect(barReplay).toBeDisabled();
 }
 const delayed=example.name==='switch winter decoy quick';
 let release=()=>{};
 const gate=new Promise<void>(resolve=>{release=resolve});
 let signalReady=()=>{};
 const ready=new Promise<void>(resolve=>{signalReady=resolve});
 if(delayed)await page.route('**/market/candles?*',async route=>{
  const params=new URL(route.request().url()).searchParams;
  if(params.get('source')!=='DUKASCOPY_SAVED'||!params.has('start'))return route.continue();
  const response=await route.fetch();
  signalReady();
  await gate;
  await route.fulfill({response});
 });
 const loading=page.waitForResponse(r=>r.url().includes('/market/candles?')&&r.url().includes('start='+start)&&r.url().includes('end='+end));
 await range.getByRole('button',{name:'Load saved range'}).click();
 if(delayed)await ready;
 let loaded=delayed?undefined:await loading;
 if(switching){
  const changed=page.waitForResponse(r=>r.url().includes('/market/candles?')&&r.url().includes('source='+source)&&r.url().includes('start='+start));
  await page.getByLabel('Market data source',{exact:true}).selectOption(source);
  loaded=await changed;
  release();
  await loading;
 }
 if(!loaded)throw Error('Missing selected market response');
 expect(new URL(loaded.url()).searchParams.get('range_domain')).toBe('UTC');
 expect(loaded.status(),await loaded.text()).toBe(200);
 expect((await loaded.json()).partitions).toEqual([{id:seed.id,sha256:seed.sha256}]);
 const plotted=()=>page.evaluate(()=>(window as any).plotted());
 await expect.poll(plotted).toContainEqual(expected);
 const until=range.getByLabel('Until time (UTC)',{exact:true});
 await until.fill(limited?'10:31':'10:30');
 await expect(page.getByRole('button',{name:'Bar replay',exact:true})).toBeDisabled();
 await expect(range.getByText('Freeze range for replay')).toBeDisabled();
 await until.fill(limited?'10:30':'10:31');
 const creating=page.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
 await page.getByRole('button',{name:action==='freeze'?'Freeze range for replay':'Bar replay',exact:true}).click();
 const created=await creating;
 expect(created.status(),await created.text()).toBe(201);
 expect(created.request().postDataJSON()).toMatchObject({start,end,range_domain:'UTC'});
 const session=await created.json(), replay=page.getByRole('region',{name:'Historical replay'});
 await replay.getByRole('slider').press('End');
 await expect(replay.locator('output')).toContainText(displayed);
 await expect.poll(plotted).toContainEqual(expected);
 expect(session.market.partitions).toEqual([{id:seed.id,sha256:seed.sha256}]);
 if(action==='quick'){
  await until.fill('10:25');
  await expect(page.getByRole('button',{name:'Save chart evidence',exact:true})).toBeDisabled();
  await until.fill(limited?'10:30':'10:31');
 }
 const last=(session.market.replay_cutoffs??session.market.candles).length-1;
 await replay.getByRole('button',{name:'Save replay position'}).click();
 await expect(replay.getByText('Replay position saved')).toBeVisible();
 const restored=await (await page.request.get(api+'/replay/sessions/'+session.id)).json();
 expect(restored.checkpoint.position).toBe(last);
 expect(restored.market.candles.map((b:any)=>b.session_utc_open??b.time)).toEqual(expected.map((_:any,i:number)=>start+i*60));
 const saving=page.waitForResponse(r=>r.url().endsWith('/chart-snapshots')&&r.request().method()==='POST');
 await page.getByRole('button',{name:'Save chart evidence',exact:true}).click();
 const response=await saving;
 expect(response.status(),await response.text()).toBe(201);
 const snapshot=await response.json();
 const {saved,reopened,zip}=await savePlan(page);
 expect(reopened.versions[0].plan.snapshot_id).toBe(snapshot.id);
 expect(Date.parse(reopened.versions[0].plan.knowledge_cutoff_utc)).toBe(utcCutoff*1000);
 expect(Date.parse(zip.knowledge_cutoff_utc)).toBe(utcCutoff*1000);
 expect((await page.request.post(api+'/trades/'+saved.id+'/decline',{data:{reason:'UTC selection review'}})).ok()).toBe(true);
 const review=await (await page.request.get(api+'/learning/reviews/'+saved.id+'/1')).json();
 expect(review.prompt.lanes[0].bars).toEqual(expected.map((bar:any,i:number)=>expect.objectContaining({
  ...bar,available_at:seed.bars[i].available_at-(expected[0].time-start)
 })));
 await page.goto('/?practice&trade='+saved.id+'&v=1');
 await expect.poll(plotted).toContainEqual(expected);
 console.log('FORM_UTC',JSON.stringify({example,start,end,load:loaded.url(),request:created.request().postDataJSON(),status:[loaded.status(),created.status(),response.status()],
  checkpoint:last,native:session.market.coverage,partition:session.market.partitions,displayed,plotted:expected,snapshot,plan:reopened,manifest:zip,review}));
});

for (const [frame, day, minutes, count] of [
  ['M1', '2025-01-02', 10, 10],
  ['M5', '2025-01-03', 30, 6],
] as const) {
  for (const action of ['Bar replay', 'Freeze range for replay']) {
    test('CSV evidence '+frame+' via '+action, async ({page}) => {
      const api = '/research/api';
      const until = '10:' + (20 + minutes);
      const csv = ['Etc/UTC,Open,High,Low,Close,Volume', ...Array.from({length:minutes}, (_,i) =>
        day+'T10:'+(20+i)+':00+00:00,1.10001,1.10003,1.1,1.10002,12500')].join('\n')+'\n';
      const imported = await page.request.post(api+'/forex/candles?symbol=EURUSD&day='+day, {
        multipart:{file:{name:'EUR-USD_1Minute_BID_'+day+'_00_00-23_59_Etc_UTC.csv',
          mimeType:'text/csv',buffer:Buffer.from(csv)}}
      });
      expect(imported.ok(), await imported.text()).toBeTruthy();
      await installProbe(page);
      await page.addInitScript(timeframe => {
        const prefs = {page:'terminal',source:'DUKASCOPY_SAVED',timeframe,
          'forex-symbol':'EURUSD','chart-comparison':'none'};
        for (const [k,v] of Object.entries(prefs)) localStorage.setItem('tradeforge.workspace.'+k,v);
      }, frame);
      await page.goto('/');
      const form = page.getByRole('form',{name:'Saved archive range'});
      const fields = {'From UTC':day,'From time (UTC)':'10:20','Until UTC (exclusive)':day,'Until time (UTC)':until};
      for (const [label,value] of Object.entries(fields)) await form.getByLabel(label,{exact:true}).fill(value);
      const loaded = page.waitForResponse(r => r.url().includes('market/candles?') && r.url().includes('start='));
      await form.getByText('Load saved range').click();
      expect((await loaded).ok()).toBeTruthy();
      const creating = page.waitForResponse(r => r.url().endsWith('/replay/sessions') && r.request().method()==='POST');
      await page.getByRole('button',{name:action,exact:true}).click();
      const session = await (await creating).json();
      expect(session.market.feed_id).toBe('dukascopy-web-m1-v1');
      expect(session.market.candles).toHaveLength(count);
      const controls = page.getByRole('region',{name:'Historical replay'});
      const plot=()=>page.evaluate(()=>(window as any).workspaceProbe.bars()[0]
        ?.map(({time,open,high,low,close}:any)=>({time,open,high,low,close})));
      const start=Date.parse(day+'T10:20Z')/1000, step=frame==='M1'?60:300;
      const series=Array.from({length:count},(_,i)=>({time:start+i*step,open:1.10001,high:1.10003,low:1.1,close:1.10002}));
      const slider=controls.getByRole('slider');
      if(action==='Bar replay'){
        await slider.press('Home');
        await expect.poll(plot).toEqual(series.slice(0,1));
        await slider.press('End');
        await expect.poll(plot).toEqual(series);
        for(let i=0;i<count/2;i++)await slider.press('ArrowLeft');
        await expect.poll(plot).toEqual(series.slice(0,count/2));
        await controls.getByText('Save replay position').click();
        await expect(controls.getByText('Replay position saved')).toBeVisible();
        await page.reload();
        await page.getByLabel('Resume saved replay').selectOption(session.id);
        await expect.poll(plot).toEqual(series.slice(0,count/2));
        for(const size of [count/2,1]){
          if(size===1)await controls.getByText('Restart',{exact:true}).click();
          await expect.poll(plot).toEqual(series.slice(0,size));
          const pending=page.waitForResponse(r=>r.url().endsWith('/chart-snapshots')&&r.request().method()==='POST');
          await page.getByRole('button',{name:'Save chart evidence',exact:true}).click();
          const frozen=await pending;
          expect(frozen.status(),await frozen.text()).toBe(201);
          expect(frozen.request().postDataJSON().lanes[0].bars).toEqual(series.slice(0,size));
          expect((await frozen.json()).cutoff).toBe(start+size*step);
        }
      }
      await controls.getByRole('slider').press('End');
      await expect.poll(plot).toEqual(series);
      await expect(controls.locator('output')).toContainText(until+':00.000Z');
      const saving = page.waitForResponse(r => r.url().endsWith('/chart-snapshots') && r.request().method()==='POST');
      await page.getByRole('button',{name:'Save chart evidence',exact:true}).click();
      const response = await saving;
      expect(response.status(),await response.text()).toBe(201);
      const snap = await response.json();
      const {saved,reopened,zip} = await savePlan(page);
      expect(reopened.versions[0].plan.snapshot_id).toBe(snap.id);
      expect(Date.parse(zip.knowledge_cutoff_utc)).toBe(Date.parse(day+'T'+until+':00Z'));
      const declined = await page.request.post(api+'/trades/'+saved.id+'/decline',{data:{reason:'Check CSV evidence'}});
      expect(declined.ok()).toBeTruthy();
      const review = await (await page.request.get(api+'/learning/reviews/'+saved.id+'/1')).json();
      expect(review.prompt.lanes).toHaveLength(1);
      const expected = session.market.candles.map(({time,open,high,low,close,available_at}:any) =>
        expect.objectContaining({time,open,high,low,close,available_at}));
      expect(review.prompt.lanes[0].bars).toEqual(expected);
      expect(snap.lanes[0].partitions).toEqual(session.market.partitions);
      expect(review.prompt.lanes[0].bars).toEqual(series.map(b=>({...b,available_at:b.time+step})));
      expect(review.prompt.snapshot_id).toBe(snap.id);
      expect(review.prompt.cutoff).toBe(start+count*step);
      const steps=async()=> (await (await page.request.get(api+'/test/review-step-count/'+saved.id)).json()).count;
      expect(await steps()).toBe(0);
      const url=api+'/learning/reviews/'+saved.id+'/1';
      const assessed=await page.request.post(url+'/assess',{data:{prompt_hash:review.prompt_hash,assessment:'Check imported candles'}});
      expect(assessed.status()).toBe(200);
      expect(await steps()).toBe(1);
      expect((await (await page.request.get(url)).json()).prompt_hash).toBe(review.prompt_hash);
      console.log('CSV_RESULT',JSON.stringify({frame,action,session:session.id,pins:snap.lanes[0].partitions,
        snapshot:snap.id,trade:saved.id,plan:reopened.versions[0].plan.knowledge_cutoff_utc,zip:zip.knowledge_cutoff_utc,
        cutoff:review.prompt.cutoff,hash:review.prompt_hash,bars:review.prompt.lanes[0].bars}));
    });
  }
}

test('CSV evidence keeps both imported panes at the same quick checkpoint',async({page})=>{
 const day='2025-01-06',api='/research/api';
 const start=Date.parse(day+'T10:20Z')/1000;
 const expected=[];
 for(const [symbol,price] of [['EURUSD',1.1],['GBPUSD',1.3]] as const){
  const rows=Array.from({length:30},(_,i)=>day+'T10:'+(20+i)+':00+00:00,'+
    [price,(price+0.002).toFixed(5),(price-0.002).toFixed(5),(price+0.001).toFixed(5),12500].join(','));
  const csv=['Etc/UTC,Open,High,Low,Close,Volume',...rows].join('\n')+'\n';
  const imported=await page.request.post(api+'/forex/candles?symbol='+symbol+'&day='+day,{
   multipart:{file:{name:symbol.slice(0,3)+'-USD_1Minute_BID_'+day+'_00_00-23_59_Etc_UTC.csv',
    mimeType:'text/csv',buffer:Buffer.from(csv)}}});
  expect(imported.ok(),await imported.text()).toBeTruthy();
  expected.push(Array.from({length:3},(_,i)=>({time:start+300*i,open:price,
   high:Number((price+0.002).toFixed(5)),low:Number((price-0.002).toFixed(5)),close:Number((price+0.001).toFixed(5))})));
 }
 await installProbe(page);
 await page.addInitScript(()=>{
  for(const [key,value] of Object.entries({page:'terminal',source:'DUKASCOPY_SAVED',timeframe:'M5',
   'forex-symbol':'EURUSD','chart-comparison':'GBPUSD'}))localStorage.setItem('tradeforge.workspace.'+key,value);
 });
 await page.goto('/');
 const form=page.getByRole('form',{name:'Saved archive range'});
 for(const [label,value] of Object.entries({'From UTC':day,'From time (UTC)':'10:20','Until UTC (exclusive)':day,'Until time (UTC)':'10:50'}))
  await form.getByLabel(label,{exact:true}).fill(value);
 await form.getByText('Load saved range').click();
 const pending=page.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
 await page.getByRole('button',{name:'Bar replay',exact:true}).click();
 const session=await (await pending).json();
 const slider=page.getByRole('region',{name:'Historical replay'}).getByRole('slider');
 await slider.press('Home');
 await slider.press('ArrowRight');
 await slider.press('ArrowRight');
 await expect.poll(()=>page.evaluate(()=>(window as any).workspaceProbe.comparisonSeries()
   .map((s:any)=>s.data.map(({time,open,high,low,close}:any)=>({time,open,high,low,close}))))).toEqual(expected);
 const saving=page.waitForResponse(r=>r.url().endsWith('/chart-snapshots')&&r.request().method()==='POST');
 await page.getByRole('button',{name:'Save chart evidence',exact:true}).click();
 const response=await saving;
 expect(response.status(),await response.text()).toBe(201);
 const snapshot=await response.json();
 expect(snapshot.lanes.map((l:any)=>l.partitions)).toEqual([session.market.partitions,session.views.comparison.partitions]);
 const {saved,reopened,zip}=await savePlan(page);
 expect(reopened.versions[0].plan.snapshot_id).toBe(snapshot.id);
 expect(Date.parse(zip.knowledge_cutoff_utc)).toBe((start+900)*1000);
 expect((await page.request.post(api+'/trades/'+saved.id+'/decline',{data:{reason:'CSV comparison'}})).ok()).toBe(true);
 const review=await (await page.request.get(api+'/learning/reviews/'+saved.id+'/1')).json();
 expect(review.prompt.lanes.map((l:any)=>l.bars)).toEqual(expected.map(rows=>rows.map(b=>({...b,available_at:b.time+300}))));
});

for(const source of ['DUKASCOPY_SAVED','MT5_SAVED'])test('overlap defaults through blind review '+source,async({page})=>{
 const api='/research/api',day='2026-12-08',broker=source==='MT5_SAVED';
 const start=Date.parse(day+'T10:20Z')/1000, offset=broker?7200:0;
 const seeded=await page.request.post(api+'/test/overlap-fixture?broker='+broker);
 expect(seeded.ok(),await seeded.text()).toBe(true);
 const pins=await seeded.json();
 const expected=Array.from({length:9},(_,i)=>({time:start+offset+60*i,open:16+i,high:17+i,low:15+i,close:16+i}));
 await installProbe(page);
 await page.addInitScript(source=>{
  for(const [key,value] of Object.entries({page:'terminal',source,timeframe:'M1','forex-symbol':'EURUSD','chart-comparison':'none'}))
   localStorage.setItem('tradeforge.workspace.'+key,value);
 },source);
 const plotted=()=>page.evaluate(()=>(window as any).workspaceProbe.bars()[0]
   ?.map(({time,open,high,low,close}:any)=>({time,open,high,low,close})));
 await page.goto('/');
 const form=page.getByRole('form',{name:'Saved archive range'});
 for(const [label,value] of Object.entries({'From UTC':day,'From time (UTC)':'10:20','Until UTC (exclusive)':day,'Until time (UTC)':'10:30'}))
  await form.getByLabel(label,{exact:true}).fill(value);
 await form.getByText('Load saved range').click();
 await expect.poll(plotted).toEqual(expected);
 const pending=page.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
 await page.getByRole('button',{name:'Bar replay',exact:true}).click();
 const session=await (await pending).json();
 expect(session.market.coverage.duplicate_bars).toBe(1);
 expect(session.market.partitions).toHaveLength(2);
 expect(session.market.partitions).toEqual(expect.arrayContaining(pins));
 const replay=page.getByRole('region',{name:'Historical replay'});
 await replay.getByRole('slider').press('End');
 await expect(replay.locator('output')).toContainText('10:29:00.000Z');
 await expect.poll(plotted).toEqual(expected);
 const saving=page.waitForResponse(r=>r.url().endsWith('/chart-snapshots')&&r.request().method()==='POST');
 await page.getByRole('button',{name:'Save chart evidence',exact:true}).click();
 const response=await saving;
 expect(response.status(),await response.text()).toBe(201);
 const snapshot=await response.json();
 expect(snapshot.lanes[0].partitions).toEqual(session.market.partitions);
 const {saved,reopened,zip}=await savePlan(page);
 expect(reopened.versions[0].plan.snapshot_id).toBe(snapshot.id);
 expect(Date.parse(zip.knowledge_cutoff_utc)).toBe((start+540)*1000);
 expect((await page.request.post(api+'/trades/'+saved.id+'/decline',{data:{reason:'Overlap review'}})).ok()).toBe(true);
 const url=api+'/learning/reviews/'+saved.id+'/1';
 const review=await (await page.request.get(url)).json();
 expect(review.prompt.cutoff).toBe(start+540);
 expect(review.prompt.lanes[0].partitions).toEqual(session.market.partitions);
 expect(review.prompt.lanes[0].bars).toEqual(expected.map(b=>expect.objectContaining({...b,available_at:b.time-offset+60})));
 await page.goto('/?practice&trade='+saved.id+'&v=1');
 await expect.poll(plotted).toEqual(expected);
 const slider=page.getByRole('region',{name:'Historical replay'}).getByRole('slider');
 await slider.press('Home');
 await expect.poll(plotted).toEqual(expected.slice(0,1));
 await slider.press('End');
 await expect.poll(plotted).toEqual(expected);
 const steps=async()=> (await (await page.request.get(api+'/test/review-step-count/'+saved.id)).json()).count;
 expect(await steps()).toBe(0);
 const assessment=await page.request.post(url+'/assess',{data:{prompt_hash:review.prompt_hash,assessment:'Verify overlap'}});
 expect(assessment.status()).toBe(200);
 expect(await steps()).toBe(1);
 console.log('OVERLAP',JSON.stringify({source,pins,session:session.id,snapshot:snapshot.id,trade:saved.id,zip:zip.knowledge_cutoff_utc,
  hash:review.prompt_hash,plotted:expected}));
});
