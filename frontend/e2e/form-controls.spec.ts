import {expect, test} from '@playwright/test';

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
