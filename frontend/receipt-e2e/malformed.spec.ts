import {expect,test} from '@playwright/test';

test('a pre-close receipt cannot start a frozen terminal decision',async({page})=>{
  await page.request.post('/research/api/test/saved-mt5-fixture?malformed=true');
  await page.addInitScript(()=>{
    for(const [key,value] of Object.entries({page:'terminal',source:'MT5_SAVED',timeframe:'M1','forex-symbol':'EURUSD','chart-comparison':'none'}))
      localStorage.setItem('tradeforge.workspace.'+key,value);
  });
  await page.goto('/');
  const response=page.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
  await page.getByRole('button',{name:'Bar replay',exact:true}).click();
  expect((await response).status()).toBe(409);
  await expect(page.getByRole('alert').filter({hasText:'precedes candle close'})).toBeVisible();
  await expect(page.getByRole('region',{name:'Historical replay'})).toHaveCount(0);
  expect(await page.evaluate(()=>localStorage.getItem('tradeforge.planner.draft.v1'))).toBeNull();
});
