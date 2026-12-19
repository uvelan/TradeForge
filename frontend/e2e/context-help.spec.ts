import {expect, test, type Locator, type Page} from '@playwright/test';

async function checkHelp(page:Page, control:Locator){
  const id=await control.getAttribute('data-tf-method');
  expect(id).toMatch(/^control\./);
  await page.keyboard.press('F1');
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  await dialog.getByText('Method, revision and source').click();
  await expect(dialog.getByText(id!,{exact:true})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
}

test('F1 follows the latest hover or focus without triggering catalog actions',async({page})=>{
  const writes:string[]=[];
  await page.route('**/api/mt5',route=>route.fulfill({json:{status:'OFFLINE'}}));
  await page.route('**/api/datasets',route=>route.fulfill({json:[]}));
  await page.route('**/api/datasets/*',route=>{
    writes.push(route.request().method());
    return route.abort();
  });
  await page.goto('/catalog.html');
  const input=page.getByLabel('MT5 symbol');
  const generate=page.getByRole('button',{name:'Generate EURUSD simulation'});
  const submit=page.getByRole('button',{name:'Import MT5 candles'});
  await expect(generate).toBeEnabled();
  await input.fill('DEMOONLY');
  await generate.hover();
  await expect(input).toBeFocused();
  await checkHelp(page,generate);
  await expect(input).toBeFocused();
  await submit.hover();
  await generate.focus();
  await checkHelp(page,generate);
  await expect(generate).toBeFocused();
  await input.focus();
  await checkHelp(page,input);
  await expect(input).toHaveValue('DEMOONLY');
  expect(writes).toEqual([]);
  await expect(page).toHaveURL(/\/catalog\.html$/);
});

test('F1 in a detached evidence editor opens and dismisses in the same document',async({page})=>{
  await page.setViewportSize({width:1376,height:880});
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','DEMO');
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Drawing layers',exact:true}).click();
  await page.getByRole('button',{name:'Close Drawing layers settings'}).click();
  await page.getByRole('navigation',{name:'Inspector views'}).getByRole('button',{name:'Evidence',exact:true}).click();
  const evidence=page.getByRole('dialog',{name:'Evidence settings'});
  const opened=page.waitForEvent('popup');
  await evidence.getByRole('button',{name:'Open in separate window'}).click();
  const popup=await opened;
  const selector=popup.getByLabel('SMT comparison');
  const before=await selector.inputValue();
  await selector.focus();
  await checkHelp(popup,selector);
  await expect(selector).toBeFocused();
  await expect(selector).toHaveValue(before);
  await expect(page.getByRole('dialog',{name:'Methods and Strategies'})).toHaveCount(0);
  await popup.close();
});
