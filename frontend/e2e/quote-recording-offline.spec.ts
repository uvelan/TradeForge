import {expect, test} from '@playwright/test';

test('missing MT5 leaves a visible outage with no fabricated quotes',async ({page})=>{
  await page.goto('/');
  await page.getByRole('button',{name:'Data Library',exact:true}).click();
  const panel=page.locator('.quote-recorder');
  await panel.getByRole('button',{name:'Start recording'}).click();
  await expect(panel.getByText('FAILED',{exact:true})).toBeVisible();
  await expect(panel.getByText(/No quotes for three polls/)).toBeVisible();
  await expect(panel.getByText(/6 observations · 6 unavailable/)).toBeVisible();
  await expect(panel.getByRole('table').getByText('UNAVAILABLE',{exact:true})).toHaveCount(2);
  await expect(panel.getByRole('button',{name:'Start recording'})).toBeEnabled();
});
