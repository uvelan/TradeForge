import {chromium} from '../../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
const out=new URL('.',import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/,'');
const b=await chromium.launch();
const p=await b.newPage({viewport:{width:1440,height:900}});
p.setDefaultTimeout(8000);
const result={responses:[]};
try{
 await p.goto('http://127.0.0.1:4295/',{waitUntil:'domcontentloaded',timeout:25000});
 await p.locator('.sidebar').getByRole('button',{name:'Market Terminal',exact:true}).click();
 let phase='initial';
 p.on('response',async r=>{
  const u=new URL(r.url());
  if(!u.pathname.endsWith('/market/candles')||!u.searchParams.get('source')?.endsWith('_SAVED')) return;
  result.responses.push({phase,symbol:u.searchParams.get('symbol'),source:u.searchParams.get('source'),frame:u.searchParams.get('timeframe'),http:r.status()});
 });
 const source=p.getByLabel('Market data source',{exact:true});
 await source.selectOption('DUKASCOPY_SAVED');
 await p.locator('.primary-chart canvas').first().waitFor();
 phase='unavailable';
 await source.selectOption('MT5_SAVED');
 await p.locator('.primary-chart canvas').first().waitFor({state:'hidden'});
 phase='restored';
 const main=p.waitForResponse(r=>{const u=new URL(r.url());return u.pathname.endsWith('/market/candles')&&u.searchParams.get('symbol')==='EURUSD'&&u.searchParams.get('source')==='DUKASCOPY_SAVED';});
 await source.selectOption('DUKASCOPY_SAVED');
 const selected=await main;assert.equal(selected.status(),200);
 let data=await selected.json();assert.equal(data.candles.length,12);
 await p.locator('.primary-chart canvas').first().waitFor();
 await p.screenshot({path:out+'source-switch-restored.png'});
 result.primaryRestored={http:selected.status(),feed:data.feed_id,count:data.candles.length,visible:true};
}catch(e){result.error=String(e);}
await b.close();await fs.writeFile(out+'source-switch.json',JSON.stringify(result,null,2));console.log(result);