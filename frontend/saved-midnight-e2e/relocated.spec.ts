import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {test,expect} from '@playwright/test';
import {record,run} from './journey';

test('identical archived inputs at a second path retain run identity and the historical label',async({page,request})=>{
  const input=(name:string)=>JSON.parse(readFileSync(join(process.env.MIDNIGHT_EVIDENCE_DIR!,name+'.json'),'utf8'));
  const previous=input('historical-browser'), original=input('original-replay');
  await page.goto('/');await page.getByRole('button',{name:'Strategy Builder',exact:true}).click();
  await page.getByRole('button',{name:previous.name,exact:true}).click();await page.getByRole('button',{name:'Open v1',exact:true}).click();
  await page.getByLabel('Saved runs').selectOption(original.run_id);
  await expect(page.getByRole('region',{name:'Midnight strategy evaluation'})).toContainText('Historical quotes');
  const result=await run(page,'2026-06-08','GBPUSD');
  expect(result.run_id).toBe(original.run_id);expect(result.input_kind).toBe('historical');expect(result.input_pin).toEqual(original.digest);
  await page.getByLabel('Inspect decision').selectOption(previous.case);
  const link=page.getByRole('link',{name:'Open decision candle in Market Terminal'});
  await expect(link).toHaveAttribute('href',previous.replay);await link.click();
  const terminal=page.getByRole('region',{name:'Midnight FVG replay'});
  await expect(terminal).toHaveAttribute('data-cutoff',String(original.cutoff));
  await expect(terminal).toContainText('Historical quotes');await expect(terminal).toContainText('INSUFFICIENT_REWARD');
  const api='/research/api/strategies/v1/'+previous.strategy+'/midnight-runs/'+result.run_id+'/replay?at='+original.cutoff+'&case='+previous.case;
  const replay=await request.get(api);expect(replay.status()).toBe(200);
  const frame=await replay.json();expect(frame.input_kind).toBe('historical');expect(frame.candles).toEqual(original.candles);
  expect(frame.cases.find((c:{id:string})=>c.id===previous.case)).toEqual(original.decision);
  record('relocated-readback',{run_id:result.run_id,input_pin:result.input_pin,case:previous.case,cutoff:frame.cutoff,replay:previous.replay,identical_candles:frame.candles.length,status:replay.status()});
});
