import {expect,test} from '@playwright/test';
import {mkdirSync} from 'node:fs';
import {resolve} from 'node:path';
const marks=[
  ['GBPUSD','FP Markets · GBP short','gbp-short','2R'],
  ['AUDUSD','OANDA · AUD short','aud-short','2R'],
  ['AUDUSD','OANDA · AUD reversal long','aud-long','2.575R'],
];
for(const [pair,label,file,rr] of marks)test('June 12 manual drawing · '+label,async({page},info)=>{
  const end=Date.parse('2026-06-12T09:00:00Z')/1000;
  await page.goto('/?midnight='+pair+'/2026-06-12/baseline&at='+end);
  await expect(page.locator('.midnight-replay[data-ready=true]')).toHaveAttribute('data-cutoff',String(end));
  await expect(page.getByLabel('Post-session reference drawing')).toHaveCount(0);
  await page.getByRole('button',{name:'Next candle'}).click();
  await expect(page.locator('.midnight-replay[data-ready=true]')).toHaveAttribute('data-cutoff',String(end+60));
  await page.getByLabel('Post-session reference drawing').selectOption(label);
  await expect(page.getByText('Manual reference ·',{exact:false})).toContainText(rr);
  const plot=page.getByRole('region',{name:'Playbook chart'});
  await plot.locator('canvas').first().waitFor();
  await page.evaluate(async()=>{await document.fonts.ready;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));});
  const dest=process.env.TRADEFORGE_REFERENCE_SHOTS;
  if(dest)mkdirSync(dest,{recursive:true});
  await plot.screenshot({path:dest?resolve(dest,file+'.png'):info.outputPath(file+'.png')});
  await page.getByRole('button',{name:'Previous candle'}).click();
  await expect(page.locator('.midnight-replay[data-ready=true]')).toHaveAttribute('data-cutoff',String(end+60-180));
  await expect(page.getByLabel('Post-session reference drawing')).toHaveCount(0);
  await expect(page.getByText('Manual reference ·',{exact:false})).toHaveCount(0);
});
