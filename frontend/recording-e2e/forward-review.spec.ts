import { expect, test } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { root } from './recorder';

test('forward review retains verified fills, corrections and the exported ledger after reload', async ({
  page,
  request,
}, info) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  const api = '/research/api/paper/forward';
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  const created = await request.post(root, {
    data: { mode: 'TICKS', symbols: ['EURUSD'], interval_seconds: 2, minutes: 3 },
  });
  expect(created.status()).toBe(201);
  const recording = (await created.json()).id;
  try {
    await expect
      .poll(async () => (await (await request.get(root + '/' + recording)).json()).samples, {
        timeout: 10000,
      })
      .toBeGreaterThan(0);
    const response = await request.post(api, {
      data: {
        mode: 'FORWARD',
        name: 'Review account',
        command_id: randomUUID(),
        recording,
        limits: {
          capital_cents: 1000000,
          trade_bps: 50,
          portfolio_bps: 150,
          daily_bps: 200,
          drawdown_bps: 500,
          leverage: 30,
          spread_points: 30,
          slippage_points: 0,
          fee_cents_per_lot: 0,
        },
      },
    });
    expect(response.ok()).toBeTruthy();
    const key = (await response.json()).id;
    const account = api + '/' + key;
    const command = async (data: object) => {
      const result = await request.post(account + '/commands', {
        data: { command_id: randomUUID(), ...data },
      });
      expect(result.ok()).toBeTruthy();
    };
    await command({
      action: 'ORDER',
      revision: 0,
      order: {
        symbol: 'EURUSD',
        side: 'BUY',
        kind: 'MARKET',
        stop_points: 100,
        target_points: 200,
        expiry_seconds: 120,
      },
    });
    const state = async () => (await (await request.get(account)).json()).state;
    await expect.poll(async () => (await state()).positions.EURUSD?.quantity, { timeout: 10000 }).toBe(50000);
    await command({ action: 'HALT', revision: 1 });
    await expect.poll(async () => (await state()).status, { timeout: 10000 }).toBe('HALTED');
    await page.goto('/');
    await click('Market Terminal');
    await page.getByRole('tab', { name: 'Paper trading', exact: true }).click();
    await click('Forward review');
    const panel = page.locator('.fr-review');
    const choice = panel.getByRole('checkbox', { name: new RegExp(key.slice(3, 10)) });
    await choice.check();
    await click('Verify selection (1)');
    await expect(panel).toContainText('Trade reviews · 0/1');
    await panel.getByText('Execution costs and session comparison').click();
    await expect(panel.getByText(/reconciled net/)).toContainText('-$10.00');
    await panel.getByLabel('Group results by').selectOption('reason');
    await expect(panel.locator('.pf-entry').first()).toContainText('OPERATOR');
    await panel.locator('.fr-row').click();
    await expect(panel.locator('.fr-detail')).toContainText('-$10.00 net');
    await panel.getByText('Stress test this exit', { exact: true }).click();
    await click('Run exit study');
    await expect(panel).toContainText('difference $0.00');
    await panel.getByLabel('Exit units per tick').fill('10000');
    await click('Run exit study');
    await expect(panel).toContainText('UNPRICED · 40000 units remaining');
    await panel.getByLabel('Exit delay · ms').fill('100');
    await click('Run exit study');
    await expect(panel).toContainText('UNPRICED · 50000 units remaining');
    await panel.getByLabel('Process review').selectOption('DEVIATION');
    const lesson = panel.getByLabel('Lesson for the next session');
    await lesson.fill('Observe spread before entry');
    await panel.getByLabel('Tags · comma separated').fill('spread');
    await click('Save to journal');
    await expect(panel).toContainText('Trade reviews · 1/1');
    await lesson.fill('Repeat the test with a tighter spread');
    await click('Append correction');
    await expect(panel).toContainText('Review history · 2');
    await page.reload();
    await expect(choice).toBeChecked();
    await click('Verify selection (1)');
    await panel.locator('.fr-row').click();
    await expect(lesson).toHaveValue('Repeat the test with a tighter spread');
    await expect(panel).toContainText('spread × 1');
    const [file] = await Promise.all([page.waitForEvent('download'), click('Download review JSON')]);
    const report = JSON.parse(await readFile(await file.path(), 'utf8'));
    expect(report.sessions[0].run).toBe(key);
    expect(report.summary).toMatchObject({ net: -1000, closed: 1, mean_r: -0.2 });
    expect(report.trades[0].fills.map((f: { kind: string }) => f.kind)).toEqual(['ENTRY', 'CLOSE']);
    expect(report.lessons).toHaveLength(2);
    expect(report.execution).toMatchObject({ fills: 2, review_digest: report.digest });
    await panel.getByText('Verified sessions · 1').click();
    await panel.getByText('Review history · 2').click();
    await page.setViewportSize({ width: 320, height: 768 });
    expect(await panel.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(1);
    await lesson.scrollIntoViewIfNeeded();
    await page.screenshot({ path: info.outputPath('forward-review-320.png') });
    expect(errors).toEqual([]);
  } finally {
    await request.post(root + '/' + recording + '/stop');
  }
});
