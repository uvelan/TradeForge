import {expect,test} from '@playwright/test';

test('live chart monitor follows the paper book and preserves selection during updates',async({page})=>{
  const now=Date.now(),at=Math.floor(now/60000);
  const check={path:[60,15,5],state:'READY',buy:true,momentum:1.5,confirmed:at-5,trigger:at,
    expires:at+10,zone:'Break retest',lower:107041,upper:107065,selected:true,strategy:'CISD',
    score:-.0521,floor:-.0055,decision:'BELOW_CUTOFF'};
  const fx={symbol:'EURUSD',model:'Forex',eligible:false,cutoff:.015,at:now,bid:107056,ask:107060,
    routes:[check,{path:[15,5,1],state:'WAIT_CONFIRMATION',buy:false,momentum:-.6}]};
  const metal={...fx,symbol:'XAUUSD',model:'Gold',routes:[{path:[240,60,15],state:'DATA_GAP'},
    {path:[60,15,1],state:'READY',filter:'NO_PATTERN'}]};
  let polls=0,phase='start';
  await page.route('**/markets/agents/live-ai',route=>{
    expect(route.request().method()).toBe('GET');
    polls++;
    if(phase==='error')return route.fulfill({status:503,json:{detail:'Book unavailable'}});
    const event={...check,model:'Forex',symbol:'EURUSD',cutoff:.015,decided_ms:now};
    return route.fulfill({json:{status:'MONITORING',now,updated_ms:phase==='stale'?now-50000:now,
      scan_ms:now,scans:polls,pending:0,open:1,fills:1,diagnostic_only:true,order_authority:false,
      reversal:{status:'MONITORING',updated_ms:now,latest:{hour:at,state:'WAIT_CISD',level:106748,
        lower:106730,upper:106773,side:1},studies:[{feed:'exness:standard',passed:false,
        qualified:0,trades:7,net_r:-.67,stress_r:-1.54}]},
      candidate:{status:'MONITORING',updated_ms:now,latest:{hour:at,state:'REJECTED',filter:'NO_M5_PAUSE'}},
      discovery:{status:'MONITORING',updated_ms:now,latest:{hour:at,state:'SIGNAL',signal_ms:now,
        wick:true,smt_source:'PRIOR_H1',origin_ms:now-400000,raid_ms:now-30000}},
      persistence:{status:'MONITORING',updated_ms:now,history_sessions:260,
        latest:{hour:at,state:'REJECTED',filter:'LOW_PERSISTENCE',history_pool:250,history_count:100,
          history_hits:2,history_stops:42,history_rate:.02,clock_rate:.04,history_stress:-.266},
        studies:[{feed:'exness:standard',passed:false,qualified:0,trades:0,net_r:0,stress_r:0}]},
      momentum:{status:'MONITORING',updated_ms:now,latest:{hour:at,state:'REJECTED',filter:'SLOW_10M',
        required_pace:3.29,pace1:10.5,pace5:7.1,pace10:2.75,break_target:106944,needed_points:196}},
      structure:{status:'MONITORING',updated_ms:now,latest:{hour:at,state:'REJECTED',filter:'SWEEP_MISMATCH',
        expected_sweep:'GBPUSD',actual_sweep:'EURUSD',eur_move:.21,gbp_move:-.2,eur_distance:.72,gbp_distance:.12}},
      markets:[fx,metal],decisions:[event,{...event,decided_ms:now-600000,score:.04,decision:'PENDING',
        trade:{state:'OPEN',entry:107055,target:107170,stop:107000,filled_ms:now-599000}}]}});
  });
  await page.goto('/?agentLive=1');
  const panel=page.locator('.ai-live');
  await expect(panel.getByRole('status')).toHaveText('Monitoring');
  const reversal=panel.getByRole('region',{name:'London reversal'});
  await expect(reversal).toContainText('CISD 1.06748');
  await expect(reversal).toContainText('Validation failed');
  await expect(reversal).toContainText('0/36 months qualified');
  await reversal.getByRole('button',{name:'Filtered'}).click();
  await expect(reversal).toContainText('First break arrived before a full M5 pause');
  await expect(reversal).not.toContainText('CISD 1.06748');
  await reversal.getByRole('button',{name:'Structure'}).click();
  await expect(reversal).toContainText('Expected sweep GBP/USD');
  await expect(reversal).toContainText('Observed EUR/USD');
  await expect(reversal).toContainText('The other pair swept its H1 reference');
  await expect(reversal).toContainText('GBP/USD 0.12 / -0.20');
  await expect(reversal).not.toContainText('before a full M5 pause');
    await reversal.getByRole('button',{name:'3R pace'}).click();
    await expect(reversal).toContainText('Required 0.329 pips/min');
    await expect(reversal).toContainText('5m 0.710 · 10m 0.275');
    await expect(reversal).toContainText('Ten-minute pace fell short of 3R');
    await expect(reversal).not.toContainText('The other pair swept its H1 reference');
  await reversal.getByRole('button',{name:'Persistence'}).click();
  await expect(reversal).toContainText('3R first 2.0% · Same time 4.0%');
  await expect(reversal).toContainText('2 targets · 42 stops · 56 time exits');
  await expect(reversal).toContainText('3R hits did not cover stop losses');
  await expect(reversal).toContainText('No performance estimate');
  await expect(reversal).not.toContainText('Ten-minute pace fell short');
  await reversal.getByRole('button',{name:'Discovery'}).click();
  await expect(reversal).toContainText('Intrabar wick reversal');
  await expect(reversal).toContainText('SMT reference · Previous H1');
  await expect(reversal).toContainText('M5 origin');
  await expect(reversal).not.toContainText('No performance estimate');
  await reversal.getByRole('button',{name:'Original'}).click();
  await expect(reversal).toContainText('CISD 1.06748');
  await expect(panel.getByText('Key area 1.07041 – 1.07065')).toBeVisible();
  await expect(panel.getByText('Paper position open')).toBeVisible();
  await expect(panel.getByText(/Stop 1.07000/)).toBeVisible();
  await expect(panel.getByRole('region',{name:'Chart analysis'}).locator('.ai-verdict')).toContainText('below the saved model cutoff');
  await panel.getByRole('button',{name:/Inspect M15/}).click();
  await expect(panel.getByRole('region',{name:'Chart analysis'}).locator('.ai-verdict')).toContainText('Waiting for a break');
  await expect.poll(()=>polls,{timeout:10000}).toBeGreaterThan(1);
  await expect(panel.getByRole('button',{name:/Inspect M15/})).toHaveAttribute('aria-pressed','true');
  await panel.getByText('XAUUSD',{exact:true}).first().click();
  await expect(panel.getByRole('region',{name:'Chart analysis'}).locator('.ai-verdict')).toContainText('none of the 12 trained patterns');
  await panel.getByRole('button',{name:/Inspect H4/}).click();
  await expect(panel.getByRole('region',{name:'Chart analysis'}).locator('.ai-verdict')).toContainText('missing minutes');
  await panel.getByText('Pause display').click();
  await expect(panel.getByRole('status')).toHaveText('Display paused');
  phase='stale';
  await panel.getByText('Resume display').click();
  await expect(panel.getByRole('status')).toHaveText('Stale heartbeat');
  phase='error';
  await panel.getByLabel('Refresh AI monitor').click();
  await expect(panel.getByRole('alert')).toContainText('Book unavailable');
  await expect(panel.getByRole('status')).toHaveText('Disconnected');
  phase='start';
  await panel.getByLabel('Refresh AI monitor').click();
  await expect(panel.getByRole('status')).toHaveText('Monitoring');
  await panel.getByLabel('Filter model decisions').selectOption('XAUUSD');
  await expect(panel.getByText(/No matching model decisions/)).toBeVisible();
  for(const width of [1440,1024,390]){
    await page.setViewportSize({width,height:850});
    expect(await panel.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  }
  await page.getByRole('group',{name:'Agent views'}).getByText('Overview',{exact:true}).click();
  await expect(page).not.toHaveURL(/agentLive/);
  await page.getByRole('button',{name:'Live AI',exact:true}).click();
  await expect(panel.getByRole('status')).toHaveText('Monitoring');
});
