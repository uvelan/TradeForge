import {expect,test,type Request} from '@playwright/test';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {record,shot} from './journey';

test('reopens the oldest saved run beyond the legacy 100-row maximum',async({page},info)=>{
  const seed=JSON.parse(readFileSync(join(process.env.MIDNIGHT_EVIDENCE_DIR!,'seed.json'),'utf8'));
  const reviewed=process.env.MIDNIGHT_HISTORY_REVIEWED==='1';
  const writes:string[]=[];
  page.on('request',r=>{if(new URL(r.url()).pathname.startsWith('/research/api/')&&!['GET','HEAD','OPTIONS'].includes(r.method()))writes.push(r.method()+' '+r.url());});
  await page.goto('/');
  await page.getByRole('button',{name:'Strategy Builder',exact:true}).click();
  await page.reload();
  await page.getByRole('button',{name:seed.name,exact:true}).click();
  await page.getByRole('button',{name:'Open v1',exact:true}).click();
  const menu=page.getByRole('combobox',{name:'Saved runs',exact:true});
  const options=menu.locator('option[value]:not([value=""])');
  await expect(options).toHaveCount(50);
  const visible=()=>options.evaluateAll(matches=>matches.map(m=>(m as HTMLOptionElement).value));
  const first=await visible();
  expect(first).not.toContain(seed.target);
  if(reviewed){
    await expect(page.getByRole('button',{name:'Older runs'})).toHaveCount(0);
    record('reviewed-browser',{strategy:seed.strategy_id,persisted:seed.ids.length,listed:first.length,maximum_api:seed.maximum_legacy_list,omitted:seed.target,direct_status:seed.direct_status,write_requests:writes});
    return;
  }
  await page.getByRole('button',{name:'Older runs'}).click();
  await expect(page.getByText('Page 2',{exact:true})).toBeVisible();
  await expect(options).toHaveCount(50);
  const second=await visible();
  await page.getByRole('button',{name:'Older runs'}).click();
  await expect(options).toHaveCount(1);await expect(page.getByText('Page 3 · End of saved runs',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Older runs'})).toBeDisabled();
  const third=await visible();
  expect([...first,...second,...third].sort()).toEqual([...seed.ids].sort());
  expect(third).toEqual([seed.target]);
  await menu.selectOption(seed.target);
  await expect(page.getByLabel('Run instrument')).toHaveValue('GBPUSD');
  await expect(page.getByLabel('New York session')).toHaveValue('2026-06-08');
  await expect(menu).toHaveValue(seed.target);
  await page.getByLabel('Inspect decision').selectOption(seed.case);
  await expect(page.getByRole('region',{name:'Inspected strategy decision'})).toContainText('INSUFFICIENT_REWARD');
  await menu.scrollIntoViewIfNeeded();await shot(page,'history-final-page',info);
  const link=page.getByRole('link',{name:'Open decision candle in Market Terminal'});
  const destination=new URL((await link.getAttribute('href'))!,page.url());
  const expected=new URL(seed.replay,page.url());
  expect(destination.pathname).toBe(expected.pathname);
  expect([...destination.searchParams]).toEqual([...expected.searchParams]);
  await link.click();
  const terminal=page.getByRole('region',{name:'Midnight FVG replay'});
  await expect(terminal).toHaveAttribute('data-cutoff',String(seed.at));
  await expect(terminal).toContainText(seed.case);await expect(terminal).toContainText('INSUFFICIENT_REWARD');
  const query=new URL(page.url()).searchParams;
  expect(query.get('strategy_run')).toBe(seed.target);expect(query.get('version')).toBe('1');
  await shot(page,'history-reopened-candle',info);
  expect(writes).toEqual([]);
  record('browser-history',{strategy:seed.strategy_id,version:1,run_id:seed.target,pair:'GBPUSD',ny_session:'2026-06-08',case:seed.case,cutoff:seed.at,page_counts:[first.length,second.length,third.length],ids_exactly_once:true,replay:seed.replay,write_requests:writes});
});


if(process.env.MIDNIGHT_HISTORY_REVIEWED!=='1'){
  test('retries a failed page and isolates late responses from another version',async({page})=>{
    const seed=JSON.parse(readFileSync(join(process.env.MIDNIGHT_EVIDENCE_DIR!,'seed.json'),'utf8'));
    const base='/research/api/strategies/v1/'+seed.strategy_id+'/midnight-runs';
    const endpoint=(r:Request)=>new URL(r.url()).pathname===base;
    const list=(r:Request)=>endpoint(r)&&r.method()==='GET'&&new URL(r.url()).searchParams.get('version')==='1';
    const older=(r:Request)=>list(r)&&new URL(r.url()).searchParams.has('cursor');
    const menu=page.getByRole('combobox',{name:'Saved runs',exact:true});
    const open=(version:number)=>page.getByRole('button',{name:'Open v'+version,exact:true}).click();
    const empty=page.getByText('No saved runs for this version.',{exact:true});
    await page.goto('/');
    await page.getByRole('button',{name:'Strategy Builder',exact:true}).click();
    await page.getByRole('button',{name:seed.name,exact:true}).click();
    await open(1);
    await expect(menu).toBeVisible();
    const pattern=/\/midnight-runs(?:[/?]|$)/;
    await page.route(pattern,async route=>{
      if(older(route.request()))await route.fulfill({status:503,json:{detail:'Page temporarily unavailable'}});
      else await route.continue();
    });
    await page.getByRole('button',{name:'Older runs'}).click();
    await expect(page.getByRole('button',{name:'Retry saved runs'})).toBeVisible();
    await page.unroute(pattern);
    await page.getByRole('button',{name:'Retry saved runs'}).click();
    await expect(menu.locator('option')).toHaveCount(51);
    await expect(page.getByText('Page 2',{exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Newer runs'}).click();
    await expect(menu).toBeVisible();

    // Delay the real server response until v2 has loaded. Only its empty history may remain.
    async function releaseAfterSwitch(match:(r:Request)=>boolean,start:()=>Promise<unknown>){
      let fetched!:()=>void,release!:()=>void,sent!:()=>void;
      const ready=new Promise<void>(resolve=>{fetched=resolve;});
      const gate=new Promise<void>(resolve=>{release=resolve;});
      const done=new Promise<void>(resolve=>{sent=resolve;});
      await page.route(pattern,async route=>{
        if(!match(route.request())){await route.continue();return;}
        const response=await route.fetch();
        expect(response.ok()).toBe(true);
        fetched();await gate;await route.fulfill({response});sent();
      });
      await start();
      try{await ready;await page.getByRole('button',{name:'Reload latest version'}).click();await expect(empty).toBeVisible();}
      finally{release();}
      await done;
      await page.unroute(pattern);
      await page.evaluate(()=>new Promise<void>(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
      await expect(empty).toBeVisible();
      await expect(menu).toHaveCount(0);
      await expect(page.getByLabel('Inspect decision')).toHaveCount(0);
    }
    await releaseAfterSwitch(older,()=>page.getByRole('button',{name:'Older runs'}).click());
    await releaseAfterSwitch(list,()=>open(1));
    await open(1);await expect(menu).toBeVisible();
    const id=await menu.locator('option').nth(1).getAttribute('value');
    await releaseAfterSwitch(r=>new URL(r.url()).pathname===base+'/'+id,()=>menu.selectOption(id!));
    await open(1);await expect(menu).toBeVisible();
    await page.getByLabel('Run instrument').selectOption('GBPUSD');
    await page.getByLabel('New York session').fill('2026-06-08');
    await releaseAfterSwitch(r=>endpoint(r)&&r.method()==='POST',()=>page.getByRole('button',{name:'Run saved strategy'}).click());
    record('history-race',{recovered_page:2,late_responses:['older page','first page','open existing run','reevaluate existing cached run'],current_version:2,current_items:0});
  });
}
