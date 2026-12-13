import { expect, test } from '@playwright/test';

test('monitor two live symbols, replay one arrival at a time and reopen a sealed archive', async ({
  page,
}, info) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  await page.goto('/');
  await click('Data Library');
  await page.getByLabel('Recording mode').selectOption('TICKS');
  await click('Start recording');
  await expect(page.locator('.quote-recorder')).toContainText('repeated rows skipped');
  await click('Monitor in terminal');
  const panel = page.locator('.recording-hub');
  const tape = panel.getByRole('table', { name: 'Recorded tick sequence' });
  await expect(panel.getByText('LIVE', { exact: true })).toBeVisible();
  await expect(panel.getByRole('img', { name: 'Recorded bid candles in UTC' })).toHaveCount(2);
  const first = Number(await tape.locator('tbody td').first().innerText());
  await expect.poll(async () => Number(await tape.locator('tbody td').first().innerText())).toBeGreaterThan(first);
  await click('Stop recording');
  await expect(panel.getByText('STOPPED', { exact: true })).toBeVisible();
  await click('Rewind');
  await expect(tape.locator('tbody tr')).toHaveCount(0);
  await click('Next tick');
  await expect(tape.locator('tbody tr')).toHaveCount(1);
  await expect(panel.getByRole('article', { name: 'GBPUSD recording' })).toContainText('No ticks at this position');
  await click('Play');
  await expect(tape.locator('tbody tr').nth(3)).toBeVisible();
  await click('Pause');
  await click('Latest');
  await click('ASK');
  await panel.getByRole('combobox', { name: 'Timeframe', exact: true }).selectOption('M15');
  await expect(panel.getByRole('img', { name: 'Recorded ask candles in UTC' })).toHaveCount(2);
  await expect(panel.getByText('M15 · ASK')).toHaveCount(2);
  await page.screenshot({ path: info.outputPath('monitor.png') });
  const key = await panel.getByLabel('Tick session').inputValue();
  const original = await (await page.request.get('/research/api/market/recordings/' + key + '/download')).body();
  await click('Archive session');
  const link = panel.getByRole('link', { name: 'Download verified archive' });
  await expect(link).toBeVisible();
  const archived = await page.request.get((await link.getAttribute('href'))!);
  expect(await archived.body()).toEqual(original);
  await page.reload();
  await expect(page.getByRole('tab', { name: 'Recordings' })).toHaveAttribute('aria-selected', 'true');
  await panel.getByLabel('Collection').selectOption('archive');
  await expect(panel.getByLabel('Tick session')).toHaveValue(key);
  await expect(tape.locator('tbody tr').first()).toBeVisible();
  expect(errors).toEqual([]);
});

test('disabled UTC schedule persists without creating a recording', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Market Terminal', exact: true }).click();
  await page.getByRole('tab', { name: 'Recordings' }).click();
  const button = page.getByRole('button', { name: 'Schedule & retention' });
  await button.click();
  const schedule = page.getByRole('region', { name: 'Recording schedule' });
  await expect(schedule.getByRole('checkbox', { name: 'Enable daily MT5 tick reads' })).not.toBeChecked();
  await schedule.getByLabel('Scheduled symbols').fill('USDJPY, EURUSD');
  await schedule.getByRole('button', { name: 'Save schedule' }).click();
  await expect(schedule).toContainText('Daily recording off');
  await page.reload();
  await button.click();
  await expect(schedule.getByLabel('Scheduled symbols')).toHaveValue('USDJPY,EURUSD');
  await expect(schedule.getByRole('checkbox', { name: 'Enable daily MT5 tick reads' })).not.toBeChecked();
});
