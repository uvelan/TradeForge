import {expect,test,type Page} from '@playwright/test';

async function india(page:Page){
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.market','india');
    const csv=['Date,Open,High,Low,Close',...Array.from({length:60},(_,i)=>{
      const d=new Date(Date.UTC(2024,0,i+1)).toISOString().slice(0,10),v=100+i;
      return [d,v,v+2,v-2,v+1].join(',');
    })].join('\n');
    localStorage.setItem('tf.yahoo.daily.v1.RELIANCE.NS',csv);
    localStorage.setItem('tf.yahoo.daily.v1.RELIANCE.BO',csv);
  });
  await page.goto('/');
}
const button=(page:Page,name:string)=>page.getByRole('button',{name,exact:true});
test('India charts keep source prices when switching projections, studying and changing venue',async({page})=>{
  await india(page);
  const picker=page.locator('.ic-chart select[aria-label="Chart type"]').first();
  await expect(picker).toHaveValue('Candlestick');
  for(const mode of ['Line','Renko','Point & Figure','Candlestick']){
    await picker.selectOption(mode);
    await expect(page.locator('.ic-chart .pv-plot > svg').first()).toHaveAttribute('aria-label','RELIANCE · '+mode);
  }
  await button(page,'Studies').click();
  const studies=page.getByRole('dialog',{name:'Technical studies'});
  await studies.getByRole('button',{name:/Simple moving average/}).click();
  await expect(studies.getByRole('button',{name:/On-balance volume/})).toBeDisabled();
  await button(page,'Close studies').click();
  await expect(page.locator('.ic-status')).toContainText('150.50');
  await button(page,'Market Terminal').click();
  await button(page,'4 panes').click();
  await expect(page.locator('.ic-pane')).toHaveCount(4);
  const interval=page.locator('.ic-chart select[aria-label^="Chart interval"]').first();
  await interval.selectOption('1W');
  await expect(page.locator('.ic-source').first()).toContainText('1W');
  await button(page,'1 pane').click();
  await interval.selectOption('1D');
  await expect(interval).toHaveValue('1D');
  await button(page,'4 panes').click();
  await expect(page.locator('.ic-chart select[aria-label^="Chart interval"]').last()).toHaveValue('1D');
  await button(page,'BSE').click();
  await expect(page.locator('.ic-pane')).toHaveCount(1);
  await expect(button(page,'Studies')).toBeVisible();
});

test('India studies report the profile and require a valid anchor after changing intervals',async({page})=>{
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.market','india');
    const csv=['Date,Open,High,Low,Close,Volume',...Array.from({length:40},(_,i)=>{
      const d=new Date(Date.UTC(2024,0,i+1)).toISOString().slice(0,10);
      return [d,100+i,102+i,99+i,101+i,1000].join(',');
    })].join('\n');
    localStorage.setItem('tf.yahoo.daily.v1.RELIANCE.NS',csv);
  });
  await page.goto('/');
  const chart=page.locator('.ic-chart').first();
  const dialog=chart.getByRole('dialog',{name:'Technical studies'});
  await expect(chart.locator('.ic-status')).toContainText('40 bars');
  await chart.locator('.study-open').click();
  await dialog.getByRole('button',{name:/Volume profile/}).click();
  await button(page,'Close studies').click();
  await expect(chart.locator('.ic-status')).toContainText('Volume profile · 20 bins');
  await chart.locator('.study-open').click();
  await dialog.getByRole('button',{name:/Anchored VWAP/}).click();
  // The initially displayed anchor must not float when the available history changes.
  const firstBar=await dialog.getByLabel('Anchor bar').inputValue();
  const savedAnchor=await page.evaluate(()=>JSON.parse(localStorage.getItem('tf.studies.v1.NSE.RELIANCE.0')||'[]')
    .find((study:{id:string})=>study.id==='anchored')?.anchor);
  expect(savedAnchor).toBe(Number(firstBar));
  await dialog.getByLabel('Anchor bar').selectOption({index:1});
  await button(page,'Close studies').click();
  await expect(chart.locator('.ic-status')).toContainText('Anchored VWAP');
  await chart.getByLabel(/Chart interval/).selectOption('1W');
  await expect(chart.locator('.ic-status')).toContainText('Choose an anchor');
  await expect(chart.locator('.ic-status')).toContainText('20 bins');
  await page.evaluate(()=>localStorage.setItem('tf.preset.NSEDefault',JSON.stringify([{id:'anchored',period:20}])));
  await chart.locator('.study-open').click();
  await dialog.getByRole('button',{name:'Load preset'}).click();
  await expect(dialog.getByLabel('Anchor bar')).toHaveValue('');
  await dialog.getByLabel('Anchor bar').selectOption({index:1});
  await button(page,'Close studies').click();
  await expect(chart.locator('.ic-status')).toContainText('Anchored VWAP');
});

test('adding a stock while editing a watchlist keeps the symbol list in sync',async({page})=>{
  await india(page);
  await button(page,'Watchlists').click();
  const symbols=page.getByLabel('Symbols · up to 12');
  await symbols.fill('INFY, TCS');
  const lookup=page.getByLabel('Find stock by symbol');
  await lookup.fill('TFLIST');
  await lookup.press('Enter');
  await expect(symbols).toHaveValue('TFLIST, INFY, TCS');
});

test('preview a financial report, run a saved stock screen and restore its alert',async({page})=>{
  await india(page);
  await button(page,'Fundamentals').click();
  const lookup=page.getByLabel('Find stock by symbol');
  await lookup.fill('TFSAMPLE');
  await lookup.press('Enter');
  await expect(page.locator('.fin-page')).toContainText('TFSAMPLE');
  await button(page,'Filings').click();
  await page.getByText(/Import an exchange filing/).click();
  await page.getByLabel('Filing ISIN').fill('INE000A01001');
  await page.getByLabel('Filing sector').fill('Technology');
  await page.getByLabel('Reporting period end').fill('2024-03-31');
  await page.getByLabel('Published with offset').fill('2024-05-11T12:00+05:30');
  await page.getByLabel('Source URL').fill('https://example.org/filing');
  await page.getByLabel('Filing document').setInputFiles({name:'annual.csv',mimeType:'text/csv',buffer:Buffer.from('metric,value,unit\nrevenue,220,crore\nnet_income,45,crore\ndebt,20,crore\nequity,100,crore')});
  await button(page,'Preview filing').click();
  await expect(page.locator('.fin-import')).toContainText('2,20,00,00,000');
  await button(page,'Confirm import').click();
  await expect(page.locator('.fin-import')).toContainText('Statement saved');
  await button(page,'Statements').click();
  await expect(page.locator('.fin-table')).toContainText('220');
  await button(page,'Scorecard').click();
  await page.getByLabel('Scoring preset').selectOption('Growth');
  await expect(page.locator('.fin-score output')).toContainText('Insufficient coverage');
  await page.locator('.fin-rule select').first().selectOption('debt_equity');
  await page.getByLabel('Full points').first().fill('1');
  await page.getByLabel('Weight %').first().fill('80');
  await page.getByLabel('Weight %').last().fill('20');
  await expect(page.locator('.fin-score output')).toContainText('20 / 100 · 80% covered');
  await button(page,'Signal Explorer').click();
  await button(page,'+ Add condition').click();
  await page.locator('.fin-group select').first().selectOption('debt_equity');
  await page.locator('.fin-group select').last().selectOption('<');
  await page.getByLabel('Threshold',{exact:true}).fill('1');
  await expect(page.locator('.fin-table tbody tr')).toHaveCount(1);
  await page.getByLabel('screen name').fill('Leverage');
  await button(page,'Save screen').click();
  await expect(page.locator('.fin-page')).toContainText('Leverage · revision 1');
  await page.getByText(/Watchlist alerts · 0 enabled/).click();
  await button(page,'Save alert').click();
  await expect(page.getByText(/Watchlist alerts · 1 enabled/)).toBeVisible();
  await button(page,'Pause').click();
  await expect(button(page,'Resume')).toBeVisible();
  await page.reload();
  await expect(page.locator('.fin-page')).toContainText('Leverage · v1');
  await button(page,'BSE').click();
  await button(page,'Watchlists').click();
  await expect(page.locator('.fin-page')).not.toContainText('Leverage');
});

test('Forex can return from all projections to the interactive chart',async({page})=>{
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','DEMO');
  });
  await page.goto('/');
  const chart=page.locator('.primary-chart').first();
  const picker=chart.locator('select[aria-label="Chart type"]');
  await expect(chart.locator('canvas').first()).toBeVisible();
  for(const mode of ['Line','Renko','Point & Figure','Candlestick']){
    await picker.selectOption(mode);
    await expect(picker).toBeVisible();
    await expect(chart.locator('.pv-replacement')).toHaveCount(mode==='Renko'||mode==='Point & Figure'?1:0);
  }
  await expect(chart.getByLabel('Interactive market candlestick chart')).toBeVisible();
});
