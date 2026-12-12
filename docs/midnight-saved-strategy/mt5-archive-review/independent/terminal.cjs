// Independent Chromium journey using loopback Vite/API, real chart canvas and public endpoints.
const [origin,frontend,uid,out]=process.argv.slice(2);
const {chromium,expect}=require(require.resolve('@playwright/test',{paths:[frontend]}));
const fs=require('node:fs'),crypto=require('node:crypto');
const hash=b=>crypto.createHash('sha256').update(b).digest('hex');
(async()=>{
 const browser=await chromium.launch({headless:true});
 try {
 const record=[];
 for(const attach of [false,true]){
 const page=await browser.newPage({viewport:{width:1720,height:1100}});
 const url=p=>origin+'/research/api/'+p;
 page.setDefaultTimeout(9000);
 try{
 await page.addInitScript(()=>{for(const [key,val] of Object.entries({timeframe:'M1',source:'MT5_SAVED','chart-comparison':'none'}))localStorage.setItem('tradeforge.workspace.'+key,val)});
 await page.goto(origin);
 const b=(name)=>page.getByRole('button',{name,exact:true});
 await b('Market Terminal').click();
 const created=page.waitForResponse(r=>r.url().endsWith('/api/replay/sessions')&&r.request().method()==='POST');
 await b('Bar replay').click();
 const sid=(await(await created).json()).id;
 const rr=page.getByRole('region',{name:'Historical replay'});
 await expect(rr).toBeVisible();
 const slider=rr.getByRole('slider');await slider.focus();await slider.press('End');await expect(slider).toHaveValue('9');
 const session=await (await page.request.get(url('replay/sessions/'+sid))).json();
 if(session.id!==sid||session.market.candles[9].time!==1796819340)throw Error('wrong original session');
 const bookmark=rr.getByRole('button',{name:'Bookmark candle',exact:true});if(await bookmark.isEnabled())await bookmark.click();
 await rr.getByRole('button',{name:'Save replay position'}).click();
 await expect(rr.getByText('Replay position saved')).toBeVisible();
 const checkpoint=await(await page.request.get(url('replay/sessions/'+sid))).json();
 const v={attached:attach,session_id:checkpoint.id,session_reference:checkpoint.request.signal_reference,
     last_candle:checkpoint.market.candles[9],checkpoint:checkpoint.checkpoint,slider:await slider.inputValue(),
     replay_output:await rr.locator('output').innerText(),bookmark_labels:await rr.getByLabel('Bookmarks').locator('option').allTextContents()};
 await b('Inspect evidence').click();
 const inspector=page.getByRole('dialog',{name:'Evidence settings'});
 await expect(inspector).toBeVisible();
 const readout=inspector.locator('.cutoff-readout');
 v.inspector_cutoff=await readout.innerText();v.inspector_datetime=await readout.locator('time').getAttribute('datetime');
 await b('Close Evidence settings').click();
 if(attach){
    const posted=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/chart-snapshots'));
    await b('Save chart evidence').click();
    const res=await posted, payload=res.request().postDataJSON(),saved=await res.json();if(!res.ok())throw Error(JSON.stringify(saved));
    const {png,...fields}=payload;v.chart_submission=fields;
    v.reopened_snapshot=await(await page.request.get(url('chart-snapshots/'+saved.id))).json();
    v.chart_png_sha256=hash(await(await page.request.get(url('chart-snapshots/'+saved.id+'/image'))).body());
    if(hash(Buffer.from(png.replace(/^data:image\/png;base64,/,''),'base64'))!==v.chart_png_sha256)throw Error('reopened PNG differs from canvas');
 }
 const planButton=b('Create trade plan');
 if(!await planButton.isVisible())await b('Record decision').click();
 await planButton.click();
 const drawer=page.getByRole('dialog',{name:'Trade plan builder'});
 await expect(drawer).toBeVisible();
 await drawer.getByLabel('Entry',{exact:true}).fill('1.12000');await drawer.getByLabel('Stop',{exact:true}).fill('1.11900');await drawer.getByLabel('Target',{exact:true}).fill('1.12200');
 for(const key of ['Context','Observation','Evidence','Hypothesis','Setup','Trigger','Invalidation'])await drawer.getByRole('textbox',{name:new RegExp(key+'$')}).fill('Independent replay review '+key);
 v.draft_cutoff=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.planner.draft.v1')).knowledge_cutoff_utc);
 const display=drawer.locator('p').filter({hasText:/^Decision cutoff ·/}).locator('time');v.displayed_draft_cutoff=await display.count()?await display.first().innerText():null;
 const savedPlan=page.waitForResponse(r=>r.url().endsWith('/api/trades')&&r.request().method()==='POST');
 await b('Save plan').click();
 const res=await savedPlan;
 v.submission=res.request().postDataJSON();v.http=res.status();v.response=await res.json();if(!res.ok())throw Error(JSON.stringify(v.response));
 const trade=await(await page.request.get(url('trades/'+v.response.id))).json();
 v.persisted_version=trade.versions[0];
 const exp=await page.request.post(url('ai/exports/'+trade.id));v.export_http=exp.status();v.export_response=await exp.json();record.push(v);
 } catch(err){console.error('BODY', (await page.locator('body').innerText()).slice(-5500));throw err;}
 finally{await page.close()}
 }
 const blind=await browser.newPage();
 const path='/research/api/learning/reviews/'+uid+'/1';
 const result=blind.waitForResponse(r=>r.url().endsWith(path));
 await blind.goto(origin+'/?practice&trade='+uid+'&v=1');
 const res=await result,body=await res.json();
 if(!res.ok())await expect(blind.getByText(body.detail,{exact:true})).toBeVisible();
 else await expect(blind.getByText('Chart at decision',{exact:true})).toBeVisible();
 const review={http:res.status(),visible:await blind.locator('main').innerText(),assessment_buttons:await blind.getByRole('button',{name:'Save assessment'}).count()};
 await blind.close();
 fs.writeFileSync(out,JSON.stringify({journeys:record,review},null,2));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
