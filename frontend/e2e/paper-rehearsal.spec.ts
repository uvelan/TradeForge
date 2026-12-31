import {expect, test} from '@playwright/test';

test('an unconfigured rehearsal never displays a healthy or flat book', async ({page}) => {
  await page.route('**/api/paper-rehearsal', route => route.fulfill({status:503, body:'{}'}));
  await page.goto('/?paper-rehearsal');
  await expect(page.getByRole('heading', {name:'Paper rehearsal'})).toBeVisible();
  await expect(page.getByRole('status')).toContainText('unavailable');
  await expect(page.getByText('Healthy', {exact:true})).toHaveCount(0);
  await expect(page.getByText('Open', {exact:true})).toHaveCount(0);
});

test('synthetic receipts keep the two venue books and protective state distinct', async ({page}) => {
  const fixture = {
    observed:2, missed_complete:0, minutes:{market_open:2,raw_fresh:1}, unknown:{},
    fills:1, pending:0, settled:1, open:0, unpriced:0, reserved_paise:0,
    gross_paise:120, fees_paise:5, net_paise:115, decisions:[],
  };
  await page.route('**/api/paper-rehearsal', route => route.fulfill({json:{
    source:'SYNTHETIC', campaign:'fixture-id', binding_version:1, enabled:false, paper_only:true, order_authority:false, revision:'ab12cd34',
    checkpoint:4, number:1, phase:'PROTECT_ONLY', healthy:false, heartbeat_current:true,
    halt:false, last_ms:1_700_000_000_000, books:{NSE:fixture, BSE:{
      ...fixture, open:1, unpriced:1, protection:'DUE_UNPRICED', settled:0, reserved_paise:10000,
      gross_paise:0, fees_paise:0, net_paise:0,
    }},
  }}));
  await page.goto('/?paper-rehearsal');
  await expect(page.getByText(/SYNTHETIC · LOCAL SIMULATION/)).toBeVisible();
  await expect(page.getByText(/Run fixture-id/)).toBeVisible();
  await expect(page.getByRole('status')).toContainText('Admissions unavailable');
  await expect(page.locator('section').filter({has:page.getByRole('heading',{name:'NSE',exact:true})})).toContainText('₹1.15');
  await expect(page.locator('section').filter({has:page.getByRole('heading',{name:'BSE',exact:true})})).toContainText('DUE_UNPRICED');
});

test('the isolated API exposes only an explicitly bound rehearsal', async ({page, request}) => {
  const response = await request.get('/api/paper-rehearsal');
  if (!process.env.TRADEFORGE_REHEARSAL_DIR) {
    expect(response.status()).toBe(404);
    return;
  }
  expect(response.status()).toBe(200);
  expect(response.headers()['cache-control']).toBe('no-store');
  const initial = await response.json();
  const receipt = page.waitForResponse(r => new URL(r.url()).pathname === '/api/paper-rehearsal' && r.ok());
  await page.goto('/?paper-rehearsal');
  const view = await (await receipt).json();
  expect(view.campaign).toBe(initial.campaign);
  expect(view.revision).toBe(initial.revision);
  expect(view.checkpoint).toBeGreaterThanOrEqual(initial.checkpoint);
  expect(view).toMatchObject({source:'SYNTHETIC', order_authority:false, enabled:false, paper_only:true});
  await expect(page.getByText('Run '+view.campaign, {exact:false})).toBeVisible();
  await expect(page.getByRole('status')).toContainText('Checkpoint '+view.checkpoint);
  for (const venue of ['NSE','BSE']) {
    const section = page.locator('section').filter({has:page.getByRole('heading',{name:venue,exact:true})});
    const value = new Intl.NumberFormat('en-IN', {style:'currency',currency:'INR'})
      .format(view.books[venue].net_paise/100);
    await expect(section).toContainText(value);
  }
});
