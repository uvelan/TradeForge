import {expect,test} from '@playwright/test';

test('a filing survives reopening in the other workspace and rewind excludes later evidence',async({page})=>{
  const writes:string[]=[];
  page.on('request',req=>{
    if(req.method()==='POST'&&req.url().includes('/markets/events/'))writes.push(new URL(req.url()).pathname);
  });
  await page.setViewportSize({width:390,height:844});
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  await page.goto('/');
  const suffix=String(Date.now()).slice(-9);
  const listing={kind:'LISTING',key:'first',venue:'NSE',symbol:'S'+suffix,isin:'INQ'+suffix,
    start:'2025-01-01',source:'https://example.org/listing',published:'2025-01-01T09:00:00+05:30'};
  const filing={kind:'FILING',key:'FY25',period:'2025-03-31',scope:'CONSOLIDATED',
    frequency:'ANNUAL',currency:'INR',unit:'PAISE',published:'2025-05-01T09:00:00+05:30',
    source:'https://example.org/filing',values:{revenue:120000}};
  const result=await page.evaluate(async records=>{
    const r=await fetch('/research/api/markets/company-history/import',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({
        permitted:true,issuer_id:records[0].symbol,records})});
    return await r.json();
  },[listing,filing]);
  expect(result.added).toBe(2);
  const button=page.getByRole('button',{name:'Open activity inbox'});
  const dialog=page.getByRole('dialog',{name:'Activity inbox'});
  await button.click();
  const row=dialog.getByRole('article').filter({hasText:listing.symbol});
  await expect(row).toContainText('inbox · delivered');
  await expect(dialog.getByRole('article').first()).toContainText('filing available');
  await row.locator('summary').click();
  const read=page.waitForResponse(r=>r.url().includes('/markets/events?after=')&&r.url().includes('through='));
  await row.getByRole('button',{name:'Replay through this event'}).click();
  const snapshot=await (await read).json();
  expect(snapshot.items.at(-1).key).toBe(result.ids[0]);
  expect(snapshot.items.every((r:{deliveries:unknown[]})=>!r.deliveries.length)).toBe(true);
  await expect(dialog.getByRole('article').first()).toContainText('listing updated');
  await expect(dialog.getByText('inbox · delivered')).toHaveCount(0);
  expect(await dialog.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
  await page.getByRole('button',{name:'Forex',exact:true}).click();
  await button.click();
  await expect(dialog.getByRole('article').first()).toContainText('filing available');
  await expect(row).toHaveCount(1);
  await dialog.getByRole('button',{name:'Delivery settings'}).click();
  await expect(dialog.getByLabel(/Desktop ·/)).not.toBeChecked();
  await expect(dialog.getByLabel(/Mobile ·/)).not.toBeChecked();
  await dialog.getByLabel('Stages').fill('CLOSED, FEED_GAP');
  await dialog.getByLabel('Symbols').fill('EURUSD, INFY');
  await dialog.getByRole('button',{name:'Save delivery preferences'}).click();
  await expect(dialog.getByRole('status')).toContainText('Preferences saved');
  await dialog.getByRole('button',{name:'Reload preferences'}).click();
  await expect(dialog.getByLabel('Stages')).toHaveValue('CLOSED, FEED_GAP');
  await dialog.getByLabel('Stages').fill('');
  await dialog.getByLabel('Symbols').fill('');
  await dialog.getByRole('button',{name:'Save delivery preferences'}).click();
  await expect(dialog.getByRole('status')).toContainText('Preferences saved');
  expect(writes).toEqual(Array(2).fill('/research/api/markets/events/preferences'));
});

test('a browser without permission leaves queued notifications for other tabs',async({page})=>{
  await page.addInitScript(()=>Object.defineProperty(window,'Notification',{value:{permission:'denied'}}));
  const posts:string[]=[];
  await page.route('**/research/api/markets/events/**',route=>{
    const req=route.request();
    if(req.method()==='POST'){posts.push(req.url());return route.abort();}
    if(req.url().endsWith('preferences'))return route.fulfill({json:{
      revision:2,desktop:true,mobile:false,stages:[],symbols:[],severities:[],binding:null}});
    return route.continue();
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Open activity inbox'}).click();
  await page.getByRole('button',{name:'Delivery settings'}).click();
  await expect(page.getByRole('dialog',{name:'Activity inbox'}).getByRole('alert')).toContainText('browser permission');
  expect(posts).toEqual([]);
});

test('older pages retain failures and explicit rewind hides current delivery status',async({page})=>{
  const items=Array.from({length:21},(_,i)=>({
    seq:i+1,key:String(i).padStart(64,'0'),stage:'FEED_GAP',at_ms:1770008490000+i,
    severity:'WARNING',mode:'OBSERVATION',venue:'NSE',symbol:'TEST',
    deliveries:[{channel:'DESKTOP',state:i===0?'FAILED':'DELIVERED',attempts:i===0?3:1}],
  }));
  await page.route('**/research/api/markets/events?*',route=>{
    const q=new URL(route.request().url()).searchParams;
    const after=q.has('recent')?1:Number(q.get('after'));
    const through=Number(q.get('through')??21);
    return route.fulfill({json:{latest:21,through,items:items.slice(after,Math.min(through,after+Number(q.get('limit'))))}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Open activity inbox'}).click();
  const inbox=page.getByRole('dialog',{name:'Activity inbox'});
  await expect(inbox.getByRole('article')).toHaveCount(20);
  await inbox.getByRole('button',{name:'Older'}).click();
  await expect(inbox.getByText('desktop · failed (3)')).toBeVisible();
  await inbox.getByText('Event evidence').click();
  await inbox.getByRole('button',{name:'Replay through this event'}).click();
  await expect(inbox.getByText('Replaying through #1')).toBeVisible();
  await expect(inbox.getByText('desktop · failed (3)')).toHaveCount(0);
  await inbox.getByRole('button',{name:'Follow latest'}).click();
  await expect(inbox.getByRole('article')).toHaveCount(20);
});
