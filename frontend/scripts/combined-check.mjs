import {build} from 'vite';
import {chromium} from 'playwright';
import assert from 'node:assert/strict';
const browser=await chromium.launch();
try{
for (const [market,symbol] of [['combined','EXAMPLE']]) {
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
  const india=page.getByRole('region',{name:'INDIA'});
  const fx=page.getByRole('region',{name:'FX',exact:true});
  await fx.getByText('EURUSD').waitFor();
  for (const [m,down,up,title] of [['FX',fx,india,'EXAMPLE'],['INDIA',india,fx,'EURUSD']]){
    await page.evaluate(m=>dispatchEvent(new Event('drop-'+m)),m);
    await down.getByText('Unavailable',{exact:false}).waitFor();
    const link=up.getByRole('link',{name:title});
    assert.equal(await down.getByRole('link').count(),0);
    assert((await link.getAttribute('href')).startsWith(m==='FX'?'/india/review?':'/forex/review?'));
    assert.match(await down.innerText(),/Last seen .*Z/);
    await down.getByRole('button').click();
    await down.getByRole('link').waitFor();
  }
  await page.evaluate(()=>dispatchEvent(new Event('replace')));
  await fx.getByText('Checking · Last seen unknown').waitFor({timeout:1600});
  assert.equal(await fx.getByRole('link').count(),0);
  assert.equal(await india.getByRole('link').count(),1);
  await page.evaluate(async()=>{dispatchEvent(new Event('return-reader'));await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))});
  assert.equal(await fx.getByRole('link').count(),0);
  assert.match(await fx.innerText(),/Last seen unknown/);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log(market,width,'offline review passed');
 }
}
}finally{await browser.close()}
