import {expect,test,type Route} from '@playwright/test';
import {downloadScanPage} from './download-scan-page';

test('page two exports the inspected rows and provenance; pending and failed pages cannot export',async({page})=>{
  const feed='Local, "London"';
  const lane=(symbol:string)=>({symbol,source:'DUKASCOPY_SAVED',feed_id:symbol==='EURUSD'?feed:'peer-feed',price_basis:'BID',dataset_id:symbol+'-partition',sha256:(symbol==='EURUSD'?'a':'b').repeat(64)});
  const records=Array.from({length:29},(_,i)=>{
    const time=1700000000+i*300, pivot={time:time-300,confirmed_at:time,price:1.1};
    const status=i%2?'SMT_CONFIRMED':'SMT_INVALIDATED';
    return {event_key:(i+1).toString(16).padStart(64,'0'),id:'fixture-'+i,strategy_revision:{id:'rev-'+(i+1),available_at:time},
      chart_cutoff:time,watch_published_at:time,status,direction:i===0?'bullish':'bearish',leader:'primary',version:1,rules:{alignment_bars:0},
      transitions:[{status,time}],confirmed_at:time,primary:{previous:pivot,current:pivot},comparison:{previous:pivot,current:pivot},
      provenance:{authority:'CONTROLLED',timeframe:'M5',primary:lane('EURUSD'),comparison:lane('GBPUSD')}};
  });
  const requests:string[]=[],writes:string[]=[];
  let delayed:Route|undefined,hold=false;
  page.on('request',r=>{if(r.method()!=='GET'&&r.url().includes('/research/api/'))writes.push(r.method()+' '+r.url());});
  await page.route('**/api/indicators/signals?*',async route=>{
    const url=new URL(route.request().url()),params=url.searchParams;requests.push(url.search);
    if(hold){delayed=route;return;}
    let rows=records.filter(row=>(!params.has('direction')||row.direction===params.get('direction'))&&!params.has('q'));
    if(params.get('sort')!=='oldest')rows=rows.toReversed();
    const start=params.has('cursor')?25:0;
    await route.fulfill({json:{items:rows.slice(start,start+25),total:rows.length,next_cursor:start+25<rows.length?'next':null}});
  });
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.page','signals'));
  await page.goto('/');
  await page.getByRole('button',{name:'Bearish SMT'}).click();
  await page.getByLabel('Transition order').selectOption('oldest');
  await page.getByRole('combobox',{name:'Columns',exact:true}).selectOption('Market');
  await expect(page.locator('.signal-results tbody .signal-row')).toHaveCount(25);
  const eighth=page.locator('.signal-results tbody .signal-row').nth(7);
  await eighth.click();
  await expect(eighth).toBeInViewport();
  await page.getByRole('button',{name:'Close evidence'}).click();
  await expect(eighth).toBeFocused();
  await expect(eighth).toBeInViewport();
  hold=true;
  await page.getByRole('button',{name:'Next page'}).click();
  await expect.poll(()=>Boolean(delayed)).toBe(true);
  await expect(page.getByRole('button',{name:/Export page as/})).toHaveCount(0);
  await delayed!.fulfill({status:503,json:{detail:'Controlled unavailable page'}});
  await expect(page.getByText('Controlled unavailable page',{exact:false})).toBeVisible();
  await expect(page.getByRole('button',{name:/Export page as/})).toHaveCount(0);
  hold=false;
  await page.getByRole('button',{name:'Previous page'}).click();
  await page.getByRole('button',{name:'Next page'}).click();
  const rows=page.locator('.signal-results tbody .signal-row'),expected=records.slice(26);
  await expect(rows).toHaveCount(3);
  await expect(page.getByText('28 matching',{exact:true})).toBeVisible();
  const inspected=[];
  for(const [i,record] of expected.entries()){
    await rows.nth(i).click();
    const inspector=page.getByRole('complementary',{name:'Evidence Inspector'});
    const key=await inspector.locator('dt').filter({hasText:/^Signal ID$/}).locator('..').locator('dd').innerText();
    const rev=await inspector.locator('dt').filter({hasText:/^Strategy revision ID$/}).locator('..').locator('dd').innerText();
    expect([key,rev]).toEqual([record.event_key,record.strategy_revision.id]);inspected.push([key,rev]);
    await expect(page.locator('tbody tr').nth(i).locator('[data-label="State"]')).toHaveText(record.status==='SMT_CONFIRMED'?'Confirmed':'Invalidated');
  }
  const counts=[requests.length,writes.length];
  const json=await downloadScanPage(page,'JSON',2);
  expect(json.items).toEqual(expected);
  expect(json.items.map((r:typeof records[number])=>[r.event_key,r.strategy_revision.id])).toEqual(inspected);
  expect(json).toMatchObject({page:2,total:28,scan:{filters:{direction:'bearish',instrument:'',status:'',timeframe:'',source:'',q:'',start:'',end:''},sort:'oldest',view:'Market'}});
  const [header,...parsed]=await downloadScanPage(page,'CSV',2);
  expect(header).toEqual(['event_key','revision','direction','state','primary','peer','timeframe','primary_feed','peer_feed','last_transition_utc']);
  expect(parsed).toEqual(expected.map(r=>[r.event_key,r.strategy_revision.id,'bearish',r.status,'EURUSD','GBPUSD','M5',feed,'peer-feed',new Date(r.chart_cutoff*1000).toISOString()]));
  expect([requests.length,writes.length]).toEqual(counts);
  await page.route('**/api/indicators/signals/*?status=*',route=>route.fulfill({status:409,json:{detail:'Controlled revision lookup failure'}}));
  await page.locator('.signal-results tbody tr').first().getByRole('button',{name:/^Invalidated ·/}).click();
  await expect(page.getByText(/Controlled revision lookup failure/)).toBeVisible();
  await expect(rows).toHaveCount(0);
  await expect(page.getByRole('button',{name:/Export page as/})).toHaveCount(0);
  await page.getByLabel('Signal, dataset or trade ID').fill('missing');
  await page.getByRole('button',{name:'Search signals'}).click();
  await expect(page.getByText('0 matching',{exact:true})).toBeVisible();
  const emptyCount=requests.length;
  expect(await downloadScanPage(page,'JSON',1)).toMatchObject({page:1,total:0,items:[],scan:{filters:{q:'missing'}}});
  expect(await downloadScanPage(page,'CSV',1)).toEqual([header]);
  expect(requests).toHaveLength(emptyCount);expect(writes).toEqual([]);
});
