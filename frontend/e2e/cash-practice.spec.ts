import {expect,test} from '@playwright/test';

test('cash practice hides outcomes and reopens a scored answer',async({page})=>{
  async function open(){
    await page.goto('/');
    await page.locator('.sidebar').getByText('Agents',{exact:true}).click();
    await page.getByRole('button',{name:'Cash lab',exact:true}).click();
    await page.getByText('Practice a cash decision',{exact:true}).click();
  }
  await open();
  await page.getByRole('button',{name:'Guided example'}).click();
  const drill=page.locator('[data-state=blind]');
  await expect(drill.getByRole('img')).toHaveAccessibleName(/30 bars/);
  await expect(page.getByRole('region',{name:'Drill outcome'})).toHaveCount(0);
  await drill.getByLabel('Trigger').selectOption('insufficient evidence');
  await drill.getByLabel('Invalidation').selectOption('wait for confirmation');
  await drill.getByRole('button',{name:'Submit'}).click();
  const outcome=page.getByRole('region',{name:'Drill outcome'});
  await expect(outcome).toContainText('Score · 100');
  await expect(page.locator('[data-state=revealed]').getByRole('img')).toHaveAccessibleName(/46 bars/);
  await page.goto('/?cashVenue=NSE&cashPractice=1');
  await expect(outcome).toContainText('Score · 100');
  await page.getByRole('link',{name:'Reopen answer and chart'}).click();
  await expect(page).toHaveURL(/cashLesson=[a-f0-9]{64}/);
  await expect(outcome).toContainText('Score · 100');
  await page.getByRole('button',{name:'Blind exercise'}).click();
  await expect(drill).toBeVisible();
  await expect(outcome).toHaveCount(0);
  await expect(page.getByText(/Source revision/)).toHaveCount(0);
  await expect(page).not.toHaveURL(/cashLesson=/);
  await page.reload();
  await expect(drill).toBeVisible();
  await expect(outcome).toHaveCount(0);
});
