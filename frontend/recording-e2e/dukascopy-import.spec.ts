import { expect, test } from '@playwright/test';

test('completed hour download requires submission and clears stale evidence', async ({ page }) => {
  const calls: unknown[] = [];
  await page.route('**/research/api/market/import/dukascopy-hour', async (route) => {
    calls.push(route.request().postDataJSON());
    if (calls.length > 1) {
      await route.fulfill({ status: 404, json: { detail: 'No published ticks for this hour' } });
      return;
    }
    await route.fulfill({ json: {
      source: { symbol: 'GBPUSD', start: 1735786800, sha256: 'a'.repeat(64) },
      quality: { valid_ticks: 13, m5_incomplete_m1: 1 },
    } });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Data Library', exact: true }).click();
  await page.getByText('Download historical Dukascopy ticks', { exact: true }).click();
  const form = page.locator('details').filter({ hasText: 'Download historical Dukascopy ticks' }).last();
  await form.getByLabel('Archive instrument').selectOption('GBPUSD');
  await form.getByLabel('Archive day UTC').fill('2025-01-02');
  await form.getByLabel('Starting hour UTC').selectOption('03');
  const submit = form.getByRole('button', { name: 'Download and import hour' });
  expect(calls).toEqual([]);
  await submit.click();
  await expect(form).toContainText('13 ticks');
  expect(calls).toEqual([{ symbol: 'GBPUSD', day: '2025-01-02', hour: 3 }]);
  await form.getByLabel('Starting hour UTC').selectOption('04');
  await expect(form).not.toContainText('13 ticks');
  await submit.click();
  await expect(form).toContainText('No published ticks');
  expect(calls).toHaveLength(2);
});
