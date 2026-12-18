import {expect, test} from '@playwright/test';

test.beforeEach(async ({page})=>{
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  await page.goto('/');
  await page.locator('.market-desk').getByRole('button',{name:'Data and practice'}).click();
  await page.locator('.company-history > summary').click();
});

test('issuer evidence keeps the original filing and binds revisions to the selected snapshot',async ({page})=>{
  await page.setViewportSize({width:390,height:844});
  const panel=page.locator('.company-history');
  const suffix=String(Date.now()).slice(-9);
  const issuer_id='SIM-'+suffix;
  const listing={kind:'LISTING',key:'first',venue:'NSE',symbol:'T'+suffix,isin:'INE'+suffix,
    start:'2025-01-01',source:'https://example.org/listing',published:'2025-01-01T09:00:00+05:30'};
  const original={kind:'FILING',key:'FY25',period:'2025-03-31',scope:'CONSOLIDATED',
    frequency:'ANNUAL',currency:'INR',unit:'PAISE',published:'2025-05-01T09:00:00+05:30',
    source:'https://example.org/filing',values:{revenue:120000,net_income:null}};
  await panel.getByText('Import dated records').click();
  const confirm=panel.getByRole('button',{name:'Confirm local import'});
  async function submit(records:unknown[]){
    await panel.getByLabel('Company evidence file').setInputFiles({name:'evidence.json',mimeType:'application/json',
      buffer:Buffer.from(JSON.stringify({issuer_id,records}))});
    await expect(confirm).toBeDisabled();
    await panel.getByRole('checkbox').check();
    const reply=page.waitForResponse(r=>r.url().endsWith('/company-history/import'));
    await confirm.click();
    return await (await reply).json();
  }
  const first=await submit([listing,original]);
  expect(first.added).toBe(2);
  await expect(panel.getByRole('status')).toContainText('2 new records');
  const review=panel.getByRole('button',{name:'Review evidence'});
  await review.click();
  const row=panel.locator('.ch-row').filter({hasText:'consolidated'});
  await row.locator('summary').click();
  await expect(row.getByText('₹1,200.00')).toBeVisible();
  await expect(row.locator('dl > div').filter({hasText:'net income'}).locator('dd')).toHaveText('Unknown');
  const amended={...original,published:'2025-06-01T09:00:00+05:30',values:{revenue:115000},replaces:first.ids[1]};
  const correction=await submit([amended]);
  expect(correction.added).toBe(1);
  await expect(row).toHaveCount(0);
  await review.click();
  await row.locator('summary').click();
  await expect(row.getByText('₹1,150.00')).toBeVisible();
  const revisions=row.getByRole('button',{name:'Inspect revisions'});
  const request=page.waitForRequest(r=>r.url().includes('/company-history/revisions?'));
  await revisions.click();
  expect(new URL((await request).url()).searchParams.get('cursor')).toBe(correction.ids[0]);
  await expect(row.locator('.ch-revisions')).toContainText('₹1,200.00');
  expect(await panel.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await page.route('**/company-history/revisions?*',async route=>{
    const response=await route.fetch();
    const body=await response.json();
    body.records.pop();
    await route.fulfill({json:body});
  });
  await revisions.click();
  await expect(row.getByRole('alert')).toBeVisible();
  await expect(row.locator('.ch-revisions')).toHaveCount(0);
  await panel.getByLabel('Knowledge cutoff (IST)').fill('2025-09-20T12:00');
  await expect(row).toHaveCount(0);
  await review.click();
  await expect(panel.locator('.ch-evidence')).toContainText('unknown issuer');
  await panel.getByLabel('Issuer ID').fill('OTHER');
  await expect(panel.locator('.ch-evidence')).toHaveCount(0);
});

test('filing lesson works without reading or updating the research ledger',async ({page})=>{
  const requests:string[]=[];
  page.on('request',r=>{if(r.url().includes('/company-history'))requests.push(r.url());});
  const lesson=page.locator('.ch-lesson');
  await lesson.locator('summary').click();
  for(const [time,amount] of [['09:03','Unknown'],['09:07','₹1,200.00'],['10:18','₹1,200.00'],['10:22','₹1,150.00']]){
    await lesson.getByRole('button',{name:time}).click();
    await expect(lesson.locator('strong')).toHaveText(amount);
  }
  expect(requests).toEqual([]);
});
