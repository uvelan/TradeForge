import {expect,test} from '@playwright/test';

test('resuming after a long pause waits for a successful snapshot before showing live health',async({page})=>{
  let now=Date.parse('2026-12-24T10:30:00Z');
  await page.clock.install({time:now});
  let release!:()=>void;
  const delayed=new Promise<void>(resolve=>{release=resolve});
  let phase='initial';
  await page.route('**/markets/agents/live-ai',async route=>{
    if(phase==='resume'){
      await delayed;
      return route.fulfill({status:503,json:{detail:'Book unavailable'}});
    }
    const base={status:'MONITORING',updated_ms:now,diagnostic_only:true,order_authority:false};
    const book={...base,started_ms:now-60000,ready:4,setups:1,
      rows:Array.from('ABCDEFGHIJKL',arm=>({arm,priced:true,pending:0,trades:[]}))};
    const paired={...base,current:book,trained:book};
    await route.fulfill({json:{...base,now,scan_ms:now,markets:[],decisions:[],
      overnight:{...base,ready:4,setups:1,rows:[],reviewers:{},paired}}});
  });
  await page.goto('/?agentLive=1');
  const scanner=page.getByRole('status',{name:'Scanner status'});
  const panel=page.getByRole('region',{name:'Current and trained paper agents'});
  await expect(scanner).toHaveText('Monitoring');
  await expect(panel.getByText(/monitoring/)).toHaveCount(2);
  await page.getByRole('button',{name:'Pause display'}).click();
  await expect(scanner).toHaveText('Display paused');
  now+=60000;
  await page.clock.fastForward(60000);
  phase='resume';
  const request=page.waitForRequest('**/markets/agents/live-ai');
  await page.getByRole('button',{name:'Resume display'}).click();
  await request;
  await expect(scanner).toHaveText('Reconnecting');
  await expect(panel.getByText(/Display offline/)).toHaveCount(2);
  release();
  await expect(scanner).toHaveText('Disconnected');
  await expect(panel.getByText(/Display offline/)).toHaveCount(2);
  phase='recovery';
  await page.getByRole('button',{name:'Refresh AI monitor'}).click();
  await expect(scanner).toHaveText('Monitoring');
  await expect(panel.getByText(/monitoring/)).toHaveCount(2);
  await expect(panel.getByText(/Updated 2026-12-24 10:31:00 UTC/)).toHaveCount(2);
});

test('scanner and paper books expose independent freshness, units and mobile tab focus',async({page})=>{
  const now=Date.parse('2026-12-24T10:30:00Z');
  await page.clock.setFixedTime(now);
  const base={status:'MONITORING',updated_ms:now,diagnostic_only:true,order_authority:false};
  const book={...base,started_ms:now-60000,ready:4,setups:1,
    rows:Array.from('ABCDEFGHIJKL',arm=>({arm,priced:true,pending:0,trades:[]}))};
  const paired={...base,current:book,trained:{...book,updated_ms:now-20000}};
  await page.route('**/markets/agents/live-ai',r=>r.fulfill({json:{...base,now,updated_ms:now-86400000,
    scan_ms:now-86400000,markets:[],decisions:[],overnight:{...base,ready:4,setups:1,rows:[],reviewers:{},paired}}}));
  await page.goto('/?agentLive=1');
  const scanner=page.getByRole('group',{name:'Three-chart scanner'});
  await expect(scanner.getByRole('status')).toHaveText('Stale heartbeat');
  await expect(scanner).toContainText('Heartbeat 2026-12-23 10:30:00 UTC · 24h old');
  const panel=page.getByRole('region',{name:'Current and trained paper agents'});
  const current=panel.locator('.pp-head>div').filter({hasText:'Current'});
  const trained=panel.locator('.pp-head>div').filter({hasText:'Trained'});
  await expect(current).toContainText('monitoring');
  await expect(current).toContainText('Updated 2026-12-24 10:30:00 UTC · 0s old');
  await expect(trained).toContainText('Stale');
  await expect(trained).toContainText('Updated 2026-12-24 10:29:40 UTC · 20s old');
  for(const width of [1440,390,360]){
    await page.setViewportSize({width,height:844});
    await expect(panel.getByText('USD · UTC',{exact:true})).toBeVisible();
    await expect(panel.getByText('12 agent pairs',{exact:true})).toBeVisible();
    const tabs=page.getByRole('group',{name:'Agent views'});
    await tabs.getByRole('button',{name:'Overview'}).focus();
    await page.keyboard.press('Tab');
    const live=tabs.getByRole('button',{name:'Live AI'});
    await expect(live).toBeFocused();
    expect(await live.evaluate(el=>{
      const style=getComputedStyle(el);
      return style.outlineStyle!=='none'&&parseFloat(style.paddingInlineStart)+parseFloat(style.outlineOffset)>=4;
    })).toBe(true);
    expect(await panel.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  }
  await page.getByRole('button',{name:'Pause display'}).click();
  await expect(panel.getByText(/Display offline/)).toHaveCount(2);
});

test('paired paper books filter carry-in trades, expire stale marks and keep realized P&L',async({page})=>{
  const now=Date.now();
  await page.clock.install({time:now});
  const rows=Array.from('ABCDEFGHIJKL',arm=>({arm,attempts:0,fills:0,pending:0,open:0,closed:0,
    wins:0,net_cents:0,drawdown_cents:0,latest:null}));
  const common={status:'MONITORING',updated_ms:now,ready:4,setups:3,order_authority:false,diagnostic_only:true,
    reviewers:{ml:{count:0,approvals:0,errors:0,latency_ms:null}}};
  const trade={symbol:'EURUSD',side:'SELL',opened_ms:now-500,closed_ms:null,mark_ms:now,cents:32};
  function trades(arm:string,early:boolean){
    if(early&&(arm==='F'||arm==='G')){
      const missing={...trade,cents:null,mark_ms:null};
      const priced={...trade,opened_ms:now-1800,mark_ms:now-1600};
      return [{...missing,symbol:'AUDUSD',opened_ms:now-4000},arm==='F'?priced:missing];
    }
    if(arm!=='A')return [];
    return early?[{...trade,opened_ms:now-4000}]:
      [trade,{...trade,symbol:'GBPUSD',closed_ms:now-5,mark_ms:null,cents:-10}];
  }
  const book=(early:boolean)=>({...common,started_ms:now-(early?5000:3000),
    rows:rows.map(r=>({arm:r.arm,priced:!early||!['A','F','G'].includes(r.arm),pending:0,
      counts:{passed:7,reserved:1,cancelled:0,no_retest:5,invalidated:0,stale:1},trades:trades(r.arm,early)}))});
  const paired={...common,current:book(true),trained:book(false)};
  await page.route('**/markets/agents/live-ai',r=>{
    expect(r.request().method()).toBe('GET');
    return r.fulfill({json:{...common,now,scans:0,pending:0,open:0,fills:0,markets:[],decisions:[],overnight:{...common,rows,paired}}});
  });
  await page.goto('/?agentLive=1');
  const panel=page.getByRole('region',{name:'Current and trained paper agents'});
  const summaries=panel.locator('summary');
  await expect(summaries).toHaveCount(12);
  const values=summaries.first().locator('.pp-values');
  await expect(values.first()).toContainText('1 / 0');
  await expect(values.first().locator('strong')).toHaveText('Unpriced');
  await expect(values.last()).toContainText('1 / 1');
  await expect(values.last().locator('strong')).toHaveText('$0.22');
  await summaries.nth(2).click();
  const diagnostics=panel.locator('details[open] .pp-checks').first();
  await expect(diagnostics).toBeVisible();
  await expect(diagnostics).toContainText('7 filter passes');
  await expect(diagnostics).toContainText('5 expired without a retest');
  await summaries.first().click();
  await expect(panel.getByText('GBPUSD · SELL')).toBeVisible();
  const mixed=summaries.nth(5).locator('.pp-values').first();
  await expect(mixed.locator('strong')).toHaveText('Unpriced');
  await panel.getByRole('button',{name:'Shared window'}).click();
  await expect(mixed).toContainText('1 / 0');
  await expect(mixed.locator('strong')).toHaveText('$0.32');
  await expect(summaries.nth(6).locator('.pp-values').first().locator('strong')).toHaveText('Unpriced');
  await expect(panel.locator('details[open]').getByText('1 earlier open position excluded')).toBeVisible();
  await expect(values.first()).toContainText('0 / 0');
  await expect(values.first().locator('strong')).toHaveText('$0.00');
  await expect(values.last()).toContainText('1 / 1');
  // A backwards host step can put the snapshot in the future while the quote is still in the past.
  await page.clock.pauseAt(new Date(now+60000));
  await page.clock.setSystemTime(now-1500);
  await page.clock.fastForward(600);
  await expect(mixed.locator('strong')).toHaveText('Unpriced');
  await page.clock.fastForward(1600);
  await expect(mixed.locator('strong')).toHaveText('$0.32');
  await page.clock.fastForward(12000);
  await expect(mixed.locator('strong')).toHaveText('Unpriced');
  await expect(values.last().locator('strong')).toHaveText('Unpriced');
  await expect(values.last()).toContainText('−$0.10');
  await page.setViewportSize({width:390,height:900});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth)).toBeLessThanOrEqual(2);
});
