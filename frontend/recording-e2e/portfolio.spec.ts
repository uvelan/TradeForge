import { test, expect } from '@playwright/test';

test('manual and automated paper accounts survive reload and reconcile to the source', async ({
  page,
  request,
}) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const seeded = await request.post('/api/fixtures/paper-portfolio');
  expect(seeded.ok()).toBeTruthy();
  const { start } = await seeded.json();
  const source = 'EURUSD · ' + new Date(start).toISOString().replace('T', ' ').replace('Z', ' UTC');
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  async function open() {
    await page.goto('/');
    await click('Market Terminal');
    await page.getByRole('tab', { name: 'Paper trading' }).click();
  }
  await open();
  const desk = page.locator('.paper-desk');
  const account = page.getByRole('region', { name: 'Paper account' });
  async function setup() {
    const option = page
      .getByLabel('Use imported window')
      .locator('option')
      .filter({ hasText: source });
    await page.getByLabel('Use imported window').selectOption((await option.getAttribute('value'))!);
  }
  await click('New session');
  await setup();
  await click('Create paper session');
  await expect(account).toContainText('PAUSED');
  await account.getByText('New paper order').click();
  await account.getByLabel('Stop distance (points)').fill('1000');
  await click('Preview risk');
  await expect(account).toContainText('planned risk');
  await click('Submit paper order');
  await expect(account).toContainText('Pending EURUSD BUY MARKET');
  await click('+60s');
  await expect(account).toContainText('LONG');
  await click('Close position');
  await expect(account).toContainText('Exit requested');
  await click('+60s');
  await expect(account).toContainText('1 closed');
  await click('Reconcile ledger');
  await expect(account).toContainText('Reconciled · 2 fills');
  await open();
  await expect(account).toContainText('1 closed');
  await click('New session');
  await setup();
  await page.getByLabel('Session name').fill('Strategy example');
  await click('Save and select BI5 example');
  await expect(desk.getByRole('checkbox', { name: /BI5 · EURUSD/ }).first()).toBeChecked();
  await click('Create paper session');
  await expect(account).toContainText('Strategy example · PAUSED');
  await click('Run to end');
  await expect(account).toContainText('COMPLETE', { timeout: 15000 });
  await expect(account).toContainText('1 closed');
  await click('Reconcile ledger');
  await expect(account).toContainText('Reconciled · 2 fills');
  await page.getByLabel('Event filter').selectOption('signals');
  await expect(account).toContainText('TRIGGER_QUALIFIED');
  await page.setViewportSize({ width: 320, height: 768 });
  expect(await desk.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  expect(errors).toEqual([]);
});
