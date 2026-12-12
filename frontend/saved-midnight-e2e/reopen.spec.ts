import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {test,expect} from '@playwright/test';
import {record,shot} from './journey';

test('returns from a persisted strict plan to the same candle after a server restart',async({page,request},info)=>{
  const original=JSON.parse(readFileSync(join(process.env.MIDNIGHT_EVIDENCE_DIR!,'fixture-browser.json'),'utf8'));
  await page.goto(original.plan);
  const source=page.getByRole('region',{name:'Strategy plan evidence'});
  await expect(source).toContainText('Synthetic fixture');
  await expect(source).toContainText('1.33076');
  await expect(source).toContainText('1.33100');
  await expect(source).toContainText('1.33105');
  await expect(source).toContainText('Saved operator levels · Entry 1.33039');
  const link=source.getByRole('link',{name:'Reopen strategy decision candle'});
  await expect(link).toHaveAttribute('href',original.replay);
  await source.scrollIntoViewIfNeeded();await shot(page,'reopened-strict-plan',info);
  await link.click();const terminal=page.getByRole('region',{name:'Midnight FVG replay'});
  await expect(terminal).toHaveAttribute('data-cutoff','1780899120');
  await expect(terminal).toContainText(original.case);await expect(terminal).toContainText('Synthetic fixture');
  await expect(page.getByRole('region',{name:'Completed session coverage'})).toHaveCount(0);
  const saved=await (await request.get('/research/api/trades/'+original.trade.id)).json();
  expect(saved.strategy_evidence).toEqual(original.trade.strategy_evidence);
  record('reopened-plan-readback',{id:saved.id,plan:original.plan,run:original.run,replay:original.replay,
    evidence:saved.strategy_evidence,operator_levels:[saved.plan.entry,saved.plan.stop,saved.plan.target]});
});
