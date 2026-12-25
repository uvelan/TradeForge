import {expect,test} from '@playwright/test';

for(const venue of ['NSE','BSE']){
  test(venue+' cash coverage and history start in the selected workspace',async({page})=>{
    await page.setViewportSize({width:1440,height:900});
    await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
    await page.route('**/markets/data-center',route=>route.fulfill({json:{
      start:'2025-01-01',end:'2025-01-31',months:[],rows:[],total:0,collector:{},
      running:false,interrupted:false,daily:false,upstox:true,india:[],job:{},contracts:[]}}));
    await page.route('**/research-lab/coverage',route=>route.fulfill({json:{
      id:'a'.repeat(64),query:route.request().postDataJSON(),counts:{},rows:[]}}));
    await page.goto('/');
    await page.getByRole('button',{name:venue,exact:true}).click();
    await page.getByRole('button',{name:'AI Data Center',exact:true}).click();
    const panel=page.getByRole('region',{name:'Cash session coverage'});
    await expect(panel.getByLabel('Venue')).toHaveValue(venue);
    await expect(page.locator('.dc-sources').getByLabel('Exchange')).toHaveValue(venue);
    await panel.getByLabel('Symbols').fill('TEST');
    for(const label of ['From','Through'])await panel.getByLabel(label).fill('2025-01-06');
    const request=page.waitForRequest('**/research-lab/coverage');
    await panel.getByRole('button',{name:'Check saved sessions'}).click();
    expect((await request).postDataJSON()).toMatchObject({venue,provider:'UPSTOX'});
    const other=venue==='BSE'?'NSE':'BSE';
    await panel.getByLabel('Venue').selectOption(other);
    await expect(panel).toContainText('Coverage uses '+other+'. Your workspace remains '+venue+'.');
  });
}

test('a missing day remains visible and venue changes invalidate the receipt',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  await page.goto('/?dataCenter');
  const panel=page.getByRole('region',{name:'Cash session coverage'});
  await panel.getByLabel('Symbols').fill('samplexyz');
  await panel.getByLabel('From').fill('2025-01-05');
  await panel.getByLabel('Through').fill('2025-01-06');
  await panel.getByRole('button',{name:'Check saved sessions'}).click();
  const rows=panel.locator('tbody tr');
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText('CLOSED');
  await expect(rows.last()).toContainText('NO SESSION');
  await expect(rows.last()).toContainText('0 / 375');
  await expect(panel).toContainText('Expected symbol-days · 1');
  await rows.last().getByText(/Sources/).click();
  await expect(rows.last()).toContainText(/Calendar · [a-f0-9]{64}/);
  expect(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+2)).toBe(true);
  const receipt=await panel.locator('code').innerText();
  await panel.getByLabel('Venue').selectOption('BSE');
  await expect(rows).toHaveCount(0);
  await expect(panel.getByLabel('Provider')).toHaveValue('UPSTOX');
  await panel.getByRole('button',{name:'Check saved sessions'}).click();
  await expect(panel).toContainText('Unknown calendar · 2');
  await expect(panel.locator('code')).not.toHaveText(receipt);
});

test('a delayed receipt cannot overwrite a new exchange',async({page})=>{
  let release!:()=>void;
  const delayed=new Promise<void>(resolve=>{release=resolve});
  let entered!:()=>void;
  const started=new Promise<void>(resolve=>{entered=resolve});
  await page.route('**/research-lab/coverage',async route=>{
    if(route.request().postDataJSON().venue!=='NSE')return route.continue();
    entered();
    await delayed;
    await route.fulfill({json:{id:'stale',query:route.request().postDataJSON(),counts:{},rows:[]}});
  });
  await page.goto('/?dataCenter');
  const panel=page.getByRole('region',{name:'Cash session coverage'});
  await panel.getByLabel('Symbols').fill('TEST');
  for(const label of ['From','Through'])await panel.getByLabel(label).fill('2025-01-06');
  const submit=panel.getByRole('button',{name:'Check saved sessions'});
  await submit.click();
  await started;
  await panel.getByLabel('Venue').selectOption('BSE');
  await submit.click();
  await expect(panel).toContainText('Unknown calendar · 1');
  release();
  await expect(panel).toContainText('BSE / UPSTOX');
  await expect(panel).not.toContainText('stale');
  await expect(panel.getByRole('alert')).toHaveCount(0);
  await expect(submit).toBeEnabled();
});

test('reviews a partial session and clears the result after a provider switch',async({page})=>{
  await page.route('**/research-lab/coverage',r=>r.fulfill({json:{
    id:'a'.repeat(64),query:r.request().postDataJSON(),counts:{PARTIAL:1},
    rows:[{day:'2025-01-06',symbol:'TEST',status:'PARTIAL',reason:'MINUTE_GAPS',observed:374,
      expected:375,session:'b'.repeat(64),strict_blockers:['MINUTE_GAPS'],isin:null,issuer:null,sector:null}]
  }}));
  const review={disposition:'ABSTAIN',vetoes:['LOW_VOLUME'],findings:[
    {area:'volume',status:'WEAK',detail:'Participation too low'}]};
  await page.route('**/coverage/NSE/*/snapshot?offset=0',r=>r.fulfill({json:{
    id:'c'.repeat(64),scope:'Raw screen only',signals:[
      {id:'x',cutoff_ms:1736223300000,side:'BUY',reason:null,review,features:{intraday_volume:1.25,same_time_volume:2.77778}},
      {id:'y',cutoff_ms:1736225100000,side:null,reason:'MINUTE_GAPS',review,features:null}],
    feed:{venue:'NSE',provider:'UPSTOX',prior:[],eligible:false,blockers:['missing_day'],
      sector:{status:'missing',reason:'no_sector_index',day:'2025-01-06',missing:null}},
    fundamentals:{issuer_id:'TESTCO',filing:null,ratios:{net_margin_pct:{value:null,reason:'Revenue is zero'}},
      adverse_effects:[],expectation:{source:null,reason:'Missing estimate'}},
    headlines:{TEST:{items:[{id:'n',title:'An issuer event'}],omitted:2}}
  }}));
  await page.goto('/?dataCenter');
  const panel=page.getByRole('region',{name:'Cash session coverage'});
  await panel.getByLabel('Symbols').fill('TEST');
  for(const name of ['From','Through'])await panel.getByLabel(name).fill('2025-01-06');
  await panel.getByRole('button',{name:'Check saved sessions'}).click();
  await panel.getByRole('button',{name:/Review windows/}).click();
  await expect(panel).toContainText('Import missing minutes');
  const view=page.getByRole('region',{name:'Historical windows'});
  await expect(view).toContainText('MINUTE GAPS');
  await expect(view).toContainText('2.77778');
  await view.getByText('ABSTAIN').first().click();
  await expect(view.getByText('Participation too low',{exact:false}).first()).toBeVisible();
  await view.getByText(/Prior sessions ·/).click();
  await expect(view).toContainText('no sector index');
  await view.getByText('Financial evidence received by the open').click();
  await expect(view).toContainText('Revenue is zero');
  await view.getByText('Headlines received by the open').click();
  await expect(view).toContainText('2 omitted');
  await panel.getByLabel('Provider').selectOption('YAHOO');
  await expect(view).toHaveCount(0);
});
