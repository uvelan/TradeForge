import {test,expect} from '@playwright/test';

test('journal filters a tagged question without classifying it as a pass',async({page,request})=>{
  const content='Journal filter acceptance '+Date.now();
  const created=await request.post('/research/api/journal',{data:{kind:'Q',title:'Question about the replay',content,tags:['no-trade']}});
  expect(created.status()).toBe(201);
  const {id}=await created.json();
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.page','journal'));
  await page.goto('/');
  await page.getByLabel('Search journal').fill(content);
  await expect(page.locator('.journal-item')).toHaveCount(1);
  await expect(page.locator('.journal-item')).toContainText(id);
  await expect(page.locator('.journal-item')).not.toContainText('Pass ·');
  await page.getByRole('combobox',{name:'Filter by category',exact:true}).selectOption('Q');
  await expect(page.locator('.journal-item')).toContainText(id);
  await page.getByLabel('Search journal').fill(content+' missing');
  await expect(page.getByText('No entries match these filters.')).toBeVisible();
});
