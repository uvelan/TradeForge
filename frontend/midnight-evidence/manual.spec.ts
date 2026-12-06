import {expect,test,type Page} from '@playwright/test';
import {mkdirSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import type {IChartApi,ISeriesApi} from 'lightweight-charts';
import type {Drawing} from '../src/Drawings';

const samples=[
  {id:'4f242f7001569256d0fa',session:'AUDUSD/2026-09-22/baseline',at:1790067240,end:1790067660,
    levels:[71080,71050,71160],mechanical:[71124,70923,71526],filled:false},
  {id:'4697798064b568e4d124',session:'GBPUSD/2026-06-03/baseline',at:1780472340,end:1780477260,
    levels:[134540,134475,134580],mechanical:[134532,134364,134868],filled:true}
];
type Probe={series:ISeriesApi<'Candlestick'>;chart:IChartApi;layer?:{items:Drawing[]}};
const phase=process.env.MIDNIGHT_BROWSER_PHASE??'both';
const original=process.env.MIDNIGHT_BROWSER_MODE==='before';
const out=process.env.MIDNIGHT_BROWSER_EVIDENCE;
const value=(n:number)=>(n/1e5).toFixed(5);
async function attach(page:Page){
  await page.addInitScript(()=>{
    // Observe real chart objects through the existing test Vite hook.
    const w=window as unknown as {midnightPlot?:Probe;workspaceProbe?:unknown};
    w.workspaceProbe={chart:(create:(root:HTMLElement,options:unknown)=>IChartApi)=>(root:HTMLElement,options:unknown)=>{
      const chart=create(root,options);
      if(!root.closest('.midnight-plot'))return chart;
      const add=chart.addSeries.bind(chart);
      chart.addSeries=((...args:Parameters<typeof add>)=>{
        const series=add(...args) as ISeriesApi<'Candlestick'>;
        if(series.seriesType()==='Candlestick'){
          const p:Probe={series,chart};w.midnightPlot=p;
          const attach=series.attachPrimitive.bind(series);
          series.attachPrimitive=(primitive)=>{
            if('items' in primitive && 'showPreview' in primitive)p.layer=primitive as unknown as Probe['layer'];
            attach(primitive);
          };
        }
        return series;
      }) as typeof add;
      return chart;
    }};
  });
}
async function overlay(page:Page){
  return page.evaluate(()=>{
    const p=(window as unknown as {midnightPlot:Probe}).midnightPlot;
    return {levels:p.series.priceLines().map(l=>l.options()).filter(l=>/entry|stop|target/i.test(l.title))
      .map(l=>({label:l.title,price:Math.round(l.price*1e5)})),
      lastCandle:Number(p.series.data().at(-1)?.time),
      markers:p.layer!.items.filter(d=>d.id==='fill'||d.id==='exit'||d.id==='retest').map(d=>({label:d.label,anchors:d.anchors}))};
  });
}
for(const sample of samples)test('journal restores the drawn '+sample.session+' execution on both timeframes',async({page,request})=>{
  test.setTimeout(120000);
  await page.setViewportSize({width:1480,height:1000});
  await attach(page);
  const {id,session,at,end,levels,mechanical,filled}=sample;
  const link='/?midnight='+session+'&case='+id+'&at='+at;
  const evidence=page.getByRole('complementary',{name:'Decision evidence'});
  const ready=async(cutoff:number)=>{await expect(page.locator('.midnight-replay[data-ready=true]')).toHaveAttribute('data-cutoff',String(cutoff),{timeout:20000});};
  const get=async(t:number)=>{
    const res=await request.get('/research/api/midnight/'+session+'?at='+t);expect(res.ok()).toBeTruthy();
    return (await res.json()).cases.find((c:{id:string})=>c.id===id);
  };
  if(phase!=='review'){
    await page.goto(link);
    await ready(at);
    await evidence.getByRole('button',{name:'Draw manual levels'}).click();
    const chart=page.locator('.midnight-plot .chart-input');
    await chart.scrollIntoViewIfNeeded();
    await page.evaluate(([lo,hi])=>{
      const {series}=(window as unknown as {midnightPlot:Probe}).midnightPlot;
      series.priceScale().setVisibleRange({from:(lo-20)/1e5,to:(hi+20)/1e5});
    },[Math.min(...levels),Math.max(...levels)]);
    for(const [i,n] of levels.entries()){
      await expect(evidence.getByText('Pick '+['entry','stop','target'][i]+' on the chart.')).toBeVisible();
      const offset=await page.evaluate(n=>{
        const {series,chart}=(window as unknown as {midnightPlot:Probe}).midnightPlot;
        return {x:Math.round(chart.timeScale().width()/2),y:Math.round(series.priceToCoordinate(n/1e5)!)};
      },n);
      await chart.click({position:offset});
    }
    await evidence.getByRole('button',{name:'Place paper limit'}).click();
    await expect(evidence.getByText(/Journal CHART-\d+ · paper/)).toBeVisible();
    const c=await get(at);
    expect([c.operator.plan.entry,c.operator.plan.stop,c.operator.plan.target]).toEqual(levels);
    expect(c.operator.replay).toBe(link);
    await page.getByRole('button',{name:'Learning Journal',exact:true}).first().click();
    await page.reload();
    if(phase==='save')return;
  }
  await page.goto('/');
  await page.getByRole('button',{name:'Learning Journal',exact:true}).first().click();
  await page.locator('a[href="'+link+'"]').click();
  await ready(at);
  await expect(page.getByLabel('Visible setup')).toHaveValue(id);
  const snapshots:unknown[]=[];
  async function snapshot(name:string,prices:number[],source:string,expected:{state:string;price?:number;at:number}[],tf:string){
    await expect.poll(async()=>(await overlay(page)).levels.map(l=>l.price)).toEqual(prices);
    const paint=await overlay(page);
    if(!original){
      expect(paint.levels.map(l=>l.label)).toEqual(['entry','stop','target'].map(k=>source+' '+k));
      const executed=expected.filter(e=>e.state==='filled'||e.state==='closed');
      expect(paint.markers).toEqual(executed.map(e=>({label:source+(e.state==='filled'?' fill':' exit'),
        anchors:[{time:Math.min(Math.floor(e.at/(Number(tf)*60))*Number(tf)*60,paint.lastCandle),price:value(e.price!)}]})));
    }else{
      expect(paint.markers.length).toBe(expected.filter(e=>e.state==='filled').length);
    }
    snapshots.push({name,paint,status:await evidence.innerText()});
    if(out && (name==='decision'||name==='M3-final'||name==='M3-comparison')){
      mkdirSync(out,{recursive:true});
      await page.locator('.midnight-grid').screenshot({path:join(out,id+'-'+name+'.png')});
    }
  }
  const start=await get(at);
  expect(start.operator.at).toBe(at);
  expect(start.operator_events).toEqual([]);
  await snapshot('decision',original?mechanical:levels,'Operator',[], '3');
  await page.getByRole('button',{name:'Previous candle'}).click();
  await ready(at-180);
  expect((await overlay(page)).levels).toEqual([]);
  expect((await overlay(page)).markers).toEqual([]);
  await page.getByRole('button',{name:'Next candle'}).click();await ready(at);
  const final=await get(end);
  const m=final.events.find((e:{state:string})=>e.state==='filled');
  expect(m).toBeTruthy();
  const op=final.operator_events.find((e:{state:string})=>e.state==='filled');
  if(filled){expect(op.price).toBe(levels[0]);expect(op.price).not.toBe(m.price);expect(final.operator_events.at(-1).state).toBe('closed');}
  else{expect(op).toBeUndefined();expect(final.operator_events.at(-1).state).toBe('unfilled');}
  if(!original && filled){
    const afterFill=Math.ceil(op.ms/1000);
    await page.goto(link.replace('at='+at,'at='+afterFill));await ready(afterFill);
    const live=await get(afterFill);
    await snapshot('M3-visible-fill',levels,'Operator',live.operator_events,'3');
    await expect(evidence.getByLabel('Operator events')).toContainText('marker on preceding candle');
    expect((await overlay(page)).markers[0].anchors[0].time).toBe(at-180);
  }
  // Use the normal replay transport to advance to the last available quote.
  await page.getByLabel('Replay cutoff').focus();await page.keyboard.press('End');await ready(end);
  for(const tf of ['3','15']){
    await page.getByLabel('Replay timeframe').selectOption(tf);await ready(end);
    if(!original)await page.getByLabel('Execution view').selectOption('operator');
    await snapshot('M'+tf+'-final',original?mechanical:levels,'Operator',original?final.events:final.operator_events,tf);
    if(!original){
      await expect(evidence.getByLabel('Operator events')).toContainText(final.operator_events.at(-1).state);
      await expect(evidence.getByLabel('Displayed execution plan')).toContainText(final.operator.plan.planned_R.toFixed(3)+'R');
      await page.getByLabel('Execution view').selectOption('mechanical');
      await snapshot('M'+tf+'-comparison',mechanical,'Mechanical',final.events,tf);
      const exit=final.events.at(-1);
      if(exit.reason==='TIME_EXIT'){
        expect((await overlay(page)).markers.at(-1)?.anchors[0].time).toBe(end-60-Number(tf)*60);
        await expect(evidence.getByLabel('Mechanical events')).toContainText('marker on preceding candle');
      }
    }
  }
  if(out)writeFileSync(join(out,id+'.json'),JSON.stringify({session,id,at,end,pinnedDecision:start,final,snapshots},null,2)+'\n');
});
