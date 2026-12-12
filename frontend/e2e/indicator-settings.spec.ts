import {expect,test} from '@playwright/test';

for(const width of [1440,390]){
  test('indicator rows open independent settings at '+width,async({page})=>{
    await page.setViewportSize({width,height:900});
    await page.addInitScript(()=>{
      localStorage.setItem('tradeforge.workspace.page','terminal');
      localStorage.setItem('tradeforge.workspace.source','DEMO');
      const key='tradeforge.workspace.indicators-v1';
      if(!localStorage.getItem(key))localStorage.setItem(key,JSON.stringify([{id:'ema',period:'12'},{id:'rsi',period:'14'}]));
    });
    await page.goto('/');
    const panel=page.getByRole('region',{name:'Indicators panel',exact:true});
    const ema=panel.getByRole('button',{name:'Exponential moving average settings'});
    const rsi=panel.getByRole('button',{name:'Relative Strength Index settings'});
    await expect(ema).toContainText('12');
    await expect(rsi).toContainText('14');
    await expect(panel.getByLabel('Period',{exact:true})).toHaveCount(0);
    await ema.press('Enter');
    const settings=page.getByRole('dialog',{name:'Exponential moving average settings'});
    await expect(settings.getByLabel('Period')).toHaveValue('12');
    await expect(settings.locator('.indicator-editor-body').getByRole('group')).toHaveCount(1);
    const box=(await settings.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x+box.width).toBeLessThanOrEqual(width);
    await settings.getByLabel('Period').fill('18');
    await page.keyboard.press('Escape');
    await expect(settings).toBeHidden();
    await expect(ema).toBeFocused();
    await expect(ema).toContainText('18');
    await rsi.click();
    const other=page.getByRole('dialog',{name:'Relative Strength Index settings'});
    await expect(other.getByLabel('Period')).toHaveValue('14');
    await other.getByRole('button',{name:'Close indicator settings'}).click();
    await expect(rsi).toBeFocused();
    await page.reload();
    await expect(ema).toContainText('18');
    await expect(rsi).toContainText('14');
  });
}

test('delete removes just the chosen indicator and persists across reload',async({page})=>{
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','DEMO');
    const indicators='tradeforge.workspace.indicators-v1';
    if(localStorage.getItem(indicators)===null){
      localStorage.setItem(indicators,JSON.stringify([{id:'fair_value_gap'}]));
      localStorage.setItem('tradeforge.workspace.indicator','ema');
      localStorage.setItem('tradeforge.workspace.indicator-period','12');
    }
  });
  await page.goto('/');
  const panel=page.getByRole('region',{name:'Indicators panel',exact:true});
  const removeGap=panel.getByRole('button',{name:'Delete Fair Value Gaps (FVG)',exact:true});
  const removeEma=panel.getByRole('button',{name:'Delete Exponential moving average',exact:true});
  await expect(panel).toContainText('2 active');
  await removeGap.press('Enter');
  await expect(removeGap).toHaveCount(0);
  await expect(panel.getByRole('dialog')).toHaveCount(0);
  await expect(panel).toContainText('1 active');
  await page.reload();
  await expect(removeEma).toBeVisible();
  await expect(removeGap).toHaveCount(0);
  await removeEma.click();
  await expect(panel).toContainText('0 active');
  await page.reload();
  await expect(panel).toContainText('0 active');
  await expect(removeEma).toHaveCount(0);
});

test('drag settings and edit the same chart from a separate window',async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','DEMO');
    localStorage.setItem('tradeforge.workspace.indicators-v1',JSON.stringify([{id:'ema',period:'12'}]));
  });
  await page.goto('/');
  const row=page.getByRole('button',{name:'Exponential moving average settings'});
  await row.click();
  const dialog=page.getByRole('dialog',{name:'Exponential moving average settings'});
  const before=(await dialog.boundingBox())!;
  const grip=dialog.locator('.indicator-titlebar');
  const box=(await grip.boundingBox())!;
  const x=box.x+box.width/2,y=box.y+box.height/2;
  await page.mouse.move(x,y);
  await page.mouse.down();
  await page.mouse.move(x-180,y-120,{steps:6});
  await page.mouse.up();
  const moved=(await dialog.boundingBox())!;
  expect(moved.x).toBeCloseTo(before.x-180,0);
  expect(moved.y).toBeCloseTo(before.y-120,0);
  await grip.press('ArrowUp');
  expect((await dialog.boundingBox())!.y).toBeCloseTo(moved.y-16,0);
  await page.setViewportSize({width:800,height:700});
  await expect.poll(async()=>{const d=(await dialog.boundingBox())!;return d.x+d.width;}).toBeLessThanOrEqual(800);
  const [child]=await Promise.all([page.waitForEvent('popup'),dialog.getByRole('button',{name:'Open in separate window'}).click()]);
  await expect(child).toHaveTitle('Exponential moving average settings');
  await child.getByLabel('Period',{exact:true}).fill('23');
  await expect(row).toContainText('23');
  await child.close();
  await expect(row).toBeFocused();
  await row.click();
  await expect(dialog.getByLabel('Period')).toHaveValue('23');
  await dialog.getByRole('button',{name:'Close indicator settings'}).click();
  await page.getByRole('button',{name:'Indicators & layers',exact:true}).click();
  const [library]=await Promise.all([page.waitForEvent('popup'),page.getByRole('button',{name:'Open in separate window'}).click()]);
  await expect(page.getByRole('dialog',{name:'Indicators & layers',exact:true})).toHaveCount(0);
  await library.getByRole('combobox',{name:'Evidence timing policy'}).click();
  await library.getByRole('listbox').getByRole('option',{name:'Strict causal'}).click();
  await library.getByRole('combobox',{name:'Add indicator',exact:true}).click();
  await library.getByRole('combobox',{name:'Search Add indicator'}).fill('RSI');
  await library.locator('[role="option"][data-value="rsi"]').click();
  await library.getByRole('button',{name:'Done',exact:true}).click();
  await library.getByRole('button',{name:'Enable indicator',exact:true}).click();
  await expect(page.getByRole('button',{name:'Relative Strength Index settings'})).toBeVisible();
  await Promise.all([library.waitForEvent('close'),library.getByRole('button',{name:'Close indicator settings'}).click()]);
});
