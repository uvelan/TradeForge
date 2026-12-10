import {expect,test} from '@playwright/test';

for(const [symbol,day,nativeHour] of [['EURUSD','2026-12-09',12],['AUDUSD','2026-06-11',13],['NZDUSD','2026-09-02',15]] as const){
  test('recorded candle clocks and bookmark survive reload for '+symbol,async({page})=>{
    const cases=await (await page.request.post('/research/api/test/recorded-clock-fixtures')).json();
    const record=cases.find((r:{symbol:string})=>r.symbol===symbol);
    await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.page','signals'));
    await page.goto('/');
    const inspector=page.getByLabel('Evidence Inspector');
    const replay=async()=>{
      // Other monitor fixtures may have produced the same instrument pair. Use the frozen event key.
      const result=await page.request.get('/research/api/indicators/signals?event_key='+record.key);
      expect((await result.json()).items[0].event_key).toBe(record.key);
      await page.getByLabel('Signal, dataset or trade ID').fill(record.key);
      await page.getByRole('button',{name:'Search signals'}).click();
      await expect(page.getByText('1 matching',{exact:true})).toBeVisible();
      const row=page.locator('.signal-row').filter({hasText:symbol+' / GBPUSD'}).first();
      await row.click();
      await expect(inspector.locator('.evidence-id').first()).toHaveText(record.key);
      await inspector.getByRole('button',{name:'Open recorded chart'}).click();
      const call=page.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
      await inspector.getByRole('button',{name:'Replay recorded evidence'}).click();
      const session=await (await call).json();
      expect(session.request.signal_reference.event_key).toBe(record.key);
      return session;
    };
    const session=await replay();
    const region=inspector.getByRole('region',{name:'Historical replay'});
    const banner=inspector.locator('p[role=status]').first();
    const expected=(minute:string)=>day+'T'+(symbol==='NZDUSD'?nativeHour:10)+':'+minute+':00.000'+(symbol==='NZDUSD'?' broker time (UTC unverified)':'Z');
    await region.getByRole('button',{name:'Next candle'}).click();
    await expect(banner).toContainText(expected('21'));
    await expect(region.locator('output')).toContainText(expected('22'));
    await region.getByRole('button',{name:'Bookmark candle'}).click();
    await region.getByLabel('Jump to event').selectOption({label:'Signal confirmation'});
    await expect(banner).toContainText(expected('29'));
    await expect(banner).toContainText(day+'T10:30:09.000Z');
    await expect(region.locator('output')).toContainText(expected('30'));
    expect(session.market.candles[9].time).toBe(record.native-60);
    await region.getByRole('button',{name:'Save replay position'}).click();
    await expect(region.getByText('Replay position saved')).toBeVisible();
    await page.reload();
    const reopened=await replay();
    expect(reopened.id).toBe(session.id);
    await expect(region.getByRole('slider')).toHaveValue('9');
    await expect(region.getByLabel('Bookmarks').locator('option').last()).toHaveText(expected('21'));
    await region.getByLabel('Bookmarks').selectOption({index:1});
    await expect(region.getByRole('slider')).toHaveValue('1');
    await expect(banner).toContainText(expected('21'));
    console.log('RECORDED',JSON.stringify({symbol,event:record.key,session:session.id,position:1,native:session.market.candles[1].time,banner:await banner.innerText(),output:await region.locator('output').innerText()}));
  });
}
