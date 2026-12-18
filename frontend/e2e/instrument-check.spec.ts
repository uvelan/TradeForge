import {expect,test,type Page} from '@playwright/test';

async function cash(page:Page,day:string){
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  await page.goto('/');
  await page.getByRole('button',{name:'BSE',exact:true}).click();
  await page.locator('.market-desk').getByRole('button',{name:'Data and practice'}).click();
  const panel=page.locator('.instrument-check');
  await panel.getByText('Instrument and feed check',{exact:false}).first().click();
  await panel.getByLabel('Session date (IST)').fill(day);
  await panel.getByRole('button',{name:'Load day'}).click();
  return panel;
}

test('a simulated BSE price with unknown hours stays blocked after a local save',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  const writes:string[]=[];
  page.on('request',request=>{
    if(request.method()==='POST'&&request.url().includes('/markets/'))writes.push(new URL(request.url()).pathname);
  });
  const panel=await cash(page,'2024-02-12');
  await panel.getByLabel('Listing ISIN').fill('INE000A01001');
  await panel.getByLabel('Minimum price change').fill('0.05');
  await panel.getByRole('button',{name:'Save instrument version'}).click();
  await expect(panel.getByText('1 of 4 instruments')).toBeVisible();
  await expect(panel.getByText('Hours unknown')).toBeVisible();
  await panel.getByLabel('Example bid').fill('101.50');
  await panel.getByLabel('Example ask').fill('101.60');
  await panel.getByRole('button',{name:'Check example'}).click();
  await expect(panel.getByRole('status')).toContainText('Blocked');
  await expect(panel.getByRole('status')).toContainText('unknown calendar');
  await panel.getByRole('combobox',{name:'Connection',exact:true}).selectOption('GAP');
  await expect(panel.getByRole('status')).toHaveCount(0);
  await panel.getByRole('button',{name:'Check example'}).click();
  await expect(panel.getByRole('status')).toContainText('transport unavailable');
  expect(writes).toEqual(['register','eligibility','eligibility'].map(t=>'/research/api/markets/instruments/'+t));
  await panel.getByText('Version and session evidence').click();
  expect(await panel.evaluate(n=>n.scrollWidth<=n.clientWidth+1)).toBe(true);
  if(process.env.TRADEFORGE_PAGE_PREVIEWS)await panel.screenshot({path:test.info().outputPath('instrument-check.png')});
});

test('two editors cannot silently overwrite a newer daily instrument set',async({page,context})=>{
  const first=await cash(page,'2024-02-13');
  const other=await context.newPage();
  const second=await cash(other,'2024-02-13');
  for(const panel of [first,second]){
    await panel.getByLabel('Listing ISIN').fill('INE000A01001');
    await panel.getByLabel('Minimum price change').fill(panel===first?'0.05':'0.10');
  }
  const submit={name:'Save instrument version'};
  await first.getByRole('button',submit).click();
  await expect(first.getByText('1 of 4 instruments')).toBeVisible();
  await second.getByRole('button',submit).click();
  await expect(second.getByRole('alert')).toContainText('Registry changed');
  await second.getByRole('button',{name:'Reload day'}).click();
  await expect(second.getByLabel('Minimum price change')).toHaveValue('0.05');
  await expect(second.getByRole('button',submit)).toBeDisabled();
  await second.getByLabel(/Save a new version/).check();
  await expect(second.getByRole('button',submit)).toBeEnabled();
  await second.getByLabel('Minimum price change').fill('0.15');
  await expect(second.getByRole('button',submit)).toBeDisabled();
  await first.getByRole('button',{name:'Check example'}).click();
  await expect(first.getByRole('status')).toContainText('Blocked');
  await second.getByLabel(/Save a new version/).check();
  await second.getByRole('button',submit).click();
  await expect(second.getByRole('button',submit)).toBeDisabled();
  await first.getByLabel('Minimum price change').fill('0.20');
  await expect(first.getByRole('status')).toHaveCount(0);
  await first.getByLabel(/Save a new version/).check();
  await first.getByRole('button',submit).click();
  await expect(first.getByRole('alert')).toContainText('Registry changed');
  await expect(first.getByRole('status')).toHaveCount(0);
});

test('Forex declarations preserve a cash listing when added to the same day',async({page})=>{
  const panel=await cash(page,'2024-02-14');
  await panel.getByLabel('Listing ISIN').fill('INE000A01001');
  await panel.getByLabel('Minimum price change').fill('0.05');
  await panel.getByRole('button',{name:'Save instrument version'}).click();
  await expect(panel.getByText('1 of 4 instruments')).toBeVisible();
  await page.evaluate(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.terminal-tab','markets');
  });
  await page.getByRole('button',{name:'Forex',exact:true}).click();
  await page.locator('.market-desk').getByRole('button',{name:'Data and practice'}).click();
  const fx=page.locator('.instrument-check');
  await fx.locator('summary').first().click();
  await fx.getByLabel('Session date (UTC)').fill('2024-02-14');
  await fx.getByRole('button',{name:'Load day'}).click();
  await fx.getByLabel('Exact broker symbol').fill('EURUSD.a');
  await fx.getByLabel('Minimum price change').fill('0.00001');
  await fx.getByLabel('Units per lot').fill('100000');
  await fx.getByLabel('Quantity step').fill('1000');
  await fx.getByLabel(/Save a new version/).check();
  await fx.getByRole('button',{name:'Save instrument version'}).click();
  await expect(fx.getByText('2 of 4 instruments')).toBeVisible();
  await expect(fx.getByText(/MT5 · EURUSD.a/)).toBeVisible();
  await expect(fx.getByText(/UPSTOX · BSE_EQ/)).toBeVisible();
  if(process.env.TRADEFORGE_PAGE_PREVIEWS)await fx.screenshot({path:test.info().outputPath('mixed-registry.png')});
  await page.route('**/instruments/eligibility',async route=>{
    const response=await route.fetch();
    const data=await response.json();
    await route.fulfill({json:{...data,verified_observation:true}});
  });
  await fx.getByRole('button',{name:'Check example'}).click();
  await expect(fx.getByRole('alert')).toContainText('Could not verify');
  await expect(fx.getByRole('status')).toHaveCount(0);
});
