import {expect,test} from '@playwright/test';

test('daily research rejects failed downloads without discarding the CSV path',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  await page.route('**/daily/run',async route=>{
    expect(route.request().postDataJSON()).toMatchObject({venue:'NSE',symbol:'RELIANCE',history:{venue:'NSE',symbol:'RELIANCE'}});
    await route.fulfill({status:502,json:{detail:'No matching Yahoo data'}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Strategy Lab',exact:true}).click();
  await page.getByText('Download and backtest',{exact:true}).click();
  await expect(page.getByText('No matching Yahoo data')).toBeVisible();
  await expect(page.getByLabel('Daily CSV for RELIANCE.NS')).toBeVisible();
});

if(process.env.TRADEFORGE_LIVE_YAHOO==='1'){
  for(const [venue,symbol] of [['NSE','RELIANCE'],['BSE','TCS'],['FX','EURUSD']]){
    test('real yfinance history, archive, decision evidence and reload · '+venue,async({page},info)=>{
      test.setTimeout(100000);
      const errors:string[]=[];
      page.on('pageerror',error=>errors.push(error.message));
      await page.addInitScript(market=>localStorage.setItem('tradeforge.workspace.market',market),venue==='FX'?'forex':'india');
      await page.goto('/');
      const button=(name:string)=>page.getByRole('button',{name,exact:true});
      if(venue==='BSE'){
        await button('BSE').click();
        await page.locator('.mx-strip').getByText('TCS').click();
      }
      await button('Strategy Lab').click();
      const panel=page.locator('.dr-panel');
      await panel.getByLabel('History priority').selectOption('yahoo');
      await panel.getByLabel('History start').fill('2024-01-01');
      await panel.getByLabel('History through').fill('2025-12-31');
      await panel.getByLabel('Reserve from').fill('2025-01-01');
      await button('Download and backtest').click();
      await expect(panel.locator('.dr-results')).toBeVisible({timeout:50000});
      await expect(panel.getByText(/holdout /)).toBeVisible();
      await expect(panel.getByRole('img',{name:/candlestick/})).toBeVisible();
      await panel.locator('.dr-results').scrollIntoViewIfNeeded();
      await page.screenshot({path:info.outputPath(venue+'-run.png')});
      await button('Freeze signal at close').click();
      await panel.getByLabel('Daily reasoning').fill('Test record only. Need more evidence.');
      await button('Save decision revision').click();
      await button('Check saved decision').click();
      await expect(panel.getByText(/Daily decision · v1 · 2025-12-31/)).toBeVisible();
      const exact=await panel.getByText('Open exact revision').getAttribute('href');
      const linked=await page.context().newPage();
      await linked.goto(exact!);
      await expect(linked.getByLabel('Daily reasoning')).toHaveValue('Test record only. Need more evidence.');
      await linked.close();
      await page.reload();
      await expect(panel.getByLabel('Saved daily history').locator('option').first()).toContainText(symbol);
      await panel.getByLabel('Saved daily reports').selectOption({index:1});
      await expect(panel.locator('.dr-results')).toBeVisible();
      expect(errors).toEqual([]);
    });
  }
}
