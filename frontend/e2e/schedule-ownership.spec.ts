import {expect,test,type Page} from '@playwright/test';

async function open(page:Page){
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.market','forex');
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.terminal-tab','recordings');
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Operations',exact:true}).click();
  const region=page.getByRole('region',{name:'Schedule ownership'});
  await expect(region.getByRole('article')).toHaveCount(8);
  return region;
}

test('local job ownership requires explicit transfer, rejects stale editors and supports rollback',async({page,context})=>{
  const writes:string[]=[];
  page.on('request',r=>{
    if(r.method()==='POST'&&r.url().includes('/operations/'))writes.push(new URL(r.url()).pathname);
  });
  const panel=await open(page);
  await expect(panel.getByRole('article',{name:'Verified backup schedule · LOCAL'})).toBeVisible();
  await expect(page.getByLabel('Daily verified backup')).toHaveCount(1);
  await expect(page.getByRole('checkbox',{name:'Daily verified backup'})).toBeVisible();
  const other=await context.newPage();
  const stale=await open(other);
  const job={name:'Midnight research · FX'};
  const current=panel.getByRole('article',job);
  const second=stale.getByRole('article',job);
  await current.getByRole('button',{name:'Review transfer'}).click();
  await expect(current.getByRole('alert')).toContainText('hourly Midnight capture');
  await second.getByRole('button',{name:'Review transfer'}).click();
  expect(writes).toEqual([]);
  const confirm={name:'Confirm transfer to Supervisor'};
  try{
    await current.getByRole('button',confirm).click();
    await expect(panel.getByRole('status')).toContainText('belongs to Supervisor');
    await second.getByRole('button',confirm).click();
    await expect(stale.getByRole('alert')).toContainText('Reload owners');
    await expect(second).toHaveCount(0);
    await stale.getByRole('button',{name:'Reload owners'}).click();
    await expect(second).toContainText('Supervisor');
  }finally{
    await other.close();
    await panel.getByRole('button',{name:'Reload owners'}).click();
    await expect(current).toContainText('Supervisor');
    await current.getByRole('button',{name:'Review transfer'}).click();
    await current.getByRole('button',{name:'Confirm transfer to Original scheduler'}).click();
    await expect(panel.getByRole('status')).toContainText('belongs to Original scheduler');
  }
  expect(writes).toEqual(Array(2).fill('/research/api/operations/jobs'));
});

test('phone shows why a missed paper start cannot move to the watchdog',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  const panel=await open(page);
  const paper=panel.getByRole('article',{name:'Scheduled paper start · FX'});
  await paper.getByRole('button',{name:'View reason'}).click();
  await expect(paper).toContainText('90 seconds');
  await expect(paper.getByRole('button',{name:/Confirm transfer/})).toHaveCount(0);
  await panel.getByText('What happens after a late start?').click();
  await expect(panel.getByText(/cannot recreate a missed paper entry/)).toBeVisible();
  expect(await panel.evaluate(n=>n.scrollWidth<=n.clientWidth+1)).toBe(true);
});
