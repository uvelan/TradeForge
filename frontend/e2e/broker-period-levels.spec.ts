import {expect,test} from '@playwright/test';
import {installProbe} from './workspace-probe';

test('live MT5 period lines roll from Thursday to Friday over the weekend and reject another feed',async({page})=>{
  const day=86400, friday=Date.parse('2026-12-04T00:00:00Z')/1000, monday=friday+3*day;
  const bar=(time:number,high:number,low:number)=>({time,high,low,open:10,close:10});
  const candles=[bar(friday+12*3600,12,8),bar(monday,13,7),bar(monday+300,999,1)];
  const daily=[bar(friday-day,18,4),bar(friday,16,6),bar(monday,999,1)];
  const weekly=[bar(friday-12*day,30,2),bar(friday-5*day,20,3),bar(monday-day,999,1)];
  await installProbe(page);
  await page.clock.setFixedTime(new Date((monday+350)*1000));
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','MT5');
    localStorage.setItem('tradeforge.workspace.indicators-v1',JSON.stringify([{id:'previous_day'},{id:'previous_week'}]));
    Object.assign(window,{EventSource:class extends EventTarget {close(){}}});
  });
  await page.route('**/market/mt5/symbols',r=>r.fulfill({json:[{name:'EURUSD',digits:5}]}));
  let mismatch=false;
  await page.route('**/market/candles?**',r=>{
    const frame=new URL(r.request().url()).searchParams.get('timeframe');
    return r.fulfill({json:{source:'MT5',feed_id:mismatch&&frame==='W1'?'other':'mt5:test',price_basis:'BID',
      timestamp_policy:'UNVERIFIED_TIMESTAMP_DOMAIN',latest_unconfirmed:true,candles:frame==='W1'?weekly:frame==='D1'?daily:candles}});
  });
  await page.goto('/');
  const lines=()=>page.evaluate(()=>Object.fromEntries(window.workspaceProbe.series('.primary-chart .chart-input').flat()
    .filter((s:{title:string})=>s.title.startsWith('previous '))
    .map((s:{title:string;data:{value?:number}[]})=>[s.title,s.data.map(p=>p.value)])));
  const dailyLines={'previous day High':[18,16,16],'previous day Low':[4,6,6]};
  await expect.poll(lines).toEqual({...dailyLines,'previous week High':[30,20,20],'previous week Low':[2,3,3]});
  mismatch=true;
  await page.reload();
  await expect.poll(lines).toEqual(dailyLines);
});
