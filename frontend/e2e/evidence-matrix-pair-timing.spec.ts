import {expect,test,type APIRequestContext,type Page} from '@playwright/test';
import type {Candle} from '../src/types';
import {eur,gbp,gbpCoverage,jpy} from './fixtures/evidenceMatrixCandles';

const utc=(stamp:string)=>Date.parse(stamp)/1000;
const iso=(stamp:string)=>new Date(stamp).toISOString();
const names=['EURUSD.r','GBPUSD.r','USDJPY.r'];
const button=(page:Page,name:string)=>page.getByRole('button',{name,exact:true});
const planner=(page:Page)=>page.getByRole('dialog',{name:'Trade plan builder'});
const evidence=(page:Page)=>planner(page).getByPlaceholder('Enter evidence with observed levels, times, or rules');

function bar(time:number,close:number,available_at?:number):Candle{
  return {time,open:close*.999,high:close*1.002,low:close*.998,close,available_at};
}

async function openMatrix(page:Page, fixture:(symbol:string, frame:string)=>Candle[]){
  await page.route('**/api/market/mt5/symbols',route=>route.fulfill({json:names.map(name=>({name,digits:name===names[2]?3:5}))}));
  await page.route('**/research/api/market/candles?*',route=>{
    const params=new URL(route.request().url()).searchParams;
    return route.fulfill({json:{source:'MT5',synthetic:false,price_basis:'BID',feed_id:'matrix-regression',
      candles:fixture(params.get('symbol')!,params.get('timeframe')!)}});
  });
  await page.goto('/');
  await page.locator('.sidebar').getByRole('button',{name:'Market Terminal',exact:true}).click();
  await page.getByRole('tab',{name:'Evidence & SMT Matrix',exact:true}).click();
}

async function saveAndReadPlan(page:Page,request:APIRequestContext,target='1.10600'){
  const draft=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.planner.draft.v1')??'{}'));
  expect(await evidence(page).inputValue()).toEqual(draft.evidence);
  await expect(planner(page).getByLabel('Entry',{exact:true})).toHaveValue(draft.entry);
  await expect(planner(page).getByPlaceholder('Enter context with observed levels, times, or rules')).toHaveValue(draft.context);

  for(const label of ['observation','hypothesis','setup','trigger','invalidation']){
    await planner(page).getByPlaceholder(`Enter ${label} with observed levels, times, or rules`).fill(`Fixture ${label} for the observed price.`);
  }
  await planner(page).getByLabel('Management plan').fill('Review the fixture position at next close.');
  await planner(page).getByLabel('Stop',{exact:true}).fill('1.10000');
  await planner(page).getByLabel('Target',{exact:true}).fill(target);
  const saved=page.waitForResponse(response=>response.url().endsWith('/api/trades')&&response.request().method()==='POST');
  await button(page,'Save plan').click();
  const response=await saved;
  expect(response.status(),await response.text()).toBe(201);
  const {id,plan}=await response.json();
  const lookup=await request.get(`/research/api/trades/${id}`);
  expect(lookup.ok(),await lookup.text()).toBeTruthy();
  const {id:restoredId,plan:restored}=await lookup.json();
  expect(restoredId).toBe(id);
  const posted=response.request().postDataJSON();
  return {draft,posted,plan,restored};
}

function pairStats(primary:Candle[],peer:Candle[]){
  const a=primary.filter(({time})=>peer.some(bar=>bar.time===time));
  const b=peer.filter(({time})=>a.some(bar=>bar.time===time));
  const changes=(bars:Candle[])=>bars.slice(1).map(({close},i)=>Math.log(close)-Math.log(bars[i].close));
  const sums=(values:number[])=>values.reduce((sum,value)=>sum+value,0);
  const x=changes(a),y=changes(b),n=x.length;
  const squares=(values:number[])=>n*sums(values.map(value=>value**2))-sums(values)**2;
  const correlation=n<5?null:(n*sums(x.map((value,i)=>value*y[i]))-sums(x)*sums(y))/Math.sqrt(squares(x)*squares(y));
  const delta=(bars:Candle[])=>bars.length?(100*(bars.at(-1)!.close-bars[0].open)/bars[0].open):null;
  return {count:a.length,correlation,primaryDelta:delta(a),peerDelta:delta(b)};
}

test('each correlated row uses only its exact EUR and peer timestamps',async({page})=>{
  const sparse=(bars:Candle[])=>[bars[1],bars[3],bars[5]];
  const interiorGap=(bars:Candle[],index:number)=>bars.slice(1).map((value,i)=>i===index?{...value,time:value.time+60}:value);
  let gbpBars=gbp,jpyBars=jpy;
  await openMatrix(page,symbol=>symbol===names[0]?eur:symbol===names[1]?gbpBars:jpyBars);
  const rows=page.getByRole('table',{name:'Correlated pair matrix'});
  const result=(peer:string)=>rows.getByRole('row').filter({hasText:peer}).getByRole('cell').allTextContents();
  const refresh=async()=>{
    await button(page,'Refresh SMT matrix').click();
    await expect(rows.getByRole('row')).toHaveCount(3);
  };
  const percent=(value:number|null)=>value===null?'—':`${value>0?'+':''}${value.toFixed(2)}%`;
  const expected=(peer:string,stats:ReturnType<typeof pairStats>)=>[
    names[0],peer,stats.correlation?.toFixed(2)??'—',percent(stats.primaryDelta),percent(stats.peerDelta),
  ];
  async function check(label:string,peer:string,bars:Candle[]){
    const stats=pairStats(eur,bars),actual=await result(peer);
    console.log(JSON.stringify({label,peer,stats,actual}));
    expect.soft(actual,label).toEqual(expected(peer,stats));
  }
  await expect(rows.getByRole('row')).toHaveCount(3);
  console.log(JSON.stringify({raw:{eur,gbp,jpy}}));
  expect(pairStats(eur,jpy).correlation).toBeCloseTo(.9447465951,9);
  for(const bars of gbpCoverage){
    const label=`GBP ${bars.length}`;
    gbpBars=bars;
    await refresh();
    await check(label,names[1],gbpBars);
    await check(label,names[2],jpyBars);
  }
  gbpBars=interiorGap(gbp,2);
  let pairedEvidence:string|undefined;
  for(const [label,bars] of [['JPY 8',jpy],['JPY 6',interiorGap(jpy,4)],['JPY 3',sparse(jpy)],['JPY 0',[]]] as const){
    jpyBars=[...bars];
    await refresh();
    await check(label,names[1],gbpBars);
    await check(label,names[2],jpyBars);
    if(pairedEvidence)page.once('dialog',dialog=>dialog.accept());
    await button(page,'Commit to Trade Plan').click();
    const copy=await evidence(page).inputValue();
    console.log(JSON.stringify({label,pairedEvidence:copy}));
    expect(copy).toContain(`Return correlation ${pairStats(eur,gbpBars).correlation?.toFixed(2)}`);
    pairedEvidence??=copy;
    expect(copy).toBe(pairedEvidence);
    await button(page,'Close Trade plan').click();
  }
});

for(const {frame,action,known,later=false} of [
  {frame:'H1',action:'Record Decision',known:true},
  {frame:'H1',action:'Record Decision',known:true,later:true},
  {frame:'H1',action:'Commit to Trade Plan',known:true,later:true},
  {frame:'H1',action:'Record Decision',known:false},
  {frame:'H1',action:'Commit to Trade Plan',known:false},
  {frame:'M5',action:'Record Decision',known:false},
  {frame:'M5',action:'Commit to Trade Plan',known:false},
])test(`${action} saves the ${frame} close and ${known?'known':'unknown'} availability${later?' with a newer primary bar':''}`,async({page,request})=>{
  const paired=action==='Commit to Trade Plan';
  const m5=frame==='M5';
  const start=utc(m5?'2026-07-06T23:50:00Z':'2026-07-06T09:00:00Z');
  const step=m5?300:3600;
  const newer=later&&!paired;
  const openTime=iso(m5?'2026-07-06T23:55:00Z':newer?'2026-07-06T11:00:00Z':'2026-07-06T10:00:00Z');
  const closeTime=iso(m5?'2026-07-07T00:00:00Z':newer?'2026-07-06T12:00:00Z':'2026-07-06T11:00:00Z');
  const knownPair=utc('2026-07-06T11:02:00Z');
  const closingAvailability=known&&(!later||paired);
  const cutoff=closingAvailability?iso('2026-07-06T11:02:00Z'):closeTime;
  const eurAvailability=known?(paired?knownPair-60:knownPair):undefined;
  const eur=[bar(start,1.1),bar(start+step,1.102,eurAvailability),...(later?[bar(start+2*step,1.103)]:[])];
  const gbp=[bar(start,1.31),bar(start+step,1.312,known?knownPair:undefined)];
  await openMatrix(page,symbol=>symbol===names[0]?eur:symbol===names[1]?gbp:[]);
  await button(page,frame).click();
  await expect(button(page,'Commit to Trade Plan')).toBeEnabled();
  await button(page,action).click();
  const {draft,posted,plan,restored}=await saveAndReadPlan(page,request);
  const closePrices=`${names[0]} ${newer?'1.10300':'1.10200'}${paired?`, ${names[1]} 1.31200`:''}`;
  for(const [stage,data] of Object.entries({draft,posted,plan,restored})){
    const {timeframe,entry,context,evidence,knowledge_cutoff_utc}=data;
    console.log(JSON.stringify({frame,action,known,later,stage,timeframe,entry,context,evidence,knowledge_cutoff_utc}));
    expect.soft({timeframe,entry:Number(entry),knowledge_cutoff_utc},stage).toEqual({
      timeframe:frame,entry:newer?1.103:1.102,knowledge_cutoff_utc:cutoff,
    });
    expect.soft(evidence,stage).toContain(`${paired?'Matched closes':'Primary close'} at ${closeTime}: ${closePrices}.`);
    expect.soft(evidence,stage).toContain(`Closing bar opened at ${openTime}.`);
    expect.soft(context,stage).toContain(`to ${closeTime}`);
    expect.soft(evidence,stage).toContain(`Knowledge cutoff ${cutoff}`);
    for(const [i,symbol] of (paired?names.slice(0,2):names.slice(0,1)).entries()){
      expect.soft(evidence,stage).toContain(closingAvailability
        ?`${symbol} recorded close availability ${new Date((i===0?eurAvailability!:knownPair)*1000).toISOString()}.`
        :`${symbol} close availability unknown.`);
    }
  }
});

test('M15 mini charts keep each symbol independent while planner actions use their own closes',async({page,request})=>{
  let gbpBars=gbp,jpyBars=jpy;
  await openMatrix(page,symbol=>symbol===names[0]?eur:symbol===names[1]?gbpBars:jpyBars);
  const grid=page.locator('.obsidian-tri-grid');
  await button(page,'M15').click();
  await expect(grid).toBeVisible();
  const round=(number:number)=>Number(number.toFixed(4));
  async function checkCard(label:string,symbol:string,bars:Candle[],digits:number){
    const card=grid.locator('.obsidian-mini-chart-card').filter({has:page.getByText(symbol,{exact:true})});
    const snapshot=await card.evaluate(node=>{
      const attrs=(element:Element,names:string[])=>names.map(name=>Number(Number(element.getAttribute(name)).toFixed(4)));
      return {
        quote:node.querySelector('.obsidian-panel-head .mono')?.textContent,
        open:node.querySelector('time')?.getAttribute('datetime')??null,
        geometry:[...node.querySelectorAll('svg g')].map(group=>[
          ...attrs(group.querySelector('line')!,['x1','x2','y1','y2']),
          ...attrs(group.querySelector('rect')!,['x','y','width','height']),
        ]),
      };
    });
    console.log(JSON.stringify({label,symbol,...snapshot}));
    const last=bars.at(-1);
    const move=last?(last.close/bars[0].open-1)*100:0;
    const quote=last?`${last.close.toFixed(digits)} ${move>0?'+':''}${move.toFixed(2)}%`:'— —';
    expect.soft(snapshot.quote,label+' '+symbol+' close and move').toBe(quote);
    expect.soft(snapshot.open,label+' '+symbol+' latest open').toBe(last?new Date(last.time*1000).toISOString():null);
    if(last){
      const utcTime=new Date(last.time*1000).toISOString().slice(11,16);
      expect.soft(await card.locator('time').isVisible(),label+' '+symbol+' timestamp visibility').toBe(true);
      expect.soft(await card.locator('time').allTextContents(),label+' '+symbol+' visible UTC timestamp')
        .toEqual([expect.stringContaining(utcTime+' UTC')]);
    }
    const min=Math.min(...bars.map(bar=>bar.low)),max=Math.max(...bars.map(bar=>bar.high));
    const y=(price:number)=>10+110*(max-price)/(max-min);
    const geometry=bars.map((bar,i)=>{
      const x=240*(i+.5)/bars.length;
      const open=y(bar.open),close=y(bar.close);
      return [x,x,y(bar.high),y(bar.low),x-3,Math.min(open,close),6,Math.max(2,Math.abs(open-close))].map(round);
    });
    expect.soft(snapshot.geometry,label+' '+symbol+' drawn wicks and bodies').toEqual(geometry);
  }
  const sparseJpy=[jpy[1],jpy[3],jpy[5]];
  for(const [label,b,c] of [
    ['GBP 8',gbp,jpy],['GBP 3',gbpCoverage[1],jpy],['GBP 0',[],jpy],
    ['JPY 3',gbp,sparseJpy],['JPY 0',gbp,[]],['GBP lag',gbp.slice(0,-1),jpy],
  ] as const){
    gbpBars=b;
    jpyBars=c;
    await button(page,'Refresh SMT matrix').click();
    await expect(grid).toBeVisible();
    await checkCard(label,names[0],eur,5);
    await checkCard(label,names[1],gbpBars,5);
    await checkCard(label,names[2],jpyBars,3);
  }

  const latestPrimary=eur.at(-1)!.close;
  const matchedPrimary=eur.at(-2)!.close;
  const matchedPeer=gbp.at(-2)!.close;
  for(const {action,entry,copy} of [
    {action:'Record Decision',entry:String(latestPrimary),copy:`Primary close at 2026-07-06T10:00:00.000Z: EURUSD.r ${latestPrimary}.`},
    {action:'Commit to Trade Plan',entry:String(matchedPrimary),copy:`Matched closes at 2026-07-06T09:45:00.000Z: EURUSD.r ${matchedPrimary}, GBPUSD.r ${matchedPeer}.`},
  ]){
    await button(page,action).click();
    await expect(planner(page).getByLabel('Entry',{exact:true})).toHaveValue(entry);
    const {draft,posted,plan,restored}=await saveAndReadPlan(page,request,'1.20000');
    for(const [stage,data] of Object.entries({draft,posted,plan,restored})){
      console.log(JSON.stringify({action,stage,entry:data.entry,evidence:data.evidence}));
      expect.soft(Number(data.entry),stage).toBe(Number(entry));
      expect.soft(data.timeframe,stage).toBe('M15');
      expect.soft(data.evidence,stage).toContain(copy);
    }
    await button(page,'Close Trade plan').click();
  }
});

const h1Open=utc('2026-07-06T10:00:00Z');
const h1Close=h1Open+3600;
const h1Late=h1Close+120;
const availabilityCases=[
  {label:'absent',last:{},cutoff:h1Close},
  {label:'modeled nominal close',last:{available_at:h1Close,availability_basis:'MODELED_NOMINAL_CLOSE'},cutoff:h1Close},
  {label:'10:30 before close',last:{available_at:h1Open+1800},cutoff:h1Close},
  {label:'11:00 on close',last:{available_at:h1Close},cutoff:h1Close,known:h1Close},
  {label:'11:02 after close',last:{available_at:h1Late},cutoff:h1Late,known:h1Late},
  {label:'earlier bar delayed past latest nominal close',last:{available_at:h1Open+1800},earlier:h1Close+300,cutoff:h1Close+300},
] as const;
const actions=['Record Decision','Commit to Trade Plan'] as const;
const timingCases=availabilityCases.flatMap(variant=>actions.map(action=>({
  label:variant.label,action,last:variant.last,peer:variant.last,cutoff:variant.cutoff,
  known:'known' in variant?variant.known:undefined,peerKnown:'known' in variant?variant.known:undefined,
  earlier:'earlier' in variant?variant.earlier:undefined,
})));
timingCases.push({
  label:'mixed 10:30 primary and 11:02 peer',action:'Commit to Trade Plan',last:{available_at:h1Open+1800},
  peer:{available_at:h1Late},cutoff:h1Late,known:undefined,peerKnown:h1Late,earlier:undefined,
});
timingCases.push(...actions.map(action=>({
  label:'earlier bar valid at 10:30 before latest close',action,last:{available_at:h1Open+1800},
  peer:{available_at:h1Open+1800},cutoff:h1Close,known:undefined,peerKnown:undefined,earlier:h1Open+1800,
})));

for(const variant of timingCases)test(`H1 availability: ${variant.action} · ${variant.label}`,async({page,request})=>{
  const paired=variant.action==='Commit to Trade Plan';
  const fixture=(price:number,last:Partial<Candle>)=>[
    bar(h1Open-3600,price,variant.earlier),
    {...bar(h1Open,price+.002),...last},
  ];
  await openMatrix(page,symbol=>symbol===names[0]?fixture(1.1,variant.last):symbol===names[1]?fixture(1.31,variant.peer):[]);
  await button(page,'H1').click();
  await expect(button(page,'Commit to Trade Plan')).toBeEnabled();
  await button(page,variant.action).click();
  const {draft,posted,plan,restored}=await saveAndReadPlan(page,request);
  const close=new Date(h1Close*1000).toISOString();
  const cutoff=new Date(variant.cutoff*1000).toISOString();
  const availabilityCopy=(symbol:string,available:number|undefined)=>available
    ?`${symbol} recorded close availability ${new Date(available*1000).toISOString()}.`
    :`${symbol} close availability unknown.`;
  for(const [stage,data] of Object.entries({draft,posted,plan,restored})){
    const {timeframe,entry,context,evidence,knowledge_cutoff_utc}=data;
    console.log(JSON.stringify({action:variant.action,label:variant.label,stage,timeframe,entry,context,evidence,knowledge_cutoff_utc}));
    expect.soft({timeframe,entry:Number(entry),knowledge_cutoff_utc},stage).toEqual({
      timeframe:'H1',entry:1.102,knowledge_cutoff_utc:cutoff,
    });
    expect.soft(context,stage).toContain(`to ${close}`);
    expect.soft(evidence,stage).toContain(paired
      ?`Matched closes at ${close}: EURUSD.r 1.10200, GBPUSD.r 1.31200.`
      :`Primary close at ${close}: EURUSD.r 1.10200.`);
    expect.soft(evidence,stage).toContain('Closing bar opened at 2026-07-06T10:00:00.000Z.');
    expect.soft(evidence,stage).toContain(`Knowledge cutoff ${cutoff}.`);
    const reported=[
      {symbol:names[0],bar:variant.last,known:variant.known},
      ...(paired?[{symbol:names[1],bar:variant.peer,known:variant.peerKnown}]:[]),
    ];
    for(const {symbol,bar,known} of reported){
      expect.soft(evidence,stage).toContain(availabilityCopy(symbol,known));
      if(!known&&'available_at' in bar){
        expect.soft(evidence,stage).not.toContain(availabilityCopy(symbol,bar.available_at));
      }
    }
  }
});
