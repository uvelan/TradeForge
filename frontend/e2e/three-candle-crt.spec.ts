import {expect, test} from '@playwright/test';

test('EURUSD forward registration persists, exports both paper feeds and stops',async({page})=>{
  await page.goto('/');
  const panel=page.getByRole('region',{name:'Three-Candle CRT'});
  const open=async()=>{
    await page.getByRole('button',{name:'Strategy Lab',exact:true}).click();
    await panel.getByRole('button',{name:'EURUSD forward'}).click();
  };
  await open();
  await expect(panel.getByText(/Paper only. No broker orders/)).toBeVisible();
  await expect(panel.getByText(/0.5 pip per closed trade/)).toBeVisible();
  await expect(panel.getByLabel('Tick archive')).toHaveCount(0);
  await panel.getByRole('button',{name:/Start (new )?paper test/}).click();
  await expect(panel.getByRole('status')).toContainText('Monitoring');
  await page.reload();
  await open();
  const table=panel.getByRole('table',{name:'EURUSD · Forward results'});
  await expect(table).toContainText('MetaQuotes Demo');
  await expect(table).toContainText('Exness Standard');
  await expect(panel.getByText('No scored sessions yet')).toHaveCount(2);
  await page.route('**/three-candle-crt/forward',route=>route.fulfill({
    status:409,json:{detail:'Cannot verify the EURUSD forward receipts.'}
  }),{times:1});
  await panel.getByRole('button',{name:'Refresh latest'}).click();
  await expect(panel.getByRole('status')).toContainText('Status unavailable');
  await expect(panel.getByRole('button',{name:'Download forward evidence'})).toBeDisabled();
  await expect(panel.getByRole('button',{name:'Stop paper test'})).toBeEnabled();
  await panel.getByRole('button',{name:'Refresh latest'}).click();
  await expect(panel.getByRole('status')).toContainText('Monitoring');
  const download=page.waitForEvent('download');
  await panel.getByRole('button',{name:'Download forward evidence'}).click();
  expect((await download).suggestedFilename()).toContain('EURUSD-forward-');
  await panel.getByRole('button',{name:'Stop paper test'}).click();
  await expect(panel.getByRole('status')).toContainText('Stopped');
  await expect(panel.getByRole('button',{name:'Start new paper test'})).toBeVisible();
});

test('EURUSD paper results distinguish pending quotes and show the cost once',async({page})=>{
  const summary={setups:1,confirmed:1,fills:1,closed:1,win_pct:100,net_r:1.95,drawdown_r:0};
  const stamp='2026-12-22T22:10:00Z';
  const feed={next_day:'2026-12-22',due:stamp,summary,cases:[{session:'2026-12-21',start:1797336000,
    status:'target',fill_ms:1797339601042,spread:12,gross_points:200,points:195,r:1.95,exit_price:107485}]};
  await page.route('**/three-candle-crt/forward',route=>route.fulfill({json:{
    runs:['new'],run:'new',first_day:'2026-12-21',registered:'2026-12-18T18:30:00Z',
    feeds:{mt5:feed,exness:{...feed,summary:{...summary,closed:0,fills:0,net_r:0,win_pct:null},
      cases:[],pending:{reason:'Waiting for Exness archive.',retry_at:1797339601}}}}}));
  await page.goto('/');
  await page.getByRole('button',{name:'Strategy Lab',exact:true}).click();
  const panel=page.getByRole('region',{name:'Three-Candle CRT'});
  await panel.getByRole('button',{name:'EURUSD forward'}).click();
  await expect(panel.getByText(/Waiting for Exness archive/)).toBeVisible();
  const results=panel.getByRole('table',{name:'Research evidence'});
  for(const text of ['1.2','0.5','19.5','1.07485'])await expect(results.getByRole('cell',{name:text,exact:true})).toBeVisible();
  await panel.getByRole('button',{name:'Exness Standard'}).click();
  await expect(results).toHaveCount(0);
});

test('New York reversal compares both entry clocks and resets results on a cost change',async({page})=>{
  await page.route('**/three-candle-crt/ny-reversal',async route=>{
    const request=route.request().postDataJSON();
    expect(request).toMatchObject({symbol:'EURUSD',broker:'exness',extra_cost_points:5});
    expect(request.frames).toBeUndefined();
    expect(request).toMatchObject({require_daily:false,first_hour:6,smt_reference:'hourly',use_fvg:true});
    const row={
      summary:{setups:1,confirmed:1,fills:1,closed:1,win_pct:100,net_r:1.937,drawdown_r:0},
      cases:[{session:'2026-12-15',start:1797336000,status:'target',trigger:'MSS',clock:'NY AM',
        armed_ms:1797339601041,fill_ms:1797339601042,direction:'long',entry:107327,stop:107248,target:107485,r:1.937}]};
    await route.fulfill({json:{request,feed:'exness:standard',peer:'GBPUSD',version:'test',
      variants:{intrabar:row,close:{summary:{...row.summary,closed:0,fills:0},cases:[]}},reference:row}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Strategy Lab',exact:true}).click();
  const panel=page.getByRole('region',{name:'Three-Candle CRT'});
  await panel.getByRole('button',{name:'NY reversal',exact:true}).click();
  await panel.getByLabel('Tick archive').selectOption('exness');
  await panel.getByRole('combobox',{name:'Pair',exact:true}).selectOption('EURUSD');
  await expect(panel.getByText(/SMT with GBPUSD/)).toBeVisible();
  await panel.getByRole('button',{name:'Compare entries'}).click();
  await expect(panel.getByRole('table',{name:'Research evidence'})).toContainText('1.07485');
  await expect(panel.getByRole('table',{name:'Research evidence'})).toContainText('13:00:01.041');
  await expect(panel.getByRole('table',{name:'Research evidence'})).toContainText('13:00:01.042');
  await expect(panel.getByRole('table',{name:/EURUSD · New York reversal/})).toContainText('1.94');
  const download=page.waitForEvent('download');
  await panel.getByRole('button',{name:'Download NY evidence'}).click();
  expect((await download).suggestedFilename()).toContain('CRT-NY-exness-EURUSD');
  await panel.getByRole('button',{name:'M5 candle close'}).click();
  await expect(panel.getByText(/No fills/)).toBeVisible();
  await panel.getByRole('button',{name:'Original session rules'}).click();
  await expect(panel.getByRole('table',{name:'Research evidence'})).toContainText('1.07485');
  await panel.getByLabel('Extra round-trip cost').selectOption('10');
  await expect(panel.getByRole('table')).toHaveCount(0);
  await panel.getByLabel('SMT reference').selectOption('session');
  await expect(panel.getByLabel('First sweep hour (NY)')).toHaveValue('7');
  await panel.getByLabel('Require daily sweep').check();
  await expect(panel.getByRole('table')).toHaveCount(0);
});

test('CRT compares confirmations, shows gaps and discards stale results on edit',async({page})=>{
  const summary={setups:2,confirmed:1,fills:1,closed:1,win_pct:100,net_r:1.5,drawdown_r:0,profit_factor:null,pips:15};
  const example={start:1736949600,direction:'long',key:125000,first:{l:124990,h:125500},raid:{c:125050},
    stop:124970,target:125500,entry:125100,fill_ms:1736950600000,exit_price:125500,status:'target',r:1.5};
  await page.route('**/three-candle-crt/backtest',async route=>{
    const request=route.request().postDataJSON();
    expect(request).toMatchObject({frames:'H4/M15',symbol:'GBPUSD',broker:'mt5',phase2:false});
    await route.fulfill({json:{request,version:'test',feed:'test',manifest_sha256:'a'.repeat(64),
      coverage:{quotes:300,slots:8,gaps:1,history_ready:5},
      branches:{MSS:{summary,cases:[example,{...example,start:1736964000,fill_ms:undefined,status:'data_gap',r:undefined}]},
        CISD:{summary:{...summary,closed:0,win_pct:null},cases:[{...example,status:'unresolved_fill',r:undefined}]}}}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Strategy Lab',exact:true}).click();
  const panel=page.getByRole('region',{name:'Three-Candle CRT'});
  await panel.getByLabel('Compare entry zones',{exact:false}).uncheck();
  await panel.getByLabel('Range → entry').selectOption('H4/M15');
  await panel.getByRole('button',{name:'Backtest CRT'}).click();
  await expect(panel.getByRole('table',{name:'Three-candle results'})).toContainText('1.50');
  await expect(panel.getByText('Quote gap',{exact:true})).toHaveCount(0);
  await panel.getByLabel('Include unfilled setups').check();
  await expect(panel.getByText('Quote gap',{exact:true})).toBeVisible();
  await panel.getByRole('button',{name:'CISD ledger'}).click();
  await expect(panel.getByText('Unresolved fill',{exact:true})).toBeVisible();
  const download=page.waitForEvent('download');
  await panel.getByRole('button',{name:'Download evidence JSON'}).click();
  expect((await download).suggestedFilename()).toContain('GBPUSD-H4-M15');
  await panel.getByRole('combobox',{name:'Pair',exact:true}).selectOption('AUDUSD');
  await expect(panel.getByRole('table')).toHaveCount(0);
});

test('Phase 2 shows paired results and the source zone for each confirmation',async({page})=>{
  const summary={setups:1,confirmed:1,fills:1,closed:1,win_pct:100,net_r:1.5,drawdown_r:0,profit_factor:null,pips:15};
  const example={start:1736949600,direction:'long',key:125000,first:{l:124990,h:125500},raid:{c:125050},
    stop:124970,target:125500,entry:125100,fill_ms:1736953600000,exit_price:125500,status:'target',r:1.5};
  const baseline={summary,cases:[example]};
  const branch={summary:{...summary,armed:1,matched_closed:1,matched_delta_r:0.25,net_r:1.75},
    cases:[{...example,r:1.75,armed:1736953200,zone:{lower:125090,upper:125100,formed:1736951400,
      failed:1736953200,structure:'BOS',failure_break:'MSS'}}]};
  const models={FVG:branch,OB:branch,IFVG:branch,BREAKER:branch};
  await page.route('**/three-candle-crt/backtest',async route=>{
    const request=route.request().postDataJSON();
    expect(request).toMatchObject({phase2:true,symbol:'NZDUSD',extra_cost_points:5});
    await route.fulfill({json:{request,version:'crt',zone_version:'zones',feed:'test',manifest_sha256:'a'.repeat(64),
      coverage:{quotes:300,slots:8,gaps:0,history_ready:8},
      branches:{MSS:baseline,CISD:baseline},entries:{MSS:models,CISD:models}}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Strategy Lab',exact:true}).click();
  const panel=page.getByRole('region',{name:'Three-Candle CRT'});
  await panel.getByRole('combobox',{name:'Pair',exact:true}).selectOption('NZDUSD');
  await panel.getByLabel('Extra round-trip cost').selectOption('5');
  await panel.getByRole('button',{name:'Backtest CRT'}).click();
  await expect(panel.getByText(/archived spread \+ 0.5 pip/)).toBeVisible();
  await expect(panel.getByRole('table',{name:'Three-candle results'}).getByRole('row')).toHaveCount(6);
  await panel.getByRole('button',{name:'Breaker block',exact:true}).click();
  await expect(panel.getByText(/\+0.25R relative to the level retest/)).toBeVisible();
  await panel.getByRole('button',{name:'CISD ledger'}).click();
  const table=panel.getByRole('table',{name:'CISD three-candle ledger'});
  await expect(table).toContainText('1.25090 – 1.25100');
  await expect(table).toContainText('BOS → MSS');
  await panel.getByRole('button',{name:'Level retest'}).click();
  await expect(table).not.toContainText('BOS → MSS');
});

test('Phase 3 ties a prior peer event to a later child entry and clears stale results',async({page})=>{
  const summary={setups:1,confirmed:1,fills:1,closed:1,win_pct:100,net_r:1.25,drawdown_r:0,profit_factor:null,pips:10};
  const example={start:1736949600,direction:'long',key:125000,first:{l:124990,h:125500},raid:{c:125050},
    stop:124970,target:125500,entry:125100,fill_ms:1736953600000,status:'target',r:1.25};
  const original={summary,cases:[example]};
  const child={summary:{...summary,same_entry_closed:1,same_entry_delta_r:0.5,net_r:1.75},
    cases:[{...example,r:1.75,intermediate:1736951400,confirmed:1736951580,
      smt:{event:{confirmed_at:1736950500,leader:'comparison'}}}]};
  const group=(branch:typeof original)=>({LEVEL:branch,FVG:branch,OB:branch,IFVG:branch,BREAKER:branch});
  await page.route('**/three-candle-crt/backtest',async route=>{
    const request=route.request().postDataJSON();
    expect(request).toMatchObject({phase2:true,phase3:true,frames:'H4/M15',child_frame:'M3'});
    await route.fulfill({json:{request,version:'crt',feed:'test',manifest_sha256:'a'.repeat(64),
      coverage:{quotes:300,slots:8,gaps:0,history_ready:8},peer:{symbol:'EURUSD',available:true},child_frame:'M3',
      branches:{MSS:original,CISD:original},entries:{MSS:group(original),CISD:group(original)},
      confluence:{BOTH:{MSS:group(child),CISD:group(child)}}}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Strategy Lab',exact:true}).click();
  const panel=page.getByRole('region',{name:'Three-Candle CRT'});
  await panel.getByLabel('Range → entry').selectOption('H4/M15');
  await panel.getByLabel('Compare confirmation filters').check();
  await panel.getByRole('button',{name:'Backtest CRT'}).click();
  await panel.getByRole('button',{name:'SMT + third timeframe'}).click();
  const summaryTable=panel.getByRole('table',{name:'Three-candle results'});
  await expect(summaryTable).toContainText('M3 level');
  await expect(summaryTable).toContainText('1.25');
  await expect(summaryTable).toContainText('1.75');
  await expect(panel.getByRole('table',{name:'MSS three-candle ledger'})).toContainText('EURUSD');
  await panel.getByRole('combobox',{name:'Third timeframe'}).selectOption('M1');
  await expect(summaryTable).toHaveCount(0);
  await expect(panel.getByLabel(/Compare confirmation filters.*M1$/)).toBeChecked();
  await panel.getByLabel('Tick archive').selectOption('exness');
  await expect(panel.getByText(/Exness has no matching/)).toBeVisible();
  await expect(summaryTable).toHaveCount(0);
  await panel.getByLabel('Compare entry zones').uncheck();
  await expect(panel.getByLabel('Compare confirmation filters')).toHaveCount(0);
});

test('Session windows, combined entries and the chart journal stay separate',async({page})=>{
  const row={summary:{setups:1,confirmed:1,fills:1,closed:1,win_pct:100,net_r:1.25,drawdown_r:0,pips:15,outcomes:{target:1}},
    cases:[{session:'2025-01-15',start:1736949600,direction:'long',fill_ms:1736953600000,status:'target',r:1.25}]};
  await page.route('**/three-candle-crt/sessions',async route=>{
    await route.fulfill({json:{feed:'test',request:route.request().postDataJSON(),
      studies:[{...row,clock:'SB AM',mode:'CISD',model:'Strict'}]}});
  });
  await page.route('**/three-candle-crt/backtest',async route=>{
    const request=route.request().postDataJSON();
    expect(request).toMatchObject({phase2:true,phase3:true,expanded:true,child_frame:'M5'});
    await route.fulfill({json:{request,version:'crt',feed:'test',manifest_sha256:'a'.repeat(64),
      coverage:{quotes:300,slots:8,gaps:0,history_ready:8},branches:{MSS:row},entries:{MSS:{FVG:row,OB:row,IFVG:row,BREAKER:row}},
      peer:{available:true,symbol:'EURUSD'},confluence:{BOTH:{MSS:{FVG:row}}},comparisons:{MSS:{'All phases':row}}}});
  });
  await page.route('**/three-candle-crt/examples',async route=>route.fulfill({json:{items:[
    {label:'HW-10 pp. 1–2',instrument:'EURUSD',family:'D SMT',related_word_rules:'W12',readiness:'Peer only'},
    {label:'HW-11 pp. 3–4',instrument:'NZDUSD',family:'D SMT',related_word_rules:'W12',readiness:'Peer only'},
  ]}}));
  await page.route('**/api/journal',async route=>{
    const note=route.request().postDataJSON();
    expect(note).toMatchObject({kind:'CHART',tags:['mytreade','W12']});
    expect(note.content).toContain('Observed sweep');
    expect(note.signal_reference).toBeUndefined();
    await route.fulfill({json:{id:'CHART-00001'}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Strategy Lab',exact:true}).click();
  const panel=page.getByRole('region',{name:'Three-Candle CRT'});
  await panel.getByRole('button',{name:'Sessions',exact:true}).click();
  await panel.getByRole('button',{name:'Backtest sessions'}).click();
  await expect(panel.getByRole('button',{name:'SB AM · Strict'})).toBeVisible();
  await panel.getByRole('button',{name:'Combined filters',exact:true}).click();
  await expect(panel.getByRole('table')).toHaveCount(0);
  await panel.getByRole('button',{name:'Run combined filters'}).click();
  const table=panel.getByRole('table',{name:'Combined studies · MSS'});
  await table.getByRole('button',{name:'All filters'}).click();
  await expect(panel.getByRole('table',{name:'Research evidence'})).toContainText('2025-01-15');
  await panel.getByText(/Review chart examples/).click();
  await panel.getByLabel('Search chart examples').fill('EURUSD');
  await expect(panel.getByText('Peer only')).toBeVisible();
  await panel.getByLabel('Review note',{exact:true}).fill('Observed sweep');
  await panel.getByLabel('Search chart examples').fill('NZDUSD');
  await expect(panel.getByLabel('Review note',{exact:true})).toHaveValue('');
  await panel.getByLabel('Search chart examples').fill('EURUSD');
  await expect(panel.getByLabel('Review note',{exact:true})).toHaveValue('Observed sweep');
  await panel.getByRole('button',{name:'Save chart note'}).click();
  await expect(panel.getByText(/Saved to journal/)).toBeVisible();
});

test('All phases explains when the requested dates lack peer candles',async({page})=>{
  const row={summary:{setups:0,confirmed:0,fills:0,closed:0,net_r:0,drawdown_r:0,pips:0,win_pct:null},cases:[]};
  await page.route('**/three-candle-crt/backtest',async route=>{
    await route.fulfill({json:{request:route.request().postDataJSON(),version:'crt',feed:'test',
      manifest_sha256:'a'.repeat(64),coverage:{quotes:300,slots:8,gaps:0,history_ready:8},
      branches:{MSS:row},entries:{MSS:{FVG:row,OB:row,IFVG:row,BREAKER:row}},
      peer:{available:false,symbol:'EURUSD'},confluence:{},comparisons:{MSS:{}}}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Strategy Lab',exact:true}).click();
  const panel=page.getByRole('region',{name:'Three-Candle CRT'});
  await panel.getByRole('button',{name:'Combined filters',exact:true}).click();
  await panel.getByRole('button',{name:'Run combined filters'}).click();
  await expect(panel.getByText(/EURUSD history unavailable for these dates/)).toBeVisible();
  await expect(panel.getByRole('table',{name:/Combined studies/})).toContainText('Level retest');
});
