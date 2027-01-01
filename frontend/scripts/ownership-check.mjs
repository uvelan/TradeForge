import {build} from 'vite';
import {chromium} from 'playwright';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';

const original=JSON.parse(readFileSync(process.argv[2],'utf8'));
const built=await build({configFile:false,define:{'process.env.NODE_ENV':'"production"'},logLevel:'error',build:{write:false,
  lib:{entry:'review-fixtures/ownership.tsx',name:'OwnershipCheck',formats:['iife']}}});
const output=[built].flat().flatMap(x=>x.output);
const browser=await chromium.launch();
try {
  for (const width of [1280,390]) {
    const page=await browser.newPage({viewport:{width,height:940}});
    const data=structuredClone(original);
    const errors=[];
    page.on('pageerror', e=>errors.push(e.message));
    const c=data.case;
    await page.clock.install({time:new Date(0)});
    await page.clock.pauseAt(new Date(2000));
    await page.clock.setFixedTime(new Date(c.snapshot.scope.cutoff_ms));
    const decisions=[];
    await page.route('**/*',async route=>{
      const req=route.request(),url=new URL(req.url());
      if(url.origin==='https://fixture.invalid') {
        if(url.pathname==='/')return route.fulfill({contentType:'text/html',body:'<!doctype html><meta charset="utf-8"><title>Review</title><body style="margin:0;background:#080f18"><main id="root"></main>'});
        if(url.pathname==='/v2/ownership/cases' && req.method()==='GET')return route.fulfill({json:[data]});
        if(url.pathname==='/v2/ownership/reviews' && req.method()==='POST'){
          const q=req.postDataJSON();
          assert.equal(q.vector,data.vector);
          assert.equal(q.review_version,c.review_version);
          assert.deepEqual(q.scope,c.snapshot.scope);
          decisions.push(q.decision);
          c.review_version++;
          data.history.push({decision:q.decision,recorded_ms:c.snapshot.scope.cutoff_ms});
          return route.fulfill({json:{decision:q.decision,key:q.key,review_version:c.review_version}});
        }
      }
      errors.push(url.pathname);
      return route.abort();
    });
    await page.goto('https://fixture.invalid/');
    await page.addStyleTag({content:output.find(x=>x.fileName.endsWith('.css')).source});
    await page.addScriptTag({content:output.find(x=>x.type==='chunk').code});
    page.setDefaultTimeout(4000);
    await page.getByText(data.thesis.summary).waitFor().catch(async e=>{console.error(errors,await page.locator('body').innerText());throw e});
    await page.locator('summary').first().click();
    await page.getByText(data.case.claims[0].citation,{exact:false}).first().waitFor();
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
    if(process.argv[3])await page.screenshot({path:process.argv[3]+'/ownership-'+width+'.png',fullPage:true});
    for(const name of ['Defer','Reject','Accept']){
      await page.getByRole('button',{name,exact:true}).click();
      await page.getByText('Review saved · '+name.toLowerCase()).waitFor();
      await page.getByRole('article').getByText(name.toLowerCase()+' ·',{exact:false}).first().waitFor();
    }
    assert.deepEqual(decisions,['defer','reject','accept']);
    await page.evaluate(()=>dispatchEvent(new Event('withdraw')));
    await page.getByText('Access changed.',{exact:false}).waitFor();
    assert.equal(await page.getByRole('article').count(),0);
    assert.equal(await page.getByRole('button',{name:'Accept'}).count(),0);
    assert.deepEqual(errors,[]);
    await page.close();
    console.log('Ownership review passed at',width);
  }
} finally {await browser.close()}
