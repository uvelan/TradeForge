import {expect, test} from '@playwright/test';

test('cash strategy uploads and checkboxes use the shared theme and fit on phones', async ({page}) => {
  await page.addInitScript(() => {
    localStorage.setItem('tradeforge.workspace.market', 'india');
    localStorage.setItem('tf.desk.NSE', 'Strategy Builder');
  });
  await page.goto('/');
  const sector = page.getByLabel(/Sector map/);
  const tariff = page.getByLabel(/Dated tariff schedule/);
  const depth = page.getByRole('checkbox', {name: /Limit forward fills/});
  await expect(depth).toBeVisible();
  await expect(depth).toHaveCSS('appearance', 'none');
  await expect(depth).toHaveCSS('width', '18px');
  await expect(depth).toHaveCSS('height', '18px');
  const unchecked = await depth.evaluate(el => getComputedStyle(el).backgroundColor);
  await depth.press('Space');
  await expect(depth).toBeChecked();
  await expect(depth).not.toHaveCSS('background-color', unchecked);
  for (const picker of [sector, tariff]) {
    const button = await picker.evaluate(el => {
      const style = getComputedStyle(el, '::file-selector-button');
      return {color: style.color, icon: style.backgroundImage};
    });
    await expect(depth).toHaveCSS('background-color', button.color);
    expect(button.icon).not.toBe('none');
  }
  await expect(page.getByLabel('Units ahead at best price')).toBeVisible();
  await depth.press('Tab');
  await expect(tariff).toBeFocused();
  await expect(tariff).not.toHaveCSS('box-shadow', 'none');
  await sector.setInputFiles({name: 'a-long-sector-map-for-the-narrow-strategy-editor.json',
    mimeType: 'application/json', buffer: Buffer.from('{"RELIANCE":"Energy"}')});
  await expect(page.getByLabel(/Sector map · 1 stock/)).toBeVisible();
  for (const width of [1440, 320]) {
    await page.setViewportSize({width, height: 800});
    const [first, second, action] = await Promise.all([
      sector.boundingBox(), tariff.boundingBox(), page.getByRole('button', {name: 'Use estimated fees'}).boundingBox()
    ]);
    expect(first!.x).toBe(second!.x);
    expect(first!.width).toBe(second!.width);
    expect(width === 320 ? action!.y - second!.y - second!.height : action!.x - second!.x - second!.width).toBeGreaterThanOrEqual(8);
    expect(await page.locator('.main').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
  }
  await tariff.setInputFiles({name: 'fees.json', mimeType: 'application/json', buffer: Buffer.from('[]')});
  await page.getByRole('button', {name: 'Use estimated fees'}).click();
  await expect(tariff).toHaveValue('');
  await page.emulateMedia({forcedColors: 'active'});
  await expect(depth).toHaveCSS('appearance', 'auto');
});

for (const width of [320, 1440]) {
  test('layer search and actions fit at ' + width, async ({page}) => {
    await page.setViewportSize({width, height: 900});
    await page.addInitScript(() => {
      localStorage.setItem('tradeforge.workspace.page', 'terminal');
      localStorage.setItem('tradeforge.workspace.source', 'DEMO');
    });
    await page.goto('/');
    await page.getByRole('button', {name: 'Indicators & layers', exact: true}).click();
    const dialog = page.getByRole('dialog', {name: 'Indicators & layers'});
    const field = dialog.getByRole('searchbox', {name: 'Find a layer'});
    const action = dialog.getByRole('button', {name: 'Inspect candle evidence'});
    await expect(field).toHaveAttribute('placeholder', 'Search layers…');
    const inputBox = (await field.boundingBox())!;
    const buttonBox = (await action.boundingBox())!;
    expect(inputBox.height).toBe(40);
    expect(buttonBox.height).toBe(inputBox.height);
    await expect(action).toHaveCSS('border-radius', '10px');
    expect(width === 320 ? buttonBox.y - inputBox.y - inputBox.height : buttonBox.x - inputBox.x - inputBox.width).toBe(10);
    expect(await dialog.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await field.hover();
    await field.focus();
    const accent = await dialog.locator('.tf-search > svg').evaluate(el => getComputedStyle(el).color);
    await expect(field).toHaveCSS('border-top-color', accent);
    await field.fill('no such layer');
    await expect(action).toBeHidden();
    await dialog.getByRole('button', {name: 'Clear search', exact: true}).click();
    await expect(field).toBeFocused();
    await expect(field).toHaveValue('');
    await expect(action).toBeVisible();
  });
}

test('catalog validation describes the invalid field and clears after correction', async ({page}) => {
  await page.goto('/catalog.html');
  const symbol = page.getByRole('textbox', {name: 'MT5 symbol'});
  await symbol.fill('');
  await symbol.press('Tab');
  await symbol.hover();
  await expect(symbol).toHaveAttribute('aria-invalid', 'true');
  await expect(symbol).toHaveCSS('border-top-color', 'rgb(248, 113, 113)');
  await expect(symbol).toHaveAccessibleDescription(/fill out this field/i);
  await symbol.fill('EURUSD');
  await expect(symbol).not.toHaveAttribute('aria-invalid');
  await expect(symbol).toHaveAccessibleDescription('');
});

test('CRT settings fit their narrow editor including long choices and actions', async ({page}) => {
  await page.setViewportSize({width: 320, height: 800});
  await page.addInitScript(() => {
    localStorage.setItem('tradeforge.workspace.page', 'terminal');
    localStorage.setItem('tradeforge.workspace.source', 'DEMO');
    localStorage.setItem('tradeforge.workspace.indicators-v1', JSON.stringify([{id: 'candle_range_theory'}]));
  });
  await page.goto('/');
  await page.getByRole('button', {name: /Candle Range Theory.*settings/}).first().press('Enter');
  const editor = page.getByRole('dialog', {name: /Candle Range Theory/});
  await expect(editor.getByLabel('CRT market schedule')).toBeVisible();
  const body = editor.locator('.indicator-editor-body');
  expect(await body.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
});
