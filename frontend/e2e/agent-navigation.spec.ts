import {expect,test,type Page} from '@playwright/test';

const tab=(page:Page,name:string)=>page.getByRole('group',{name:'Agent views'}).getByRole('button',{name,exact:true});
const exchange=(page:Page,name:string)=>page.getByRole('group',{name:'Indian exchange'}).getByRole('button',{name,exact:true});
const active=async(page:Page,venue:string,name:string)=>{
  await expect(exchange(page,venue)).toHaveAttribute('aria-pressed','true');
  await expect(tab(page,name)).toHaveAttribute('aria-pressed','true');
};

test('BSE cash link takes priority over saved Forex, clears cash parameters and restores history',async({page})=>{
  let polls=0;
  await page.route('**/markets/agents/live-ai**',r=>{polls++;return r.abort()});
  await page.route('**/markets/research-lab?venue=*',r=>r.fulfill({json:{inventory:[],runs:[]}}));
  await page.goto('/?agents&cashVenue=BSE&cashRun=expired&cashPractice=1&cashLesson=expired&keep=1#desk');
  await active(page,'BSE','Cash lab');
  await expect(page.getByRole('button',{name:'BSE cash'})).toHaveAttribute('aria-pressed','true');
  await tab(page,'Live AI').click();
  await active(page,'BSE','Live AI');
  expect(page.url()).not.toMatch(/cashVenue|cashRun|cashPractice|cashLesson|[?&]agents\b/);
  expect(new URL(page.url()).searchParams.get('keep')).toBe('1');
  expect(new URL(page.url()).hash).toBe('#desk');
  await page.goBack();
  await active(page,'BSE','Cash lab');
  await page.goForward();
  await active(page,'BSE','Live AI');
  await page.reload();
  await active(page,'BSE','Live AI');
  expect(polls).toBe(0);
  await tab(page,'Cash lab').click();
  await page.getByRole('button',{name:'NSE cash'}).click();
  await active(page,'NSE','Cash lab');
  await page.reload();
  await active(page,'NSE','Cash lab');
  await page.locator('.sidebar').getByRole('button',{name:'Overview',exact:true}).click();
  expect(page.url()).not.toMatch(/agentVenue|agentTab|cashVenue/);
  await page.goBack();
  await active(page,'NSE','Cash lab');
  await page.goForward();
  await expect(page.getByRole('heading',{name:'Overview',exact:true,level:1})).toBeVisible();
  await expect(page.locator('.ag')).toHaveCount(0);
});

test('a replay override preserves the parent and moves a cash-only day back into the UTC range',async({page})=>{
  await page.clock.setFixedTime(new Date('2026-12-24T19:00:00Z'));
  const requested:string[]=[];
  await page.route('**/markets/agents/replay?*',r=>{
    const q=new URL(r.request().url()).searchParams;
    requested.push(q.get('model_scope')+' '+q.get('day'));
    return r.fulfill({json:{sessions:[],horizon:15,truncated:false}});
  });
  await page.goto('/?agentReplay=2026-12-24&agentMarket=BSE');
  await active(page,'BSE','Session replay');
  const market=page.getByLabel('Agent market',{exact:true});
  await market.selectOption('FX');
  await expect(page.getByLabel('Replay date')).toHaveValue('2026-12-23');
  await expect.poll(()=>requested).toContain('FX 2026-12-23');
  expect(requested).not.toContain('FX 2026-12-24');
  await page.reload();
  await active(page,'BSE','Session replay');
  await expect(market).toHaveValue('BSE');
  await market.selectOption('ALL');
  await page.reload();
  await active(page,'BSE','Session replay');
  await expect(market).toHaveValue('ALL');
  await exchange(page,'NSE').click();
  await active(page,'NSE','Session replay');
  await page.reload();
  await active(page,'NSE','Session replay');
});

test('Back restores Forex while Indian capabilities are still loading',async({page})=>{
  const release=Promise.withResolvers<void>();
  await page.route('**/markets/capabilities',async route=>{
    await release.promise;
    await route.abort();
  });
  await page.goto('/?agentLive=1');
  const live=page.getByRole('group',{name:'Three-chart scanner'});
  await expect(live).toBeVisible();
  await page.getByRole('button',{name:'India',exact:true}).click();
  await expect(page.locator('.india-loading')).toBeVisible();
  try{
    await page.goBack();
    await expect(live).toBeVisible();
  }finally{release.resolve()}
  await expect(page.locator('.india-loading')).toHaveCount(0);
});

test('returning forward to Forex leaves the Indian research tab',async({page})=>{
  await page.goto('/?agentVenue=BSE&agentTab=Live+AI');
  await active(page,'BSE','Live AI');
  await page.getByRole('button',{name:'Forex',exact:true}).click();
  await expect(page.locator('.india-shell')).toHaveCount(0);
  await page.goBack();
  await active(page,'BSE','Live AI');
  await page.goForward();
  await expect(page.getByText('Forex workspace',{exact:true})).toBeVisible();
  await expect(page.locator('.ag')).toHaveCount(0);
});

test('NSE replay link keeps its day on exchange switch and removes stale replay settings on exit',async({page})=>{
  await page.route('**/markets/agents/replay?*',r=>r.fulfill({json:{sessions:[],horizon:15,truncated:false}}));
  await page.goto('/?agentReplay=2026-12-22&agentMarket=NSE&agentPace=on&agentAgreement=on');
  await active(page,'NSE','Session replay');
  await expect(page.getByLabel('Agent market',{exact:true})).toHaveValue('NSE');
  await exchange(page,'BSE').click();
  await active(page,'BSE','Session replay');
  await expect(page.getByLabel('Agent market',{exact:true})).toHaveValue('BSE');
  await expect(page.getByLabel('Replay date')).toHaveValue('2026-12-22');
  await tab(page,'Decisions').click();
  expect(page.url()).not.toMatch(/agentReplay|agentPace|agentMarket|agentAgreement/);
  await page.reload();
  await active(page,'BSE','Decisions');
});

test('legacy global and FX replay links preserve their intent with India saved',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  await page.route('**/markets/agents/replay?*',r=>r.fulfill({json:{sessions:[],horizon:15,truncated:false}}));
  for(const scope of ['ALL','FX']){
    await page.goto('/?agentReplay=2026-12-22&agentMarket='+scope);
    await expect(page.locator('.india-shell')).toHaveCount(0);
    await expect(page.getByLabel('Agent market',{exact:true})).toHaveValue(scope);
  }
});
