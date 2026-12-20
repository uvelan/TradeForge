import {expect,test} from '@playwright/test';

test('agents use the local worker endpoint and remember each workspace independently',async({page})=>{
  await page.goto('/');
  const nav=()=>page.locator('.sidebar').getByRole('button',{name:'Agents',exact:true});
  const monitor=page.locator('.ag');
  const scope=monitor.getByLabel('Agent market');
  await nav().click();
  await expect(monitor.locator('.ag-worker')).toHaveCount(7);
  await expect(scope).toHaveValue('FX');
  await monitor.getByRole('button',{name:'Pause',exact:true}).click();
  await expect(monitor.getByText(/Paused ·/)).toBeVisible();
  await scope.selectOption('ALL');
  await page.getByRole('button',{name:'India',exact:true}).click();
  await nav().click();
  await expect(scope).toHaveValue('NSE');
  await expect(monitor.locator('.ag-worker')).toHaveCount(6);
  await scope.selectOption('BSE');
  await page.reload();
  await expect(scope).toHaveValue('BSE');
  await page.getByRole('button',{name:'Forex',exact:true}).click();
  await expect(scope).toHaveValue('ALL');
  for(const width of [1920,1440,1280,1024,768,390]){
    await page.setViewportSize({width,height:880});
    expect(await monitor.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  }
});

test('rankings open frozen decision candles and never combine venues',async({page})=>{
  const at=Date.UTC(2025,10,13,14);
  let fail=false;
  await page.route('**/markets/agents',route=>fail?route.fulfill({status:503,json:{detail:'Worker unavailable'}}):
    route.fulfill({json:{now:at,health:{rank:'RECORDED'},next:{},order_authority:false,events:[
      {id:'fx',trial:'trial',at,agent:'rank',venue:'FX',symbol:'EURUSD',action:'SELECTED',side:'BUY',version:'FX_GAP_V1',score:1500},
      {id:'in',at,agent:'rank',venue:'NSE',symbol:'TCS',action:'ABSTAIN'},
      {id:'outcome',at,agent:'shadow',venue:'FX',symbol:'EURUSD',action:'SHADOW_WIN',net:12000}
    ]}}));
  await page.route('**/markets/agents/chart/trial',r=>r.fulfill({json:{at,venue:'FX',symbol:'EURUSD',scale:100000,
    bars:[{time:at-60000,open:1,high:1.1,low:0.9,close:1.02}]}}));
  await page.goto('/');
  await page.locator('.sidebar').getByText('Agents',{exact:true}).click();
  const monitor=page.locator('.ag');
  await monitor.getByText('Decisions',{exact:true}).click();
  await expect(monitor.getByText('TCS',{exact:true})).toHaveCount(0);
  await monitor.getByText('EURUSD',{exact:true}).click();
  await monitor.getByText('Decision chart').click();
  await expect(monitor.locator('.pv-plot svg').first()).toBeVisible();
  await monitor.getByText('Performance',{exact:true}).click();
  await expect(monitor.getByText('100.0%',{exact:true})).toBeVisible();
  fail=true;
  await monitor.getByLabel('Refresh agents').click();
  await expect(monitor.getByRole('alert')).toContainText('Showing the last successful snapshot');
});
