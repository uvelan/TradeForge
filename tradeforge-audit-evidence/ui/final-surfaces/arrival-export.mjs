import {chromium} from '../../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const out=new URL('.',import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/,'');
const base='http://127.0.0.1:4295',api=base+'/research/api';
const b=await chromium.launch();
const c=await b.newContext({viewport:{width:1440,height:900},acceptDownloads:true});
const p=await c.newPage();p.setDefaultTimeout(15000);
const log={browser:b.version(),input:{},checks:[],errors:[]};
try{
 const bytes=await fs.readFile(new URL('../../../storage/t06-input/13h_ticks.bi5',import.meta.url));
 const checksum=createHash('sha256').update(bytes).digest('hex');
 assert.equal(checksum,'2f47bcb14e0a2c4dcd6d65eb819b85f1b5168b656d1f5f67c3dcd2240569f014');
 const raw=await p.request.post(api+'/market/import/bi5?symbol=EURUSD&day=2025-11-13&hour=13',{multipart:{file:{name:'13h_ticks.bi5',mimeType:'application/octet-stream',buffer:bytes}}});
 assert.ok(raw.ok(),await raw.text());
 const receipt=await raw.json();const pin=receipt.candle_datasets.find(x=>x.timeframe==='M5'&&x.price_basis==='BID');assert.ok(pin);
 log.input={pin,checksum};
 await p.goto(base,{waitUntil:'domcontentloaded',timeout:25000});
 const btn=n=>p.getByRole('button',{name:n,exact:true});
 await p.locator('.sidebar').getByRole('button',{name:'Data Library',exact:true}).click();
 const select=p.locator('select').filter({has:p.locator('option[value=HISTORICAL_SIMULATION]')});
 const primary=p.locator('label').filter({hasText:'Primary frozen evidence'}).first().locator('select');
 for(const [width,height] of [[1440,900],[1366,768]]){
  await p.setViewportSize({width,height});
  await select.selectOption('HISTORICAL_SIMULATION');
  await primary.selectOption(pin.id);
  const readiness=p.waitForResponse(r=>r.url().endsWith('/market/arrival/readiness')&&r.request().method()==='POST');
  const evaluation=p.waitForResponse(r=>r.url().endsWith('/indicators/evaluate')&&r.request().method()==='POST');
  await btn('Evaluate frozen evidence').click();
  const assessmentResponse=await readiness;assert.ok(assessmentResponse.ok(),await assessmentResponse.text());
  const analysisResponse=await evaluation;assert.ok(analysisResponse.ok(),await analysisResponse.text());
  const analysis=await analysisResponse.json();const assessment=await assessmentResponse.json();
  const summary=p.getByText('Analytical evidence · HISTORICAL_SIMULATION',{exact:true});
  await summary.click();
  const [download]=await Promise.all([p.waitForEvent('download'),btn('Download evidence JSON').click()]);
  const file=out+'frozen-evidence-'+width+'.json';await download.saveAs(file);
  const actual=JSON.parse(await fs.readFile(file,'utf8'));
  assert.deepEqual(actual,{availability_mode:'HISTORICAL_SIMULATION',assessment,analysis});
  await summary.scrollIntoViewIfNeeded();await p.screenshot({path:out+'frozen-evidence-'+width+'.png'});
  log.checks.push({width,height,filename:download.suggestedFilename(),ready:assessment.primary.status,payload:analysisResponse.request().postDataJSON(),exactExportMatch:true});
  await select.selectOption('LEGACY_RESEARCH');assert.equal(await btn('Download evidence JSON').isVisible(),false);
 }
}catch(e){log.errors.push(String(e));}
await c.close();await b.close();await fs.writeFile(out+'arrival-export.json',JSON.stringify(log,null,2));console.log(JSON.stringify(log,null,2));