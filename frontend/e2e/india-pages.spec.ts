import {expect,test,type Page} from '@playwright/test';

const button=(page:Page,name:string)=>page.getByRole('button',{name,exact:true});
test.beforeEach(async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  await page.goto('/');
  await expect(page.locator('.market-desk')).toBeVisible();
});

test('both exchanges expose all ten destinations and preserve editor settings into the lab',async({page},info)=>{
  await page.setViewportSize({width:1440,height:1000});
  const pages=['Overview','Market Terminal','Signal Explorer','Trade Planner','AI Review Center',
    'Strategy Lab','Strategy Builder','Learning Journal','Data Library','Settings'];
  for(const venue of ['NSE','BSE']){
    await button(page,venue).click();
    for(const name of pages){
      await button(page,name).click();
      await expect(page.getByRole('heading',{level:1,name,exact:true})).toBeVisible();
      if(venue==='NSE'&&process.env.TRADEFORGE_PAGE_PREVIEWS){
        await page.waitForLoadState('networkidle');
        await page.screenshot({path:info.outputPath(name+'.png'),animations:'disabled'});
      }
      if(name==='Strategy Builder'){
        await page.getByLabel(/Starting capital/).fill('123456');
        await button(page,'Test in Strategy Lab').click();
        await expect(page.getByLabel(/Starting capital/)).toHaveValue('123456');
      }
    }
  }
});

test('planner hands a saved draft to review and a journal record to its exchange',async({page},info)=>{
  await button(page,'Trade Planner').click();
  for(const [name,value] of [['Capital','100000'],['Entry','2000'],['Stop','1980'],['Target','2040']])
    await page.getByLabel(name+' (INR)').fill(value);
  await page.getByLabel('Setup and invalidation').fill('Test only. Invalidate at the stop.');
  await expect(page.getByText('50 shares',{exact:true})).toBeVisible();
  if(process.env.TRADEFORGE_PAGE_PREVIEWS)await page.screenshot({path:info.outputPath('plan.png')});
  await button(page,'Save plan to journal').click();
  await expect(page.getByText(/Open journal ·/)).toBeVisible();
  await button(page,'Review plan').click();
  await expect(page.getByText(/Test only/)).toBeVisible();
  await button(page,'Learning Journal').click();
  await expect(page.getByText(/Test only/)).toBeVisible();
  await button(page,'BSE').click();
  await button(page,'Trade Planner').click();
  await expect(page.getByLabel('Capital (INR)')).toHaveValue('');
  await button(page,'Learning Journal').click();
  // The shared browser archive can already contain a legitimate BSE decision for TCS.
  const filtered=page.waitForResponse(r=>r.url().includes('/daily/journal?venue=BSE&symbol=RELIANCE'));
  await page.getByLabel('Only RELIANCE').check();
  expect((await filtered).ok()).toBe(true);
  await expect(page.getByText('No BSE entries on this page.')).toBeVisible();
  await expect(page.getByText(/Test only\. Invalidate/)).toHaveCount(0);
});

test('Yahoo daily files run in both workspaces with separate quotes, results and costs',async({page},info)=>{
  const csv=['Date,Open,High,Low,Close,Adj Close,Volume',...Array.from({length:50},(_,i)=>{
    const date=new Date(Date.UTC(2024,0,i+1)).toISOString().slice(0,10);
    return [date,100+i,102+i,98+i,101+i,101+i,1000].join(',');
  })].join('\n');
  for(const ticker of ['RELIANCE.NS','EURUSD=X']){
    if(ticker==='EURUSD=X')await button(page,'Forex').click();
    await button(page,'Data Library').click();
    const panel=page.locator('.yf-panel');
    if(await panel.getAttribute('open')===null)await panel.locator('summary').click();
    await panel.getByLabel('Daily CSV for '+ticker).setInputFiles({name:ticker+'.csv',mimeType:'text/csv',buffer:Buffer.from(csv)});
    await button(page,'Import '+ticker+' history').click();
    await expect(panel.getByRole('status')).toContainText('50 daily bars');
    if(ticker==='RELIANCE.NS'){
      await button(page,'Overview').click();
      await expect(page.getByText('Yahoo Finance · 1D')).toBeVisible();
    }
    await button(page,'Strategy Lab').click();
    await button(page,'Run daily backtest').click();
    await expect(panel.getByText(/Net return/)).toBeVisible();
    if(process.env.TRADEFORGE_PAGE_PREVIEWS)await page.screenshot({path:info.outputPath(ticker+'.png')});
    await panel.getByLabel(/Cost per side/).fill('10');
    await expect(panel.getByText(/Net return/)).toHaveCount(0);
    if(ticker==='RELIANCE.NS'){
      await button(page,'BSE').click();
      await button(page,'Data Library').click();
      await expect(panel.getByText('RELIANCE.BO · 1D')).toBeVisible();
      await expect(panel.getByText(/50 bars/)).toHaveCount(0);
    }
  }
});

test('320px mobile navigation keeps content within the viewport',async({page},info)=>{
  await page.setViewportSize({width:320,height:720});
  if(process.env.TRADEFORGE_PAGE_PREVIEWS)await page.screenshot({path:info.outputPath('mobile.png'),animations:'disabled'});
  for(const name of ['Trade Planner','AI Review Center','Strategy Lab','Data Library','Settings']){
    await button(page,'Open navigation').click();
    await button(page,name).click();
    await expect(page.locator('h1')).toHaveText(name);
    expect(await page.locator('.main').evaluate(el=>el.scrollWidth-el.clientWidth),name).toBeLessThanOrEqual(1);
  }
});

test('review uses a real imported minute session and shows the candle close as cutoff',async({page})=>{
  await button(page,'Replay').click();
  await page.getByLabel('Session date').fill('2025-03-04');
  const csv=['time,open,high,low,close,volume',...Array.from({length:30},(_,i)=>
    '2025-03-04T09:'+String(i+15)+':00+05:30,100,102,99,101,1000')].join('\n');
  await page.getByLabel('Local M1 file').setInputFiles({name:'RELIANCE.csv',mimeType:'text/csv',buffer:Buffer.from(csv)});
  await button(page,'Import CSV for RELIANCE').click();
  await expect(page.getByText('Export M1 CSV')).toBeVisible();
  await button(page,'AI Review Center').click();
  await expect(page.getByText(/Decision cutoff · 09:16:00 IST/)).toBeVisible();
  await page.getByLabel('Plan, reasoning and invalidation').fill('Test only, stop below the prior low.');
  await button(page,'Check evidence').click();
  await expect(page.getByText(/Saved review · cutoff 2025-03-04T03:46/)).toBeVisible();
});
