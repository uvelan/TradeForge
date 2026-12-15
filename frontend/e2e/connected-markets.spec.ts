import {expect, test} from '@playwright/test';

test.use({hasTouch:true});

test.beforeEach(async ({page}) => {
  await page.addInitScript(() => {
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.terminal-tab','markets');
  });
});

test('connected desk reviews only the draft for the current settings', async ({page}) => {
  const writes:string[]=[];
  await page.route('**/markets/**', async route => {
    const request=route.request();
    if(request.method()!=='POST') return route.continue();
    const path=new URL(request.url()).pathname;
    writes.push(path);
    if(!path.endsWith('/cash-rules/draft')) return route.abort();
    await route.fulfill({json:{model:'fixture',changes:{
      signal:'VWAP',side:'BUY',window:10,volume_pct:110,structure:[],
    }}});
  });
  await page.goto('/');
  const desk=page.locator('.market-desk');
  await desk.getByRole('button',{name:'Portfolio'}).click();
  await desk.getByText('Draft entry rules with a local model').press('Enter');
  await desk.getByLabel('Describe a paper setup').fill('VWAP reclaim with volume');
  const draft=desk.getByText('Draft entry conditions',{exact:true});
  const apply=desk.getByText('Apply to editor',{exact:true});
  await draft.click();
  await expect(apply).toBeVisible();
  await desk.getByLabel(/Starting capital/).fill('125000');
  await expect(apply).toHaveCount(0);
  await draft.click();
  await desk.getByText('Discard',{exact:true}).click();
  await expect(desk.getByRole('combobox',{name:'Signal',exact:true})).toHaveValue('RANGE');
  await draft.click();
  await apply.click();
  await expect(desk.getByRole('combobox',{name:'Signal',exact:true})).toHaveValue('VWAP');
  await expect(desk.getByLabel(/Starting capital/)).toHaveValue('125000');
  expect(writes).toEqual(Array(3).fill('/research/api/markets/cash-rules/draft'));
});

test('mobile connected desk uploads dated evidence and resumes a stored job', async ({page}) => {
  const job='a'.repeat(64), registry='b'.repeat(64);
  const requests:string[]=[];
  await page.route('**/markets/**', async route => {
    const request=route.request();
    const path=new URL(request.url()).pathname.split('/markets/')[1];
    if(request.method()!=='POST'&&!path.startsWith('archive/queue/')) return route.continue();
    requests.push(path);
    if(path==='archive/cohort') expect(request.postDataJSON()).toMatchObject({registry_id:registry,start:'2025-02-03',end:'2025-02-04'});
    const json=path==='archive/register'?{id:registry}:path==='feeds/check'?{providers:[{quality:'STALE'}]}:
      path==='nse/announcements'?{archival:true,latest_publication:'2025-02-03'}:
      path==='calendar/import'?{manual_priority:true}:{job,rows:[{page:0,status:'QUEUED'}]};
    await route.fulfill({json});
  });
  await page.setViewportSize({width:390,height:844});
  await page.goto('/');
  const desk=page.locator('.market-desk');
  await desk.getByRole('button',{name:'Data and practice'}).tap();
  await desk.getByLabel('ISIN',{exact:true}).fill('INE000000001');
  await desk.getByText('Check Kite and Upstox feeds').tap();
  await expect(desk.locator('pre')).toContainText('STALE');
  await desk.getByText('Refresh NSE announcements').tap();
  await expect(desk.locator('pre')).toContainText('archival');
  const upload=(data:unknown)=>({name:'fixture.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(data))});
  await desk.getByLabel(/Import cited exchange calendar/).setInputFiles(upload({days:[{venue:'NSE',day:'2025-02-03',closed:false,reference:'https://www.nseindia.com/'}]}));
  await expect(desk.locator('pre')).toContainText('manual_priority');
  await desk.getByLabel('First day',{exact:true}).fill('2025-02-03');
  await desk.getByLabel('Review date or last day').fill('2025-02-04');
  await desk.getByText('Resumable downloads and issuer watchlists').tap();
  await desk.getByLabel(/Dated listing evidence/).setInputFiles(upload({listings:[{venue:'NSE',symbol:'TEST',isin:'INE000000001',start:'2025-01-01',source:'https://www.nseindia.com/'}]}));
  await desk.getByText('Download dated NSE minute history').tap();
  await desk.getByText('Queue dated register history').tap();
  await expect(desk.getByLabel('Job ID')).toHaveValue(job);
  await page.reload();
  await desk.getByText('Resumable downloads and issuer watchlists').tap();
  await expect(desk.getByLabel('Job ID')).toHaveValue(job);
  await desk.getByText('Check progress',{exact:true}).tap();
  await expect(desk.locator('pre')).toContainText('QUEUED');
  await desk.getByText('resume',{exact:true}).tap();
  await expect.poll(()=>requests.at(-1)).toBe('archive/queue/'+job+'/resume');
});
