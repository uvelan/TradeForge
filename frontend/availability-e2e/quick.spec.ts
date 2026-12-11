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
for(const attach of [false,true])test('quick delayed decisions attach='+attach,async({page})=>{
 const api='/research/api';
 await page.request.post(api+'/test/saved-mt5-fixture?delayed=true');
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
 let snapshot;
 if(attach){
  const saving=page.waitForResponse(r=>r.url().endsWith('/chart-snapshots')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'Save chart evidence',exact:true}).click();
  const r=await saving;
  snapshot={request:r.request().postDataJSON(),http:r.status(),response:await r.json()};
  console.log('QUICK_SNAPSHOT',JSON.stringify(snapshot));
  expect(r.status()).toBe(201);
  expect(snapshot.request).toMatchObject({cutoff:1796812260,chart_cutoff_native:1796819460});
  snapshot.readback=await (await page.request.get(api+'/chart-snapshots/'+snapshot.response.id)).json();
 }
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
 console.log('QUICK_DECISION',JSON.stringify({attach,session,states,output,decision,bookmark,snapshot,draft,payload,reopened,manifest:zip}));
 for(const value of [draft.knowledge_cutoff_utc,payload.knowledge_cutoff_utc,reopened.versions[0].plan.knowledge_cutoff_utc,zip.knowledge_cutoff_utc])
  expect(Date.parse(value)).toBe(1796812260000);
});
