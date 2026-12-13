import { expect, type Page } from '@playwright/test';

export const root = '/research/api/market/recordings';

export async function startRecording(page: Page, mode: 'TICKS' | 'SAMPLES') {
  const panel = page.locator('.quote-recorder');
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === root),
    panel.getByRole('button', {name: 'Start recording', exact: true}).click(),
  ]);
  expect(response.status()).toBe(201);
  const run = await response.json();
  expect(run.id).toEqual(expect.any(String));
  expect(run.state).toBe('RUNNING');
  expect(run.mode ?? 'SAMPLES').toBe(mode);
  await expect(panel.getByText('RUNNING', {exact: true})).toBeVisible();

  // The previous run's summary can remain visible until Start resolves.
  // Verify committed observations against the ID returned by this click.
  await expect.poll(async () => {
    const detail = await page.request.get(root + '/' + run.id);
    expect(detail.ok()).toBe(true);
    return detail.json();
  }, {timeout: 10000}).toMatchObject({
    id: run.id, state: 'RUNNING',
    latest: [{symbol: 'EURUSD'}, {symbol: 'GBPUSD'}],
  });
  return run.id as string;
}

export async function stopRecording(page: Page, id: string) {
  const panel = page.locator('.quote-recorder');
  await panel.getByRole('button', {name: 'Stop recording', exact: true}).click();
  await expect(panel.getByText('STOPPED', {exact: true})).toBeVisible();
  const url = root + '/' + id + '/download';
  await expect(panel.getByRole('link', {name: 'Download JSONL'})).toHaveAttribute('href', url);
  return url;
}
