import { expect, test } from '@playwright/test';

test('a closed-bar drill hides the next candle, survives reload and supports mobile diagnostics', async ({
  page,
  request,
}, info) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const created = await request.post('/api/fixtures/chart-practice');
  expect(created.ok()).toBeTruthy();
  const { id } = await created.json();
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  await page.goto('/');
  await click('Learning Journal');
  const panel = page.locator('.learning-coach');
  const load = async () => {
    await click('Recorded chart drill');
    await panel.getByRole('combobox', { name: 'Practice recording' }).selectOption(id);
    await panel.getByRole('combobox', { name: 'Chart instrument' }).selectOption('EURUSD');
  };
  await load();
  await expect(panel.getByRole('img', { name: 'Recorded bid candles in UTC' })).toBeVisible();
  await expect(panel).not.toContainText('1.09');
  await panel.getByRole('radio', { name: 'ABOVE' }).check();
  await panel.getByLabel('Chart reasoning').fill('Close 1.04 exceeded 1.03');
  await click('Save chart answer');
  await expect(panel).toContainText('Correct · ABOVE');
  await expect(panel).toContainText('Next minute close 1.09');
  await page.reload();
  await load();
  await expect(panel).toContainText('Next minute close 1.09');
  await click('Market Terminal');
  await page.getByRole('tab', { name: 'Recordings', exact: true }).click();
  await page.getByLabel('Tick session').selectOption(id);
  await click('Tick quality');
  const quality = page.getByRole('region', { name: 'Recording diagnostics' });
  await expect(quality).toContainText('8 ticks');
  await expect(quality).toContainText('7 over 30 seconds');
  await page.setViewportSize({ width: 320, height: 768 });
  await quality.scrollIntoViewIfNeeded();
  expect(await quality.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: info.outputPath('quality-320.png'), animations: 'disabled' });
  expect(errors).toEqual([]);
});

test('assess draft risk and clear results after edits', async ({ page }) => {
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  await page.goto('/');
  await click('Trade Planner');
  await click('New Trade Plan');
  await click('Fill example wording (edit before saving)');
  const drawer = page.getByRole('dialog', { name: 'Trade plan builder' });
  if (await drawer.getByRole('button', { name: 'Levels and risk', exact: true }).isVisible())
    await click('Levels and risk');
  for (const [name, value] of [
    ['Entry', '1.1'],
    ['Stop', '1.099'],
    ['Target', '1.103'],
  ]) {
    await drawer.getByLabel(name, { exact: true }).fill(value);
  }
  await click('Assess draft and compare history');
  const result = drawer.getByRole('region', { name: 'Draft assessment' });
  await expect(result).toContainText('3.00 R target');
  await expect(result).toContainText('Fewer than three prior matches');
  await drawer.getByLabel('Target', { exact: true }).fill('1.102');
  await expect(result).not.toContainText('3.00 R target');
});
