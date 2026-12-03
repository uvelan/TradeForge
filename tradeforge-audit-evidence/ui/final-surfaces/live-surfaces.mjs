import {chromium} from '../../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
const dir=new URL('.',import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/,'');
const base='http://127.0.0.1:4295';
const b=await chromium.launch();
const c=await b.newContext({acceptDownloads:true,viewport:{width:1440,height:900}});
const p=await c.newPage();p.setDefaultTimeout(9000);
const result={browser:b.version(),runs:{},errors:[]};
const search=(n)=>p.getByLabel(n,{exact:true});
const btn=(n)=>p.getByRole('button',{name:n,exact:true});
const nav=n=>p.locator('.sidebar').getByRole('button',{name:n,exact:true}).click();
const tab=(name)=>p.getByRole('tab',{name,exact:true}).click();
const shot=id=>p.screenshot({path:dir+id+'.png'});
async function test(id,fn){try{result.runs[id]=await fn();}catch(e){result.errors.push([id,String(e)]);}}
function csv(s){
 return s.trim().split(/\r?\n/).map(line=>[...line.matchAll(/(?:^|,)(?:"((?:""|[^"])*)"|([^,]*))/g)].map(m=>m[1]===undefined?m[2]:m[1].replaceAll('""','"')));
}
async function download(label,artifact){
 const [d]=await Promise.all([p.waitForEvent('download'),btn(label).click()]);
 await d.saveAs(dir+artifact+'.csv'); return {filename:d.suggestedFilename(),rows:csv(await fs.readFile(dir+artifact+'.csv','utf8'))};
}
await p.goto(base,{waitUntil:'domcontentloaded',timeout:25000});
await test('documentation',async()=>{
 const runs=[];
 for(const [width,height] of [[1440,900],[1366,768]]){
  await p.setViewportSize({width,height});await nav('Settings');
  const link=p.getByRole('link',{name:'Open API documentation'});
  const href=await link.getAttribute('href');await link.scrollIntoViewIfNeeded();await shot('docs-link-'+width);
  const docs=await c.newPage();let http, title='',openapi=false,error='';
  try{const r=await docs.goto(href,{timeout:5000,waitUntil:'domcontentloaded'});http=r?.status();title=await docs.title();openapi=(await docs.content()).includes('/research/openapi.json');}catch(e){error=String(e);}
  await docs.close();
  const same=await p.request.get(base.replace(':4295',':8295')+'/research/docs'); 
  runs.push({width,height,href,http,title,openapi,error,isolatedBackendStatus:same.status()});
 }
 return runs;
});
await test('watchlist-csv',async()=>{
 const shots=[];
 for(const [width,height] of [[1440,900],[1366,768]]){
  await p.setViewportSize({width,height});await nav('Market Terminal');await tab('Watchlist & Order Book');
  await btn('All pairs').click(); await search('Filter instruments').fill(''); await btn('CSV').waitFor();await p.waitForFunction(()=>document.querySelectorAll('table[aria-label="Institutional watchlist"] tbody tr td strong').length>0);
  const status=p.getByText(/^MT5 quotes(?: stale| unavailable)?$/).first();const quoteStatus=await status.innerText();
  const table=p.getByRole('table',{name:'Institutional watchlist'});
  await search('Sort watchlist').selectOption('symbol');
  const expected=()=>table.locator('tbody tr td strong').allTextContents();
  const all=await expected();
  const complete=await download('CSV','watchlist-all-'+width);
  assert.deepEqual(complete.rows.slice(1).map(r=>r[0]),all);
  await btn('Metals').click();
  const metals=await expected();const filtered=await download('CSV','watchlist-metals-'+width);
  assert.deepEqual(filtered.rows.slice(1).map(r=>r[0]),metals);
  assert.ok(all.length>metals.length&&metals.length>0);
  const matching=await table.locator('tbody tr').evaluateAll(rows=>rows.map(r=>[r.querySelector('strong')?.textContent,...[2,3,4].map(i=>r.cells[i]?.textContent),r.querySelector('time')?.dateTime]));
  const confirmed=filtered.rows.slice(1).map(row=>{
   const ui=matching.find(r=>r[0]===row[0]);
   return {id:row[0],bid:row[2],ask:row[3],spread:row[4],time:row[6],matches:ui?.[1]==='—' ? !row[2] : Number(ui[1])===Number(row[2])&&Number(ui[2])===Number(row[3])&&Number(ui[3])===Number(row[4])&&ui[4]===row[6]};
  });assert.ok(confirmed.every(x=>x.matches));
  await shot('watchlist-metals-'+width);
  await search('Filter instruments').fill('zz_not_an_instrument');
  assert.equal(await btn('CSV').isDisabled(),true);
  shots.push({width,height,quoteStatus,all,metals,confirmed,allQuotes:complete.rows.slice(1).filter(r=>r[2]&&r[3]).length});
 }
 return shots;
});
await test('mt5-symbol-search',async()=>{
 const runs=[];
 for(const [width,height] of [[1440,900],[1366,768]]){
  await p.setViewportSize({width,height});await nav('Market Terminal');await tab('Terminal (Chart & Orders)');
  await search('Market data source').selectOption('MT5');
  const query=search('Search broker symbols');
  await query.fill('GBP');
  await p.waitForFunction(()=>[...document.querySelectorAll('select[aria-label="Broker instrument"] option')].some(o=>o.value.toUpperCase().includes('GBP')));
  const values=await search('Broker instrument').locator('option').evaluateAll(o=>o.map(x=>x.value));
  assert.ok(values.some(v=>v.toUpperCase().startsWith('GBP')));
  await shot('broker-symbol-gbp-'+width);
  await query.fill('ZZ_NOT_AN_MT5_INSTRUMENT');
  await p.getByText('No matching instruments',{exact:true}).waitFor();
  const invalid=await search('Broker instrument').locator('option').evaluateAll(o=>o.map(x=>x.value));
  assert.equal(invalid.length,1);
  runs.push({width,height,values,invalid});
 }
 return runs;
});
const root=base+'/research/api';
async function apiSeed(name,symbol,session,outcome){
 const plan={symbol,direction:'BUY',strategy:name,session,timeframe:'M5',context:'Audit test context',observation:'Audit test observation',evidence:'Audit test evidence',hypothesis:'Audit test hypothesis',setup:'Audit test setup',trigger:'Audit test trigger',invalidation:'Audit test invalidation',management:'Audit manual review only',entry:'1.1000',stop:'1.0950',target:'1.1100',equity_usd:'10000',risk_percent:'0.5',pip_value_per_lot_usd:'10'};
 const created=await p.request.post(root+'/trades',{data:plan});assert.equal(created.status(),201,await created.text());const {id}=await created.json();
 if(outcome){const closed=await p.request.post(root+'/trades/'+id+'/close',{data:{pnl_usd:outcome.pnl,result_r:outcome.r,notes:'audit fixture'}});assert.ok(closed.ok(),await closed.text());}
 return {id,name,symbol,session,outcome};
}
await test('trade-csv',async()=>{
 const token='Audit '+process.pid+' '; const seeds=[await apiSeed(token+' "quoted", win','EURUSD','LONDON',{pnl:'100',r:'2'}),await apiSeed(token+'loss','GBPUSD','NEW_YORK',{pnl:'-50',r:'-1'}),await apiSeed(token+'planned','EURUSD','LONDON',null)];
 const runs=[];
 for(const [width,height] of [[1440,900],[1366,768]]){
  await p.setViewportSize({width,height});await nav('Market Terminal');await tab('Trade Journal & Analytics');
  const table=p.getByRole('table',{name:'Trade decision logs'}); await search('Search decision logs').fill(token); await p.locator('select').filter({has:p.locator('option[value=WINS]')}).selectOption('ALL');
  await table.locator('tbody tr').first().waitFor();
  const names=await table.locator('tbody tr').evaluateAll(rows=>rows.map(r=>r.cells[4]?.textContent));
  const all=await download('Export CSV','journal-all-'+width);
  assert.deepEqual(all.rows.slice(1).map(r=>r[6]),names);
  assert.deepEqual(new Set(all.rows.slice(1).map(row=>row[0])),new Set(seeds.map(x=>x.id)));
  const outcomes=p.locator('select').filter({has:p.locator('option[value=WINS]')});
  await outcomes.selectOption('WINS');
  const win=await download('Export CSV','journal-win-'+width);
  assert.equal(win.rows.length,2);
  assert.deepEqual([win.rows[1][0],win.rows[1][6],win.rows[1][8],win.rows[1][9]],[seeds[0].id,seeds[0].name,'100','2']);
  const lossFilter=p.locator('select').filter({has:p.locator('option[value=LOSSES]')});
  await lossFilter.selectOption('LOSSES');
  const loss=await download('Export CSV','journal-loss-'+width);
  assert.equal(loss.rows.length,2);assert.equal(loss.rows[1][0],seeds[1].id);
  await shot('journal-loss-'+width);
  await search('Search decision logs').fill('nonexistent-audit-result');assert.equal(await btn('Export CSV').isDisabled(),true);
  runs.push({width,height,allIds:all.rows.slice(1).map(r=>r[0]),winId:win.rows[1][0],lossId:loss.rows[1][0],names});
 }
 return {seeds,runs};
});
await c.close();await b.close();await fs.writeFile(dir+'live-surfaces.json',JSON.stringify(result,null,2));
console.log(JSON.stringify(result,null,2));