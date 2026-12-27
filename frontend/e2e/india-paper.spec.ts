import {expect,test} from '@playwright/test';

for(const venue of ['NSE','BSE']){
  test(venue+' paper desk separates fresh marks, realized results and replay',async({page})=>{
    const now=Date.parse('2026-12-24T05:15:00Z');
    await page.clock.setFixedTime(now+500);
    const trade={symbol:'INFY',score:0.34,opened_ms:now-3000,closed_ms:null,buy:10000,sell:null,
      mark:10100,mark_ms:now,mark_until_ms:now+8000,fees:15,realized:null,floating:85};
    const live={venue,day:'2026-12-24',model:{id:'classifier',unit:'probability',threshold:.3,audit_bps:null,sha256:'test'},
      trades:[trade],realized:0,floating:85,pending:0,scored:10,signals:1,blocked:0};
    const replay={...live,venue,realized:-130,floating:0,
      trades:[{...trade,sell:9885,closed_ms:now,realized:-130,floating:null}]};
    let calls=0;
    await page.route('**/markets/agents/india-paper/**',r=>{
      expect(r.request().method()).toBe('GET');
      expect(r.request().url()).toContain('/india-paper/'+venue);
      calls++;
      return r.fulfill({json:{venue,paper_only:true,order_authority:false,provider:'UPSTOX',currency:'INR',
        status:'NORMAL_OPEN',updated_ms:now,instruments:10,ready:10,model_sha256:'test',live,replay}});
    });
    await page.goto('/?agentTab=Live+AI&agentVenue='+venue);
    const panel=page.getByRole('region',{name:venue+' paper desk'});
    await expect(panel).toContainText('₹0.85');
    await expect(panel).toContainText('10:45:00 IST');
    await expect(panel).not.toContainText(/USD|MetaQuotes|MT5/);
    await panel.getByRole('button',{name:/Replay/}).click();
    await expect(panel).toContainText('Historical replay');
    await expect(panel).toContainText('-₹1.30');
    await panel.getByRole('button',{name:'Live paper'}).click();
    await expect(panel).toContainText('Held-out mean unavailable');
    await page.clock.setFixedTime(now+8500);
    await expect(panel).toContainText('Unpriced');
    await page.clock.setFixedTime(now+21000);
    await expect(panel).toContainText('Feed stale');
    await expect(panel).not.toContainText('fresh quotes');
    expect(calls).toBeGreaterThan(0);
    await page.setViewportSize({width:390,height:844});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth)).toBeLessThanOrEqual(1);
    expect(await panel.locator('.ip-list').evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  });
}

test('an invalid cross-market response cannot be displayed',async({page})=>{
  await page.route('**/markets/agents/india-paper/NSE',r=>r.fulfill({json:{venue:'BSE',order_authority:true}}));
  await page.goto('/?agentTab=Live+AI&agentVenue=NSE');
  await expect(page.locator('.ag')).toContainText('Paper feed unavailable or unverified.');
  await expect(page.locator('.ag .ip')).toHaveCount(0);
});

test('closed without a price keeps the reserve and known P&L separate',async({page})=>{
  const now=Date.parse('2026-12-25T05:15:00Z');
  await page.clock.setFixedTime(now);
  const trade={symbol:'INFY',score:.34,opened_ms:now-90000000,closed_ms:now-86400000,buy:10000,sell:null,
    mark:null,mark_ms:null,mark_until_ms:null,fees:null,realized:null,floating:null,
    session:'2026-12-24',valuation:'UNPRICED',exposure:'CLOSED'};
  const live={venue:'NSE',day:'2026-12-25',model:{id:'classifier',unit:'probability',threshold:.3,audit_bps:null,sha256:'test'},
    trades:[trade,{...trade,symbol:'TCS',sell:10100,fees:15,realized:85,valuation:'REALIZED'}],realized:85,floating:0,
    pending:0,scored:0,signals:0,blocked:0,complete:false,reserved:10000,closed_unpriced:1};
  await page.route('**/markets/agents/india-paper/NSE',r=>r.fulfill({json:{venue:'NSE',paper_only:true,
    order_authority:false,provider:'UPSTOX',currency:'INR',status:'NORMAL_OPEN',updated_ms:now,instruments:10,ready:10,
    model_sha256:'test',live}}));
  await page.goto('/?agentTab=Live+AI&agentVenue=NSE');
  const panel=page.getByRole('region',{name:'NSE paper desk'});
  await expect(panel).toContainText('Entries paused · ₹100.00 reserved · 1 closed without a price · P&L incomplete');
  await expect(panel.locator('.ip-summary div').nth(0)).toContainText('Unpriced');
  await expect(panel.locator('.ip-summary div').nth(1)).toContainText('Known realized₹0.85');
  await expect(panel).toContainText('2026-12-24');
  await expect(panel.locator('.ip-summary div').nth(3)).toContainText('0 / 2');
});
