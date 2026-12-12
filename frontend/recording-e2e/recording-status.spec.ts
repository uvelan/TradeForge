import {expect, test} from '@playwright/test';

const base = '/research/api/market/recordings';
const makeRun = (id:string, reason:string|null) => ({
  id, mode:'TICKS', symbols:['EURUSD','GBPUSD'], started_ms:1000, deadline_ms:61000,
  state:reason?'FAILED':'COMPLETE', reason, samples:4, latest:[], interval_seconds:1,
  ticks:{from_ms:1000,cursor_ms:2000,until_ms:61000,duplicates:2,retries:0,empty_reads:0,recovered_windows:0},
});

test('changing selection invalidates a pending detail and its recovery action', async ({page})=>{
  const a = {...makeRun('alpha','SOURCE_CAPACITY'), recover_until_ms:60000};
  const b = {...makeRun('beta','TICK_LIMIT'), recover_until_ms:60000};
  const c = {...makeRun('child',null),ticks:{...a.ticks,parent_id:'alpha'}};
  const held = Promise.withResolvers<void>(), release = Promise.withResolvers<void>();
  const posts:string[]=[];
  let delayed=true;
  await page.route('**'+base+'**', async route=>{
    const path = new URL(route.request().url()).pathname;
    if(route.request().method()==='POST'){
      posts.push(path);
      return route.fulfill({json:c});
    }
    if(path===base)return route.fulfill({json:{items:[a,b,c],next_cursor:null}});
    if(path===base+'/beta' && delayed){
      held.resolve();
      await release.promise;
    }
    return route.fulfill({json:[a,b,c].find(r=>path===base+'/'+r.id)});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Data Library',exact:true}).click();
  const panel=page.locator('.quote-recorder');
  const history=panel.getByLabel('Recording history (UTC)');
  await expect(panel).toContainText('Request capacity exhausted');
  await page.reload();
  await page.getByRole('button',{name:'Data Library',exact:true}).click();
  await expect(panel).toContainText('Request capacity exhausted');
  await history.selectOption('beta');
  await held.promise;
  await expect(panel.getByText('Recover unread interval')).toHaveCount(0);
  await expect(panel.getByText('Start recording')).toBeDisabled();
  await history.selectOption('child');
  await expect(panel).toContainText('Recovery of alpha');
  const stale=page.waitForResponse(r=>r.url().endsWith(base+'/beta'));
  delayed=false;
  release.resolve();
  await stale;
  await expect(history).toHaveValue('child');
  await expect(panel.getByText('Download JSONL')).toHaveAttribute('href',base+'/child/download');
  await panel.getByText('Open original recording').click();
  await expect(history).toHaveValue('alpha');
  await history.selectOption('beta');
  await expect(panel).toContainText('Recording storage limit');
  await history.selectOption('alpha');
  await panel.getByText('Recover unread interval').click();
  await expect(history).toHaveValue('child');
  expect(posts).toEqual([base+'/alpha/recover']);
});

test('retry, recovery progress and stop remain bound to the active child', async ({page})=>{
  const child={...makeRun('newchild',null),state:'RUNNING'};
  const retry={...child.ticks,parent_id:'source',retries:1,last_error:'SOURCE_UNAVAILABLE'};
  const posts:string[]=[];
  let stopped=false, retrying=true;
  await page.route('**'+base+'**', route=>{
    const path=new URL(route.request().url()).pathname;
    if(route.request().method()==='POST'){
      posts.push(path);
      stopped=true;
    }
    const item={...child,state:stopped?'STOPPED':'RUNNING',
      ticks:retrying?retry:{...retry,last_error:null,retries:0}};
    return route.fulfill({json:path===base?{items:[item],next_cursor:null}:item});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Data Library',exact:true}).click();
  const panel=page.locator('.quote-recorder');
  await expect(panel.getByText('RETRYING',{exact:true})).toBeVisible();
  await expect(panel).toContainText('59000 ms to target');
  retrying=false;
  await expect(panel.getByText('RECOVERING',{exact:true})).toBeVisible();
  await panel.getByText('Stop recording').click();
  await expect(panel.getByText('STOPPED',{exact:true})).toBeVisible();
  await expect(panel.getByText('Start recording')).toBeEnabled();
  expect(posts).toEqual([base+'/newchild/stop']);
});
