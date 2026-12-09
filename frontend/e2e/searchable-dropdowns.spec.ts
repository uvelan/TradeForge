import {expect,test} from '@playwright/test';

test('indicator picker searches, stages multiple choices and applies them together',async({page},info)=>{
  await page.goto('/');
  await page.getByRole('button',{name:'Market Terminal',exact:true}).click();
  await page.getByRole('combobox',{name:'Market data source'}).selectOption('DEMO');
  await page.getByText('Indicator library',{exact:true}).click();
  const select=page.getByRole('combobox',{name:'Add indicator',exact:true});
  await select.click();
  const search=page.getByRole('combobox',{name:'Search Add indicator'});
  await expect(search).toBeFocused();
  await search.fill('no such indicator');
  await expect(page.getByRole('status').filter({hasText:'No matching options'})).toBeVisible();
  await search.press('Escape');
  await expect(select).toHaveText('Choose indicators');
  await expect(select).toBeFocused();
  await select.press('r');
  await expect(search).toHaveValue('r');
  await search.fill('moving average');
  const list=page.getByRole('listbox',{name:'Add indicator'});
  await expect(list.getByRole('option',{name:'Weighted moving average',exact:true})).toBeVisible();
  await expect(list).toHaveAttribute('aria-multiselectable','true');
  await expect(list.locator('mark')).toHaveCount(3);
  const popup=page.locator('.tf-options-popup');
  await popup.getByRole('button',{name:'Select shown'}).click();
  await expect(list.locator('[aria-selected=true]')).toHaveCount(3);
  await page.locator('.tf-options-popup').screenshot({path:info.outputPath('indicator-picker.png')});
  await popup.getByRole('button',{name:'Clear',exact:true}).click();
  await search.fill('rsi');
  await search.press('Enter');
  await search.fill('average true range');
  await search.press('Enter');
  await expect(popup.getByRole('status')).toHaveText('2 / 8 selected');
  await popup.getByRole('button',{name:'Done'}).click();
  await expect(list).toHaveCount(0);
  await page.getByRole('button',{name:'Remove Average True Range'}).click();
  await expect(page.getByRole('button',{name:'Remove Relative Strength Index'})).toBeVisible();
  await select.press('ArrowDown');
  await search.fill('average true range');
  await search.press('Enter');
  await popup.getByRole('button',{name:'Done'}).click();
  await page.getByRole('button',{name:'Enable 2 indicators'}).click();
  await expect(page.getByRole('group',{name:'Relative Strength Index',exact:true})).toBeVisible();
  await expect(page.getByRole('group',{name:'Average True Range',exact:true})).toBeVisible();
  await expect(select).toHaveText('Choose indicators');
  await select.click();
  for(let i=0;i<6;i++) await list.locator('[aria-selected=false][aria-disabled=false]').first().click();
  await expect(popup.getByRole('status')).toHaveText('6 / 6 selected');
  await expect(list.locator('[aria-selected=false][aria-disabled=false]')).toHaveCount(0);
  await search.press('Backspace');
  await expect(popup.getByRole('status')).toHaveText('5 / 6 selected');
});

test('broker search includes descriptions beyond the first page of options',async({page})=>{
  const instruments=['EURUSD',...Array.from({length:180},(_,i)=>'TEST'+i)].map(name=>({
    name,description:name==='TEST178'?'Palladium test instrument':name,digits:5
  }));
  await page.route('**/market/mt5/symbols',route=>route.fulfill({json:instruments}));
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','MT5');
  });
  await page.goto('/');
  const select=page.getByRole('combobox',{name:'Primary instrument',exact:true});
  await expect(select.locator('option')).toHaveCount(instruments.length);
  await select.click();
  const list=page.getByRole('listbox',{name:'Primary instrument'});
  await expect(list.getByRole('option')).toHaveCount(60);
  await page.getByRole('combobox',{name:'Search Primary instrument'}).fill('palladium');
  await expect(list.getByRole('option',{name:'TEST178'}).locator('mark')).toHaveText('Palladium');
  await list.getByRole('option',{name:'TEST178'}).click();
  await expect(select).toHaveValue('TEST178');
});

test('catalog picker stays inside a phone viewport and supports touch and keyboard',async({browser,baseURL})=>{
  const context=await browser.newContext({baseURL,viewport:{width:390,height:740},hasTouch:true});
  try{
    const page=await context.newPage();
    await page.goto('/catalog.html');
    const select=page.getByRole('combobox',{name:'Timeframe',exact:true});
    await select.tap();
    const search=page.getByRole('combobox',{name:'Search Timeframe'});
    await search.fill('H');
    const popup=page.locator('.tf-options-popup');
    await expect(popup).toBeInViewport({ratio:1});
    await search.press('ArrowDown');await search.press('Enter');
    await expect(select).toHaveValue('H4');
    await select.tap();await search.press('Tab');
    await expect(popup).toHaveCount(0);
    await expect(select).not.toBeFocused();
  }finally{await context.close();}
});

test('a layout size picker keeps its parent panel open and restores focus',async({page})=>{
  await page.goto('/');
  await page.getByRole('button',{name:'Market Terminal',exact:true}).click();
  await page.getByRole('button',{name:'Layout',exact:true}).click();
  const layout=page.getByRole('dialog',{name:'Workspace layout'});
  const size=layout.getByRole('combobox',{name:'Watchlist size',exact:true});
  await size.click();
  const list=layout.getByRole('listbox',{name:'Watchlist size'});
  await expect(list.getByRole('option',{name:'Automatic'})).toHaveAttribute('aria-selected','true');
  const preset=list.getByRole('option',{name:/px/}).first();
  const value=await preset.getAttribute('data-value');
  await preset.click();
  await expect(size).toHaveValue(value!);
  await expect(size).toBeFocused();
  await expect(layout).toBeVisible();
});

for(const [frame,alreadyOn] of [['M3',false],['M3',true],['H4',false],['D1',true]] as const){
  test('Midnight search on '+frame+' with enabled='+alreadyOn,async({page})=>{
    await page.addInitScript(({frame,alreadyOn})=>{
      for(const [k,v] of Object.entries({page:'terminal',source:'DEMO',timeframe:frame,
        'indicators-v1':JSON.stringify([{id:alreadyOn?'midnight_open':'ema'}])}))
        localStorage.setItem('tradeforge.workspace.'+k,v);
    },{frame,alreadyOn});
    await page.goto('/');
    await page.getByRole('button',{name:'Indicators & layers',exact:true}).click();
    await page.getByRole('combobox',{name:'Add indicator',exact:true}).click();
    await page.getByRole('combobox',{name:'Search Add indicator'}).fill('mi');
    const row=page.getByRole('option',{name:'New York Midnight Open',exact:true});
    await expect(row).toBeVisible();
    const incompatible=frame==='D1'||frame==='H4';
    await expect(row).toHaveAttribute('aria-disabled',String(alreadyOn||incompatible));
    if(alreadyOn)await expect(row).toContainText('Already enabled');
    if(incompatible)await expect(row).toContainText('Unavailable on '+frame);
    if(incompatible)await expect(row).toContainText('M3');
    if(alreadyOn||incompatible)await expect(page.getByRole('button',{name:'Select shown'})).toBeDisabled();
  });
}
