import {expect,test} from '@playwright/test';

test('run links, same-day studies, paging, comparison, refresh and venue isolation',async({page})=>{
  const ids=['a'.repeat(64),'b'.repeat(64)];
  const first='2025-02-03',provider='YAHOO';
  const runs=ids.map(id=>({id,provider,first,last:first}));
  const stats={count:1,wins:0,net:-20,stressed:-50,drawdown:20};
  let offline=false;
  let firstReads=0;
  await page.route('**/markets/research-lab**',async route=>{
    const url=new URL(route.request().url());
    if(offline)return route.fulfill({status:503,json:{detail:'Archive offline'}});
    if(url.searchParams.has('venue')){
      const empty=url.searchParams.get('venue')==='BSE';
      return route.fulfill({json:{inventory:empty?[]:[{provider,symbol:'TEST',sessions:1,first,last:first}],runs:empty?[]:runs}});
    }
    const id=url.pathname.split('/').at(-1);
    if(id===ids[0])firstReads++;
    const offset=Number(url.searchParams.get('offset'));
    const rows=Array.from({length:offset?1:50},(_,i)=>({symbol:offset?'LAST':'TEST',signal:{at:1700000000000+i*60000,side:'BUY'},trade:{net:-20}}));
    const report={id,offset,rows,limitations:[],sessions:5,desk:{},verification:null,
      study:{start:first,end:first,provider,quantity:1,slippage_bp:3,short_eligible:[],symbols:['TEST']},
      summary:{windows:51,total:stats,sides:{BUY:stats,SELL:stats},missed:{},split:null,drift:{},rejected:{}},
      cohort:{id,feed:provider,horizon:15,tariff:null,universe:'same',start:first,end:first,n:51,priced:1,missing:0,net:-20,slippage:4,uncertainty:null,rejections:{},stale:false},
      monitor:{status:'INSUFFICIENT',priced:1,alerts:[]}};
    return route.fulfill({json:report});
  });
  await page.goto('/?cashVenue=NSE&cashRun='+ids[0]);
  await expect(page.getByRole('link',{name:'Link to this run'})).toHaveAttribute('href',new RegExp(ids[0]));
  await page.getByRole('button',{name:'Next',exact:true}).click();
  await expect(page.getByRole('cell',{name:'LAST',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Use as baseline'}).click();
  await page.getByLabel('Search studies').fill('bbbbbbbb');
  await page.getByLabel('Saved run').selectOption(ids[1]);
  await expect(page.getByText(/Delta withheld/)).toBeVisible();
  expect(firstReads).toBeGreaterThanOrEqual(3);
  await page.getByRole('combobox',{name:'Provider'}).selectOption(provider);
  await expect(page.getByRole('heading',{name:'Decision journal'})).toHaveCount(0);
  offline=true;
  await page.getByRole('button',{name:'Refresh lab'}).click();
  await expect(page.locator('.cash-lab [role=alert]').first()).toBeVisible();
  offline=false;
  await page.getByRole('button',{name:'BSE cash'}).click();
  await expect(page.getByText(/No complete cash sessions/)).toBeVisible();
  await expect(page.getByLabel('Saved run')).toHaveCount(0);
});

test('late NSE catalog cannot replace an empty BSE catalog',async({page})=>{
  let finish!:()=>void;
  const hold=new Promise<void>(resolve=>{finish=resolve});
  await page.route('**/markets/research-lab?venue=NSE',async route=>{
    await hold;
    await route.fulfill({json:{inventory:[{provider:'YAHOO'}],runs:[]}});
  });
  await page.route('**/markets/research-lab?venue=BSE',route=>route.fulfill({json:{inventory:[],runs:[]}}));
  const pending=page.waitForRequest('**/markets/research-lab?venue=NSE');
  await page.goto('/?cashVenue=NSE');
  await pending;
  await page.getByRole('button',{name:'BSE cash'}).click();
  finish();
  await expect(page.getByText(/No complete cash sessions/)).toBeVisible();
  await expect(page.getByRole('combobox',{name:'Provider'})).toHaveCount(0);
});
