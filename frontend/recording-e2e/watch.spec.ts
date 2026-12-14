import { expect, test } from '@playwright/test';

test('save a watch, scan, review, reload and rewind a bounded alert', async ({ page, request }, info) => {
  const errors: string[] = [];
  page.on('pageerror', e => errors.push(e.message));
  const seed = await request.post('/api/fixtures/recording-watch');
  expect(seed.ok(), seed.ok() ? '' : await seed.text()).toBe(true);
  const { id } = await seed.json();
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click();
  const monitor = page.getByRole('region', { name: 'Recording signal monitor' });
  const open = async () => {
    await page.goto('/');
    await click('Market Terminal');
    await page.getByRole('tab', { name: 'Recordings' }).click();
    await page.getByLabel('Tick session').selectOption(id);
    await click('Signal monitor');
  };
  await open();
  const add = monitor.getByRole('button', { name: 'Add rule' });
  await expect(monitor).toContainText(/Rules v\d+/);
  if (!(await add.isVisible())) await click('Configure rules');
  while (await monitor.getByLabel('Remove rule 1', { exact: true }).count()) {
    await monitor.getByLabel('Remove rule 1', { exact: true }).click();
  }
  await add.click();
  await monitor.getByLabel('Rule name').fill('Level review ' + id.slice(0, 6));
  for (const kind of ['BREAK_RETEST', 'INSIDE_BREAK', 'SWEEP_SHIFT']) {
    await monitor.getByLabel('Condition').selectOption(kind);
    await expect(monitor.getByLabel('Condition')).toHaveValue(kind);
  }
  await monitor.getByLabel('Condition').selectOption('LEVEL_CROSS');
  await monitor.getByRole('spinbutton', {name: 'Price level', exact: true}).fill('1.05');
  await monitor.getByLabel('Monitor new tick recordings automatically').uncheck();
  await click('Save rules');
  await expect(monitor).toContainText('Loaded rules v');
  await click('Scan selected recording');
  await expect(monitor).toContainText('2 matches', { timeout: 10000 });
  const alerts = monitor.getByRole('article');
  await expect(alerts).toHaveCount(2);
  const up = alerts.filter({ hasText: 'UP' });
  await up.getByText('Evidence & review').click();
  await up.getByLabel('Review note').fill('Closed above the saved level.');
  await up.getByRole('button', { name: 'Save review' }).click();
  await expect(up).toContainText('REVIEWED');
  await page.reload();
  await open();
  await monitor.getByLabel('Selected session only').check();
  await monitor.getByLabel('Review status').selectOption('REVIEWED');
  await expect(alerts).toHaveCount(1);
  await up.getByText('Evidence & review').click();
  await expect(up.getByLabel('Review note')).toHaveValue('Closed above the saved level.');
  const download = await request.get((await up.getByText('Download evidence JSON').getAttribute('href'))!);
  const evidence = await download.json();
  expect(evidence.alert).toMatchObject({ recording_id: id, origin: 'SCAN', position: 3, attempt: 5 });
  expect(evidence.reviews).toHaveLength(1);
  await page.screenshot({ path: info.outputPath('monitor.png'), fullPage: true });
  await page.setViewportSize({ width: 360, height: 800 });
  await expect.poll(() => monitor.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  await up.getByRole('button', { name: 'Replay at alert' }).click();
  await expect(page.getByText('SNAPSHOT', { exact: true })).toBeVisible();
  const slider = page.getByLabel('Recording sequence');
  await expect(slider).toHaveAttribute('max', '3');
  const tape = page.getByRole('table', { name: 'Recorded tick sequence' });
  await expect(tape).not.toContainText('1.09');
  await click('Rewind');
  await expect(tape.locator('tbody tr')).toHaveCount(0);
  await click('Latest');
  await expect(tape.locator('tbody tr')).toHaveCount(3);
  await click('Back to alerts');
  await expect(monitor.getByLabel('Review status')).toHaveValue('REVIEWED');
  await expect(monitor.getByLabel('Selected session only')).toBeChecked();
  expect(errors).toEqual([]);
});

test('automatic watch detects without an open terminal and stays distinct from a scan', async ({ page, request }) => {
  const root = '/research/api/market/engine/watch';
  const current = await (await request.get(root + '/settings')).json();
  const payload = { enabled: true, revision: current.revision,
    rules: [{ name: 'Automatic level', kind: 'LEVEL_CROSS', level: 1.05, direction: 'UP' }] };
  const saved = await request.post(root + '/settings', { data: payload });
  expect(saved.ok()).toBe(true);
  const { revision } = await saved.json();
  try {
    const result = await request.post('/api/fixtures/recording-watch');
    expect(result.ok(), result.ok() ? '' : await result.text()).toBe(true);
    const { id } = await result.json();
    await expect.poll(async () => {
      const response = await request.get(root + '/inbox?recording=' + id);
      return (await response.json()).items;
    }).toMatchObject([{ recording_id: id, origin: 'CAPTURE', direction: 'UP', revision }]);
    await page.goto('/');
    await page.getByRole('button', { name: 'Market Terminal', exact: true }).click();
    await page.getByRole('tab', { name: 'Recordings' }).click();
    await page.getByLabel('Tick session').selectOption(id);
    await page.getByRole('button', { name: 'Signal monitor' }).click();
    const monitor = page.getByRole('region', { name: 'Recording signal monitor' });
    await monitor.getByLabel('Selected session only').check();
    await expect(monitor).toContainText('Auto on');
    await monitor.getByLabel('Alert source').selectOption('SCAN');
    await expect(monitor).toContainText('No alerts for these filters.');
    await monitor.getByLabel('Alert source').selectOption('CAPTURE');
    await expect(monitor.getByRole('article')).toHaveCount(1);
    await monitor.getByRole('button', { name: 'Scan selected recording' }).click();
    await expect(monitor).toContainText('Opened run #');
    await expect(monitor.getByRole('article')).toHaveCount(1);
    await expect(monitor.getByRole('article')).toContainText('Automatic level');
  } finally {
    const restore = await request.post(root + '/settings', { data: { ...current, revision } });
    expect(restore.ok()).toBe(true);
  }
});
