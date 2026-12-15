import {expect, test} from '@playwright/test';

test('switch workspaces, restore Forex and keep venue history separate',async ({page})=>{
  const reads:string[]=[];
  await page.route('**/markets/captures?*',async route=>{
    const url=new URL(route.request().url());
    reads.push(url.searchParams.get('venue')??'');
    await route.fulfill({json:[]});
  });
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.terminal-tab','markets');
    localStorage.setItem('tf.archive.job.NSE','a'.repeat(64));
    localStorage.setItem('tf.archive.job.FX','b'.repeat(64));
  });
  await page.goto('/');
  const button=(name:string)=>page.getByRole('button',{name,exact:true});
  const desk=page.locator('.market-desk');
  await expect(button('Forex')).toHaveAttribute('aria-pressed','true');
  await expect(desk.getByLabel(/Watchlist/)).toHaveValue('EURUSD, GBPUSD');
  await expect(button('Portfolio')).toHaveCount(0);
  await button('India').press('Enter');
  await expect(page.locator('.sidebar')).toHaveCount(0);
  await expect(button('NSE')).toHaveAttribute('aria-pressed','true');
  await desk.getByLabel(/Watchlist/).fill('TCS, LT');
  await button('Save list').click();
  await button('Data and practice').click();
  await desk.getByText(/Resumable downloads/).click();
  await expect(desk.getByLabel('Job ID')).toHaveValue('a'.repeat(64));
  await button('BSE').click();
  await expect(desk.getByLabel(/Watchlist/)).toHaveValue('RELIANCE, TCS, INFY');
  await button('Portfolio').click();
  await desk.getByLabel(/Stocks for historical research/).fill('lt, tcs, LT');
  await expect(desk.getByText(/Selected universe · LT · TCS\./)).toBeVisible();
  await page.reload();
  await expect(desk.getByText('Portfolio lab · BSE')).toBeVisible();
  await button('Forex').click();
  await expect(desk.getByLabel(/Watchlist/)).toHaveValue('EURUSD, GBPUSD');
  await button('Data and practice').click();
  await desk.getByText(/Resumable downloads/).click();
  await expect(desk.getByLabel('Job ID')).toHaveValue('b'.repeat(64));
  await expect(desk.getByText(/Download dated/)).toHaveCount(0);
  await button('India').click();
  await expect(desk.getByText('Portfolio lab · BSE')).toBeVisible();
  await button('NSE').click();
  await expect(desk.getByRole('heading',{name:/Data and practice · NSE · TCS/})).toBeVisible();
  await button('Feed').click();
  await expect(desk.getByLabel(/Watchlist/)).toHaveValue('TCS, LT');
  expect(new Set(reads)).toEqual(new Set(['FX','NSE','BSE']));
  await button('Forex').click();
  await button('Strategy Builder').click();
  await expect(page.getByRole('heading',{name:'Strategy Builder',exact:true})).toBeVisible();
  await expect(page.getByText(/Indian cash strategy builder/)).toHaveCount(0);
});

test('320px terminal keeps both market switches reachable by touch',async ({browser})=>{
  const page=await browser.newPage({viewport:{width:320,height:720},hasTouch:true});
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.page','terminal'));
  await page.goto('/');
  const group=page.getByRole('group',{name:'Market workspace'});
  const layout=page.locator('#terminal-layout-slot .layout-trigger');
  await expect(layout).toBeVisible();
  const a=await group.boundingBox(), b=await layout.boundingBox();
  expect(a!.x+a!.width).toBeLessThanOrEqual(b!.x);
  await group.getByText('India').tap();
  await expect(page.getByRole('heading',{name:'Indian equities'})).toBeVisible();
  await page.getByRole('button',{name:'BSE',exact:true}).tap();
  await expect(page.getByRole('heading',{name:/BSE cash equities/})).toBeVisible();
  await group.getByText('Forex').tap();
  await expect(layout).toBeVisible();
  await page.close();
});

test('public preview switches archives without enabling provider controls',async ({page})=>{
  await page.route('**/',async route=>{
    const response=await route.fetch();
    const body=(await response.text()).replace('<head>',
      '<head><meta name="tradeforge-preview" content="isolated"><meta name="tradeforge-data" content="public">');
    await route.fulfill({response,body});
  });
  await page.route('**/markets/public-sources',route=>route.fulfill({json:{sources:[],unavailable:[]}}));
  await page.setViewportSize({width:320,height:720});
  await page.goto('/');
  const button=(name:string)=>page.getByRole('button',{name,exact:true});
  const archive=(venue:string)=>page.getByRole('heading',{name:new RegExp('Public archives · '+venue)});
  await expect(archive('NSE')).toBeVisible();
  await button('BSE').click();
  await expect(archive('BSE')).toBeVisible();
  await button('Forex').click();
  await expect(archive('FX')).toBeVisible();
  await expect(button('Broker')).toHaveCount(0);
  await expect(button('Portfolio')).toHaveCount(0);
  await button('India').click();
  await expect(archive('BSE')).toBeVisible();
  await button('NSE').click();
  await button('Data and practice').click();
  await expect(page.getByText('Check Kite and Upstox feeds')).toHaveCount(0);
  await expect(page.getByText(/broker connections disabled/)).toBeVisible();
});
