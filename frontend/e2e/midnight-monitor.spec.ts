import {expect, test} from '@playwright/test';

test('paper validation separates the two samples and clears results on verification failure', async ({page})=>{
  const score={orders:1,filled:1,closed:1,days:1,wins:1,stale:0,unresolved:0,net:2,drawdown:0,win_pct:100};
  const requests:string[]=[];
  await page.route('**/research/api/midnight-monitor/performance?*',async route=>{
    const params=new URL(route.request().url()).searchParams;
    requests.push(route.request().method());
    if(params.get('broker')==='dukascopy')
      return route.fulfill({status:409,json:{detail:'Paper verification failed.'}});
    const historical=params.get('scope')==='historical';
    return route.fulfill({json:{
      sessions:historical?1:0,complete:historical?1:0,last:historical?'2024-08-07':null,
      next_session:'2026-12-17',waiting:true,peers:['exness'],missing:[],review:[],stops:{},review_days:30,
      scores:Object.fromEntries(['control','forward','continuation','regime','confirmed','paper'].map(k=>[k,score])),
      ledger:[],confirmed:[],
      portfolio:{accepted:historical?1:0,blocked:0,closed:historical?1:0,drawdown_usd:0,
                 equity_usd:historical?10085:10000,weekly_limit_usd:100,drawdown_limit_usd:200,ledger:[]}
    }});
  });
  await page.goto('/?midnight=GBPUSD/2024-08-07/adaptive&paperMonitor=1');
  const panel=page.getByRole('region',{name:'Midnight paper validation'});
  await expect(panel).toContainText('$10,085.00');
  await panel.getByRole('combobox',{name:'Sample'}).selectOption('prospective');
  await expect(panel).toContainText('0 sessions');
  await expect(panel).toContainText('$10,000.00');
  await expect(panel.getByRole('table')).toHaveCount(0);
  await panel.getByRole('combobox',{name:'Broker'}).selectOption('dukascopy');
  await expect(panel.getByRole('alert')).toContainText('verification failed');
  await expect(panel).not.toContainText('$10,000.00');
  await panel.getByRole('button',{name:'Return to replay'}).click();
  await expect(page.getByRole('button',{name:'Paper validation'})).toBeVisible();
  expect(new Set(requests)).toEqual(new Set(['GET']));
});

test('paper validation keeps the broker from the linked replay while the archive list loads', async ({page})=>{
  const run='b'.repeat(64);
  await page.route('**/research/api/midnight/runs',route=>route.fulfill({json:[
    {id:run,variant:'adaptive',label:'Exness Standard 2021 to 2026'}
  ]}));
  const reads:string[]=[];
  await page.route('**/research/api/midnight-monitor/performance?*',route=>{
    const broker=new URL(route.request().url()).searchParams.get('broker')!;
    reads.push(broker);
    return route.fulfill({status:409,json:{detail:'Broker '+broker}});
  });
  await page.goto('/?midnight=GBPUSD/2024-08-07/adaptive&paperMonitor=1&run='+run);
  const panel=page.getByRole('region',{name:'Midnight paper validation'});
  await expect(panel.getByRole('alert')).toHaveText('Broker exness');
  expect(new Set(reads)).toEqual(new Set(['exness']));
});
