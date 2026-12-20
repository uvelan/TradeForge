import {expect, test} from '@playwright/test';
import {addIndicator, openIndicatorLibrary} from './indicator-picker';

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
  await expect(button('AI Data Center')).toHaveCount(1);
  await button('India').press('Enter');
  await expect(page.locator('.sidebar .nav-item')).toHaveCount(15);
  await expect(button('AI Data Center')).toHaveCount(1);
  await expect(button('Agents')).toHaveCount(1);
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

test('Forex chart settings survive a round trip through the Indian cash desk', async ({page}) => {
  const button = (name:string) => page.getByRole('button', {name, exact:true});
  await page.goto('/');
  await button('Market Terminal').click();
  const source = page.getByRole('combobox', {name:'Market data source'});
  await source.selectOption('DEMO');
  await expect(page.locator('.primary-chart .chart-input')).toBeVisible();
  await addIndicator(page, 'atr');
  const period = page.getByRole('group', {name:'Average True Range'}).getByLabel('Period');
  await period.fill('9');
  await button('India').click();
  await button('BSE').click();
  await button('Portfolio').click();
  await expect(page.getByText('Portfolio lab · BSE')).toBeVisible();
  await expect(page.locator('.indicator-library')).toHaveCount(0);
  await button('Forex').click();
  await expect(source).toHaveValue('DEMO');
  await openIndicatorLibrary(page);
  await expect(period).toHaveValue('9');
  await expect(page.locator('.market-desk')).toHaveCount(0);
});

test('a saved plan opens its exact Forex revision until the user switches back to India', async ({page}) => {
  const market = page.getByRole('group', {name:'Market workspace'});
  await page.goto('/');
  await market.getByText('India').click();
  await page.getByRole('button', {name:'BSE', exact:true}).click();
  await expect(page.getByRole('heading', {name:/BSE cash equities/})).toBeVisible();
  const versions = [2,1].map(version=>({
    id:'version-'+version, version, created_at:'2026-02-02T10:00:00Z',
    plan:{symbol:'EURUSD', hypothesis:'Plan revision '+version},
  }));
  await page.route('**/research/api/trades/fixture-plan', route=>route.fulfill({json:{
    id:'fixture-plan', status:'PLANNED', versions, plan:versions[0].plan,
    recording_origin:{kind:'RECORDING_SIMULATION', decision_id:'fixture'},
  }}));
  await page.goto('/?plan=fixture-plan&plan_version=1&keep=other');
  const history = page.getByRole('region', {name:'Plan versions'});
  await expect(history.getByText('Plan revision 1', {exact:true})).toBeVisible();
  await expect(history.getByRole('button', {name:'Create revision from latest'})).toHaveCount(0);
  await market.getByText('India').click();
  await expect(page.getByRole('heading', {name:/BSE cash equities/})).toBeVisible();
  await page.reload();
  await expect(market.getByText('India')).toHaveAttribute('aria-pressed','true');
  await expect(page.getByRole('heading', {name:/BSE cash equities/})).toBeVisible();
  expect(new URL(page.url()).search).toBe('?keep=other');
});

test('a plan link overrides the last Planner revision and never substitutes a missing one', async ({page}) => {
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.page','plans'));
  const versions = [2,1].map(version=>({
    id:'version-'+version, version, created_at:'2026-02-02T10:00:00Z',
    plan:{symbol:'EURUSD', hypothesis:'Saved version '+version},
  }));
  await page.route('**/research/api/trades/selection', route=>route.fulfill({json:{
    id:'selection', status:'PLANNED', versions, plan:versions[0].plan,
    recording_origin:{kind:'RECORDING_SIMULATION', decision_id:'fixture'},
  }}));
  await page.goto('/?plan=selection&plan_version=1');
  const history = page.getByRole('region', {name:'Plan versions'});
  await expect(history.locator('p').filter({hasText:/^Saved version/})).toHaveText('Saved version 1');
  await page.goto('/?plan=selection&plan_version=3');
  await expect(page.getByText('The requested plan version is unavailable.')).toBeVisible();
  await expect(history).toHaveCount(0);
});

test('a saved signal targets Signal Explorer and malformed links leave India selected', async ({page}) => {
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  const key='a'.repeat(64);
  const path='/research/api/indicators/signals/'+key+'?status=SMT_CONFIRMED';
  await page.route(url=>url.pathname+url.search===path, route=>route.fulfill({status:404,json:{detail:'Fixture revision unavailable'}}));
  await page.goto('/?scan.event='+key+'&scan.revision=SMT_CONFIRMED&keep=1#target');
  await expect(page.getByRole('heading',{name:'Signal Explorer',exact:true})).toBeVisible();
  await expect(page.getByText('Fixture revision unavailable')).toBeVisible();
  await page.getByRole('button',{name:'India',exact:true}).click();
  await expect(page).toHaveURL(/\?keep=1#target$/);
  await page.goto('/?scan.event=bad&scan.revision=UNKNOWN&plan=bad&plan_version=0');
  await expect(page.getByRole('button',{name:'India',exact:true})).toHaveAttribute('aria-pressed','true');
});

test('a late signal response cannot undo an explicit switch to India', async ({page})=>{
  const signal={event_key:'c'.repeat(64),status:'SMT_CONFIRMED'};
  const plan={symbol:'EURUSD',hypothesis:'Late signal',signal_reference:signal};
  await page.route('**/research/api/trades/pending',route=>route.fulfill({json:{
    id:'pending',status:'PLANNED',plan,versions:[{id:'one',version:1,created_at:'2026-02-02T10:00:00Z',plan}],
    recording_origin:{kind:'RECORDING_SIMULATION',decision_id:'fixture'},
  }}));
  let release!:()=>void;
  const hold=new Promise<void>(resolve=>{release=resolve;});
  const match='**/indicators/signals/'+signal.event_key+'?status=*';
  await page.route(match,async route=>{await hold;await route.fulfill({json:signal});});
  await page.goto('/?plan=pending&plan_version=1');
  const requested=page.waitForRequest(match);
  await page.getByRole('button',{name:'Inspect original SMT evidence'}).click();
  await requested;
  const india=page.getByRole('button',{name:'India',exact:true});
  await india.click();
  await expect(india).toHaveAttribute('aria-pressed','true');
  const finished=page.waitForResponse(match);
  release();
  await (await finished).finished();
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  await expect(page).not.toHaveURL(/scan\.event/);
  await page.reload();
  await expect(india).toHaveAttribute('aria-pressed','true');
});

test('research import rejects a mixed venue file before writing any records',async ({page})=>{
  const posted:unknown[]=[];
  await page.route('**/markets/facts',route=>{
    posted.push(route.request().postDataJSON());
    return route.fulfill({json:{added:1}});
  });
  await page.goto('/');
  const click=(name:string)=>page.getByRole('button',{name,exact:true}).click();
  await click('India');
  await click('Research');
  const upload=async (items:unknown[])=>{
    await page.getByLabel(/Evidence bundle/).setInputFiles({
      name:'facts.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify({items})),
    });
    await click('Import records');
  };
  const fact={venue:'NSE',symbol:'TCS',kind:'NEWS',title:'Example',source:'https://example.org',published:'2025-02-04T10:00:00Z'};
  await upload([fact,{...fact,venue:'FX',symbol:'EURUSD'}]);
  await expect(page.getByText('Choose a file with records for NSE only.')).toBeVisible();
  expect(posted).toEqual([]);
  await upload([fact]);
  await expect(page.getByText('1 new record',{exact:true})).toBeVisible();
  expect(posted).toEqual([{items:[fact]}]);
});

test('download controls identify the active exchange for a pasted job ID',async ({page})=>{
  const calls:string[]=[];
  const job='d'.repeat(64);
  await page.route('**/markets/archive/queue/**',route=>{
    const url=new URL(route.request().url());
    calls.push(url.pathname.split('/').at(-1)+url.search);
    return route.fulfill({json:{job,rows:[]}});
  });
  await page.goto('/');
  const button=(name:string)=>page.getByRole('button',{name,exact:true});
  await button('India').click();
  await button('BSE').click();
  await button('Data and practice').click();
  await page.getByText(/Resumable downloads/).click();
  await page.getByLabel('Job ID').fill(job);
  await button('cancel').click();
  await button('resume').click();
  await expect.poll(()=>calls).toEqual(['cancel?venue=BSE','resume?venue=BSE']);
});

test('a full browser store does not trap the user on a blank market desk',async ({page})=>{
  await page.addInitScript(()=>{
    const save=Storage.prototype.setItem;
    Storage.prototype.setItem=function(key,value){
      if(key.startsWith('tf.'))throw new DOMException('Full','QuotaExceededError');
      save.call(this,key,value);
    };
  });
  await page.goto('/');
  const button=(name:string)=>page.getByRole('button',{name,exact:true});
  await button('India').click();
  await expect(page.getByRole('heading',{name:/NSE cash equities/})).toBeVisible();
  await button('Portfolio').click();
  await expect(page.getByText('Portfolio lab · NSE')).toBeVisible();
  const session={venue:'NSE',symbol:'RELIANCE',id:'e'.repeat(64),day:'2025-02-03',count:1,
    provider:'fixture',basis:'INDEX',start:60000,through:120000,missing:0,scale:100,bars:[[60000,100,101,99,100,1]]};
  await page.route('**/markets/history?*',r=>r.fulfill({json:[session]}));
  await page.route('**/markets/history/'+session.id,r=>r.fulfill({json:session}));
  await button('Replay').click();
  await page.getByLabel('Saved sessions').selectOption(session.id);
  await button('Save layout').click();
  await expect(page.getByText('Chart changes could not be saved in this browser.')).toBeVisible();
  await button('Forex').click();
  await expect(button('Forex')).toHaveAttribute('aria-pressed','true');
});
