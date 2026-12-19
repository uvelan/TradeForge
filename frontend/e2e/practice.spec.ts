import {expect,test,type Page} from '@playwright/test';

async function enter(page:Page){
  await page.goto('/');
  if(page.viewportSize()!.width<600)await page.getByRole('button',{name:'Open navigation'}).click();
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.getByRole('button',{name:'Browse methods'}).click();
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  await dialog.getByRole('button',{name:'Chart practice',exact:true}).click();
  await expect(dialog.getByText('Guided demo · Synthetic')).toBeVisible();
  return dialog;
}

test('guided gap, sealed practice, answer history and exact rewind',async({page},info)=>{
  await page.setViewportSize({width:1280,height:1640});
  const panel=await enter(page);
  const next=panel.getByRole('button',{name:'Next step'});
  const previous=panel.getByRole('button',{name:'Previous step'});
  await next.click();
  await expect(panel.getByText('Wait for candle three')).toBeVisible();
  await next.click();
  await expect(panel.getByText(/Zone 1.10000/)).toBeVisible();
  await expect(panel.getByRole('img',{name:/GBPUSD/})).toBeVisible();
  await panel.screenshot({path:info.outputPath('gap.png')});
  await previous.click();
  await expect(panel.getByText(/Zone 1.10000/)).toHaveCount(0);
  await panel.getByRole('button',{name:'Try it',exact:true}).click();
  await panel.getByLabel('Practice case').selectOption('agent');
  await panel.getByLabel('Scenario').selectOption('A');
  await panel.getByRole('button',{name:'Show me'}).click();
  await panel.getByRole('button',{name:'Try it',exact:true}).click();
  await expect(panel.getByLabel('Scenario')).toHaveValue('B');
  await panel.getByLabel('Practice case').selectOption('agent');
  await panel.getByLabel('Scenario').selectOption('A');
  await next.click();await next.click();
  await expect(panel.getByText('Choose at the cutoff')).toBeVisible();
  await expect(next).toBeDisabled();
  await expect(panel.getByText(/Missed winner|Rule answer/)).toHaveCount(0);
  const submit=panel.getByRole('button',{name:'Save answer and reveal'});
  await expect(submit).toBeDisabled();
  await panel.getByRole('radio',{name:'Proposal A'}).check();
  await panel.getByLabel('Why this answer?').fill('Testing a net reward comparison.');
  await submit.click();
  await expect(panel.getByText('Review this decision',{exact:true})).toBeVisible();
  await expect(panel.getByText(/Review on 20/)).toBeVisible();
  await expect(panel.getByText('Missed winner',{exact:true})).toHaveCount(0);
  await next.click();await next.click();
  await expect(panel.getByText('Missed winner',{exact:true})).toBeVisible();
  await panel.getByRole('button',{name:'Restart lesson'}).click();
  await expect(panel.getByText('Freeze one event')).toBeVisible();
  await expect(panel.getByText(/Missed winner|Rule answer|Testing a net/)).toHaveCount(0);
  await page.reload();
  await page.getByRole('button',{name:'Browse methods'}).click();
  await panel.getByRole('button',{name:'Chart practice',exact:true}).click();
  await panel.getByRole('button',{name:'Practice history'}).click();
  await panel.locator('.ml-row:visible').first().click();
  await expect(panel.getByText('Testing a net reward comparison.')).toBeVisible();
});

test('investment and cash practice on mobile have no order controls',async({page},info)=>{
  await page.setViewportSize({width:390,height:844});
  const panel=await enter(page);
  const writes:string[]=[];
  page.on('request',r=>{if(r.method()!=='GET'&&r.url().includes('/markets/'))writes.push(r.url());});
  await panel.getByLabel('Practice case').selectOption('investment');
  const next=panel.getByRole('button',{name:'Next step'});
  await next.click();await next.click();await next.click();
  await panel.getByRole('button',{name:'Split-adjusted prices'}).click();
  await expect(panel.getByRole('button',{name:'Split-adjusted prices'})).toHaveAttribute('aria-pressed','true');
  await panel.screenshot({path:info.outputPath('investment.png')});
  expect(await panel.evaluate(e=>e.scrollWidth-e.clientWidth)).toBeLessThanOrEqual(1);
  await panel.getByLabel('Practice case').selectOption('india');
  await panel.getByLabel('Playback speed').selectOption('2');
  await panel.getByRole('button',{name:'Play',exact:true}).click();
  await expect(panel.getByText('Step 2 of 11')).toBeVisible();
  await panel.getByRole('button',{name:'Pause',exact:true}).click();
  await panel.getByRole('button',{name:'Follow live'}).click();
  await expect(panel.getByText(/No matching observation/)).toBeVisible();
  await panel.getByRole('button',{name:'Play guided demo'}).click();
  await expect(panel.getByLabel('Practice case')).toHaveValue('india');
  expect(writes).toEqual([]);
});

test('follow an existing paper source, rewind its receipt and reject a stale identity',async({page})=>{
  const identity='1'.repeat(64),receipt='2'.repeat(64);
  let removed=false;
  const calls:string[]=[];
  await page.route('**/markets/methods/practice/observe?*',async route=>{
    const url=new URL(route.request().url());
    const replay=url.searchParams.get('receipt')===receipt;
    calls.push(route.request().method());
    const time=replay?1704067200000:1704067260000;
    const projection={mode:'PAPER',view:replay?'REPLAY':'SNAPSHOT',order_authority:false,
      method:'indicator.fair_value_gap',symbol:'AUDUSD',at_ms:time,decision_ms:time,observed_ms:time,
      quality:replay?'Recorded example':'Current paper observation',decimals:5,levels:[],
      bars:[{at_ms:time,open:1.1,high:1.2,low:1.1,close:1.2}],
      conditions:[{label:'Feed at cutoff',state:'PASSED',detail:'Observed at candle close'}]};
    await route.fulfill({json:{mode:'PAPER',order_authority:false,selected:removed?null:identity,
      options:removed?[]:[{identity,venue:'FX',symbol:'AUDUSD'}],receipt:removed?null:receipt,
      projection:removed?null:projection}});
  });
  const panel=await enter(page);
  await panel.getByRole('button',{name:'Follow live'}).click();
  await expect(panel.getByText('Current paper observation')).toBeVisible();
  await panel.getByRole('button',{name:'Last recorded paper decision'}).click();
  await expect(panel.getByText('Recorded example',{exact:true})).toBeVisible();
  removed=true;
  await panel.getByRole('button',{name:'Return to current observation'}).click();
  await expect(panel.getByText(/No matching observation/)).toBeVisible();
  await expect(panel.getByText('Observed at candle close')).toHaveCount(0);
  expect(new Set(calls)).toEqual(new Set(['GET']));
});
