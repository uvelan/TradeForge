import {expect, test} from '@playwright/test';
import {root, startRecording, stopRecording, releaseRecordings} from './recorder';

test.afterEach(async ({page, request}) => {
  await releaseRecordings(page, request);
});

test('stopped ticks expose bid and ask previews without changing the export',async ({page})=>{
  await page.goto('/');
  await page.getByRole('button',{name:'Data Library',exact:true}).click();
  const panel=page.locator('.quote-recorder');
  const click=(name:string)=>panel.getByRole('button',{name,exact:true}).click();
  await panel.getByLabel('Recording mode').selectOption('TICKS');
  // Force a non-empty previous summary even when this test runs alone.
  const previous=await startRecording(page,'TICKS');
  await expect(panel.getByText(/[1-9]\d* ticks ·/)).toBeVisible({timeout:10000});
  await stopRecording(page,previous);

  const release=Promise.withResolvers<void>();
  await page.route('**'+root,async route=>{
    if(route.request().method()==='POST')await release.promise;
    await route.continue();
  });
  const [id]=await Promise.all([
    startRecording(page,'TICKS'),
    (async ()=>{
      try {
        await expect(panel.getByRole('button',{name:'Start recording'})).toBeDisabled();
        await expect(panel.getByText('Download JSONL')).toHaveAttribute('href',root+'/'+previous+'/download');
      } finally {
        release.resolve();
      }
    })(),
  ]);
  expect(id).not.toBe(previous);
  await expect(panel.getByText(/[1-9]\d* ticks ·/)).toBeVisible({timeout:10000});
  await expect(panel.getByRole('button',{name:'Preview candles'})).toHaveCount(0);
  const url=await stopRecording(page,id);
  const download=await page.request.get(url);
  expect(download.ok()).toBe(true);
  const original=await download.text();
  const [header,...rows]=original.trim().split('\n').map(line=>JSON.parse(line));
  expect(header.recording).toMatchObject({id,state:'STOPPED',samples:rows.length});
  expect(new Set(rows.map(row=>row.symbol))).toEqual(new Set(['EURUSD','GBPUSD']));
  await click('Preview candles');
  const table=panel.getByRole('table',{name:'Recorded candle values'});
  await expect(table).toContainText('1.0812');
  await expect(table).toContainText('Partial edge');
  const canvas=await panel.locator('.tick-preview-chart canvas').first().elementHandle();
  await click('Ask');
  expect(await canvas.evaluate(el=>el.isConnected)).toBe(true);
  await expect(table).toContainText('1.0814');
  await expect(panel.getByRole('img',{name:'Recorded ask candles in UTC'})).toBeVisible();
  await panel.getByLabel('Recorded symbol').selectOption('GBPUSD');
  await panel.getByLabel('Candle interval').selectOption('M5');
  await expect(table).toContainText(/[12]\/5/);
  await expect(panel.getByRole('button',{name:'Ask',exact:true})).toHaveAttribute('aria-pressed','true');
  await click('Hide candles');
  await expect(table).toHaveCount(0);
  expect(await (await page.request.get(url)).text()).toBe(original);
});

test('a pending symbol cannot replace the selected candle view',async ({page},info)=>{
  const run={id:'recorded',state:'COMPLETE',mode:'TICKS',symbols:['EURUSD','GBPUSD'],started_ms:0,
    deadline_ms:1800000,interval_seconds:1,samples:200,latest:[],
    ticks:{from_ms:0,cursor_ms:1800000,until_ms:1800000,duplicates:0,retries:0,recovered_windows:0,empty_reads:0}};
  const wait=Promise.withResolvers<void>(), release=Promise.withResolvers<void>();
  await page.route('**'+root+'**',async route=>{
    const url=new URL(route.request().url());
    if(url.pathname===root)return route.fulfill({json:{items:[run],next_cursor:null}});
    if(!url.pathname.endsWith('/candles'))return route.fulfill({json:run});
    const symbol=url.searchParams.get('symbol');
    if(symbol==='EURUSD'){
      wait.resolve();
      await release.promise;
      return route.fulfill({status:409,json:{detail:'Stale request'}});
    }
    const slots=Array.from({length:30},(_,i)=>{
      const empty=i===15, clipped=i===0;
      const open=1.26+Math.sin(i/4)*0.001;
      const round=(n:number)=>Number(n.toFixed(5));
      const prices=(p:number)=>({open:round(p),high:round(p+0.0006),low:round(p-0.0006),close:round(p+Math.cos(i)*0.0004)});
      return {open_ms:Date.UTC(2026,11,11,9,i),status:empty?'EMPTY':clipped?'PARTIAL':'OBSERVED',clipped,
        minutes_with_ticks:empty?0:1,tick_count:empty?0:6,late_count:i===2?1:0,
        bid:empty?null:prices(open),ask:empty?null:prices(open+0.0002)};
    });
    return route.fulfill({json:{recording_id:run.id,symbol,timeframe:'M1',tick_count:174,slots}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Data Library',exact:true}).click();
  const preview=page.getByRole('region',{name:'Recorded candles'});
  await preview.getByRole('button',{name:'Preview candles'}).click();
  await wait.promise;
  await preview.getByLabel('Recorded symbol').selectOption('GBPUSD');
  await expect(preview).toContainText('174 ticks · 1 late · 1 partial · 1 empty');
  const stale=page.waitForResponse(r=>r.url().includes('candles?symbol=EURUSD'));
  release.resolve();
  await stale;
  await expect(preview.getByLabel('Recorded symbol')).toHaveValue('GBPUSD');
  await expect(preview).not.toContainText('Stale request');
  const gap=preview.getByRole('row').filter({hasText:'Empty'});
  await expect(gap.getByRole('cell',{name:'—'})).toHaveCount(4);
  await page.mouse.move(0,0);
  await preview.screenshot({path:info.outputPath('preview.png')});
});
