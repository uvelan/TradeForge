import { expect, test } from '@playwright/test';

test('scan confirmed closes, rewind, review risk, save once and reopen', async ({ page, request }) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const response = await request.post('/api/fixtures/automation');
  expect(response.ok()).toBe(true);
  const { id } = await response.json();
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  const section = page.getByRole('region', { name: 'Strategy automation' });
  async function open() {
    await page.goto('/');
    await click('Market Terminal');
    await page.getByRole('tab', { name: 'Recordings' }).click();
    await page.getByLabel('Tick session').selectOption(id);
    await click('Strategy automation');
  }
  await open();
  await expect(section).toContainText('Auto off');
  await click('Save M1 gap example');
  await click('Scan recording');
  await expect(section).toContainText('11 closes');
  const trigger = section.getByRole('button', { name: /trigger qualified/ });
  await trigger.click();
  await click('Replay decision');
  await expect(page.getByText('SNAPSHOT', { exact: true })).toBeVisible();
  const slider = page.getByLabel('Recording sequence');
  await expect(slider).toHaveAttribute('max', '48');
  await slider.fill('4');
  await expect(slider).toHaveValue('4');
  await click('Back to decision');
  await section.getByLabel('Equity USD').fill('10000');
  await section.getByLabel('Pip value USD per lot').fill('10');
  await section.getByLabel('Open risk %').fill('0');
  await section.getByLabel('Session loss %').fill('0');
  await section.getByLabel('Hypothesis').fill('The recorded gap holds on retest');
  await click('Calculate risk');
  await expect(section).toContainText('0.50 illustrative lots');
  await section.getByLabel('Review reason').fill('Retest seen on replay');
  await click('Save research plan');
  await expect(section).toContainText('Saved PLAN');
  await open();
  await trigger.click();
  await expect(section).toContainText('Retest seen on replay');
  await expect(section).toContainText('Paper actions unavailable');
  await page.setViewportSize({ width: 320, height: 768 });
  await expect(section).toBeVisible();
  expect(await section.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
  await section
    .getByRole('button', { name: /insufficient evidence/ })
    .first()
    .click();
  await section.getByLabel('Review reason').fill('Insufficient warmup');
  await click('Pass with reason');
  await expect(section).toContainText('Saved PASS');
  expect(errors).toEqual([]);
});
