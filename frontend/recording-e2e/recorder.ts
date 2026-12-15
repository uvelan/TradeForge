import { expect, type Page, type APIRequestContext } from '@playwright/test';

export const root = '/research/api/market/recordings';

// Track only sessions created by this page. A failed wait must not leak an
// active lease to the next test or shut down someone else's recording.
const owned = new WeakMap<Page, Set<string>>();

export async function releaseRecordings(page: Page, request: APIRequestContext) {
  for (const id of owned.get(page) ?? []) {
    const stopped = await request.post(root + '/' + id + '/stop');
    expect(stopped.ok(), 'Failed to release recording ' + id).toBeTruthy();
  }
  owned.delete(page);
}

export async function startRecording(page: Page, mode: 'TICKS' | 'SAMPLES') {
  const panel = page.locator('.quote-recorder');
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === 'POST' && new URL(r.url()).pathname === root),
    panel.getByRole('button', {name: 'Start recording', exact: true}).click(),
  ]);
  expect(response.status()).toBe(201);
  const run = await response.json();
  expect(run.id).toEqual(expect.any(String));
  const sessions = owned.get(page) ?? new Set<string>();
  sessions.add(run.id);
  owned.set(page, sessions);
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
  owned.get(page)?.delete(id);
  return url;
}
