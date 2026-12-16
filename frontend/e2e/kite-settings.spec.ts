import {expect,test} from '@playwright/test';

test('India Settings signs in through a one-time callback and shows each exchange separately',async({page},info)=>{
  const secret='mockSecret123', key='mockApp123', nonce='fixtureState', token='fixtureRequest';
  const button=(name:string)=>page.getByRole('button',{name,exact:true});
  let status:any={source:null,session:false,can_remember:true,can_login:false,venues:{}};
  let callbackCount=0;
  const leaks:string[]=[];
  page.on('request',req=>{
    if(req.headers().referer?.includes(token))leaks.push('referer');
    if(req.url().includes(secret))leaks.push('url');
  });
  await page.route('**/api/markets/kite/**',async route=>{
    const req=route.request();
    const endpoint=new URL(req.url()).pathname.split('/').at(-1);
    switch(endpoint){
      case 'credentials':
        expect(req.postDataJSON()).toEqual({api_key:key,api_secret:secret,user_id:'XX1234',remember:true});
        status={...status,source:'windows',can_login:true};
        break;
      case 'login':
        return route.fulfill({json:{url:'https://kite.zerodha.com/connect/login?v=3&api_key='+key+'&redirect_params=tf_kite%3D'+nonce}});
      case 'session':
        expect(req.postDataJSON()).toEqual({state:nonce,request_token:token});
        callbackCount++;
        status={...status,session:true,checked_at:Date.now(),venues:{NSE:'available',BSE:'disabled'}};
        break;
      case 'check':
        status={...status,venues:{NSE:'available',BSE:'available'}};
        break;
      case 'disconnect':
        status={...status,session:false,venues:{}};
        break;
      case 'forget':
        status={...status,source:null,can_login:false};
        break;
      case 'status':break;
      default:return route.abort();
    }
    return route.fulfill({json:status});
  });
  await page.goto('/');
  const origin=new URL(page.url()).origin;
  await page.route('https://kite.zerodha.com/**',route=>route.fulfill({status:302,headers:{
    Location:origin+'/?action=login&status=success&request_token='+token+'&tf_kite='+nonce,
  }}));
  await button('India').click();
  await button('Settings').click();
  const kite=page.getByRole('region',{name:'Kite Connect'});
  await expect(kite.getByText(origin+'/',{exact:true})).toBeVisible();
  await expect(kite.getByText('Not configured')).toHaveCount(2);
  await page.screenshot({path:info.outputPath('setup.png')});
  await kite.getByLabel('Zerodha client ID').fill('xx1234');
  await kite.getByLabel('API key').fill(key);
  await kite.getByLabel('API secret').fill(secret);
  await kite.getByLabel('Remember on this Windows account').check();
  await button('Save credentials').click();
  await button('Sign in at Kite').click();
  await expect(kite.getByText('Signed in to Kite.')).toBeVisible();
  await expect(page).toHaveURL(origin+'/');
  await expect(kite.locator('dl').getByText('NSE').locator('..')).toContainText('Quote available');
  await expect(kite.locator('dl').getByText('BSE').locator('..')).toContainText('Exchange disabled');
  await button('Check connection').click();
  await expect(kite.getByText('Quote available')).toHaveCount(2);
  await page.reload();
  await expect(kite.getByText('Quote available')).toHaveCount(2);
  expect(callbackCount).toBe(1);
  expect(leaks).toEqual([]);
  const saved=await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]));
  for(const value of [key,secret,token,nonce])expect(saved).not.toContain(value);
  await page.setViewportSize({width:360,height:760});
  await page.screenshot({path:info.outputPath('connected-mobile.png'),fullPage:true});
  expect(await kite.evaluate(el=>el.scrollWidth<=el.clientWidth)).toBe(true);
  await button('Disconnect').click();
  await expect(kite.getByText('Sign in required')).toHaveCount(2);
  await button('Remove credentials').click();
  await button('Confirm removal').click();
  await expect(kite.getByLabel('API secret')).toHaveValue('');
});

test('a cancelled sign-in is scrubbed without contacting the broker',async({page})=>{
  await page.route('**/api/markets/kite/session',async route=>{
    expect(route.request().postDataJSON().request_token).toBeNull();
    return route.fulfill({status:400,json:{detail:'Cancelled'}});
  });
  await page.goto('/?tf_kite=fixtureState&status=error&request_token=unused');
  await expect(page.getByText(/Kite sign-in was cancelled/)).toBeVisible();
  expect(new URL(page.url()).search).toBe('');
  await expect(page.getByRole('button',{name:'India',exact:true})).toHaveAttribute('aria-pressed','true');
});

test('local server accepts session-only credentials, masks them and clears them',async({page})=>{
  await page.goto('/');
  const click=(name:string)=>page.getByRole('button',{name,exact:true}).click();
  await click('India');
  await click('BSE');
  await click('Settings');
  const kite=page.getByRole('region',{name:'Kite Connect'});
  await kite.getByLabel('Zerodha client ID').fill('XX1234');
  await kite.getByLabel('API key').fill('testKey');
  await kite.getByLabel('API secret').fill('testSecret');
  await click('Save credentials');
  await expect(kite.getByText('Stored in memory for this server session.')).toBeVisible();
  await click('NSE');
  await click('Kite · Sign in required');
  await expect(kite.getByText('Sign in required')).toHaveCount(2);
  await click('Remove credentials');
  await click('Confirm removal');
  await expect(kite.getByText('Not configured')).toHaveCount(2);
});

test('Kite callback opens India Settings even if a saved Forex preference cannot be updated',async({page})=>{
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.market','forex');
    Storage.prototype.setItem=()=>{throw new DOMException('Full','QuotaExceededError');};
  });
  await page.route('**/markets/kite/session',route=>route.fulfill({status:400,json:{detail:'Cancelled'}}));
  await page.goto('/?tf_kite=fixture&status=error');
  await expect(page.getByText(/Kite sign-in was cancelled/)).toBeVisible();
  await page.getByRole('button',{name:'Forex',exact:true}).click();
  await expect(page.getByRole('button',{name:'Forex',exact:true})).toHaveAttribute('aria-pressed','true');
});

test('broker snapshots disappear on a session change or disconnect in another tab',async({page})=>{
  let connection:string|null='first';
  const button=(name:string)=>page.getByRole('button',{name,exact:true});
  await page.context().route('**/markets/capabilities',route=>route.fulfill({json:{
    NSE:{configured:!!connection,provider:'KITE_NSE',tickets:false},
  }}));
  await page.context().route('**/markets/kite/status',route=>route.fulfill({json:{
    source:'session',session:!!connection,connection,can_login:true,venues:{NSE:'available'},
  }}));
  await page.context().route('**/markets/broker/read?*',route=>route.fulfill({json:{
    user:connection+' holder',gross:0,pnl:0,direct:false,active:[],positions:[],orders:[],audit:[],
  }}));
  await page.goto('/');
  await button('India').click();
  await button('Broker').click();
  const read=button('Refresh and reconcile');
  await read.click();
  await expect(page.getByText('first holder',{exact:true})).toBeVisible();
  connection='second';
  await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
  await expect(page.getByText('first holder',{exact:true})).toHaveCount(0);
  await read.click();
  await expect(page.getByText('second holder',{exact:true})).toBeVisible();
  const other=await page.context().newPage();
  await other.route('**/markets/kite/disconnect',route=>{
    connection=null;
    return route.fulfill({json:{}});
  });
  await other.goto('/');
  await other.getByRole('button',{name:'Settings',exact:true}).click();
  await other.getByRole('button',{name:'Disconnect',exact:true}).click();
  await expect(read).toBeDisabled();
  await expect(page.getByText('second holder',{exact:true})).toHaveCount(0);
});

test('a cancelled redirect reaches the real local callback once with its browser cookie',async({page})=>{
  const click=(name:string)=>page.getByRole('button',{name,exact:true}).click();
  await page.goto('/');
  const origin=new URL(page.url()).origin;
  await page.route('https://kite.zerodha.com/**',route=>{
    const params=new URL(route.request().url()).searchParams;
    const redirect=new URLSearchParams(params.get('redirect_params')!);
    expect(redirect.has('tf_kite')).toBe(true);
    return route.fulfill({status:302,headers:{Location:origin+'/?status=error&'+redirect}});
  });
  await click('India');
  await click('Settings');
  const kite=page.getByRole('region',{name:'Kite Connect'});
  await kite.getByLabel('Zerodha client ID').fill('XX1234');
  await kite.getByLabel('API key').fill('testKey');
  await kite.getByLabel('API secret').fill('testSecret');
  await click('Save credentials');
  const callback=page.waitForResponse('**/markets/kite/session');
  await click('Sign in at Kite');
  // A missing browser cookie or stale state returns 403. A bound cancellation returns 400.
  expect((await callback).status()).toBe(400);
  await expect(page.getByText(/Kite sign-in was cancelled/)).toBeVisible();
  await expect(page).toHaveURL(origin+'/');
  await click('Remove credentials');
  await click('Confirm removal');
  await expect(kite.getByText('Not configured')).toHaveCount(2);
});

test('NSE and BSE feed controls respect permissions and never reuse a previous login snapshot',async({page})=>{
  let connection='first';
  const button=(name:string)=>page.getByRole('button',{name,exact:true});
  await page.route('**/markets/capabilities',route=>route.fulfill({json:{
    NSE:{configured:true,provider:'KITE_NSE',tickets:false},
    BSE:{configured:true,provider:'KITE_BSE',tickets:false},
  }}));
  await page.route('**/markets/kite/status',route=>route.fulfill({json:{
    source:'session',session:true,connection,can_login:true,venues:{NSE:'available',BSE:'denied'},
  }}));
  await page.route('**/markets/quotes',route=>route.fulfill({json:{
    server_ms:1700000000000,quotes:[{symbol:'RELIANCE',last:150000,bid:149999,ask:150001,
      observed:1700000000000,received:1700000000000,quality:'OBSERVED'}],
  }}));
  await page.goto('/');
  await button('India').click();
  await button('Get snapshot').click();
  await expect(page.getByText('1500.00',{exact:true})).toBeVisible();
  connection='second';
  await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
  await expect(page.getByText('1500.00',{exact:true})).toHaveCount(0);
  await button('BSE').click();
  await expect(button('Kite · Data permission denied')).toBeVisible();
  await expect(button('Get snapshot')).toBeDisabled();
  await expect(button('Record saved watchlist')).toBeDisabled();
  await button('NSE').click();
  await expect(button('Get snapshot')).toBeEnabled();
});
