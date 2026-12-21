import {expect,test,type Page} from '@playwright/test';

const source=(page:Page)=>page.getByLabel('Market data source',{exact:true});
const live={source:'MT5',synthetic:false,price_basis:'BID',feed_id:'mt5:test',latest_unconfirmed:true,
  candles:Array.from({length:40},(_,i)=>({time:1700000400+i*300,open:1.1,close:1.11,high:1.12,low:1.09,volume:20}))};
async function setup(page:Page,symbol='EURUSD'){
  await page.addInitScript(s=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    if(!localStorage.getItem('tradeforge.workspace.source'))localStorage.setItem('tradeforge.workspace.source','MT5');
    if(!localStorage.getItem('tradeforge.workspace.broker-symbol'))localStorage.setItem('tradeforge.workspace.broker-symbol',s);
    localStorage.setItem('tradeforge.workspace.chart-comparison','none');
    Object.assign(window,{EventSource:class extends EventTarget{
      constructor(){super();Object.assign(window,{testStream:this});}
      close(){}
    }});
  },symbol);
  let online=false,calls=0,downloads=0;
  await page.route('**/markets/monitor',r=>{
    const now=Date.now();
    const provider=online?'MT5':'Swissquote';
    return r.fulfill({json:{server_ms:now,selected:provider,providers:[
      {provider,observed:now,quality:'Fresh',bid:100000,ask:100002,midpoint:100001}
    ]}});
  });
  await page.route('**/market/mt5/symbols',r=>r.fulfill({json:[{name:symbol,digits:5,description:symbol}]}));
  await page.route('**/market/candles?*',r=>{
    calls++;
    return online?r.fulfill({json:live}):r.fulfill({status:503,json:{detail:'Broker disconnected'}});
  });
  await page.route('**/markets/daily/forex/latest?*',r=>r.fulfill({json:null}));
  await page.route('**/markets/daily/history',r=>{
    downloads++;
    const {symbol,venue,priority}=r.request().postDataJSON();
    if(priority)expect(priority).toEqual(['Dukascopy','Yahoo']);
    const bars=Array.from({length:150},(_,i)=>({date:new Date(Date.UTC(2024,0,i+1)).toISOString().slice(0,10),
      open:1+i/1000,high:1.2+i/1000,low:.99+i/1000,close:1.1+i/1000}));
    return r.fulfill({json:{venue,symbol,kind:'HISTORY',revision:1,data:{ticker:symbol+'=X',basis:'CLOSE',provider:'yfinance',interval:'1d',bars}}});
  });
  return {connect:()=>{online=true;},disconnect:()=>{online=false;},calls:()=>calls,downloads:()=>downloads};
}

test('MT5 startup failure shows matching daily history then restores the selected live chart',async({page},info)=>{
  const duplicateKeys:string[]=[];
  page.on('console',message=>{
    if(message.type()==='error'&&message.text().includes('same key'))duplicateKeys.push(message.text());
  });
  const broker=await setup(page,'GBPUSD.a');
  await page.goto('/');
  await expect(page.getByText('GBPUSD=X',{exact:true})).toBeVisible();
  await expect(page.getByText(/MT5 unavailable/)).toBeVisible();
  await expect(page.getByText('GBPUSD · Swissquote · Fallback')).toBeVisible();
  await expect(page.getByRole('img',{name:'Swissquote sampled midpoint chart'})).toBeVisible();
  await expect(page.getByLabel('Yahoo historical chart')).toBeVisible();
  await expect(page.getByText(/Latest MT5 bar/)).toHaveCount(0);
  await expect(source(page)).toHaveValue('MT5');
  await expect(page.getByText('Create trade plan')).toHaveCount(0);
  await page.screenshot({path:info.outputPath('fallback.png')});
  broker.connect();
  await expect(page.locator('.primary-chart canvas').first()).toBeVisible({timeout:14000});
  await expect(page.getByLabel('Primary instrument',{exact:true})).toHaveValue('GBPUSD.a');
  await expect(page.getByText(/Latest MT5 bar/).first()).toBeVisible();
  expect(broker.downloads()).toBe(1);
  await expect(page.getByLabel('MT5 broker heartbeat')).toHaveCount(1);
  expect(duplicateKeys).toEqual([]);
});

test('interrupted live feed recovers and manual Yahoo cancels automatic recovery',async({page})=>{
  const broker=await setup(page);
  broker.connect();await page.goto('/');
  await expect(page.locator('.primary-chart canvas').first()).toBeVisible();
  broker.disconnect();
  await page.evaluate(()=>(window as any).testStream.dispatchEvent(new MessageEvent('mt5_error',{data:JSON.stringify({error:'Terminal lost'})})));
  await expect(page.getByText('EURUSD=X',{exact:true})).toBeVisible();
  await source(page).selectOption('YAHOO');
  await expect(page.getByText(/MT5 unavailable/)).toHaveCount(0);
  await page.getByLabel('Yahoo currency pair').selectOption('USDJPY');
  await expect(page.getByText('USDJPY=X',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Weekly',exact:true}).click();
  await page.reload();
  await expect(source(page)).toHaveValue('YAHOO');
  await expect(page.getByText('USDJPY=X',{exact:true})).toBeVisible();
  broker.connect();
  const requests=broker.calls();
  await page.waitForTimeout(5500);
  expect(broker.calls()).toBe(requests);
  await source(page).selectOption('MT5');
  await expect(page.locator('.primary-chart canvas').first()).toBeVisible();
});

test('historical FX panes allow independent pairs and restore the layout after MT5 recovery',async({page})=>{
  const broker=await setup(page);
  await page.goto('/');
  await page.getByRole('button',{name:'4 panes'}).click();
  await expect(page.locator('.yt-chart')).toHaveCount(4);
  const third=page.getByRole('region',{name:'Historical view 3',exact:true});
  await third.getByRole('button',{name:'Weekly'}).click();
  await page.getByLabel('View 3 instrument').selectOption('USDCAD');
  await expect(page.getByText('USDCAD=X',{exact:true})).toBeVisible();
  await expect(third.getByRole('button',{name:'Weekly'})).toHaveAttribute('aria-pressed','true');
  await source(page).selectOption('YAHOO');
  await expect(page.locator('.yt-chart')).toHaveCount(4);
  await expect(page.getByLabel('View 3 instrument')).toHaveValue('USDCAD');
  await expect(third.getByRole('button',{name:'Weekly'})).toHaveAttribute('aria-pressed','true');
  await page.getByLabel('View 1 instrument').selectOption('USDCHF');
  await expect(page.getByText('USDCHF=X',{exact:true})).toBeVisible();
  await expect(page.getByRole('region',{name:'Historical view 1'}).getByRole('button',{name:'Daily',exact:true})).toHaveAttribute('aria-pressed','true');
  await page.getByLabel('View 1 instrument').selectOption('EURUSD');
  await page.getByRole('button',{name:'3 panes'}).click();
  await expect(page.locator('.yt-chart')).toHaveCount(3);
  broker.connect();
  await source(page).selectOption('MT5');
  await expect(page.locator('.terminal-chart-columns .chart-input')).toHaveCount(3);
});

test('unsupported instrument never substitutes another market and can retry manually',async({page})=>{
  const broker=await setup(page,'XAUUSD');
  await page.goto('/');
  await expect(page.getByText(/No matching Yahoo history/)).toBeVisible();
  expect(broker.downloads()).toBe(0);
  broker.connect();
  await page.getByRole('button',{name:'Retry MT5 now'}).click();
  await expect(page.locator('.primary-chart canvas').first()).toBeVisible();
});

test('a dropped broker connection automatically restores the live data window',async({page})=>{
  const broker=await setup(page);
  broker.connect();
  await page.goto('/');
  await expect(page.getByText(/Latest MT5 bar/).first()).toBeVisible();
  broker.disconnect();
  await page.evaluate(()=>(window as any).testStream.dispatchEvent(new MessageEvent('mt5_error',{data:JSON.stringify({error:'Broker offline'})})));
  await expect(page.getByLabel('Yahoo historical chart')).toBeVisible();
  broker.connect();
  await expect(page.getByText(/Latest MT5 bar/).first()).toBeVisible({timeout:12000});
  await expect(page.getByLabel('Yahoo historical chart')).toHaveCount(0);
});

test('saved Yahoo history remains available in a narrow viewport if a refresh fails',async({page})=>{
  await page.setViewportSize({width:320,height:760});
  await setup(page);
  await page.route('**/markets/daily/forex/latest?*',route=>route.fulfill({json:{
    symbol:'EURUSD',venue:'FX',kind:'HISTORY',revision:5,data:{provider:'yfinance',basis:'CLOSE',ticker:'EURUSD=X',interval:'1d',
      bars:['2024-10-01','2024-10-02'].map(date=>({date,open:1,high:1.1,low:1,close:1.05}))}}}));
  await page.route('**/markets/daily/history',route=>route.fulfill({status:502,json:{detail:'Offline test'}}));
  await page.goto('/');
  await expect(page.getByText(/Showing saved prices through 2024-10-02/)).toBeVisible();
  await expect(page.getByLabel('Yahoo historical chart')).toBeVisible();
  await page.getByRole('button',{name:'Inspect historical evidence'}).click();
  await expect(page.getByText(/2 sessions/)).toBeVisible();
  expect(await page.locator('.main').evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
});
