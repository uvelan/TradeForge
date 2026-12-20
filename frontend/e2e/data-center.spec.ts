import {expect,test} from '@playwright/test';

test('training locks sync, polls progress and exposes test results on mobile',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  let phase='idle';
  const model={name:'Gold',symbols:['XAUUSD'],percent:60,stage:'Fitting',iteration:12,rows:3000,excluded:2};
  const done={...model,stage:'Complete',percent:100,splits:{train:2000,validation:500,test:500},
    result:{accuracy:.53,baseline:.5,trades:20,wins:8,mean_bps:-1.25,gross_bps:.25,logloss:.69},
    monthly:[{month:'2025-01',trades:20,mean_bps:-1.25}]};
  await page.route('**/markets/data-center',route=>route.fulfill({json:{
    start:'2020-02-01',end:'2025-01-31',india:[],contracts:[],job:{},collector:{},total:1,
    months:['2025-01'],rows:[{symbol:'XAUUSD',months:['2025-01'],ticks:60,bars:1,missing:[],alternate:[],failures:[]}],
    training:phase==='idle'?{}:{running:phase==='fit',run:'run1',rounds:150,test:'2024-02-01',
      end:'2025-01-31',models:[phase==='fit'?model:done]}
  }}));
  await page.route('**/markets/data-center/train',r=>{phase='fit';return r.fulfill({json:{started:true}})});
  await page.goto('/?dataCenter');
  await page.getByRole('button',{name:'Train models'}).click();
  await expect(page.getByRole('progressbar')).toHaveAttribute('value','60');
  await expect(page.getByRole('button',{name:'Sync now'})).toBeDisabled();
  phase='done';
  const training=page.getByRole('region',{name:'Model training'});
  await expect(training).toContainText('53.00%');
  await expect(training).toContainText('-1.25 bp');
  await training.getByText('Model details',{exact:false}).first().click();
  await expect(training.getByRole('table')).toContainText('2025-01');
  expect(await training.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
  await expect(page.getByRole('button',{name:'Sync now'})).toBeEnabled();
});
