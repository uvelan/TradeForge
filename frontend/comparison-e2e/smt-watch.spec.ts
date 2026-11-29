import {expect,test} from '@playwright/test';
import {readFileSync,writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {downloadScanPage} from '../e2e/download-scan-page';
const profile=resolve(process.env.TRADEFORGE_PAIR_STORAGE??'.','scan-browser-state.json');
if(process.env.TRADEFORGE_PAIR_REOPEN==='1')test.use({storageState:profile});

test('restore paired watch and inspect the original confirmation',async({page})=>{
  test.setTimeout(90000);
  const lanes=JSON.parse(readFileSync(resolve('../docs/implementation/evidence/TF-I10A1-dukascopy-nov13/pin.json'),'utf8')).run.selection.series;
  await page.goto('/');
  await page.getByRole('button',{name:'Data Library',exact:true}).click();
  if(process.env.TRADEFORGE_PAIR_REOPEN!=='1'){
    for(const [symbol,key] of [['EURUSD','PRIMARY:M5'],['GBPUSD','COMPARISON:M5']]){
      await page.getByLabel(symbol+' M5 BID partition').selectOption(lanes[key].dataset_id);
    }
    const panel=page.locator('section.card').filter({has:page.getByRole('heading',{name:'Historical SMT watch'})});
    await panel.getByLabel('Start UTC').fill('2026-11-13T12:15');
    await panel.getByLabel('End UTC').fill('2026-11-13T13:40');
    await panel.getByRole('button',{name:'Watch exact M5 pairs'}).click();
  }
  await expect(page.getByText(/EURUSD \/ GBPUSD · COMPLETE · Verified through 2026-11-13T13:40/)).toBeVisible({timeout:45000});
  await page.getByRole('button',{name:'Signal Explorer',exact:true}).click();
  const reopening=process.env.TRADEFORGE_PAIR_REOPEN==='1';
  if(!reopening){
    await page.getByRole('button',{name:'Bullish SMT'}).click();
    await page.getByLabel('Instrument',{exact:true}).fill('EURUSD');
    await page.getByRole('combobox',{name:'Timeframe',exact:true}).selectOption('M5');
    await page.getByRole('button',{name:'Search signals'}).click();
    await page.getByLabel('Transition order').selectOption('oldest');
    await page.getByRole('combobox',{name:'Columns',exact:true}).selectOption('Data');
    await page.getByLabel('Scan name').fill('Bullish archive');
    await page.getByRole('button',{name:'Save scan',exact:true}).click();
    await expect(page.getByRole('status').filter({hasText:'Saved Bullish archive'})).toBeVisible();
    await page.getByRole('combobox',{name:'Direction',exact:true}).selectOption('bearish');
    await expect(page.getByRole('button',{name:'Save scan',exact:true})).toBeDisabled();
  }
  await page.getByRole('combobox',{name:'Saved scans',exact:true}).selectOption('Bullish archive');
  await expect(page.getByRole('combobox',{name:'Direction',exact:true})).toHaveValue('bullish');
  await expect(page.getByRole('combobox',{name:'Columns',exact:true})).toHaveValue('Data');
  await expect(page).toHaveURL(/scan.sort=oldest/);
  await page.reload();
  await expect(page.getByLabel('Instrument',{exact:true})).toHaveValue('EURUSD');
  await expect(page.getByRole('combobox',{name:'Timeframe',exact:true})).toHaveValue('M5');
  await expect(page.getByRole('combobox',{name:'Direction',exact:true})).toHaveValue('bullish');
  await expect(page.getByLabel('Transition order')).toHaveValue('oldest');
  await expect(page.getByRole('combobox',{name:'Columns',exact:true})).toHaveValue('Data');
  console.log('Saved bullish scan:',await page.getByText(/^\d+ matching$/).innerText());
  await page.getByRole('combobox',{name:'Columns',exact:true}).selectOption('Setup');
  await page.getByRole('button',{name:'Bearish SMT'}).click();
  await page.goBack();await expect(page.getByRole('combobox',{name:'Direction',exact:true})).toHaveValue('bullish');
  await page.goForward();await expect(page.getByRole('combobox',{name:'Direction',exact:true})).toHaveValue('bearish');
  const family=page.locator('.signal-results tbody tr').filter({hasText:'bearish'}).filter({hasText:'Invalidated'}).first();
  // Export the displayed latest states before opening a historical revision.
  await expect(family).toBeVisible();
  const requests:string[]=[];
  const track=(r:import('@playwright/test').Request)=>{
    if(r.method()!=='GET'||new URL(r.url()).pathname==='/research/api/indicators/signals')requests.push(r.url());
  };
  page.on('request',track);
  const exported=await downloadScanPage(page,'JSON',1);
  expect(exported.items).toHaveLength(await page.locator('.signal-results tbody .signal-row').count());
  const matched=exported.items.find((r:{event_key:string})=>r.event_key==='7e9485b627eb7c327f80ae78f4e524920c33ef6ffe6802ecdd76397c53985e43');
  expect(matched).toMatchObject({direction:'bearish',status:'SMT_INVALIDATED'});
  for(const [side,key] of [['primary','PRIMARY:M5'],['comparison','COMPARISON:M5']]){
    const lane=matched.provenance[side],pin=lanes[key].partitions[0];
    expect(lane.partitions??[{id:lane.dataset_id,sha256:lane.sha256}]).toContainEqual(expect.objectContaining(pin));
  }
  const [columns,...records]=await downloadScanPage(page,'CSV',1);
  expect(records).toHaveLength(exported.items.length);
  const row=records.find((r:string[])=>r[columns.indexOf('event_key')]===matched.event_key);
  expect(row).toEqual([matched.event_key,matched.strategy_revision.id,'bearish','SMT_INVALIDATED','EURUSD','GBPUSD','M5',
    lanes['PRIMARY:M5'].feed_id,lanes['COMPARISON:M5'].feed_id,'2026-11-13T13:30:00.000Z']);
  console.log('Genuine export',JSON.stringify({page:exported.page,total:exported.total,key:matched.event_key,status:matched.status,revision:matched.strategy_revision.id,requests}));
  expect(requests).toEqual([]);page.off('request',track);
  await family.getByRole('button',{name:/^Confirmed ·/}).focus();await page.keyboard.press('Enter');
  const bookmark=resolve(process.env.TRADEFORGE_PAIR_STORAGE!,'confirmation-url.txt');
  await expect(page).toHaveURL(/scan.revision=SMT_CONFIRMED/);
  if(reopening)await page.goto(readFileSync(bookmark,'utf8'));
  else writeFileSync(bookmark,page.url());
  const inspector=page.getByRole('complementary',{name:'Evidence Inspector'});
  await expect(inspector).toContainText('7e9485b627eb7c327f80ae78f4e524920c33ef6ffe6802ecdd76397c53985e43');
  await expect(inspector.getByText('c04e4d87c513f365988fa35d9e81f4c67eb80afb603623b550b7d82e012c9ff0',{exact:true})).toBeVisible();
  for(const key of ['PRIMARY:M5','COMPARISON:M5']){
    const pin=lanes[key].partitions[0];
    await inspector.getByText('Dataset '+pin.id.slice(0,12)).click();
    await expect(inspector.getByText(pin.sha256,{exact:false})).toBeVisible();
  }
  await expect(inspector.getByRole('heading',{name:'Why it matched'})).toBeVisible();
  await inspector.getByRole('button',{name:'Open exact replay'}).press('Enter');
  await expect(inspector).toContainText('Candle 2026-11-13T13:20:00.000Z · Cutoff 2026-11-13T13:25:00.000Z');
  await inspector.getByRole('button',{name:'Previous candle'}).click();
  await expect(inspector.locator('.evidence-chart span[role=status]')).toHaveText('Candidate');
  await expect(inspector.getByText('c04e4d87c513f365988fa35d9e81f4c67eb80afb603623b550b7d82e012c9ff0',{exact:true})).toHaveCount(0);
  await inspector.getByRole('button',{name:'Exit replay'}).click();
  await page.reload();await expect(inspector).toContainText('7e9485b627eb7c327f80ae78f4e524920c33ef6ffe6802ecdd76397c53985e43');
  const loaded=page.waitForResponse(r=>r.url().includes('/candles?status=SMT_CONFIRMED'));
  await inspector.getByRole('button',{name:'Open recorded chart'}).click();
  const candles=await (await loaded).json();
  for(const side of ['primary','comparison'])expect(candles[side].at(-1).time+300).toBe(Date.parse('2026-11-13T13:25:00Z')/1000);
  await expect(inspector.getByRole('button',{name:'Recorded chart loaded'})).toBeVisible();
  await inspector.getByRole('button',{name:'Replay recorded evidence'}).click();
  const state=inspector.locator('.evidence-chart span[role=status]');
  await expect(state).toHaveText('No visible signal at this cutoff');
  await inspector.getByRole('button',{name:'Last candle'}).click();
  await expect(state).toHaveText('Confirmed');
  await expect(inspector).toContainText('1 confirmed · 0 candidates · 0 invalidated');
  await inspector.getByRole('button',{name:'Previous candle'}).click();
  await expect(state).toHaveText('Candidate');
  await expect(inspector.locator('.badge').first()).toHaveText('Candidate');
  await expect(inspector).toContainText('0 confirmed · 1 candidates · 0 invalidated');
  await expect(inspector.getByText('c04e4d87c513f365988fa35d9e81f4c67eb80afb603623b550b7d82e012c9ff0',{exact:true})).toHaveCount(0);
  await expect(inspector.getByRole('button',{name:'Record lesson'})).toHaveCount(0);
  await inspector.getByRole('button',{name:'Previous candle'}).click();
  await expect(state).toHaveText('No visible signal at this cutoff');
  await inspector.getByRole('button',{name:'Exit replay'}).click();
  await family.getByRole('button',{name:/^Invalidated ·/}).click();
  await inspector.getByRole('button',{name:'Open recorded chart'}).click();
  await inspector.getByRole('button',{name:'Replay recorded evidence'}).click();
  await inspector.getByRole('button',{name:'Last candle'}).click();
  await expect(state).toHaveText('Invalidated');
  await expect(inspector).toContainText('0 confirmed · 0 candidates · 1 invalidated');
  await inspector.getByRole('button',{name:'Previous candle'}).click();
  await expect(state).toHaveText('Confirmed');
  await expect(inspector).toContainText('1 confirmed · 0 candidates · 0 invalidated');
  await page.context().storageState({path:profile});
});
