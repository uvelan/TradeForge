import {test,expect} from '@playwright/test';

test('journal filters use recorded plan fields and distinguish a pass with unknown session',async({page})=>{
  const decisions=[{kind:'Plan',instrument:'GBPUSD',session:'LONDON',setup:'Retest'},{kind:'Pass',instrument:'EURUSD',session:null,setup:null}];
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.page','journal'));
  await page.route('**/research/api/journal',route=>route.fulfill({json:decisions.map((d,i)=>({
    kind:'CHART',id:'CHART-'+i,title:'Decision '+i,content:'Process review',created_at:'2026-11-13T12:00:00Z',
    decision_summary:{...d,cutoff:1794578700,source:'DUKASCOPY_SAVED'}}))}));
  await page.goto('/');
  await page.getByRole('combobox',{name:'Decision',exact:true}).selectOption('Pass');
  await expect(page.getByText('1 of 2 entries')).toBeVisible();
  await expect(page.getByText('Decision 1',{exact:true})).toBeVisible();
  await page.getByRole('combobox',{name:'Session',exact:true}).selectOption('LONDON');
  await expect(page.getByText('No entries match these filters.')).toBeVisible();
  await page.getByRole('combobox',{name:'Decision',exact:true}).selectOption('Plan');
  await expect(page.getByText('Decision 0',{exact:true})).toBeVisible();
  await expect(page.getByText(/Decision cutoff/)).toContainText('DUKASCOPY_SAVED');
});
