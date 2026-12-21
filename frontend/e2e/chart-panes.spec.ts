import {expect,test,type Page} from '@playwright/test';

const panes=(page:Page,count:number)=>page.getByRole('group',{name:'Chart panes'})
  .getByRole('button',{name:count===1?'1 pane':count+' panes',exact:true});

test('Forex chart panes persist across the dashboard and terminal with a full-width third layout',async({page},info)=>{
  await page.setViewportSize({width:1440,height:900});
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.source','DEMO'));
  await page.goto('/');
  await panes(page,3).click();
  await expect(page.locator('.overview-chart-grid .chart-input')).toHaveCount(3);
  await page.locator('.sidebar').getByRole('button',{name:'Market Terminal',exact:true}).click();
  const grid=page.locator('.terminal-chart-columns');
  await expect(panes(page,3)).toHaveAttribute('aria-pressed','true');
  await expect(grid.locator('.chart-input')).toHaveCount(3);
  expect(await grid.evaluate(el=>el.firstElementChild!.clientWidth>=el.clientWidth-2)).toBe(true);
  await page.getByLabel('View 2 timeframe',{exact:true}).selectOption('M30');
  for(const count of [1,2,3,4]){
    await panes(page,count).click();
    await expect(grid.locator('.chart-input')).toHaveCount(count);
    await expect(page.getByLabel('Chart layout',{exact:true})).toHaveValue(String(count));
  }
  await expect(page.getByLabel('View 2 timeframe',{exact:true})).toHaveValue('M30');
  await page.screenshot({path:info.outputPath('forex.png')});
  await page.reload();
  await expect(grid.locator('.chart-input')).toHaveCount(4);
  await page.setViewportSize({width:390,height:844});
  await panes(page,2).click();
  await expect(grid.locator('.chart-input')).toHaveCount(2);
  expect(await grid.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
});

test('India chart panes and symbol choices follow the selected exchange',async({page},info)=>{
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.market','india');
    localStorage.setItem('tf.grid.BSE','99');
    const csv=['Date,Open,High,Low,Close',...Array.from({length:45},(_,i)=>
      [new Date(Date.UTC(2025,0,i+1)).toISOString().slice(0,10),100+i,103+i,98+i,102+i].join(','))].join('\n');
    for(const name of ['RELIANCE','HDFCBANK','INFY'])localStorage.setItem('tf.yahoo.daily.v1.'+name+'.NS',csv);
  });
  await page.goto('/');
  await panes(page,3).click();
  await expect(page.locator('.ic-pane')).toHaveCount(3);
  await page.getByRole('button',{name:'Market Terminal',exact:true}).click();
  const grid=page.locator('.ic-grid');
  await expect(grid.locator('.ic-pane')).toHaveCount(3);
  await expect(grid.locator('.pv-plot > svg')).toHaveCount(3);
  await page.getByLabel('Pane 2 symbol').selectOption('INFY');
  await panes(page,4).click();
  await expect(grid.locator('.pv-plot > svg')).toHaveCount(4);
  await grid.scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath('india.png')});
  for(const count of [4,1,2,3]){
    await panes(page,count).click();
    await expect(grid.locator('.ic-pane')).toHaveCount(count);
  }
  await page.reload();
  await expect(panes(page,3)).toHaveAttribute('aria-pressed','true');
  await expect(page.getByLabel('Pane 2 symbol')).toHaveValue('INFY');
  await page.getByRole('button',{name:'BSE',exact:true}).click();
  await expect(panes(page,1)).toHaveAttribute('aria-pressed','true');
  await panes(page,4).click();
  await expect(grid.locator('.ic-pane')).toHaveCount(4);
  await page.getByRole('button',{name:'NSE',exact:true}).click();
  await expect(grid.locator('.ic-pane')).toHaveCount(3);
  await page.setViewportSize({width:390,height:844});
  await panes(page,4).click();
  await expect(grid.locator('.ic-pane')).toHaveCount(4);
  expect(await grid.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
});
