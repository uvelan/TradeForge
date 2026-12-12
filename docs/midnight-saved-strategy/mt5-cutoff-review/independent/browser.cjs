// Real Chromium, local Vite and API. No response interception.
const [origin,frontend,out]=process.argv.slice(2);
const {chromium,expect}=require(require.resolve('@playwright/test',{paths:[frontend]}));
const fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
 const page=await browser.newPage({viewport:{width:1500,height:1000}});
 await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.page','signals'));
 await page.goto(origin);
 const answer={};
 const inspector=page.getByLabel('Evidence Inspector');
 const enter=async()=>{
   await page.locator('.signal-row').filter({hasText:'EURUSD / GBPUSD'}).first().click();
   await expect(inspector.getByText('Why it matched')).toBeVisible();
 };
 await enter();
 const picker=inspector.getByRole('combobox',{name:/Chart capture evidence/});
 if(await picker.count()){
   await picker.selectOption({index:1});
   await inspector.getByText('Chart capture details',{exact:true}).click();
   await expect(inspector.getByText(/Signal transition/i).first()).toBeVisible();
   answer.snapshot=await inspector.getByText(/Frozen chart cutoff/).last().locator('..').innerText();
   answer.snapshot_warning=await inspector.getByText(/unavailable in the frozen view/).count();
 }
 const replay=async()=>{
   await inspector.getByRole('button',{name:'Open recorded chart'}).click();
   const result=page.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
   await inspector.getByRole('button',{name:'Replay recorded evidence'}).click();
   const session=await (await result).json();
   if(!session.id)throw Error(JSON.stringify(session));
   return session;
 };
 let session=await replay();
 answer.session_id=session.id;
 answer.session_event=session.request.signal_reference;
 const rr=page.getByRole('region',{name:'Historical replay'});
 async function read(){
   const slider=rr.getByRole('slider');
   const idx=Number(await slider.inputValue());
   const bar=session.market.candles[idx];
   return {position:idx,native:bar.time,banner:await inspector.locator('p[role=status]').first().innerText(),
      output:await rr.locator('output').innerText(),bookmarks:await rr.getByLabel('Bookmarks').locator('option').allTextContents()};
 }
 await rr.getByRole('button',{name:'Next candle'}).click();answer.ordinary=await read();
 await rr.getByRole('button',{name:'Bookmark candle'}).click();
 await rr.getByLabel('Jump to event').selectOption({label:'Signal confirmation'});answer.confirmation=await read();
 await rr.getByRole('button',{name:'Save replay position'}).click();await expect(rr.getByText('Replay position saved')).toBeVisible();
 await page.reload();await enter();session=await replay();
 answer.reopened={id:session.id,event:session.request.signal_reference,...await read()};
 await rr.getByLabel('Bookmarks').selectOption({index:1});answer.bookmarked=await read();
 fs.writeFileSync(out,JSON.stringify(answer,null,2));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
