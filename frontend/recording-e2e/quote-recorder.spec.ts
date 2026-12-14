import {readFile} from 'node:fs/promises';
import {expect, test} from '@playwright/test';
import {startRecording, stopRecording, releaseRecordings} from './recorder';

test.afterEach(async ({page, request}) => {
  await releaseRecordings(page, request);
});

test('recording survives navigation and exports the same sampled quotes after stop',async ({page},info)=>{
  const click=(name:string)=>page.getByRole('button',{name,exact:true}).click();
  await page.goto('/');
  await click('Data Library');
  const recorder=page.locator('.quote-recorder');
  await recorder.getByLabel('Quote symbols').fill('EURUSD, eurusd');
  await expect(recorder.getByRole('button',{name:'Start recording'})).toBeDisabled();
  await recorder.getByLabel('Quote symbols').fill('EURUSD, GBPUSD');
  const id=await startRecording(page,'SAMPLES');
  const quotes=recorder.getByRole('table',{name:'Latest recorded quotes'});
  await expect(quotes.getByText('1.0812')).toHaveCount(2);
  await expect(quotes.getByText('1.0814')).toHaveCount(2);
  await recorder.screenshot({path:info.outputPath('running.png')});
  await click('Market Terminal');
  await click('Data Library');
  await expect(recorder.getByText('RUNNING',{exact:true})).toBeVisible();
  const href=await stopRecording(page,id);
  await page.reload();
  await click('Data Library');
  await expect(recorder.getByText('Download JSONL')).toHaveAttribute('href',href);
  const download=page.waitForEvent('download');
  await recorder.getByText('Download JSONL').click();
  const body=await readFile(await (await download).path(),'utf8');
  const [header,...rows]=body.trim().split('\n').map(line=>JSON.parse(line));
  expect(header.recording.samples).toBe(rows.length);
  expect(rows.slice(0,2).map(r=>r.symbol)).toEqual(['EURUSD','GBPUSD']);
  expect(rows.every((r,i)=>r.sequence===i+1 && r.bid===1.0812 && r.ask===1.0814)).toBe(true);
});

test('tick history reconciles overlap and recovers the unread tail separately',async ({page},info)=>{
  await page.goto('/');
  await page.getByRole('button',{name:'Data Library',exact:true}).click();
  const panel=page.locator('.quote-recorder');
  const click=(name:string)=>panel.getByRole('button',{name,exact:true}).click();
  await panel.getByLabel('Recording mode').selectOption('TICKS');
  const id=await startRecording(page,'TICKS');
  await expect(panel.getByText(/ticks · [1-9]\d* repeated rows skipped/)).toBeVisible({timeout:10000});
  await panel.screenshot({path:info.outputPath('tick-history.png')});
  const url=await stopRecording(page,id);
  const original=await (await page.request.get(url)).text();
  const [header,...rows]=original.trim().split('\n').map(line=>JSON.parse(line));
  expect(header.format).toBe('tradeforge.ticks.v1');
  expect(rows.length).toBeGreaterThan(1);
  expect(rows.length).toBe(header.recording.samples);
  expect(new Set(rows.map(r=>[r.symbol,r.market_utc_ms,r.ordinal].join('/'))).size).toBe(rows.length);
  expect(rows.filter(r=>r.ordinal===1)).toHaveLength(rows.length/2);
  await click('Recover unread interval');
  await expect(panel.getByText('COMPLETE',{exact:true})).toBeVisible();
  await expect(panel.getByText(/Recovery of/)).toBeVisible();
  const child=await panel.getByText('Download JSONL').getAttribute('href');
  const recovered=await (await page.request.get(child!)).text();
  const run=JSON.parse(recovered.split('\n')[0]).recording;
  expect(run.ticks.parent_id).toBe(header.recording.id);
  expect(run.ticks.from_ms).toBe(header.recording.ticks.cursor_ms);
  expect(run.ticks.until_ms).toBe(header.recording.ended_ms);
  expect(await (await page.request.get(url)).text()).toBe(original);
});
