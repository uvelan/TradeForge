import {readFile} from 'node:fs/promises';
import {expect,test} from '@playwright/test';

for(const width of [320,375,768,1440]){
  test('SMT scan keyboard evidence and unavailable exact replay at '+width,async({page},info)=>{
    await page.setViewportSize({width,height:900});
    await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.page','signals'));
    const base={time:100,price:1.11,confirmed_at:400};
    const lane=(symbol:string)=>({symbol,source:'DUKASCOPY_SAVED',feed_id:'controlled',price_basis:'BID'});
    const missingPeer=width===375,corrected=width===768;
    const record={chart_cutoff:missingPeer||corrected?700:undefined,event_key:'a'.repeat(64),id:'fixture',rules:{alignment_bars:0},version:1,leader:'primary',direction:'bullish',
      status:corrected?'SMT_SOURCE_CORRECTED':'SMT_CONFIRMED',confirmed_at:700,transitions:[{status:'SMT_CONFIRMED',time:700},...(corrected?[{status:'SMT_SOURCE_CORRECTED',time:1000}]:[])],
      primary:{previous:base,current:{...base,time:400}},comparison:{previous:base,current:{...base,time:400}},
      provenance:{authority:'TEST',timeframe:'M5',primary:lane('EURUSD'),comparison:lane('GBPUSD')}};
    const writes:string[]=[];
    page.on('request',r=>{if(r.method()==='POST')writes.push(r.url());});
    await page.route('**/api/indicators/signals?*',r=>r.fulfill({json:{items:[record],total:1,next_cursor:null}}));
    await page.goto('/');await page.getByRole('button',{name:'Bullish SMT'}).click();
    await expect(page.getByText('1 matching')).toBeVisible();
    await expect(page.getByRole('complementary',{name:'Evidence Inspector'})).toHaveCount(0);
    const table=page.locator('.scan-table-wrap');
    expect(await table.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
    if(width===1440){
      const results=await page.locator('.signal-results').boundingBox();
      expect(results!.width).toBeGreaterThan(1000);
      expect(results!.y).toBeLessThan(400);
    }
    await page.getByRole('button',{name:'More filters'}).click();
    await expect(page.getByRole('combobox',{name:'Direction',exact:true})).toHaveValue('bullish');
    await expect(page.getByLabel('Until UTC')).toBeVisible();
    expect(await page.locator('.main').evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
    await page.getByRole('button',{name:'More filters'}).click();
    await expect(page.getByLabel('Until UTC')).toBeHidden();
    if(width===1440){
      for(const format of ['JSON','CSV']){
        const arrived=page.waitForEvent('download');
        await page.getByRole('button',{name:'Export page as '+format}).click();
        const file=await arrived;
        expect(file.suggestedFilename()).toBe('smt-scan-page-1.'+format.toLowerCase());
        const body=await readFile((await file.path())!,'utf8');
        if(format==='JSON')expect(JSON.parse(body)).toMatchObject({total:1,page:1,scan:{filters:{direction:'bullish'}},items:[JSON.parse(JSON.stringify(record))]});
        else expect(body).toContain('"EURUSD","GBPUSD","M5","controlled","controlled"');
      }
    }
    const row=page.locator('.signal-results .signal-row');await row.focus();await page.keyboard.press('Enter');
    await expect(page.getByRole('heading',{name:'Why it matched'})).toBeVisible();
    await expect(page.getByRole('button',{name:'Close evidence'})).toBeVisible();
    expect(await table.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
    await expect(page.getByRole('button',{name:'Open exact replay'})).toBeDisabled();
    await expect(page.getByText(corrected?/does not match this revision/:missingPeer?/pinned archive lane is missing/:/no recorded decision cutoff/)).toBeVisible();
    await page.screenshot({path:info.outputPath('match-'+width+'.png')});
    if(width<768){
      await expect(page.getByRole('button',{name:'Close evidence'})).toBeFocused();
    }
    await page.keyboard.press('Escape');
    await expect(page.getByRole('heading',{name:'Why it matched'})).toHaveCount(0);
    await expect(row).toBeFocused();
    await expect(page).not.toHaveURL(/scan.event/);
    expect(writes).toEqual([]);
  });
}
