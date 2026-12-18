import {expect,test} from '@playwright/test';

test('find a rule, revise a private note and reopen the original from the other market',async({page},info)=>{
  await page.goto('/');
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  const launch=page.getByRole('button',{name:'Browse methods'});
  await launch.click();
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  const query=dialog.getByLabel('Search methods');
  await query.fill('FVG');
  await dialog.getByLabel('Market scope').selectOption('FX');
  const fvg=dialog.getByRole('button').filter({hasText:'indicator.fair_value_gap'});
  await expect(fvg).toBeVisible();
  await dialog.screenshot({path:info.outputPath('library.png')});
  await fvg.click();
  await expect(dialog.getByText('Worked example · simulated')).toBeVisible();
  await dialog.getByLabel('My reasoning').fill('Check candle three before deciding.');
  await dialog.getByLabel('Mistake tags').fill('early confirmation, timing');
  await dialog.getByLabel('Review on').fill('2028-01-25');
  await dialog.getByRole('button',{name:'Save method note'}).click();
  await expect(dialog.getByText('My note · version 1')).toBeVisible();
  await dialog.getByRole('button',{name:'Open latest note editor'}).click();
  await dialog.getByLabel('My reasoning').fill('First wait for the candle to finish.');
  await dialog.getByRole('button',{name:'Save note revision'}).click();
  await expect(dialog.getByText('My note · version 2')).toBeVisible();
  await dialog.getByRole('button',{name:'Close methods'}).click();
  await page.getByRole('button',{name:'India',exact:true}).click();
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.reload();
  await launch.click();
  await dialog.getByRole('button',{name:'My notes',exact:true}).click();
  await dialog.getByRole('button').filter({hasText:'Check candle three before deciding.'}).click();
  await expect(dialog.getByText('My note · version 1')).toBeVisible();
  await expect(dialog.getByText('Review on 2028-01-25')).toBeVisible();
  await dialog.getByRole('button',{name:'Library',exact:true}).click();
  await query.fill('NO_BOOK');
  await dialog.getByLabel('Market scope').selectOption('India');
  await dialog.getByRole('button').filter({hasText:'outcome.markets.forward.no_book'}).click();
  await expect(dialog.getByText('What would change the result?')).toBeVisible();
  await page.setViewportSize({width:360,height:760});
  expect(await dialog.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await dialog.screenshot({path:info.outputPath('lesson-phone.png')});
});

test('open the exact indicator guide without losing a changed period',async({page})=>{
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','DEMO');
    localStorage.setItem('tradeforge.workspace.indicators-v1',JSON.stringify([{id:'ema',period:'12'}]));
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Exponential moving average settings'}).click();
  const settings=page.getByRole('dialog',{name:'Exponential moving average settings'});
  await settings.getByLabel('Period').fill('13');
  await settings.getByRole('button',{name:/Explain Exponential moving average/i}).click();
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  await dialog.getByText('Method, revision and source').click();
  await expect(dialog.getByText('indicator.ema',{exact:true})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(settings.getByLabel('Period')).toHaveValue('13');
});

test('explain and save the exact listing event and recover it after browser reload',async({page})=>{
  await page.goto('/');
  const suffix=String(Date.now()).slice(-9);
  const result=await page.evaluate(async suffix=>{
    const response=await fetch('/research/api/markets/company-history/import',{method:'POST',
      headers:{'Content-Type':'application/json'},body:JSON.stringify({issuer_id:'TEST-'+suffix,permitted:true,
        records:[{kind:'LISTING',key:'listing',venue:'NSE',symbol:'N'+suffix,isin:'INP'+suffix,
          start:'2025-01-01',source:'https://example.org/listing',published:'2025-01-01T09:00:00+05:30'}]})});
    return response.json();
  },suffix);
  expect(result.added).toBe(1);
  await page.getByRole('button',{name:'Open activity inbox'}).click();
  const event=page.getByRole('article').filter({hasText:'N'+suffix});
  await event.getByText('Event evidence').click();
  await event.getByRole('button',{name:'Explain this decision'}).click();
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  await expect(dialog.getByText(result.ids[0],{exact:true})).toBeVisible();
  await dialog.getByLabel('My reasoning').fill('Use dated identity '+suffix);
  await dialog.getByRole('button',{name:'Save method note'}).click();
  await expect(dialog.getByText('My note · version 1')).toBeVisible();
  await page.reload();
  await page.getByRole('button',{name:'Open activity inbox'}).click();
  await event.getByText('Event evidence').click();
  await event.getByRole('button',{name:'Explain this decision'}).click();
  await expect(dialog.getByLabel('My reasoning')).toHaveValue('Use dated identity '+suffix);
});
