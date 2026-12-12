import {expect,test} from '@playwright/test';
import {openInspector} from '../e2e/inspector';
for(const source of ['MT5_SAVED','DUKASCOPY_SAVED'] as const)test(source+' bookmarks identify the inspected candle',async({page})=>{
 const api='/research/api',broker=source==='MT5_SAVED',native=1796819400-(source==='DUKASCOPY_SAVED'?7200:0);
 if(broker)await page.request.post(api+'/test/saved-mt5-fixture?companion=true');
 else await page.request.post(api+'/test/utc-chart-fixture');
 const response=await page.request.post(api+'/replay/sessions',{data:{symbol:'EURUSD',source,timeframe:'M1',
   start:native-600,end:native+60,window_bars:5000,...(broker?{views:[{view:'comparison',symbol:'GBPUSD',timeframe:'M1'}]}:{})}});
 expect(response.status()).toBe(201);
 const session=await response.json(),id=session.id;
 expect((await page.request.post(api+'/replay/sessions/'+id+'/checkpoint',{data:{position:10,bookmarks:[]}})).ok()).toBe(true);
 await page.addInitScript(source=>{for(const [k,v] of Object.entries({page:'terminal',source,timeframe:'M1','forex-symbol':'EURUSD','chart-comparison':'none'}))
   localStorage.setItem('tradeforge.workspace.'+k,v)},source);
 await page.goto('/?timezone=Asia/Kolkata');
 await page.getByLabel('Resume saved replay').selectOption(id);
 const inspector=await openInspector(page,'Evidence');
 const slider=inspector.getByRole('slider',{name:'Inspect candle',exact:true});
 const rows=[];
 for(const [i,key] of [[0,'Home'],[1,'ArrowRight']] as const){
   await slider.press(key);
   const shown=inspector.getByRole('region',{name:'Selected candle',exact:true});
   const utc=new Date((native-(broker?7200:0)-600+i*60)*1000).toISOString();
   await expect.soft(shown.locator('time').first()).toHaveText(utc);
   const sourceDetails=shown.locator('.archive-replay-candle-source');
   if(await sourceDetails.getAttribute('open')===null)await sourceDetails.locator('summary').click();
   await expect(sourceDetails.getByText('Available at (UTC)',{exact:true})).toBeVisible();
   await expect(sourceDetails.locator('time')).toHaveText(new Date(Date.parse(utc)+60000).toISOString());
   await inspector.getByRole('button',{name:'Bookmark candle (E)'}).click();
   await expect.poll(async()=> (await (await page.request.get(api+'/replay/sessions/'+id)).json()).checkpoint.selected?.time).toBe(native-600+i*60);
   if(broker)await expect(inspector.getByRole('status').filter({hasText:'Bookmarked EURUSD'})).toContainText(utc);
   const checkpoint=await (await page.request.get(api+'/replay/sessions/'+id)).json();
   expect(checkpoint.checkpoint).toMatchObject({position:10,selected:{view:'primary',time:native-600+i*60}});
   const stored=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.workspace.evidence-bookmarks.v1')!));
   rows.push({i,text:await shown.innerText(),confirmation:await inspector.getByRole('status').filter({hasText:'Bookmarked EURUSD'}).innerText(),stored,checkpoint:checkpoint.checkpoint});
   if(broker)expect.soft(stored[0].utc_time).toBe(native-7200-600+i*60);
   await expect(slider).toHaveAttribute('aria-valuetext',utc);
 }
 const legacy=await page.evaluate(broker=>{
   const key='tradeforge.workspace.evidence-bookmarks.v1';
   const stored=JSON.parse(localStorage.getItem(key)!);
   if(broker){
     stored[0].utc_time=1796812140;
     delete stored[1].utc_time;
     stored.push({...stored[0],id:'unavailable-session',session_id:'f'.repeat(64),utc_time:1796812140});
     localStorage.setItem(key,JSON.stringify(stored));
   }
   return stored;
 },broker);
 await page.reload();
 const reopened=await openInspector(page,'Evidence');
 await reopened.getByText(broker?'Evidence bookmarks (3)':'Evidence bookmarks (2)',{exact:true}).click();
 await expect(reopened.locator('.evidence-bookmark-row').filter({hasText:'15:50'})).toBeVisible();
 await expect(reopened.locator('.evidence-bookmark-row').filter({hasText:'15:51'})).toBeVisible();
 const list=await reopened.locator('.evidence-bookmark-row').allTextContents();
 expect.soft(list.join(' ')).toContain('15:50');
 expect.soft(list.join(' ')).toContain('15:51');
 if(broker)await expect(reopened.locator('.evidence-bookmark-row').filter({hasText:'UTC unverified'})).toHaveCount(1);
 const migrated=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.workspace.evidence-bookmarks.v1')!));
 if(broker){
   expect(migrated.find((b:any)=>b.time===1796818800&&b.id!=='unavailable-session').utc_time).toBe(1796811600);
   expect(migrated.find((b:any)=>b.time===1796818860&&b.id!=='unavailable-session').utc_time).toBe(1796811660);
   expect(migrated.find((b:any)=>b.id==='unavailable-session').utc_time).toBeNull();
 }
 const reopenedRows=[];
 for(const i of [0,1]){
   const row=reopened.locator('.evidence-bookmark-row').filter({hasText:i===0?'15:50':'15:51'});
   await row.getByRole('button',{name:'Open',exact:true}).click();
   const selected=page.getByRole('region',{name:'Selected candle',exact:true});
   const instant=new Date((native-(broker?7200:0)-600+i*60)*1000).toISOString();
   await expect(selected.locator('time').first()).toHaveText(instant);
   await expect(page.getByRole('region',{name:'Historical replay'}).getByRole('slider')).toHaveValue('10');
   const bar=session.market.candles[i];
   for(const [j,k] of ['open','high','low','close'].entries())
     await expect(selected.getByLabel('Selected candle OHLC').locator('dd').nth(j)).toHaveText(bar[k].toFixed(5));
   reopenedRows.push(await selected.innerText());
 }
 let companion;
 if(broker){
   await reopened.getByLabel('Inspection pane').selectOption('comparison');
   await expect(reopened.getByRole('region',{name:'Selected candle'}).locator('time').first()).toHaveText('2026-12-09T10:30:00.000Z');
   await reopened.getByRole('button',{name:'Bookmark candle (E)'}).click();
   await expect(reopened.getByRole('status').filter({hasText:'Bookmarked GBPUSD'})).toBeVisible();
   companion=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.workspace.evidence-bookmarks.v1')!)[0]);
   expect(companion).toMatchObject({view:'comparison',time:1796819400,utc_time:1796812200,position:10});
   await page.reload();
   const final=await openInspector(page,'Evidence');
   await final.getByText('Evidence bookmarks (4)',{exact:true}).click();
   await final.locator('.evidence-bookmark-row').filter({hasText:'GBPUSD'}).getByRole('button',{name:'Open',exact:true}).click();
   await expect(final.getByRole('region',{name:'Selected candle'}).locator('time').first()).toHaveText('2026-12-09T10:30:00.000Z');
   await expect(page.getByRole('region',{name:'Historical replay'}).getByRole('slider')).toHaveValue('10');
 }
 console.log('BOOKMARK_SELECTION',JSON.stringify({source,session:id,rows,legacy,migrated,list,reopenedRows,companion}));

});
