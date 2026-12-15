// Smoke-test the actual built launcher with a disposable profile. No provider mocks.
import assert from 'node:assert/strict';
import { chromium, expect } from '@playwright/test';

const baseURL = 'http://127.0.0.1:4180';
const faults = [];
const browser = await chromium.launch({ headless: true });
try {
  const context = await browser.newContext({ baseURL, viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  page.on('pageerror', error => faults.push(error.message));
  page.on('console', event => {
    if (event.type() === 'error') faults.push(event.text());
  });
  page.on('response', response => {
    if (response.status() >= 400) faults.push(response.status() + ' ' + response.url());
  });
  page.on('request', request => {
    const url = new URL(request.url());
    if (url.pathname.startsWith('/research/api/market/mt5/') ||
        (['/research/api/market/candles', '/research/api/market/quote'].includes(url.pathname) &&
          url.searchParams.get('source') === 'MT5')) faults.push('Unexpected live request ' + url.href);
  });
  for (const route of ['/api/health', '/research/api/health', '/catalog.html']) {
    const response = await context.request.get(route);
    assert.equal(response.status(), 200, route);
    if (route === '/research/api/health') assert.equal((await response.json()).execution_enabled, false);
  }
  const click = name => page.getByRole('button', {name, exact: true}).click();
  const picker = page.getByRole('region', { name: 'Offline market data' });
  // Check the bootstrap marker before navigating any UI on an unexpected server.
  const index = await context.request.get('/');
  assert.equal(index.status(), 200);
  assert.match(await index.text(), /<meta name="tradeforge-mt5" content="disabled">/);
  await page.goto('/');
  await expect(picker).toBeVisible();
  await page.evaluate(() => {
    localStorage.setItem('tradeforge.workspace.source', 'MT5');
    localStorage.removeItem('tradeforge.workspace.offline-source');
  });
  await page.goto('/index.html');
  await expect(picker).toBeVisible();
  await click('Market Terminal');
  await expect(picker.getByRole('button', {name: 'Saved MT5'})).toBeVisible();
  await page.getByRole('tab', {name: 'Evidence & SMT Matrix', exact: true}).click();
  await expect(page.getByText('Offline · Saved signals', {exact: true})).toBeVisible();
  await page.getByRole('tab', {name: 'Watchlist & Order Book', exact: true}).click();
  await expect(page.getByText(/Order book and live quotes require/)).toBeVisible();
  await page.getByRole('tab', {name: 'Paper trading', exact: true}).click();
  await click('Broker simulation');
  await expect(page.locator('.broker-exercise')).toBeVisible();
  await click('Learning Journal');
  await click('Open coach');
  await expect(page.locator('.coach-prompt').first()).toBeVisible();
  await click('Data Library');
  await expect(page.getByRole('button', { name: 'Import last 500 completed bars' })).toBeDisabled();
  await click('Overview');
  await click('Use synthetic demo');
  await expect(page.locator('.market-pair-row').first()).toContainText('SIMULATED');
  assert.equal(await page.evaluate(() => localStorage.getItem('tradeforge.workspace.source')), 'MT5');
  await page.reload();
  await expect(page.locator('.market-pair-row').first()).toContainText('SIMULATED');
  await context.close();
  assert.deepEqual(faults, []);
  console.log('PASS · No live MT5 requests, failed responses, console errors or page exceptions');
} finally {
  if (faults.length) console.error(JSON.stringify(faults, null, 2));
  await browser.close();
}
