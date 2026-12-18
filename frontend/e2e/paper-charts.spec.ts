import {expect,test} from '@playwright/test';

test('four slots rewind to the selected decision and return to the cutoff without sending orders',async({page},info)=>{
  const calls:string[]=[];
  page.on('request',request=>{if(request.url().includes('/paper-charts'))calls.push(request.method());});
  await page.goto('/');
  await page.locator('.sidebar').getByRole('button',{name:'Market Terminal',exact:true}).click();
  await page.getByRole('button',{name:'Paper charts',exact:true}).first().click();
  const board=page.getByRole('dialog',{name:'Paper charts'});
  await expect(board.getByText('No paper slots to display')).toBeVisible();
  await page.setViewportSize({width:1510,height:1050});
  await board.getByRole('button',{name:'Four-symbol demo'}).click();
  await expect(board.getByRole('article')).toHaveCount(4);
  await expect(board.getByText('Synthetic demo')).toBeVisible();
  await expect(board.getByRole('img')).toHaveCount(4);
  await board.screenshot({path:info.outputPath('four.png')});
  const first=board.getByRole('article',{name:'EURUSD FX paper chart'});
  await expect(first.getByText('closed',{exact:true})).toBeVisible();
  await board.getByRole('button',{name:'Ask',exact:true}).click();
  await expect(first.getByRole('img',{name:/M1 ask/})).toBeVisible();
  await first.getByRole('img').press('ArrowLeft');
  await board.getByRole('button',{name:/EURUSD · open /i}).click();
  await expect(board.getByText('Receipt replay')).toBeVisible();
  await expect(first.getByText('open',{exact:true})).toBeVisible();
  await expect(board.getByRole('button',{name:/EURUSD · closed/i})).toHaveCount(0);
  await expect(board.getByRole('button',{name:'Explain this stage'})).toBeVisible();
  await board.getByRole('button',{name:'Back to latest'}).click();
  await expect(first.getByText('closed',{exact:true})).toBeVisible();
  await first.getByRole('button',{name:'Expand EURUSD FX'}).click();
  await expect(board.getByRole('article')).toHaveCount(1);
  await board.getByLabel('Shadow').check();
  await expect(board.getByText('No shadow alternatives recorded',{exact:true})).toBeVisible();
  await page.setViewportSize({width:360,height:780});
  await board.getByRole('button',{name:'Show all charts'}).click();
  await expect(board.getByRole('article')).toHaveCount(4);
  expect(await board.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await board.screenshot({path:info.outputPath('phone.png')});
  await page.keyboard.press('Escape');
  await expect(board).toHaveCount(0);
  expect(calls.length).toBeGreaterThanOrEqual(4);
  expect(calls.every(m=>m==='GET')).toBe(true);
});

test('India chart view resumes an ordered stream and requests a fresh snapshot after disconnection',async({page})=>{
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  const requests:(string|null)[]=[];
  await page.route('**/markets/paper-charts?**',route=>{
    const q=new URL(route.request().url()).searchParams;
    requests.push(q.get('after'));
    if(requests.length===2)return route.fulfill({status:503,json:{detail:'Disconnected'}});
    return route.fulfill({json:{mode:'PAPER',order_authority:false,state:'RUNNING',
      view:q.has('after')?'RESUME':'SNAPSHOT',at_ms:1800000000000+requests.length,
      cursor:'f'.repeat(64),events:[],lanes:[]}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Paper charts',exact:true}).first().click();
  const board=page.getByRole('dialog',{name:'Paper charts'});
  await expect(board.getByText(/last view is stale/)).toBeVisible({timeout:7500});
  await expect(board.getByRole('alert')).toHaveCount(0,{timeout:7500});
  expect(requests.slice(0,3)).toEqual([null,'f'.repeat(64),null]);
});
