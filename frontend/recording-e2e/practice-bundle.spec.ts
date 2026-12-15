import { test, expect } from '@playwright/test';

test('coach locks reasoning before feedback, records a retry and reopens its journal entry', async ({
  page,
}, info) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  await page.goto('/');
  const progress = await (await page.request.get('/research/api/learning/coach')).json();
  const initial = progress.skills[0].revision;
  await click('Learning Journal');
  await click('Open coach');
  const panel = page.locator('.learning-coach');
  await panel.getByRole('button', { name: /1\. Context/ }).click();
  await expect(panel.locator('.coach-prompt')).not.toContainText('half-open window');
  await panel.getByRole('radio', { name: 'Inside the window' }).check();
  await expect(panel.getByRole('button', { name: 'Save and check answer' })).toBeDisabled();
  await panel.getByLabel('Explain your choice').fill('I interpreted the offset from UTC.');
  await click('Save and check answer');
  await expect(panel).toContainText('Revisit this step');
  await expect(panel).toContainText('half-open window');
  await click('Practice again');
  await expect(panel).toContainText('The window starts at 08:00 London');
  await panel.getByRole('radio', { name: 'Window has opened' }).check();
  await panel.getByLabel('Explain your choice').fill('The first instant is included.');
  await click('Save and check answer');
  await expect(panel).toContainText('Correct choice');
  await expect(panel.locator('.coach-receipt').first()).toContainText('level 0/5');
  await page.reload();
  await click('Open coach');
  await panel.getByRole('button', { name: /1\. Context/ }).click();
  await panel.getByText('Attempt history · ' + (initial + 2), { exact: true }).click();
  await panel.locator('details details summary').first().click();
  await expect(panel).toContainText('The first instant is included.');
  await panel.getByRole('button', { name: /Open R-/ }).click();
  await expect(page.getByRole('heading', { name: /R-\d+ · Coach · Context/ })).toBeVisible();
  await page.setViewportSize({ width: 320, height: 768 });
  await expect
    .poll(() => page.locator('.sidebar').evaluate((e) => e.getBoundingClientRect().right))
    .toBeLessThanOrEqual(1);
  await panel.getByLabel('Explain your choice').scrollIntoViewIfNeeded();
  expect(await panel.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  await page.screenshot({ path: info.outputPath('coach-mobile.png') });
  expect(errors).toEqual([]);
});

test('offline broker distinguishes cancellation, a blocked quote and a reproducible fill', async ({
  page,
}, info) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto('/');
  await page.getByRole('button', { name: 'Market Terminal', exact: true }).click();
  await page.getByRole('tab', { name: 'Paper trading', exact: true }).click();
  await page.getByRole('button', { name: 'Broker simulation', exact: true }).click();
  const panel = page.locator('.broker-exercise');
  const run = async (value: string) => {
    await panel.getByRole('combobox', { name: 'Scenario', exact: true }).selectOption(value);
    await panel.getByRole('button', { name: 'Run offline simulation' }).click();
  };
  const receipt = panel.getByRole('region', { name: 'Simulation receipt' });
  await run('PARTIAL_CANCEL');
  await expect(receipt).toContainText('PARTIALLY_FILLED');
  await expect(receipt).toContainText('CANCELED');
  await expect(receipt).toContainText('1000 units');
  const text = await receipt.innerText();
  await run('STALE');
  await expect(receipt).toContainText('STALE_OR_FUTURE_EVIDENCE');
  await expect(receipt).toContainText('Simulated events · 0');
  await run('SPLIT');
  await expect(receipt).toContainText('3 · FILLED');
  await page.reload();
  await panel
    .getByRole('button', { name: 'Replay ' + text.match(/Exercise ([a-f0-9]{8})/)![1], exact: true })
    .click();
  await expect(receipt).toContainText('CANCELED');
  expect(await receipt.innerText()).toEqual(text);
  await receipt.getByText('Risk evidence and limits').click();
  await page.setViewportSize({ width: 320, height: 768 });
  await expect
    .poll(() => page.locator('.sidebar').evaluate((e) => e.getBoundingClientRect().right))
    .toBeLessThanOrEqual(1);
  expect(await panel.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  await receipt.scrollIntoViewIfNeeded();
  await page.screenshot({ path: info.outputPath('broker-mobile.png') });
  expect(errors).toEqual([]);
});
