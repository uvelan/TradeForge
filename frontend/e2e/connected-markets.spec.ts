import {expect, test} from '@playwright/test';

test.use({hasTouch:true});

test.beforeEach(async ({page}) => {
  await page.addInitScript(() => {
    localStorage.setItem('tradeforge.workspace.market','india');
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

test('saved history preview uses the offline API and distinguishes a closed day from a gap',async({page})=>{
  const archiveWrites:string[]=[];
  page.on('request', r=>{
    if(r.method()==='POST'&&r.url().includes('/markets/archive/'))archiveWrites.push(new URL(r.url()).pathname);
  });
  await page.goto('/');
  const desk=page.locator('.market-desk');
  await desk.getByRole('button',{name:'Data and practice'}).click();
  await desk.getByLabel('First day',{exact:true}).fill('2025-02-02');
  await desk.getByLabel('Review date or last day').fill('2025-02-03');
  await desk.getByText('Resumable downloads and issuer watchlists').click();
  await desk.getByLabel(/Issuer list, one/).fill('TEST,INE000A01001');
  const panel=desk.getByRole('region',{name:'History coverage'});
  await panel.getByRole('button',{name:'How are gaps counted?'}).click();
  await expect(panel.getByText(/5 missing minutes/)).toBeVisible();
  expect(archiveWrites).toEqual([]);
  await panel.getByRole('button',{name:'Check coverage'}).click();
  await expect(panel.getByText('1 eligible gap · 2 records')).toBeVisible();
  await expect(panel.locator('summary').filter({hasText:'closed'})).toContainText('2025-02-02');
  await panel.locator('summary').filter({hasText:'missing'}).click();
  await expect(panel.getByText('375 minutes')).toBeVisible();
  await expect(panel.getByRole('button',{name:'Queue missing history'})).toBeDisabled();
  expect(archiveWrites).toEqual(['/research/api/markets/archive/coverage']);
});

test('saved history preview scopes consent to one selection and queues only verified gaps',async({page})=>{
  const job='c'.repeat(64), preview='b'.repeat(64);
  let selection:unknown, writes=0;
  await page.route('**/markets/archive/coverage**', async route=>{
    const req=route.request();
    if(req.url().endsWith('/queue')){
      writes++;
      expect(req.postDataJSON()).toEqual({selection,preview,confirm:true});
      if(writes===1) return route.fulfill({status:409,json:{detail:'Coverage changed.'}});
      const status=writes===2?'QUEUED':'CANCELLED';
      return route.fulfill({json:{job,complete:false,counts:[{status,n:1}],rows:[{page:0,status}]}});
    }
    selection=req.postDataJSON();
    expect(selection).toMatchObject({kind:'INDIA',assets:[{venue:'NSE',isin:'INE000000001'}]});
    const row={venue:'NSE',symbol:'TEST',isin:'INE000000001',provider:'Upstox',timeframe:'M1',
      first:null,last:null,missing:375,missing_unit:'minutes',queueable:true,status:'MISSING',
      permitted_use:'Research',reason:'No local bars',publication_delay_ms:null};
    await route.fulfill({json:{preview,queueable:1,counts:{MISSING:1,CLOSED:1},
      rows:[{...row,day:'2025-02-02',status:'CLOSED',missing:0,queueable:false},
        {...row,day:'2025-02-03'}]}});
  });
  await page.setViewportSize({width:390,height:844});
  await page.goto('/');
  const desk=page.locator('.market-desk');
  await desk.getByRole('button',{name:'Data and practice'}).tap();
  await desk.getByLabel('ISIN',{exact:true}).fill('INE000000001');
  await desk.getByLabel('First day',{exact:true}).fill('2025-02-02');
  await desk.getByLabel('Review date or last day').fill('2025-02-03');
  await desk.getByText('Resumable downloads and issuer watchlists').tap();
  const panel=desk.getByRole('region',{name:'History coverage'});
  const check=panel.getByRole('button',{name:'Check coverage'});
  const submit=panel.getByRole('button',{name:'Queue missing history'});
  const consent=panel.getByLabel(/I have permission/);
  await check.tap();
  await expect(submit).toBeDisabled();
  await panel.getByLabel('Only eligible gaps').check();
  await expect(panel.locator('summary')).toHaveCount(1);
  await panel.locator('summary').tap();
  await expect(panel.getByText('375 minutes')).toBeVisible();
  await consent.check();
  await desk.getByLabel('First day',{exact:true}).fill('2025-02-01');
  await expect(submit).toHaveCount(0);
  expect(writes).toBe(0);
  await check.tap();
  await expect(consent).not.toBeChecked();
  await consent.check();
  await submit.tap();
  await expect(panel.getByText(/Coverage changed/)).toBeVisible();
  await expect(submit).toHaveCount(0);
  await check.tap();
  await consent.check();
  await submit.tap();
  await expect(desk.getByLabel('Job ID')).toHaveValue(job);
  await expect(panel.getByText(/1 queued/)).toBeVisible();
  await check.tap();
  await consent.check();
  await submit.tap();
  await expect(panel.getByText(/1 cancelled.*Resume/)).toBeVisible();
  expect(writes).toBe(3);
});

test('saved history preview follows FX hours and paginates without downloading',async({page})=>{
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.terminal-tab','markets');
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Forex',exact:true}).click();
  const desk=page.locator('.market-desk');
  await desk.getByRole('button',{name:'Data and practice'}).click();
  await desk.getByLabel('First day',{exact:true}).fill('2025-02-04');
  await desk.getByLabel('Review date or last day').fill('2025-02-04');
  await desk.getByText('Resumable downloads',{exact:true}).click();
  const panel=desk.getByRole('region',{name:'History coverage'});
  await panel.getByRole('button',{name:'How are gaps counted?'}).click();
  await expect(panel.getByText(/Only 09:00 is missing/)).toBeVisible();
  await panel.getByRole('button',{name:'Check coverage'}).click();
  await expect(panel.locator('summary')).toHaveCount(12);
  await expect(panel.locator('summary').first()).toContainText('00:00 UTC');
  await panel.getByRole('button',{name:'Next records'}).click();
  await expect(panel.locator('summary').first()).toContainText('12:00 UTC');
  await expect(panel.getByLabel(/permission.*Dukascopy/)).not.toBeChecked();
  await desk.getByLabel('First UTC hour').fill('8');
  await expect(panel.locator('summary')).toHaveCount(0);
});
