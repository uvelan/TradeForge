import {expect,test,type Locator,type Page} from '@playwright/test';

const path='/research/api/markets/holdings';
const button=(scope:Page|Locator,name:string)=>scope.getByRole('button',{name,exact:true});

async function open(page:Page){
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  await page.goto('/');
  await button(page.locator('.market-desk'),'Portfolio').click();
  const preview=page.waitForResponse(r=>new URL(r.url()).pathname===path+'/example');
  await button(page,'Swing and investments').click();
  const panel=page.getByRole('dialog',{name:'Paper holdings'});
  await expect(panel).toBeVisible();
  const data=await (await preview).json();
  expect(data).toMatchObject({mode:'PAPER',preview:true,order_authority:false,revision:25,total:25});
  return {panel,data};
}

async function read(page:Page,control:Locator,portfolio?:string){
  const response=page.waitForResponse(r=>{
    const url=new URL(r.url());
    return r.request().method()==='GET'&&(portfolio
      ?url.pathname===path&&url.searchParams.get('portfolio')===portfolio
      :url.pathname===path+'/example');
  });
  await control.click();
  return (await response).json();
}

async function record(panel:Locator,submit:Locator){
  await expect(submit).toBeDisabled();
  await panel.getByLabel('Record this event in my simulated portfolio').check();
  const saved=panel.page().waitForResponse(r=>new URL(r.url()).pathname===path&&r.request().method()==='POST');
  await submit.click();
  const response=await saved;
  const data=await response.json();
  expect(response.status(),JSON.stringify(data.detail)).toBe(200);
  expect(data).toMatchObject({mode:'PAPER',preview:false,order_authority:false,reconciled:true});
  return {data,command:response.request().postDataJSON()};
}

async function load(panel:Locator,portfolio:string){
  await button(panel,'My portfolios').click();
  await panel.getByLabel('Portfolio name').fill(portfolio);
  return read(panel.page(),button(panel,'Load portfolio'),portfolio);
}

test('phone preview steps across the delisting without writing the practice portfolio',async({page},info)=>{
  await page.setViewportSize({width:390,height:844});
  const practice=async()=> (await page.request.get(path+'?portfolio=practice')).json();
  const before=await practice();
  expect(before.preview).toBe(false);
  const writes:string[]=[];
  page.on('request',r=>{
    if(r.method()==='POST'&&r.url().includes('/markets/'))writes.push(new URL(r.url()).pathname);
  });
  const {panel,data}=await open(page);
  expect(data.positions).toMatchObject([{symbol:'ACME2',quantity:46,status:'DELISTED',mark:null,unrealized:null}]);
  await expect(panel.locator('.ph-cursor')).toContainText('25 of 25 · 2026-02-04');
  await expect(panel.locator('article')).toContainText('ACME2');
  await expect(panel.locator('article')).toContainText('No current mark');
  await expect(panel.locator('article')).toContainText('Unavailable');
  await expect(panel.getByLabel('Record this event in my simulated portfolio')).toHaveCount(0);
  expect(await panel.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await page.screenshot({path:info.outputPath('holdings-phone.png'),animations:'disabled'});
  const prior=await read(page,button(panel,'Previous event'));
  expect(prior).toMatchObject({preview:true,revision:24,total:25,as_of:'2026-02-03',
    head:data.history[23].receipt,positions:[{mark:3200,status:'ACTIVE',review_due:true}]});
  await expect(panel.locator('.ph-cursor')).toContainText('24 of 25 · 2026-02-03');
  await expect(panel.locator('article')).toContainText('Review due');
  await expect(panel.locator('article')).toContainText('₹271.96');
  await expect(panel).not.toContainText(/delisted/i);
  expect(await read(page,button(panel,'Latest'))).toEqual(data);
  await expect(panel).toContainText(/delisted/i);
  expect(await practice()).toEqual(before);
  expect(writes).toEqual([]);
});


test('compare fees, valuation and sector limits in the synthetic investment book',async({page},info)=>{
  await page.setViewportSize({width:1200,height:1280});
  const {panel}=await open(page);
  const writes:string[]=[];
  page.on('request',r=>{if(r.url().includes('/markets/')&&r.method()==='POST')writes.push(r.url());});
  await button(panel,'Investment research').click();
  const study=panel.getByRole('region',{name:'Investment comparison'});
  await expect(study.getByText('Synthetic · proposed')).toBeVisible();
  await expect(study.getByText('₹5.79',{exact:true})).toBeVisible();
  await expect(study.getByText('₹10,089.21',{exact:true})).toBeVisible();
  await expect(study.getByText('0.50%',{exact:true})).toBeVisible();
  await panel.screenshot({path:info.outputPath('rebalance.png')});
  await study.getByText(/Thesis, financials and evidence · ALPHA/).click();
  await expect(study.getByText('20.00%',{exact:true}).first()).toBeVisible();
  await expect(study.getByText(/Sector P\/E · BRAVO/)).toBeVisible();
  await button(panel,'Test concentration limits').click();
  await expect(study.getByText('Synthetic · blocked')).toBeVisible();
  await expect(study.getByText(/sector limit/).first()).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  expect(await panel.evaluate(e=>e.scrollWidth-e.clientWidth)).toBeLessThanOrEqual(1);
  expect(writes).toEqual([]);
});

test('a private paper study preserves unknown facts and cannot change the book',async({page})=>{
  const keyErrors:string[]=[];
  page.on('console',m=>{if(m.text().includes('same key'))keyErrors.push(m.text());});
  const portfolio='review_'+Date.now();
  const {panel}=await open(page);
  await load(panel,portfolio);
  await panel.getByLabel('Simulation day').fill('2026-02-04');
  await panel.getByLabel('Opening INR').fill('10000');
  const {data}=await record(panel,button(panel,'Create paper portfolio'));
  await button(panel,'Investment research').click();
  const study=panel.getByRole('region',{name:'Investment research'});
  for(const [key,value] of Object.entries({'Issuer ID':'SAMPLE','Symbol':'SAMPLE','ISIN':'INE000A01999',
    'Closing price ₹':'90.10','Target weight %':'15','Review date':'2026-10-01','Public evidence URL':'https://example.org/study',
    'Thesis':'Test earnings quality','Counterevidence':'Rising debt'})){
    await study.getByLabel(key,{exact:true}).fill(value);
  }
  await button(study,'Preview allocation').click();
  await expect(study.getByText('Paper research · no action')).toBeVisible();
  await expect(study.getByText(/listing unverified/)).toBeVisible();
  const save=button(study,'Save research snapshot');
  await expect(save).toBeDisabled();
  await study.getByLabel(/Save these assumptions/).check();
  await save.click();
  await expect(study.getByText(/Saved snapshot/)).toBeVisible();
  await study.getByText(/Decision journal/).click();
  await study.getByRole('button',{name:/2026-02-04 · no action/}).click();
  await expect(study.getByText(/Saved snapshot/)).toBeVisible();
  const result=await read(page,button(panel,'Latest'),portfolio);
  expect(result.head).toEqual(data.head);
  expect(keyErrors).toEqual([]);
});

test('named simulation keeps exact cash, waits for the opening and restores a pinned prior day',async({page},info)=>{
  const portfolio='browser_'+Date.now();
  const {panel}=await open(page);
  const field=(name:string)=>panel.getByLabel(name,{exact:true});
  const input=async(name:string,value:string)=>field(name).fill(value);
  expect(await load(panel,portfolio)).toMatchObject({portfolio,head:null,total:0});
  const consent=field('Record this event in my simulated portfolio');
  const create=button(panel,'Create paper portfolio');
  const append=button(panel,'Record paper event');
  await input('Simulation day','2026-01-21');
  await input('Opening INR','5000.071');
  await input('Opening USD','300.42');
  await expect(create).toBeDisabled();
  await consent.check();
  await create.click();
  await expect(panel.getByRole('alert')).toContainText('Check numeric precision');
  await input('Opening INR','5000.07');
  await expect(consent).not.toBeChecked();
  const start=await record(panel,create);
  expect(start.command).toMatchObject({portfolio,expected_head:null,consent:true,
    event:{kind:'OPEN',inr:500007,usd:30042,day:'2026-01-21'}});
  expect(start.data.revision).toBe(1);
  await input('Symbol','example');
  await input('Listing ISIN','INE000A01001');
  await input('Shares','7');
  await input('Maximum price · INR','102.35');
  await input('Fee · INR','1.63');
  await input('Review date','2026-02-02');
  const plan=await record(panel,append);
  expect(plan.command).toMatchObject({portfolio,expected_head:start.data.head,consent:true,
    event:{kind:'SIGNAL',venue:'NSE',symbol:'EXAMPLE',quantity:7,limit:10235,fee:163,horizon:'INVEST'}});
  expect(plan.data).toMatchObject({revision:2,positions:[],orders:[{due:'2026-01-22',reserved:71808}]});
  await expect(panel).toContainText('EXAMPLE');
  await panel.getByLabel('Instruction').selectOption('SESSION');
  await input('Simulation day','2026-01-22');
  await input('Symbol','EXAMPLE');
  await input('Raw open','100.11');
  await input('Raw high','104');
  await input('Raw low','99');
  await input('Raw close','103.07');
  await input('Adjusted close · research only','52.20');
  const fill=await record(panel,append);
  expect(fill.data).toMatchObject({revision:3,as_of:'2026-01-22',orders:[],
    positions:[{quantity:7,cost:70240,mark:10307,adjusted_close:5220,unrealized:1909}],
    cash:[{currency:'INR',available:429767,reserved:0},{currency:'USD',available:30042}]});
  await expect(panel.locator('article')).toContainText('₹19.09');
  await expect(panel.locator('article')).toContainText('Adjusted research close 52.20');
  await panel.locator('.ph-cursor').scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath('holdings-fill.png'),animations:'disabled'});
  // Resend the exact earlier HTTP command after the later fill. A retry must return the current head.
  const duplicate=await page.evaluate(async({path,command})=>{
    const reply=await fetch(path,{method:'POST',mode:'same-origin',redirect:'error',
      headers:{'Content-Type':'application/json'},body:JSON.stringify(command)});
    return {status:reply.status,book:await reply.json()};
  },{path,command:plan.command});
  expect(duplicate.status).toBe(200);
  expect(duplicate.book).toEqual(fill.data);
  await panel.locator('.ph-log summary').click();
  const reservation=panel.getByRole('button',{name:/^#2 · 2026-01-21 · EXAMPLE reserved$/});
  await expect(reservation.locator('..').locator('code')).toHaveText(plan.data.head);
  const previous=await read(page,reservation,portfolio);
  expect(previous).toEqual({...plan.data,total:3});
  await expect(panel.locator('.ph-cursor')).toContainText('2 of 3 · 2026-01-21');
  await expect(panel).toContainText('Waiting for the next opening');
  await expect(panel).not.toContainText('19.09');
  await expect(append).not.toBeVisible();
  expect(await read(page,button(panel,'Latest'),portfolio)).toEqual(fill.data);
  await expect(panel).toContainText('19.09');
  await expect(field('Simulation day')).toHaveValue('2026-01-22');
  await open(page);
  expect(await load(panel,portfolio)).toEqual(fill.data);
  await expect(panel).toContainText('19.09');
});

test('FX swing uses the ask, reserves three nights of carry and exits at the gap bid',async({page},info)=>{
  const {panel}=await open(page);
  const field=(name:string)=>panel.getByLabel(name,{exact:true});
  const input=(name:string,value:string)=>field(name).fill(value);
  const append=button(panel,'Record paper event');
  await load(panel,'swing_'+Date.now());
  await input('Simulation day','2026-01-22');
  await input('Opening INR','0');
  await input('Opening USD','2000');
  await record(panel,button(panel,'Create paper portfolio'));
  await panel.getByLabel('Market').selectOption('FX');
  await expect(panel.getByLabel('Holding period')).toBeDisabled();
  await expect(panel.getByLabel('Holding period')).toHaveValue('SWING');
  await expect(field('Listing ISIN')).toHaveCount(0);
  await input('Symbol','EURUSD');
  await input('Units · steps of 1,000','1000');
  await input('Maximum price · USD','1.10025');
  await input('Fee · USD','0.03');
  await input('Protective stop','1.08');
  await input('Maximum sessions','5');
  await input('USD carry per day per 1,000 units · signed','-0.02');
  const plan=await record(panel,append);
  expect(plan.command.event).toMatchObject({venue:'FX',symbol:'EURUSD',horizon:'SWING',quantity:1000,
    limit:110025,stop:108000,fee:3,financing_per_day:-2});
  expect(plan.data.orders).toMatchObject([{due:'2026-01-23',reserved:110028}]);
  await expect(panel).toContainText('EURUSD');

  async function session(day:string,open:string,ask:string,high:string,low:string,close:string,fee:string){
    await panel.getByLabel('Instruction').selectOption('SESSION');
    await panel.getByLabel('Market').selectOption('FX');
    await input('Simulation day',day);
    await input('Symbol','EURUSD');
    await input('Raw open bid',open);
    await input('Opening ask',ask);
    await input('Raw high bid',high);
    await input('Raw low bid',low);
    await input('Raw close bid',close);
    await input('Exit fee · USD',fee);
    return (await record(panel,append)).data;
  }
  const friday=await session('2026-01-23','1.10','1.10023','1.13','1.09','1.12','0');
  expect(friday.positions).toMatchObject([{cost:110026,carry:6,next_day:'2026-01-26',unrealized:1974,
    lots:[{quantity:1000,raw_price:110023}]}]);
  expect(friday.cash).toContainEqual(expect.objectContaining({currency:'USD',reserved:6,available:89968}));
  await expect(panel).toContainText('19.74');
  await panel.locator('.ph-cursor').scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath('holdings-swing.png'),animations:'disabled'});
  const monday=await session('2026-01-26','1.07','1.07010','1.09','1.06','1.071','0.04');
  expect(monday.positions).toEqual([]);
  expect(monday.history.at(-1)).toMatchObject({reason:'STOP_GAP',price:107000,financing:-6});
  expect(monday.cash).toContainEqual(expect.objectContaining({currency:'USD',reserved:0,available:196964,
    realized:-3030,fees:7,financing:-6}));
  await expect(panel).toContainText(/stop gap/i);
});
