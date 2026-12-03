import {expect,test,type Page} from '@playwright/test';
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
  await page.route('**/api/market/mt5/symbols',route=>route.fulfill({json:names.map(name=>({name,digits:5}))}));
  await page.route('**/research/api/market/candles?*',route=>{
    const params=new URL(route.request().url()).searchParams;
    return route.fulfill({json:{source:'MT5',synthetic:false,price_basis:'BID',feed_id:'matrix-regression',
      candles:fixture(params.get('symbol')!,params.get('timeframe')!)}});
  });
  await page.goto('/');
  await page.locator('.sidebar').getByRole('button',{name:'Market Terminal',exact:true}).click();
  await page.getByRole('tab',{name:'Evidence & SMT Matrix',exact:true}).click();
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
  const draft=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.planner.draft.v1')??'{}'));
  expect(await evidence(page).inputValue()).toEqual(draft.evidence);

  for(const label of ['observation','hypothesis','setup','trigger','invalidation']){
    await planner(page).getByPlaceholder(`Enter ${label} with observed levels, times, or rules`).fill(`Fixture ${label} for the observed price.`);
  }
  await planner(page).getByLabel('Management plan').fill('Review the fixture position at next close.');
  await planner(page).getByLabel('Stop',{exact:true}).fill('1.10000');
  await planner(page).getByLabel('Target',{exact:true}).fill('1.10600');
  const saved=page.waitForResponse(response=>response.url().endsWith('/api/trades')&&response.request().method()==='POST');
  await button(page,'Save plan').click();
  const response=await saved;
  expect(response.status(),await response.text()).toBe(201);
  const {id,plan}=await response.json();
  const lookup=await request.get(`/research/api/trades/${id}`);
  expect(lookup.ok(),await lookup.text()).toBeTruthy();
  const restored=(await lookup.json()).plan;
  const posted=response.request().postDataJSON();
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
