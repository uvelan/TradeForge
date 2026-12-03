import {expect,test,type Page} from '@playwright/test';

const actions=['Record Decision','Commit to Trade Plan'] as const;
const start=Date.parse('2026-07-06T09:00:00Z')/1000;
const button=(page:Page,name:string)=>page.getByRole('button',{name,exact:true});
const bar=(index:number,close:number)=>({time:start+index*300,open:close,high:close*1.001,low:close*.999,close});

function evidencePrice(close:number,digits?:number):string {
  const raw=String(close);
  if(digits===undefined)return raw;
  const [whole,fraction='']=raw.split('.');
  return digits>0?`${whole}.${fraction.padEnd(digits,'0')}`:raw;
}

const variants=[
  {name:'broker digits · aligned closes',suffix:'.r',digits:[6,4,2],prices:[1.123456,1.123456,1.2512,151.24],labels:['1.123456','1.123456','1.2512','151.24'],aligned:true},
  {name:'broker digits',suffix:'.r',digits:[6,4,2],prices:[1.123456,1.123457,1.2512,151.24],labels:['1.123456','1.123457','1.2512','151.24']},
  {name:'conventional digits',suffix:'',digits:[5,5,3],prices:[1.1234,1.1235,1.2512,151.24],labels:['1.12340','1.12350','1.25120','151.240']},
  {name:'failed symbol discovery',suffix:'',digits:undefined,prices:[1.123456,1.123457,1.2512,151.24],labels:['1.123456','1.123457','1.2512','151.24']},
  {name:'inconsistent broker digits',suffix:'.r',digits:[5,4,2],prices:[1.123456,1.123457,1.251234,151.24],labels:['1.12346','1.12346','1.2512','151.24']},
];

for(const variant of variants)for(const action of actions)test(`${variant.name} · ${action}`,async({page,request},info)=>{
  const health=await request.get('/research/api/health');
  expect(health.ok(),await health.text()).toBe(true);
  expect(await health.json()).toMatchObject({execution_enabled:false});

  const [eur,gbp,jpy]=['EURUSD','GBPUSD','USDJPY'].map(name=>name+variant.suffix);
  const [matched,latest,peer,yen]=variant.prices;
  const [matchedText,latestText,peerText,yenText]=variant.labels;
  const feeds={
    [eur]:[bar(0,1.122),bar(1,matched),...(!variant.aligned?[bar(2,latest)]:[])],
    [gbp]:[bar(0,1.25),bar(1,peer)],
    [jpy]:[bar(0,151),bar(1,yen)],
  };
  await page.route('**/api/market/mt5/symbols',route=>variant.digits
    ?route.fulfill({json:[eur,gbp,jpy].map((name,i)=>({name,digits:variant.digits![i]}))})
    :route.fulfill({status:503,json:{detail:'Symbol discovery is unavailable'}}));
  await page.route('**/research/api/market/candles?*',route=>{
    const symbol=new URL(route.request().url()).searchParams.get('symbol')!;
    return route.fulfill({json:{source:'MT5',synthetic:false,price_basis:'BID',feed_id:'matrix-price-regression',candles:feeds[symbol]??[]}});
  });
  await page.goto('/');
  await page.locator('.sidebar').getByRole('button',{name:'Market Terminal',exact:true}).click();
  await page.getByRole('tab',{name:'Evidence & SMT Matrix',exact:true}).click();
  await expect(button(page,'Commit to Trade Plan')).toBeEnabled();
  const cards=page.locator('.obsidian-tri-grid .obsidian-mini-chart-card');
  const quotes=Object.fromEntries(await Promise.all([eur,gbp,jpy].map(async symbol=>[
    symbol,(await cards.filter({has:page.getByText(symbol,{exact:true})}).locator('.obsidian-panel-head .mono').innerText()).split(' ')[0],
  ])));
  const referenceCard=page.locator('.obsidian-mini-chart-card').filter({hasText:'Reference Close'});
  await expect(referenceCard).toBeVisible();
  const reference=await referenceCard.locator('strong').innerText();

  const paired=action==='Commit to Trade Plan';
  const price=paired?matched:latest;
  const closeText=paired?matchedText:latestText;
  const entryText=Number(closeText)===price?closeText:String(price);
  const cutoff=paired||variant.aligned?'2026-07-06T09:10:00.000Z':'2026-07-06T09:15:00.000Z';
  const primaryEvidence=evidencePrice(price,variant.digits?.[0]);
  const peerEvidence=evidencePrice(peer,variant.digits?.[1]);
  const closeLine=paired?`Matched closes at ${cutoff}: ${eur} ${primaryEvidence}, ${gbp} ${peerEvidence}.`
    :`Primary close at ${cutoff}: ${eur} ${primaryEvidence}.`;
  await button(page,action).click();
  const planner=page.getByRole('dialog',{name:'Trade plan builder'});
  await expect(planner).toBeVisible();
  const entry=await planner.getByLabel('Entry',{exact:true}).inputValue();
  const evidence=await planner.getByPlaceholder('Enter evidence with observed levels, times, or rules').inputValue();
  const draft=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.planner.draft.v1')??'{}'));
  if(variant.aligned)await planner.screenshot({path:info.outputPath('planner-draft.png')});

  for(const label of ['observation','hypothesis','setup','trigger','invalidation']){
    await planner.getByPlaceholder(`Enter ${label} with observed levels, times, or rules`).fill(`Fixture ${label} for the observed price.`);
  }
  await planner.getByLabel('Management plan').fill('Review the fixture position at next close.');
  await planner.getByLabel('Stop',{exact:true}).fill('1.12200');
  await planner.getByLabel('Target',{exact:true}).fill('1.12650');
  const saving=page.waitForResponse(response=>response.url().endsWith('/api/trades')&&response.request().method()==='POST');
  await button(page,'Save plan').click();
  const response=await saving;
  expect(response.status(),await response.text()).toBe(201);
  const posted=response.request().postDataJSON();
  const {id,plan:saved}=await response.json();
  const lookup=await request.get(`/research/api/trades/${id}`);
  expect(lookup.ok(),await lookup.text()).toBe(true);
  const {id:restoredId,plan:restored}=await lookup.json();
  expect(restoredId).toBe(id);

  const stages=Object.fromEntries(Object.entries({draft,posted,saved,restored}).map(([stage,value])=>[
    stage,{entry:value.entry,evidence:value.evidence,cutoff:value.knowledge_cutoff_utc},
  ]));
  const receipt={fixture:variant.name,action,quotes,reference,entry,evidence,id,postStatus:response.status(),getStatus:lookup.status(),stages};
  await info.attach('price-precision',{body:JSON.stringify(receipt,null,2),contentType:'application/json'});
  console.log(JSON.stringify(receipt));

  expect.soft(quotes,'mini chart closes').toEqual({[eur]:latestText,[gbp]:peerText,[jpy]:yenText});
  expect.soft(reference,'matched reference close').toBe(matchedText);
  expect.soft(entry,'visible Entry field').toBe(entryText);
  expect.soft(evidence,'visible evidence field').toContain(closeLine);
  expect.soft(draft.entry,'draft Entry').toBe(entryText);
  for(const [stage,data] of Object.entries(stages)){
    expect.soft(Number(data.entry),`${stage} numeric Entry`).toBe(price);
    expect.soft(data.evidence,`${stage} evidence`).toContain(closeLine);
    expect.soft(data.cutoff,`${stage} knowledge cutoff`).toBe(cutoff);
  }
});
