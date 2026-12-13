import { expect, test } from '@playwright/test';

test('operations settings stay opt-in, survive reload and keep the integrity report readable on mobile', async ({
  page,
  request,
}, info) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  await page.goto('/');
  await click('Market Terminal');
  await page.getByRole('tab', { name: 'Recordings', exact: true }).click();
  await click('Operations');
  const panel = page.getByRole('region', { name: 'Operations center' });
  const recover = panel.getByLabel('Recover interrupted ticks');
  const backup = panel.getByLabel('Daily verified backup');
  await expect(recover).not.toBeChecked();
  await expect(backup).not.toBeChecked();
  await expect(panel.getByRole('combobox', { name: 'Scheduled paper account' })).toHaveValue('');
  await click('Check catalog integrity');
  await expect(panel).toContainText('Research OK · Fixed OK');
  const before = await (await request.get('/research/api/operations/settings')).json();
  await recover.check();
  await click('Save operations settings');
  await expect(panel).toContainText('revision ' + (before.revision + 1));
  await page.reload();
  await click('Operations');
  await expect(recover).toBeChecked();
  await recover.uncheck();
  await click('Save operations settings');
  await expect(panel).toContainText('revision ' + (before.revision + 2));
  await expect(recover).not.toBeChecked();
  await page.setViewportSize({ width: 320, height: 768 });
  expect(await panel.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  await panel.getByRole('heading', { name: 'Operations center' }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('ops-320.png') });
  expect(errors).toEqual([]);
});
