import { expect, test } from '@playwright/test';
import { root } from './recorder';

test('forward paper order follows new ticks, survives reload and reconciles an emergency exit', async ({
  page,
  request,
}, info) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const res = await request.post(root, {
    data: { mode: 'TICKS', symbols: ['EURUSD'], interval_seconds: 2, minutes: 3 },
  });
  expect(res.status()).toBe(201);
  const id = (await res.json()).id;
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  try {
    await page.goto('/');
    await click('Market Terminal');
    await page.getByRole('tab', { name: 'Paper trading', exact: true }).click();
    await click('Forward testing');
    const panel = page.locator('.fw-desk');
    const source = panel.getByRole('combobox', { name: 'Tick history', exact: true });
    const accountSelect = panel.getByRole('combobox', { name: 'Forward account', exact: true });
    await expect(source.or(accountSelect)).toBeVisible();
    if (await accountSelect.isVisible()) await click('New account');
    await source.selectOption(id);
    await click('Start manual paper account');
    const account = panel.getByRole('region', { name: 'Forward account' });
    await expect(account).toContainText('FORWARD · RUNNING');
    await account.getByText('New paper order', { exact: true }).click();
    await click('Preview risk');
    await expect(account).toContainText('50,000 units');
    await click('Submit paper order');
    await expect(account).toContainText('LONG · 50000 units', { timeout: 10000 });
    await page.reload();
    await expect(account).toContainText('LONG · 50000 units');
    await click('Emergency stop');
    await expect(account).toContainText('FORWARD · HALTED', { timeout: 10000 });
    await expect(account).toContainText('$9,990.00');
    await expect(account.getByRole('img', { name: 'Cumulative closed trade net in USD' })).toBeVisible();
    await click('Reconcile ledger');
    await expect(account).toContainText('Verified checkpoint');
    await page.setViewportSize({ width: 320, height: 768 });
    expect(await panel.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({ path: info.outputPath('forward-mobile.png') });
    expect(errors).toEqual([]);
  } finally {
    await request.post(root + '/' + id + '/stop');
  }
});
