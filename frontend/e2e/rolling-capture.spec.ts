import {expect,test} from '@playwright/test';

test('the recording exercise is inert and consent is scoped to the saved instruments',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  const id='b'.repeat(64),identity='a'.repeat(64),stream_id='f'.repeat(64);
  const at=Date.parse('2026-02-03T05:00:00Z');
  const requests:unknown[]=[];
  let enabled=false;
  const group={venue:'NSE',provider:'UPSTOX',state:'GAP',stream_id,seq:2,segments:2,gaps:1,
    generation:1,watermarks:{[identity]:at-11000},members:[{symbol:'TEST',identity,scale:100}]};
  await page.route('**/markets/instruments?*',route=>route.fulfill({json:{
    day:'2026-02-03',id,version:1,instruments:[{identity,symbol:'TEST',venue:'NSE',provider:'UPSTOX',
      reasons:[],calendar:{status:'OPEN',segments:[]}}]}}));
  await page.route('**/research/api/markets/rolling**',async route=>{
    const req=route.request();
    if(req.method()==='POST'){
      requests.push(req.postDataJSON());
      enabled=!enabled;
    }
    if(req.url().includes(stream_id)){
      return route.fulfill({json:{stream_id,after:0,order_authority:false,events:[
        {seq:1,kind:'QUOTE',identity,observed_ms:at-11000,received_ms:at-11000,bid:10005,ask:10010},
        {seq:2,kind:'GAP',identity,observed_ms:at,received_ms:at,reason:'SOURCE_TIMEOUT'}]}});
    }
    return route.fulfill({json:{enabled,revision:(enabled?'1':'0').repeat(64),server_ms:at,
      groups:enabled?[group]:[],order_authority:false,registry_id:enabled?id:null,follow_dates:enabled}});
  });
  await page.goto('/');
  await page.locator('.market-desk').getByRole('button',{name:'Data and practice'}).click();
  const desk=page.locator('.instrument-check');
  await desk.locator('summary').first().click();
  await desk.getByLabel('Session date (IST)').fill('2026-02-03');
  await desk.getByRole('button',{name:'Load day'}).click();
  await expect(desk.getByText('1 of 4 instruments')).toBeVisible();
  const panel=desk.locator('.rolling-capture');
  await panel.locator('summary').first().click();
  const start=panel.getByRole('button',{name:'Start continuous observation'});
  await expect(start).toBeDisabled();
  await panel.getByText('Try a restart',{exact:false}).click();
  for(const name of ['Restart stream','Receive next tick','Disconnect feed']){
    await panel.getByRole('button',{name}).click();
  }
  await expect(panel.getByText(/No price or fill/)).toBeVisible();
  expect(requests).toEqual([]);
  const permission=panel.getByLabel(/I permit read-only/);
  await permission.check();
  await panel.getByLabel(/On days without/).check();
  await expect(start).toBeDisabled();
  await permission.check();
  await start.click();
  await expect(panel.getByText('Later dates can reuse revalidated mappings.')).toBeVisible();
  await expect(panel.getByText(/Last observed.*stale/)).toBeVisible();
  await panel.getByRole('button',{name:'Inspect recent events'}).click();
  await expect(panel.locator('ol')).toContainText('Bid 100.05 / Ask 100.10');
  await expect(panel.locator('ol')).toContainText('source timeout');
  expect(await panel.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await panel.getByRole('button',{name:'Stop continuous observation'}).click();
  await expect(start).toBeDisabled();
  await expect(panel.getByLabel(/On days without/)).not.toBeChecked();
  await expect(permission).not.toBeChecked();
  expect(requests).toEqual([{action:'START',revision:'0'.repeat(64),registry_id:id,consent:true,follow_dates:true},
    {action:'STOP',revision:'1'.repeat(64)}]);
});
