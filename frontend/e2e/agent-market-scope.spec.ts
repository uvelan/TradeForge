import {expect,test} from '@playwright/test';

for(const venue of ['NSE','BSE']){
  test(venue+' Live AI stays off MT5 even after a Forex replay and reload',async({page})=>{
    let liveRequests=0;
    await page.route('**/markets/agents/live-ai*',route=>{
      liveRequests++;
      return route.abort();
    });
    await page.route('**/agents/replay?*',route=>route.fulfill({json:{sessions:[],horizon:5}}));
    await page.addInitScript(exchange=>{
      if(!localStorage.getItem('tf.agents.'+exchange))localStorage.setItem('tf.agents.'+exchange,'FX');
    },venue);
    await page.goto('/?agentVenue='+venue+'&agentTab=Overview');
    const agents=page.locator('.ag');
    const scope=agents.getByLabel('Agent market');
    await expect(scope).toHaveValue(venue);
    await agents.getByRole('button',{name:/Forex agent/}).click();
    await expect(scope).toHaveValue('FX');
    await expect(agents).toContainText('Viewing Forex');
    await expect(agents).toContainText('Choose a day with MT5 bid bars (UTC)');
    await page.reload();
    await expect(scope).toHaveValue(venue);
    await expect(agents).toContainText(venue+' cash trade bars (IST)');
    await expect(agents).not.toContainText('MT5');
    await scope.selectOption('ALL');
    await expect(agents).toContainText('Viewing All markets');
    await agents.getByRole('button',{name:'Use '+venue}).click();
    await expect(scope).toHaveValue(venue);
    await agents.getByRole('button',{name:'Live AI',exact:true}).click();
    const message=agents.getByRole('region',{name:venue+' research'});
    await expect(message).toContainText('No paper feed connected for this exchange.');
    await page.reload();
    await expect(message).toBeVisible();
    await expect(agents).not.toContainText(/MT5|MetaQuotes|Forex and metals|heartbeat|USD/i);
    await agents.getByRole('button',{name:'Open '+venue+' Cash lab'}).click();
    await expect(agents.getByRole('button',{name:venue+' cash',exact:true})).toHaveAttribute('aria-pressed','true');
    expect(liveRequests).toBe(0);
  });
}

for(const venue of ['NSE','BSE','FX']){
  test(venue+' decision summary and list use the same local day',async({page})=>{
    const midnight=Date.parse('2026-12-24T18:30:00Z');
    const events=[-1,0].map((offset,i)=>({id:String(i),symbol:i?'AFTER':'BEFORE',at:midnight+offset,
      agent:'rank',action:'SELECTED',venue}));
    await page.route('**/markets/agents',route=>route.fulfill({json:{
      health:{},next:{},now:midnight+1000,order_authority:false,events
    }}));
    await page.goto('/?agentVenue='+venue+'&agentTab=Overview');
    const agents=page.locator('.ag');
    const summary=agents.getByRole('button',{name:/Decisions today/});
    const count=venue==='FX'?2:1;
    await expect(summary.locator('b')).toHaveText(String(count));
    await summary.click();
    await expect(agents.locator('.ag-event')).toHaveCount(count);
    await expect(agents.locator('.ag-event').first()).toContainText('AFTER');
  });
}
