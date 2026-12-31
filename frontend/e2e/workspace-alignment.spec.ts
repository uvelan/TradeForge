import {expect, test} from '@playwright/test';

test('dashboard aligns the market chart and readiness panel', async ({page}) => {
  await page.setViewportSize({width: 1440, height: 900});
  await page.addInitScript(() => localStorage.setItem('tradeforge.workspace.source', 'DEMO'));
  await page.goto('/');
  const chart = page.locator('.market-card');
  await expect(chart).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  const [left, right] = await Promise.all([chart.boundingBox(), page.locator('.readiness-card').boundingBox()]);
  expect(Math.abs(left!.y - right!.y)).toBeLessThanOrEqual(1);
});

test('watchlist quotes fit the pane at desktop, tablet and phone widths', async ({page}) => {
  await page.addInitScript(() => {
    localStorage.setItem('tradeforge.workspace.page', 'terminal');
    localStorage.setItem('tradeforge.workspace.terminal-tab', 'watchlist');
  });
  await page.goto('/');
  const quotes = page.locator('.watchlist-quotes .obsidian-table-wrap');
  await expect(quotes.locator('tbody tr')).toHaveCount(4);
  await page.evaluate(() => document.fonts.ready);
  for (const width of [1280, 960, 768, 390, 320]) {
    await page.setViewportSize({width, height: 820});
    await expect(quotes.locator('tr').last().locator('td')).toHaveCount(8);
    expect(await quotes.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    const timestamp = quotes.locator('tbody tr').first().locator('td').last();
    await expect(timestamp).toBeInViewport({ratio: 1});
  }
});

test('India desk navigation shares a row with the standard watchlist and reflows on phones', async ({page}) => {
  await page.addInitScript(() => localStorage.setItem('tradeforge.workspace.market', 'india'));
  await page.goto('/');
  for (const exchange of ['NSE', 'BSE']) {
    await page.setViewportSize({width: 1440, height: 820});
    await page.getByRole('button', {name: exchange, exact: true}).click();
    await page.locator('.sidebar').getByText('Trade Planner').click();
    const instruments = page.locator('.mx-navigation .mx-strip');
    await expect(instruments).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    const nav = await page.locator('.mx-navigation nav').boundingBox();
    const strip = await instruments.boundingBox();
    expect(Math.abs(nav!.y + nav!.height / 2 - strip!.y - strip!.height / 2)).toBeLessThan(2);
    await page.setViewportSize({width: 390, height: 820});
    const [stop, target] = await Promise.all(['Stop', 'Target'].map(name => page.getByLabel(name+' (INR)').boundingBox()));
    expect(stop!.y).toEqual(target!.y);
    expect(await page.locator('.main').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  }
});

test('library shortcut puts the dataset catalog below the sticky header', async ({page}) => {
  await page.addInitScript(() => localStorage.setItem('tradeforge.workspace.page', 'data'));
  await page.goto('/');
  await page.getByRole('link', {name: 'Datasets', exact: true}).click();
  const catalog = page.locator('#data-catalog');
  await expect(catalog).toBeFocused();
  const heading = catalog.getByRole('heading', {name: 'Verified dataset catalog'});
  await expect(heading).toBeInViewport({ratio: 1});
  const header = await page.locator('.topbar').boundingBox();
  expect((await heading.boundingBox())!.y).toBeGreaterThanOrEqual(header!.y + header!.height);
  await page.keyboard.press('Tab');
  await expect(catalog.getByRole('region', {name: 'Dataset partitions'})).toBeFocused();
});

test('narrow navigation keeps focus and long strategy actions inside the workspace', async ({page}) => {
  await page.setViewportSize({width: 320, height: 720});
  await page.emulateMedia({reducedMotion: 'reduce'});
  await page.goto('/');
  const menu = page.getByRole('button', {name: 'Open navigation'});
  for (const market of ['Forex', 'India']) {
    await page.getByRole('group', {name: 'Market workspace'}).getByText(market).click();
    await menu.press('Enter');
    await expect(page.locator('.sidebar [aria-current="page"]')).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(menu).toBeFocused();
    await menu.click();
    await page.locator('.sidebar').getByText('Strategy Builder').click();
    await expect(page.getByRole('heading', {level: 1, name: 'Strategy Builder'})).toBeVisible();
    await expect(page.locator('.sidebar')).toBeHidden();
    expect(await page.locator('.main').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  }
});

test('restored terminal tabs stay visible on narrow screens and support keyboard travel', async ({page}) => {
  // Reflow the labels after keyboard travel, while the strip itself stays the same width.
  const font = Promise.withResolvers<void>();
  await page.route(/dm-sans.*\.woff2/, async route => {
    await font.promise;
    await route.continue();
  });
  await page.setViewportSize({width: 390, height: 844});
  await page.addInitScript(() => {
    localStorage.setItem('tradeforge.workspace.page', 'terminal');
    localStorage.setItem('tradeforge.workspace.terminal-tab', 'journal');
  });
  await page.goto('/', {waitUntil: 'domcontentloaded'});
  const active = page.getByRole('tab', {selected: true});
  await expect(active).toHaveText('Trade Journal & Analytics');
  await expect(active).toBeInViewport({ratio: 1});
  await active.press('End');
  await expect(active).toHaveText('Connected markets');
  await expect(active).toBeFocused();
  await expect(active).toBeInViewport({ratio: 1});
  const tabFontReady = () => page.evaluate(() => document.fonts.check('600 13px "DM Sans"'));
  expect(await tabFontReady()).toBe(false);
  font.resolve();
  await page.evaluate(() => document.fonts.ready);
  expect(await tabFontReady()).toBe(true);
  await expect(active).toBeFocused();
  await expect(active).toBeInViewport({ratio: 1});
});

test('settings line up all candle swatches and keep the provider form below the page title', async ({page}) => {
  await page.addInitScript(() => localStorage.setItem('tradeforge.workspace.page', 'settings'));
  await page.goto('/');
  const fields = page.locator('.candle-color-settings input');
  await expect(fields).toHaveCount(4);
  for (const width of [1440, 320]) {
    await page.setViewportSize({width, height: 900});
    const positions = await fields.evaluateAll(nodes => nodes.map(n => n.getBoundingClientRect().left));
    expect(Math.max(...positions) - Math.min(...positions)).toBeLessThanOrEqual(1);
    await expect(page.getByRole('heading', {name: 'Platform settings'})).toBeInViewport();
    expect(await page.locator('.main').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  }
});

test('the MT5 chart fills its reserved workspace down to the bottom panels', async ({page}) => {
  await page.addInitScript(() => {
    localStorage.setItem('tradeforge.workspace.page', 'terminal');
    localStorage.setItem('tradeforge.workspace.source', 'MT5');
    localStorage.setItem('tradeforge.workspace.broker-symbol', 'XAUUSD');
  });
  await page.goto('/');
  await expect(page.locator('.broker-heartbeat')).toBeVisible();
  for (const [width, height] of [[1280, 660], [960, 720], [1440, 900]]) {
    await page.setViewportSize({width, height});
    const [panels, footer] = await Promise.all([
      page.locator('.workspace-bottom-panels').boundingBox(), page.locator('.footer').boundingBox()
    ]);
    const gap = footer!.y - panels!.y - panels!.height;
    expect(gap).toBeGreaterThanOrEqual(0);
    expect(gap).toBeLessThanOrEqual(13);
  }
});

test('desktop intervals and actions stay in their rows while picking plan levels', async ({page}) => {
  await page.addInitScript(() => {
    localStorage.setItem('tradeforge.workspace.page', 'terminal');
    localStorage.setItem('tradeforge.workspace.source', 'DEMO');
  });
  await page.goto('/');
  const intervals = page.locator('.terminal-identity .timeframe-buttons button');
  const actions = page.locator('.terminal-action-strip button');
  await expect(intervals).toHaveCount(8);
  await expect(actions).toHaveCount(7);
  await page.evaluate(() => document.fonts.ready);
  for (const width of [1280, 1100, 1440]) {
    await page.setViewportSize({width, height: 768});
    const boxes = await page.locator('.terminal-pair, .terminal-head-price, .terminal-identity .timeframe-buttons button')
      .evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().toJSON()));
    expect(Math.max(...boxes.map(b => b.top))).toBeLessThan(Math.min(...boxes.map(b => b.bottom)));
    const positions = () => actions.evaluateAll(nodes => nodes.map(el => el.getBoundingClientRect().top));
    const initial = await positions();
    expect(Math.max(...initial) - Math.min(...initial)).toBeLessThan(1);
    await page.getByRole('button', {name: 'Select plan levels'}).click();
    await expect(page.getByText('Click primary price for entry')).toBeVisible();
    expect(await positions()).toEqual(initial);
    await page.getByRole('button', {name: 'Cancel level selection'}).click();
  }
  await page.getByRole('button', {name: 'Select plan levels'}).click();
  await page.locator('.drawing-strip').getByRole('button', {name: /^Minimize /}).click();
  await expect(page.getByText('Click primary price for entry')).toBeVisible();
  await expect(page.locator('.drawing-strip button:visible')).toHaveCount(0);
});

test('a narrow chart keeps the instrument, intervals, plot and panels separate', async ({page}) => {
  await page.setViewportSize({width: 900, height: 900});
  await page.addInitScript(() => {
    localStorage.setItem('tradeforge.workspace.page', 'terminal');
    localStorage.setItem('tradeforge.workspace.source', 'DEMO');
  });
  await page.goto('/');
  const plot = page.locator('.primary-chart .chart-input');
  await expect(plot.locator('canvas').first()).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  const [instrument, price, intervals, chart, bottom] = await Promise.all(
    ['.terminal-pair', '.terminal-head-price', '.timeframe-buttons', '.primary-chart .chart-input', '.workspace-bottom-panels']
      .map(selector => page.locator(selector).boundingBox())
  );
  expect(intervals!.y).toBeGreaterThanOrEqual(Math.max(instrument!.y + instrument!.height, price!.y + price!.height));
  expect(chart!.y + chart!.height).toBeLessThanOrEqual(bottom!.y);
  await expect(page.getByRole('button', {name: 'Chart legend', exact: true})).toHaveAttribute('aria-expanded', 'false');
  await expect(page.locator('.obsidian-subtab-bar')).toHaveCSS('scrollbar-width', 'none');
});

test('invisible scrollbars retain keyboard and wheel scrolling in menus and across the desk', async ({page}) => {
  await page.setViewportSize({width: 390, height: 660});
  await page.addInitScript(() => localStorage.setItem('tradeforge.workspace.page', 'settings'));
  await page.goto('/');
  const zone = page.getByRole('combobox', {name: 'Display timezone', exact: true});
  await zone.click();
  const list = page.getByRole('listbox', {name: 'Display timezone'});
  await expect(list).toHaveCSS('scrollbar-width', 'none');
  await page.keyboard.press('Home');
  await expect.poll(() => list.evaluate(el => el.scrollTop)).toBe(0);
  await list.hover();
  await page.mouse.wheel(0, 160);
  await expect.poll(() => list.evaluate(el => el.scrollTop)).toBeGreaterThan(0);
  await page.keyboard.press('End');
  await expect(list.getByRole('option').last()).toBeInViewport();
  await page.keyboard.press('Escape');
  await expect(zone).toBeFocused();
  await page.getByRole('button', {name: 'India', exact: true}).click();
  const nav = page.getByRole('navigation', {name: 'Market desk navigation'});
  await expect(nav).toHaveCSS('scrollbar-width', 'none');
  await page.getByRole('button', {name: 'Scroll tabs right'}).click();
  await expect.poll(() => nav.evaluate(el => el.scrollLeft)).toBeGreaterThan(0);
  await page.getByRole('button', {name: 'Scroll tabs left'}).click();
  await expect.poll(() => nav.evaluate(el => el.scrollLeft)).toBe(0);
  await nav.getByRole('button', {name: 'Compact'}).focus();
  await expect.poll(() => nav.evaluate(el => el.scrollLeft)).toBeGreaterThan(0);
});

test('saved strategy names wrap inside the 320px library after it loads', async ({page}) => {
  await page.setViewportSize({width: 320, height: 720});
  const name = 'Saved strategy recovered after unavailable library';
  await page.route('**/strategies/v1?limit=40', route => route.fulfill({json: [
    {strategy_id: 'sample', name, version: 1, status: 'READY_FOR_EVALUATION',
     purpose: 'HISTORICAL_SIMULATION', created_at: 1780899120000}
  ]}));
  await page.goto('/');
  await page.getByRole('button', {name: 'Open navigation'}).click();
  await page.locator('.sidebar').getByText('Strategy Builder').click();
  const saved = page.getByRole('button', {name, exact: true});
  await expect(saved).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  expect(await page.locator('.main').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  expect(await saved.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  await saved.scrollIntoViewIfNeeded();
  await expect(saved).toBeInViewport({ratio: 1});
});
