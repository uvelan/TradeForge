import {expect,test} from '@playwright/test';
import {mkdirSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';

test('archived GBP GDP release on the January 15 NY session',async({page,request})=>{
  const mode=process.env.MIDNIGHT_BROWSER_MODE;
  const out=process.env.MIDNIGHT_BROWSER_EVIDENCE!;
  const at=Date.parse('2026-01-15T07:03:00Z')/1000;
  const session='GBPUSD/2026-01-15/strict';
  let run='';
  if(mode!=='before'){
    const result=await request.get('/research/api/midnight/runs');expect(result.ok()).toBeTruthy();
    run=(await result.json()).find((r:{calendar_sha256:string|null})=>r.calendar_sha256)?.id;
    expect(run).toMatch(/^[0-9a-f]{64}$/);
  }
  const params=new URLSearchParams({at:String(at)});if(run)params.set('run',run);
  const frame=await (await request.get('/research/api/midnight/'+session+'?'+params)).json();
  const c=frame.cases.at(-1);if(c)params.set('case',c.id);
  await page.setViewportSize({width:1480,height:1000});
  await page.goto('/?midnight='+session+'&'+params);
  await expect(page.locator('.midnight-replay[data-ready=true]')).toHaveAttribute('data-cutoff',String(at));
  const evidence=page.getByRole('complementary',{name:'Decision evidence'});
  if(mode==='before')await expect(evidence.getByText(/Archived news coverage unavailable/)).toBeVisible();
  else{
    expect(frame.calendar_status.status).toBe('NEWS_BLACKOUT');
    const selected=c?.calendar_evidence??frame.calendar_status;
    expect(selected.status).toBe('NEWS_BLACKOUT');
    await expect(evidence.getByText('NEWS_BLACKOUT',{exact:true})).toBeVisible();
    await expect(evidence).toContainText('GDP');
    await evidence.getByText('Calendar provenance').click();
    await expect(evidence).toContainText(selected.calendar_sha256);
  }
  mkdirSync(out,{recursive:true});
  await page.locator('.midnight-grid').screenshot({path:join(out,'GBPUSD-2026-01-15.png')});
  writeFileSync(join(out,'GBPUSD-2026-01-15.json'),JSON.stringify({session,run,at,case_id:c?.id??null,
    replay:page.url().split('/?')[1],cutoff_calendar:frame.calendar_status??frame.calendar,
    decision_calendar:c?.calendar_evidence??null,display:await evidence.innerText()},null,2)+'\n');
});
