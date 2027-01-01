import {build} from 'vite';
import {chromium} from 'playwright';
import assert from 'node:assert/strict';
const browser=await chromium.launch();
try{
for (const [market,symbol] of [['india','SAMPLE'],['forex','EURUSD']]) {
 if(process.argv[3] && process.argv[3]!==market)continue;
 const built=await build({configFile:false,define:{'process.env.NODE_ENV':'"production"'},logLevel:'error',build:{write:false,
   lib:{entry:'review-fixtures/'+market+'.tsx',name:'ReviewDemo',formats:['iife']}}});
 const output=[built].flat().flatMap(x=>x.output);
 for (const width of [1280,390]) {
  const page=await browser.newPage({viewport:{width,height:920}});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',r=>{errors.push('Network access');return r.abort()});
  await page.setContent('<!doctype html><body style="margin:0;background:#080f18"><main id="root"></main>');
  await page.addStyleTag({content:output.find(x=>x.fileName.endsWith('.css')).source});
  await page.addScriptTag({content:output.find(x=>x.type==='chunk').code});
  page.setDefaultTimeout(3000);
  await page.getByText(symbol,{exact:false}).first().waitFor();
  await page.getByText('Original rationale').waitFor();
  await page.getByText('What changed').click();
  await page.getByText('Latest review').click();
  await page.getByText('Updated rationale').waitFor();
  await page.getByText('Investigate this decision').click();
  await page.getByText('source-1').waitFor();
  await page.evaluate(()=>window.dispatchEvent(new Event('release-old')));
  assert.equal(await page.getByText('Stale response').count(),0);
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  if(process.argv[2])await page.screenshot({path:process.argv[2]+'/'+market+'-'+width+'.png',fullPage:true});
  await page.evaluate(()=>window.dispatchEvent(new Event('offline')));
  await page.getByText('Evidence unavailable.',{exact:false}).waitFor();
  assert.equal(await page.getByText('Updated rationale').count(),0);
  await page.getByRole('button',{name:'Refresh'}).click();
  await page.getByText('Updated rationale').waitFor();
  assert.deepEqual(errors,[]);
  await page.close();
  console.log(market,width,'offline review passed');
 }
}
}finally{await browser.close()}
