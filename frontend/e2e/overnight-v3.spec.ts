import { expect, test } from '@playwright/test';

test('overnight comparisons remain separate and read only', async ({page})=>{
  const now=Date.now();
  await page.clock.install({time:now});
  const rows=Array.from('ABCDEFGHIJKL',arm=>({arm,attempts:0,fills:0,pending:0,open:0,closed:0,
    wins:0,net_cents:0,drawdown_cents:0,latest:null}));
  const common={status:'MONITORING',updated_ms:now,ready:4,setups:0,order_authority:false,
    diagnostic_only:true,reviewers:{ml:{count:0,approvals:0,errors:0,latency_ms:null}}};
  await page.route('**/markets/agents/live-ai',route=>{
    expect(route.request().method()).toBe('GET');
    return route.fulfill({json:{...common,now,scans:0,pending:0,open:0,fills:0,markets:[],decisions:[],
      comparison:{...common,rows:rows.slice(0,6)},overnight:{...common,
        reviewers:{...common.reviewers,quant:{count:3,approvals:0,errors:0,waiting_history:3,latency_ms:0}},
        rows:rows.map(row=>row.arm==='A'?{...row,open:1,floating_cents:-23,mark_ms:now,closed:1,net_cents:145}:
          row.arm==='J'?{...row,open:1,floating_cents:null,mark_ms:null}:row.arm==='H'?{...row,latest:{at:now,symbol:'AUDUSD',status:'BLOCKED',
          reason:'H_INVALID_VOTE',detail:'quant: vote error'}}:row)}}});
  });
  await page.goto('/?agentLive=1');
  const panel=page.getByRole('region',{name:'Overnight research · 12 paper books'});
  const ledger=panel.locator(':scope > .ag-ledger');
  await expect(ledger.locator('tbody tr td:first-child b')).toHaveText(Array.from('ABCDEFGHIJKL'));
  expect(await ledger.evaluate(el=>el.scrollHeight-el.clientHeight)).toBeLessThanOrEqual(1);
  await expect(panel.getByText('Realized P&L',{exact:true})).toBeVisible();
  await expect(panel.getByText('Floating P&L',{exact:true})).toBeVisible();
  const floating=ledger.locator('tbody tr td:nth-child(2)');
  await expect(floating).toHaveText(['−$0.23',...Array(8).fill('$0.00'),'Unpriced','$0.00','$0.00']);
  await expect(ledger.locator('tbody tr td:nth-child(3)').first()).toHaveText('$1.45');
  await page.clock.fastForward(11000);
  await expect(floating.first()).toHaveText('Unpriced');
  await expect(ledger.locator('tbody tr td:nth-child(3)').first()).toHaveText('$1.45');
  await expect(panel.getByText(/AUDUSD · awaiting settled history/)).toBeVisible();
  await expect(panel.getByText(/3 awaiting settled history/)).toBeVisible();
  await expect(panel.getByText(/Prior performance weights/)).toBeVisible();
  await expect(panel.getByRole('button')).toHaveCount(0);
  await expect(page.getByRole('region',{name:'FX paper comparison'}).locator('tbody tr')).toHaveCount(6);
  await page.setViewportSize({width:390,height:900});
  await expect(panel.getByText(/No broker orders/)).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth-window.innerWidth)).toBeLessThanOrEqual(2);
});
