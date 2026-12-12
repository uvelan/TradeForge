import {expect,test} from '@playwright/test';
import {openEditor,run,shot,record} from './journey';

const examples=[
  {symbol:'AUDUSD',day:'2025-12-01',state:'Complete coverage',bars:100,quarters:20,quotes:8634,missing:null,time:null,slug:'complete'},
  {symbol:'AUDUSD',day:'2025-12-25',state:'No quotes available',bars:0,quarters:0,quotes:0,missing:1766638800,time:'00:00:00 NY · 10:30:00 IST',slug:'zero'},
  {symbol:'GBPUSD',day:'2026-10-27',state:'Partial coverage',bars:5,quarters:1,quotes:12473,missing:1793074500,time:'00:15:00 NY · 09:45:00 IST',slug:'partial'},
];

test('shows archive coverage and costs for each empty session on run and reopen',async({page},info)=>{
  const name='Archived coverage '+Date.now(),strategy=await openEditor(page,name);
  const region=page.getByRole('region',{name:'Completed session coverage'});
  const output=[];
  for(const example of examples){
    const result=await run(page,example.day,example.symbol);
    expect(result.input_kind).toBe('historical');
    expect(result.summary).toMatchObject({first_missing:example.missing,bars_3m:example.bars,bars_15m:example.quarters,quotes:example.quotes});
    expect(result.cases).toHaveLength(0);
    for(const action of ['fresh','reopened']){
      if(action==='reopened'){
        await page.reload();await page.getByRole('button',{name,exact:true}).click();
        await page.getByLabel('Saved runs').selectOption(result.run_id);
      }
      await expect(page.getByLabel('Run instrument')).toHaveValue(example.symbol);
      await expect(page.getByLabel('New York session')).toHaveValue(example.day);
      await expect(region.getByRole('heading',{name:example.state,exact:true})).toBeVisible();
      await expect(region).toContainText('mt5:MetaQuotes-Demo');await expect(region).toContainText('Modeled costs');
      await expect(region.locator('dt',{hasText:'M3 bars'}).locator('+ dd')).toHaveText(String(example.bars));
      await expect(region.locator('dt',{hasText:'M15 bars'}).locator('+ dd')).toHaveText(String(example.quarters));
      await expect(region.locator('dt',{hasText:'Session quotes'}).locator('+ dd')).toHaveText(example.quotes.toLocaleString('en-US'));
      if(example.time)await expect(region).toContainText(example.time);
      else await expect(region).not.toContainText('First missing M3 bar');
      await expect(page.getByLabel('Inspect decision')).toHaveCount(0);
    }
    await region.scrollIntoViewIfNeeded();await shot(page,'coverage-'+example.slug,info);
    output.push({run_id:result.run_id,input_kind:result.input_kind,summary:result.summary,reopened:true});
  }
  record('coverage-readbacks',{strategy:strategy.strategy_id,results:output});
});
