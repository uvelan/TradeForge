import {stageIndicator,addIndicator,openIndicatorLibrary} from './indicator-picker';
import {expect, test, type Page} from "@playwright/test";

const primary = ".primary-chart .chart-input";

async function terminal(page: Page) {
  await page.setViewportSize({width:1536,height:900});
  await page.goto("/");
  await page.getByRole("button",{name:"Market Terminal",exact:true}).click();
  await page.getByRole("combobox",{name:"Market data source"}).selectOption("DEMO");
  await expect(page.locator(primary)).toBeVisible();
}

async function enable(page: Page, query: string, id: string) {
  await stageIndicator(page, id, query);
  await page.getByRole("button",{name:"Enable indicator",exact:true}).click();
}

async function useHourlyDemo(page: Page) {
  const hourly = page.waitForResponse(response => {
    const url = new URL(response.url());
    return url.pathname.endsWith("/market/candles") && url.searchParams.get("timeframe") === "H1"
      && url.searchParams.get("source") === "DEMO" && response.ok();
  });
  await page.getByRole("button",{name:"H1",exact:true}).click();
  await hourly;
  await expect(page.locator(primary)).toBeVisible();
}

test("multiple canonical indicators persist, update panes and clean up on remount",async ({page},info)=>{
  const errors:string[]=[];
  page.on("pageerror", error=>errors.push(error.message));
  await terminal(page);
  await addIndicator(page,'ema');
  await enable(page,"relative strength","rsi");
  await enable(page,"average true range","atr");
  const atr=page.getByRole("group",{name:"Average True Range"});
  const updated=page.waitForResponse(res=>res.url().endsWith("/indicators/evaluate") &&
    res.request().postDataJSON().indicators.some((item:{id:string;period:number})=>item.id==="atr"&&item.period===9));
  await atr.getByLabel("Period").fill("9");
  const response=await updated;
  expect(response.status()).toBe(200);
  const body=await response.json();
  expect(body.results.map((result:{id:string})=>result.id)).toEqual(["ema","rsi","atr"]);
  expect(body.results[2].series.ATR.length).toBeGreaterThan(0);
  expect(body.results[2].unit).toBe("price");
  const panes=page.locator(primary+" tr");
  await expect(panes).toHaveCount(6); // Three panes, two separators and the shared time axis.
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("numerical-panes.png")});
  await page.reload();
  await expect((await openIndicatorLibrary(page)).getByRole('group',{name:'Exponential moving average',exact:true})).toBeVisible();
  await expect(page.getByRole("group",{name:"Average True Range"}).getByLabel("Period")).toHaveValue("9");
  await expect(panes).toHaveCount(6);
  for(let i=0;i<2;i++){
    await page.getByRole("button",{name:"Disable Average True Range"}).click();
    await expect(panes).toHaveCount(4);
    await enable(page,"average true range","atr");
    await expect(panes).toHaveCount(6);
  }
  const switched=page.waitForResponse(res=>res.url().endsWith("/indicators/evaluate")&&
    res.request().postDataJSON().timeframe==="M15"&&res.request().postDataJSON().symbol==="GBPUSD");
  await page.getByRole("button",{name:"M15",exact:true}).click();
  await page.locator(".market-watchlist").getByRole("button",{name:/GBPUSD/}).click();
  expect((await switched).ok()).toBe(true);
  await expect(panes).toHaveCount(6);
  expect(errors).toEqual([]);
});

test("replay submits only closed evidence within the visible cutoff",async ({page})=>{
  await terminal(page);
  await addIndicator(page,'ema');
  await page.getByLabel("Period",{exact:true}).fill("2");
  await page.getByRole("button",{name:"Bar replay",exact:true}).click();
  const replay=page.getByLabel("Historical replay");
  await replay.getByRole("button",{name:"Restart"}).click();
  const request=page.waitForResponse(res=>{
    if(!res.url().endsWith("/indicators/evaluate"))return false;
    const payload=res.request().postDataJSON();
    return payload.candles.length===2 && payload.indicators[0]?.period===2;
  });
  await replay.getByRole("button",{name:"Next candle"}).click();
  const responded=await request;
  const input=responded.request().postDataJSON();
  const result=await responded.json();
  expect(input.candles.every((bar:{time:number;available_at?:number})=>
    Math.max(bar.time+300,bar.available_at??0)<=input.cutoff)).toBe(true);
  expect(result.results[0].series.EMA).toHaveLength(1);
  expect(result.results[0].series.EMA[0].available_at).toBeLessThanOrEqual(input.cutoff);
});


test("a session overlay exposes provisional and completed backend values",async ({page},info)=>{
  await terminal(page);
  await useHourlyDemo(page);
  await page.getByText("Indicator library",{exact:true}).click();
  const evaluated=page.waitForResponse(res=>res.url().endsWith("/indicators/evaluate")&&
    res.request().postDataJSON().indicators[0]?.id==="session_new_york");
  await enable(page,"New York","session_new_york");
  const response=await evaluated;
  expect(response.ok()).toBe(true);
  const {results}=await response.json();
  expect(results[0].series.High.some((point:{status:string})=>point.status==="provisional")).toBe(true);
  expect(results[0].series.High.some((point:{status:string})=>point.status==="confirmed")).toBe(true);
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("session-overlay.png")});
});

test("previous week requests a bounded M5 reference beyond chart history",async ({page},info)=>{
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  const next=page.waitForResponse(res=>res.url().endsWith("/indicators/evaluate")&&
    res.request().postDataJSON().indicators[0]?.id==="previous_week");
  await enable(page,"previous utc week","previous_week");
  const response=await next;
  expect(response.ok()).toBe(true);
  const data=await response.json();
  expect(data.input.candles).toBeLessThan(2016);
  expect(data.results[0].coverage.retrieval.requested_candles).toBe(2016);
  expect(data.results[0].coverage.status).toBe("COMPLETE");
  await expect(page.getByText("Previous UTC week · Confirmed previous range",{exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath("continuous-week.png")});
});

test("the terminal distinguishes a complete forex week from missing open-market coverage",async ({page},info)=>{
  // Supply an independently constructed H1 feed fixture to the real evaluator.
  const start=Date.parse("2026-11-02T00:00:00Z")/1000, next=start+7*86400;
  const bars=Array.from({length:168},(_,i)=>i).filter(i=>i<118||i>=166).map(i=>({
    time:start+i*3600,open:10,close:10,high:i===166?14:12,low:i===117?8:9,
  }));
  let incomplete=false;
  await page.route("**/research/api/indicators/evaluate",route=>{
    const data=route.request().postDataJSON();
    return route.continue({postData:JSON.stringify({...data,source:"MT5_SAVED",timeframe:"H1",cutoff:next+3600,
      load_reference:false, candles:[...bars.filter((_,index)=>!incomplete||index!==10),
        {time:next,open:10,close:10,high:40,low:1}]})});
  });
  await terminal(page);
  await useHourlyDemo(page);
  await page.getByText("Indicator library",{exact:true}).click();
  await enable(page,"previous utc week","previous_week");
  const group=page.getByRole("group",{name:"Previous UTC week"});
  const market=group.getByRole("combobox",{name:"Market schedule",exact:true});
  const check=page.waitForResponse(res=>res.url().endsWith("/indicators/evaluate")&&
    res.request().postDataJSON().indicators[0]?.schedule?.kind==="forex_weekly");
  await market.selectOption("forex_weekly");
  const ready=(await (await check).json()).results[0];
  expect(ready.coverage).toMatchObject({status:"COMPLETE",expected_candles:120,observed_candles:120,
    candidate_high:14,candidate_low:8,available_at:next});
  expect(ready.series.High[0].value).toBe(14);
  await expect(page.getByText("Previous UTC week · Confirmed previous range",{exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath("forex-confirmed.png")});
  incomplete=true;
  await market.selectOption("continuous");
  await market.selectOption("forex_weekly");
  await expect(page.getByText(/Previous UTC week · Insufficient history: expected market-open candles are missing/)).toBeVisible();
  await page.screenshot({path:info.outputPath("forex-incomplete.png")});
});

test("structure replay with Order Blocks paints CHoCH at confirmation and removes it on rewind",async ({page},info)=>{
  await page.addInitScript(()=>{
    const painted=new WeakMap<HTMLCanvasElement,string[]>();
    const {fillText,clearRect,fillRect}=CanvasRenderingContext2D.prototype;
    CanvasRenderingContext2D.prototype.fillText=function(label,x,y,maxWidth){
      const labels=painted.get(this.canvas)??[];
      if(label==="CHoCH"||label==="BOS")labels.push(label);
      painted.set(this.canvas,labels);
      if(maxWidth===undefined)fillText.call(this,label,x,y);else fillText.call(this,label,x,y,maxWidth);
    };
    CanvasRenderingContext2D.prototype.clearRect=function(x,y,w,h){
      painted.delete(this.canvas);clearRect.call(this,x,y,w,h);
    };
    CanvasRenderingContext2D.prototype.fillRect=function(x,y,w,h){
      if(x===0&&y===0&&w>=this.canvas.clientWidth&&h>=this.canvas.clientHeight)painted.delete(this.canvas);
      fillRect.call(this,x,y,w,h);
    };
    Object.assign(window,{readStructure:(canvas:HTMLCanvasElement)=>painted.get(canvas)??[]});
  });
  const start=Date.parse("2026-11-02T00:00:00Z")/1000, step=300;
  const market={source:"DEMO",synthetic:true,price_basis:"SIMULATED",feed_id:"demo-v1",
    candles:[10,12,10,13,11,14,12,15,13,10,11].map((price,index)=>({
      time:start+index*step,available_at:start+(index+1)*step,
      open:price,high:price,low:price,close:price,
    }))};
  await page.route("**/research/api/replay/sessions",route=>route.fulfill({status:201,json:{
    id:"structure-fixture",market,checkpoint:{position:8,bookmarks:[]},views:{},
  }}));
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  await enable(page,"order blocks","order_blocks");
  const blocks=page.getByRole("group",{name:"Confirmed Order Blocks (OB)"});
  await blocks.getByLabel("Left bars").fill("1");
  await blocks.getByLabel("Right confirmation bars").fill("1");
  await blocks.getByRole("combobox",{name:"Pivot price",exact:true}).selectOption("close");
  await page.getByRole("button",{name:"Bar replay",exact:true}).click();
  const replay=page.getByLabel("Historical replay");
  await expect(replay.getByLabel("Replay timeline")).toHaveValue("8");
  const rendered=()=>page.locator(primary+" canvas").evaluateAll(canvases=>canvases.flatMap(canvas=>
    (window as unknown as {readStructure:(node:HTMLCanvasElement)=>string[]}).readStructure(canvas as HTMLCanvasElement)));
  await expect.poll(rendered).toContain("BOS");
  expect(await rendered()).not.toContain("CHoCH");
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("structure-before-choch.png")});
  await replay.getByRole("button",{name:"Next candle"}).click();
  await expect.poll(rendered).toContain("CHoCH");
  await expect(blocks.getByLabel("Order block evidence")).toContainText("Current order blocks 0 / 0");
  const standaloneLabels=(await rendered()).sort();
  await enable(page,"confirmed market structure","market_structure");
  const group=page.getByRole("group",{name:"Confirmed market structure"});
  await group.getByLabel("Left bars").fill("1");
  await group.getByLabel("Right confirmation bars").fill("1");
  await group.getByRole("combobox",{name:"Pivot price",exact:true}).selectOption("close");
  await expect(group.getByLabel("Recent structure events")).toContainText("CHOCH · confirmed · 2026-11-02 00:50 UTC");
  await expect.poll(async()=>(await rendered()).sort()).toEqual(standaloneLabels);
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("structure-after-choch.png")});
  await group.getByLabel("Show breaks",{exact:true}).uncheck();
  await expect.poll(rendered).not.toContain("CHoCH");
  await group.getByLabel("Show breaks",{exact:true}).check();
  await expect.poll(rendered).toContain("CHoCH");
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect.poll(rendered).toContain("BOS");
  expect(await rendered()).not.toContain("CHoCH");
  await page.reload();
  await page.getByText("Indicator library",{exact:true}).click();
  await expect(group.getByLabel("Right confirmation bars")).toHaveValue("1");
  await expect(group.getByRole("combobox",{name:"Pivot price",exact:true})).toHaveValue("close");
  await group.getByRole("button",{name:"Disable Confirmed market structure",exact:true}).click();
  await expect(group).toHaveCount(0);
  await blocks.getByRole("button",{name:"Disable Confirmed Order Blocks (OB)",exact:true}).click();
  await expect.poll(rendered).not.toContain("BOS");
});

test("a pending market structure result stays tied to the original chart scope",async ({page})=>{
  let release!:()=>void;
  const hold=new Promise<void>(resolve=>{release=resolve;});
  let entered!:()=>void;
  const started=new Promise<void>(resolve=>{entered=resolve;});
  await page.route("**/research/api/indicators/evaluate",async route=>{
    const payload=route.request().postDataJSON();
    if(payload.symbol==="EURUSD"&&payload.timeframe==="M5"){
      entered();
      await hold;
    }
    try{await route.continue();}catch{ /* The app aborts removed chart scopes. */ }
  });
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  await enable(page,"confirmed market structure","market_structure");
  await started;
  const current=page.waitForResponse(response=>response.url().endsWith("/indicators/evaluate")&&
    response.request().postDataJSON().timeframe==="H1"&&response.request().postDataJSON().symbol==="GBPUSD");
  await page.getByRole("button",{name:"H1",exact:true}).click();
  await page.locator(".market-watchlist").getByRole("button",{name:/GBPUSD/}).click();
  const result=await (await current).json();
  expect(result.results[0].provenance).toMatchObject({symbol:"GBPUSD",timeframe:"H1"});
  release();
  await expect(page.locator(".primary-chart .pane-label")).toContainText("GBPUSD · H1");
  const library=page.locator("details.indicator-library");
  if(await library.getAttribute("open")===null)await page.getByText("Indicator library",{exact:true}).click();
  await expect(page.getByRole("group",{name:"Confirmed market structure"}).getByRole("status")).toContainText("Structure");
});

test("older structure pages are bounded and leave the latest chart and state intact",async ({page},info)=>{
  const prices=[10,12,10,13,11,14,12,15,13,10,11];
  const start=Date.parse("2026-11-02T00:00:00Z")/1000;
  await page.route("**/research/api/indicators/evaluate",route=>{
    const data=route.request().postDataJSON();
    return route.continue({postData:JSON.stringify({...data,cutoff:start+250*300,
      candles:Array.from({length:250},(_,index)=>{
        const price=prices[index%prices.length];
        return {time:start+index*300,open:price,close:price,high:price,low:price};
      })})});
  });
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  await enable(page,"confirmed market structure","market_structure");
  const group=page.getByRole("group",{name:"Confirmed market structure"});
  await group.getByLabel("Left bars").fill("1");
  await group.getByLabel("Right confirmation bars").fill("1");
  await group.getByRole("combobox",{name:"Structure algorithm"}).selectOption("2");
  await expect(group.getByText(/Trading hours unknown · Source unverified/)).toBeVisible();
  const latest=group.getByLabel("Recent structure events");
  await expect(latest).toBeVisible();
  const current=await latest.innerText();
  const pageResponse=page.waitForResponse(response=>response.url().endsWith("/indicators/evaluate")&&
    response.request().postDataJSON().indicators[0]?.structure_delivery?.pivot_cursor);
  await group.getByRole("button",{name:/Older pivots/}).click();
  const first=(await (await pageResponse).json()).results[0];
  const evidence=group.getByLabel("Historical structure evidence");
  await expect(evidence.getByRole("listitem")).toHaveCount(40);
  const label=await evidence.locator("p").innerText();
  const nextResponse=page.waitForResponse(response=>response.url().endsWith("/indicators/evaluate")&&
    response.request().postDataJSON().indicators[0]?.structure_delivery?.pivot_cursor===
      first.event_page.pivots.next_cursor);
  await evidence.getByRole("button",{name:"Next older page"}).click();
  const second=(await (await nextResponse).json()).results[0];
  expect(second.event_page.snapshot).toBe(first.event_page.snapshot);
  expect(second.event_page.pivots.end).toBe(first.event_page.pivots.start);
  await expect(evidence.locator("p")).not.toHaveText(label);
  expect(await latest.innerText()).toBe(current);
  await evidence.scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("bounded-structure-evidence.png")});
  await evidence.getByRole("button",{name:"Close evidence"}).click();
  await expect(evidence).toHaveCount(0);
});

test("calendar structure confirms a real reopening BOS and removes it on replay rewind",async ({page},info)=>{
  const close=Date.parse("2026-11-06T22:00:00Z")/1000;
  const reopen=Date.parse("2026-11-08T22:00:00Z")/1000;
  const market={source:"DEMO",synthetic:true,price_basis:"SIMULATED",feed_id:"demo-v1",
    candles:[10,12,10,13,11,14,12,15].map((price,index)=>{
      const time=index<7?close+(index-7)*300:reopen;
      return {time,available_at:time+300,open:price,high:price,low:price,close:price};
    })};
  await page.route("**/research/api/replay/sessions",route=>route.fulfill({status:201,
    json:{id:"weekend-fixture",market,checkpoint:{position:6,bookmarks:[]},views:{}}}));
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  await enable(page,"confirmed market structure","market_structure");
  const group=page.getByRole("group",{name:"Confirmed market structure"});
  await group.getByLabel("Left bars").fill("1");
  await group.getByLabel("Right confirmation bars").fill("1");
  await group.getByRole("combobox",{name:"Structure algorithm"}).selectOption("2");
  await group.getByRole("combobox",{name:"Structure market schedule"}).selectOption("forex_weekly");
  await page.getByRole("button",{name:"Bar replay",exact:true}).click();
  const replay=page.getByLabel("Historical replay");
  await expect(replay.getByLabel("Replay timeline")).toHaveValue("6");
  await expect(group.getByLabel("Recent structure events")).not.toContainText("2026-11-08");
  const response=page.waitForResponse(res=>res.url().endsWith("/indicators/evaluate")&&
    res.request().postDataJSON().cutoff===reopen+300);
  await replay.getByRole("button",{name:"Next candle"}).click();
  const result=(await (await response).json()).results[0];
  expect(result.continuity.counts).toEqual({SCHEDULED_CLOSURE:1});
  expect(result.breaks.at(-1)).toMatchObject({type:"BOS",direction:"BULLISH",level_price:14,
    break_price:15,break_time:reopen,available_at:reopen+300,opening_status:"CLOSE_CONFIRMED"});
  await expect(group.getByLabel("Recent structure events")).toContainText("BOS · confirmed · 2026-11-08 22:05 UTC");
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("weekend-structure-replay.png")});
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect(group.getByLabel("Recent structure events")).not.toContainText("2026-11-08");
  await expect(group.getByText(/scheduled closure 1/)).toHaveCount(0);
});

test("liquidity replay exposes the sweep only after its closed evidence and keeps it inspectable",async ({page},info)=>{
  const start=Date.parse("2026-11-02T00:00:00Z")/1000, step=300;
  const market={source:"DEMO",synthetic:true,price_basis:"SIMULATED",feed_id:"demo-v1",
    candles:[10,12,10,12,10,11].map((price,index)=>({
      time:start+index*step,available_at:start+(index+1)*step,
      open:price,high:index===5?13:price,low:price,close:price,
    }))};
  await page.route("**/research/api/replay/sessions",route=>route.fulfill({status:201,
    json:{id:"liquidity-fixture",market,checkpoint:{position:4,bookmarks:[]},views:{}}}));
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  await enable(page,"liquidity pools","liquidity_sweeps");
  const group=page.getByRole("group",{name:"Liquidity pools and sweeps"});
  await group.getByLabel("Left bars").fill("1");
  await group.getByLabel("Right confirmation bars").fill("1");
  await page.getByRole("button",{name:"Bar replay",exact:true}).click();
  const replay=page.getByLabel("Historical replay");
  const evidence=group.getByLabel("Liquidity evidence",{exact:true});
  await expect(evidence.getByRole("button",{name:/BSL · ACTIVE/})).toBeVisible();
  await expect(evidence.getByRole("button",{name:/BSL · SWEPT/})).toHaveCount(0);
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("liquidity-before.png")});
  await replay.getByRole("button",{name:"Next candle"}).click();
  const hit=evidence.getByRole("button",{name:/BSL · SWEPT/}).first();
  await expect(hit).toBeVisible();
  await hit.click();
  const detail=evidence.getByLabel("Selected liquidity event");
  await expect(detail).toContainText("12 – 12");
  await expect(detail).toContainText("11 / 13 / 11 / 11");
  await expect(detail).toContainText("00:30:00");
  await expect(detail).toContainText("Confirmed pivots");
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("liquidity-after.png")});
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect(evidence.getByRole("button",{name:/BSL · ACTIVE/})).toBeVisible();
  await expect(hit).toHaveCount(0);
  await expect(detail).toHaveCount(0);
});

for(const [title,query,id] of [["Liquidity","liquidity pools","liquidity_sweeps"],
  ["FVG","fair value gap","fair_value_gap"],["Order block","order blocks","order_blocks"],["CRT","candle range theory","candle_range_theory"]]){
test("a pending "+title+" request cannot replace another instrument or timeframe",async ({page})=>{
  let release!:()=>void;
  const hold=new Promise<void>(resolve=>{release=resolve;});
  let entered!:()=>void;
  const started=new Promise<void>(resolve=>{entered=resolve;});
  await page.route("**/research/api/indicators/evaluate",async route=>{
    const payload=route.request().postDataJSON();
    if(payload.symbol==="EURUSD"&&payload.timeframe==="M5"){entered();await hold;}
    try{await route.continue();}catch{ /* The app aborts old scopes. */ }
  });
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  await enable(page,query,id);
  await started;
  const current=page.waitForResponse(response=>response.url().endsWith("/indicators/evaluate")&&
    response.request().postDataJSON().timeframe==="H1"&&response.request().postDataJSON().symbol==="GBPUSD");
  await page.getByRole("button",{name:"H1",exact:true}).click();
  await page.locator(".market-watchlist").getByRole("button",{name:/GBPUSD/}).click();
  const result=await (await current).json();
  expect(result.results[0].provenance).toMatchObject({symbol:"GBPUSD",timeframe:"H1"});
  release();
  await expect(page.locator(".primary-chart .pane-label")).toContainText("GBPUSD · H1");
  const library=page.locator("details.indicator-library");
  if(await library.getAttribute("open")===null)await page.getByText("Indicator library",{exact:true}).click();
  await expect(page.getByLabel(title+" evidence",{exact:true})).toBeVisible();
});
}

test("FVG paints a causal zone and updates its remaining depth during replay",async ({page},info)=>{
  await page.addInitScript(()=>{
    const fill=CanvasRenderingContext2D.prototype.fillRect;
    CanvasRenderingContext2D.prototype.fillRect=function(x,y,w,h){
      if(typeof this.fillStyle==="string" && /^rgba\(45,\s*212,\s*191,/.test(this.fillStyle)&&w>0&&h>0)
        this.canvas.dataset.fvgPainted="true";
      return fill.call(this,x,y,w,h);
    };
  });
  const start=Date.parse("2026-11-02T00:00:00Z")/1000,step=300;
  const market={source:"DEMO",synthetic:true,price_basis:"SIMULATED",feed_id:"demo-v1",
    candles:[[99,100,98,99],[100,106,100,105],[105,110,105,108],[106,107,103.75,106]].map(
      ([open,high,low,close],index)=>({open,high,low,close,time:start+index*step,available_at:start+(index+1)*step}))};
  await page.route("**/research/api/replay/sessions",route=>route.fulfill({status:201,
    json:{id:"fvg-fixture",market,checkpoint:{position:1,bookmarks:[]},views:{}}}));
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  await enable(page,"fair value gap","fair_value_gap");
  await enable(page,"liquidity pools","liquidity_sweeps");
  await page.getByRole("button",{name:"Bar replay",exact:true}).click();
  const replay=page.getByLabel("Historical replay");
  const evidence=page.getByLabel("FVG evidence",{exact:true});
  const formed=evidence.getByRole("button",{name:"BULLISH · ACTIVE · 0.0%"});
  const partial=evidence.getByRole("button",{name:"BULLISH · PARTIALLY MITIGATED · 25.0%"});
  await expect(evidence).toContainText("Current FVGs 0 / 0");
  await expect(page.getByLabel("Liquidity evidence",{exact:true})).toBeVisible();
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("fvg-before.png")});
  await replay.getByRole("button",{name:"Next candle"}).click();
  await expect(formed).toBeVisible();
  await expect(page.locator(primary).locator('canvas[data-fvg-painted="true"]').first()).toBeAttached();
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("fvg-formed.png")});
  await replay.getByRole("button",{name:"Next candle"}).click();
  await partial.click();
  await expect(evidence.getByLabel("Selected FVG")).toContainText("100 – 103.75");
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("fvg-mitigated.png")});
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect(partial).toHaveCount(0);
  await expect(formed).toBeVisible();
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect(evidence).toContainText("Current FVGs 0 / 0");
});

test("FVG selection survives a rolling MT5 refresh and drops corrected evidence",async ({page},info)=>{
  const start=1793577600,step=300;
  const candles=Array.from({length:601},(_,index)=>{
    const [open,high,low,close]=index<588?[99,100,98,99]:
      ([[99,100,98,99],[100,106,100,105],[105,110,105,108],[106,107,103.75,106]][index-588]??[106,107,106,106]);
    return {open,high,low,close,time:start+index*step,available_at:start+(index+1)*step};
  });
  let phase=0;
  await page.route("**/research/api/market/candles?**",route=>{
    const window=phase===0?candles.slice(0,600):candles.slice(1);
    const rows=phase===2?window.map(row=>row.time===candles[589].time?{...row,close:104}:row):window;
    return route.fulfill({json:{source:"MT5",synthetic:false,price_basis:"BID",feed_id:"identity-fixture",candles:rows}});
  });
  const calculated=(match:(bars:typeof candles)=>boolean)=>page.waitForResponse(response=>
    response.url().endsWith("/indicators/evaluate")&&match(response.request().postDataJSON().candles));
  const result=async(response:Awaited<ReturnType<typeof calculated>>)=>
    (await response.json()).results[0].current_fvgs.items.filter((event:{c_time:number})=>event.c_time===candles[590].time);
  await page.goto("/");
  await page.getByRole("button",{name:"Market Terminal",exact:true}).click();
  await page.getByRole("combobox",{name:"Market data source"}).selectOption("MT5");
  await page.getByText("Indicator library",{exact:true}).click();
  const first=calculated(bars=>bars[0]?.time===start);
  await enable(page,"fair value gap","fair_value_gap");
  const original=await result(await first);
  expect(original).toHaveLength(1);
  const evidence=page.getByLabel("FVG evidence",{exact:true});
  const row=evidence.getByRole("button",{name:"BULLISH · PARTIALLY MITIGATED · 25.0%"});
  const detail=evidence.getByLabel("Selected FVG");
  await row.click();
  await expect(detail).toContainText("100 – 103.75");
  const refresh=calculated(bars=>bars[0]?.time===start+step);
  phase=1;
  const refreshed=await result(await refresh);
  expect(refreshed).toHaveLength(1);
  expect(refreshed[0].id).toBe(original[0].id);
  await expect(detail).toContainText("identity policy 2");
  await expect(row).toHaveCount(1);
  await detail.scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("fvg-selection-rolling.png")});
  const correction=calculated(bars=>bars.some(bar=>bar.time===candles[589].time&&bar.close===104));
  phase=2;
  const corrected=await result(await correction);
  expect(corrected).toHaveLength(1);
  expect(corrected[0].id).not.toBe(original[0].id);
  await expect(detail).toHaveCount(0);
  await expect(row).toBeVisible();
});

test("order block appears at BOS availability and rewinds independently of FVG and liquidity",async ({page},info)=>{
  await page.addInitScript(()=>{
    const paintText=CanvasRenderingContext2D.prototype.fillText;
    CanvasRenderingContext2D.prototype.fillText=function(label,x,y,maxWidth){
      if(label==="BOS")this.canvas.dataset.obBreak="true";
      if(label==="Bullish OB")this.canvas.dataset.obCaption="true";
      if(maxWidth===undefined)paintText.call(this,label,x,y);else paintText.call(this,label,x,y,maxWidth);
    };
    const fill=CanvasRenderingContext2D.prototype.fillRect;
    CanvasRenderingContext2D.prototype.fillRect=function(x,y,w,h){
      if(typeof this.fillStyle==="string"&&/^rgba\(96,\s*165,\s*250,/.test(this.fillStyle)&&w>0&&h>0)
        this.canvas.dataset.obPainted="true";
      return fill.call(this,x,y,w,h);
    };
  });
  const start=1793577600,step=300;
  const market={source:"DEMO",synthetic:true,price_basis:"SIMULATED",feed_id:"demo-v1",
    candles:[[9,10,8,9],[11,13,10,12],[11,12,9,10],[12,15,11,14],[13,14,11.25,13],
      [13,14,9,11],[14,15,13,14]].map(
      ([open,high,low,close],i)=>({open,high,low,close,time:start+i*step,available_at:start+(i+1)*step}))};
  await page.route("**/research/api/replay/sessions",route=>route.fulfill({status:201,
    json:{id:"ob-fixture",market,checkpoint:{position:2,bookmarks:[]},views:{}}}));
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  await enable(page,"order blocks","order_blocks");
  const group=page.getByRole("group",{name:"Confirmed Order Blocks (OB)"});
  await group.getByLabel("Left bars").fill("1");
  await group.getByLabel("Right confirmation bars").fill("1");
  await enable(page,"fair value gap","fair_value_gap");
  await enable(page,"liquidity pools","liquidity_sweeps");
  await page.getByRole("button",{name:"Bar replay",exact:true}).click();
  const replay=page.getByLabel("Historical replay");
  const evidence=group.getByLabel("Order block evidence");
  await expect(evidence).toContainText("Current order blocks 0 / 0");
  await expect(page.getByLabel("FVG evidence",{exact:true})).toBeVisible();
  await expect(page.getByLabel("Liquidity evidence",{exact:true})).toBeVisible();
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("ob-before-bos.png")});
  await replay.getByRole("button",{name:"Next candle"}).click();
  const active=evidence.getByRole("button",{name:"BULLISH · ACTIVE · 0.0%"});
  await active.click();
  const detail=evidence.getByLabel("Selected order block");
  await expect(detail).toContainText("11 / 12 / 9 / 10");
  await expect(detail).toContainText("BOS and broken pivot");
  await expect(page.locator(primary).locator('canvas[data-ob-painted="true"]').first()).toBeAttached();
  await expect(page.locator(primary+' canvas[data-ob-break="true"]').first()).toBeAttached();
  await expect(page.locator(primary+' canvas[data-ob-caption="true"]').first()).toBeAttached();
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("ob-after-bos.png")});
  await replay.getByRole("button",{name:"Next candle"}).click();
  const partial=evidence.getByRole("button",{name:"BULLISH · PARTIALLY MITIGATED · 25.0%"});
  await partial.click();
  await expect(detail).toContainText("9 – 11.25");
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("ob-partial.png")});
  await replay.getByRole("button",{name:"Next candle"}).click();
  const full=evidence.getByRole("button",{name:"BULLISH · FULLY MITIGATED · 100.0%"});
  await full.click();
  await expect(detail).toContainText("OBSERVED_FULL_DEPTH");
  await replay.getByRole("button",{name:"Next candle"}).click();
  await expect(full).toBeVisible();
  await expect(evidence).toContainText("Current order blocks 0 / 0");
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect(full).toHaveCount(0);
  await expect(partial).toBeVisible();
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect(partial).toHaveCount(0);
  await expect(active).toBeVisible();
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect(evidence).toContainText("Current order blocks 0 / 0");
});

test("CRT delays the H1 range, excludes a straddling sweep and rewinds cleanly",async ({page},info)=>{
  await page.addInitScript(()=>{
    const fill=CanvasRenderingContext2D.prototype.fillRect;
    CanvasRenderingContext2D.prototype.fillRect=function(x,y,w,h){
      if(typeof this.fillStyle==="string"&&/^rgba\(250,\s*204,\s*21,/.test(this.fillStyle)&&w>0&&h>0)
        this.canvas.dataset.crtPainted="true";
      return fill.call(this,x,y,w,h);
    };
  });
  const start=Date.parse("2026-11-02T10:00:00Z")/1000,step=300;
  const values=[...Array.from({length:12},()=>[102,105,100,103]),
    [104,106,103,104],[104,106,103,104],[104,104,102,103]];
  const candles=values.map(([open,high,low,close],i)=>({
    open,high,low,close,time:start+i*step,available_at:start+(i+1)*step+(i===11?120:0),
  }));
  const market={source:"DEMO",synthetic:true,price_basis:"SIMULATED",feed_id:"demo-v1",candles};
  await page.route("**/research/api/replay/sessions",route=>route.fulfill({status:201,
    json:{id:"crt-fixture",market,checkpoint:{position:10,bookmarks:[]},views:{}}}));
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  await enable(page,"candle range theory","candle_range_theory");
  await enable(page,"order blocks","order_blocks");
  await enable(page,"fair value gap","fair_value_gap");
  await enable(page,"liquidity","liquidity_sweeps");
  await enable(page,"confirmed market structure","market_structure");
  await page.getByRole("button",{name:"Bar replay",exact:true}).click();
  const replay=page.getByLabel("Historical replay");
  const evidence=page.getByLabel("CRT evidence",{exact:true});
  const active=evidence.getByRole("button",{name:/^ACTIVE/});
  const swept=evidence.getByRole("button",{name:/^HIGH SWEPT RECLAIMED/});
  await expect(evidence).toContainText("Current ranges 0 / 0");
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("crt-before-reference.png")});
  await replay.getByRole("button",{name:"Next candle"}).click();
  await active.click();
  const selected=evidence.getByLabel("Selected CRT event");
  await expect(selected).toContainText("100 / 102.5 / 105");
  await expect(selected).toContainText("11:02:00.000Z");
  await expect(page.locator(primary).locator('canvas[data-crt-painted="true"]').first()).toBeAttached();
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("crt-reference-available.png")});
  await replay.getByRole("button",{name:"Next candle"}).click();
  await expect(active).toBeVisible();
  await expect(swept).toHaveCount(0);
  await replay.getByRole("button",{name:"Next candle"}).click();
  await swept.click();
  await expect(selected).toContainText("105 / 1 / 104");
  await expect(selected).toContainText("11:10:00.000Z");
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("crt-reclaimed.png")});
  await replay.getByRole("button",{name:"Next candle"}).click();
  await expect(evidence.getByRole("button",{name:/^EXPANSION OBSERVED/})).toBeVisible();
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect(evidence.getByRole("button",{name:/^EXPANSION OBSERVED/})).toHaveCount(0);
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect(swept).toHaveCount(0);
});

test("shared context follows chart structure settings and visibility changes send no request",async ({page},info)=>{
  const start=1793577600,step=300;
  const center=[102,103,101,102];
  const values=[[102,105,100,103],...Array.from({length:8},()=>center),
    [102,104,101,103],[103,103.5,102,102.5],center,[104,106,103.5,104.5],center];
  const candles=values.map(([open,high,low,close],i)=>({time:start+i*step,open,high,low,close}));
  await page.addInitScript(()=>{
    const structure={algorithm_version:2,left:1,right:1,price_source:"wick",ties:"strict",
      tolerance_bps:0,break_bps:0,wick_candidates:false};
    localStorage.setItem("tradeforge.workspace.indicators-v1",JSON.stringify([
      {id:"market_structure",structure},{id:"liquidity_sweeps",structure},
      {id:"order_blocks",structure},{id:"fair_value_gap"},{id:"candle_range_theory"},
    ]));
  });
  await page.route("**/research/api/market/candles?**",route=>route.fulfill({json:{
    source:"DEMO",synthetic:true,price_basis:"SIMULATED",feed_id:"demo-v1",candles,
  }}));
  let requests=0;
  page.on("request",request=>{if(request.url().endsWith("/indicators/evaluate"))requests++;});
  const shared=(left:number)=>page.waitForResponse(response=>{
    if(!response.url().endsWith("/indicators/evaluate"))return false;
    const body=response.request().postDataJSON();
    return body.indicators?.some((item:{id:string;context?:{policy:string}})=>
      item.id==="candle_range_theory"&&item.context?.policy==="shared")
      &&body.indicators.find((item:{id:string})=>item.id==="market_structure")?.structure?.left===left;
  });
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  const crt=page.getByRole("group",{name:/Candle Range Theory/});
  await crt.getByLabel("Include CRT context").check();
  const response=shared(1);
  await crt.getByLabel("CRT context policy").selectOption("shared");
  const first=await (await response).json();
  expect(first.diagnostics.executions.structure).toBe(1);
  const crtResult=first.results.find((item:{id:string})=>item.id==="candle_range_theory");
  const structure=first.results.find((item:{id:string})=>item.id==="market_structure");
  const observation=crtResult.crt_sweeps[0];
  expect(observation.context.BOS.observation_id).toBe(structure.breaks.at(-1).id);
  await crt.getByText(/CRT effective context/).click();
  await expect(crt.locator("pre")).toContainText('"left": 1');
  const before=requests;
  const unexpected=page.waitForRequest(request=>request.url().endsWith("/indicators/evaluate"),
    {timeout:600}).then(()=>true,()=>false);
  await crt.getByLabel("Show CRT midpoint").uncheck();
  await expect(crt.getByLabel("Show CRT midpoint")).not.toBeChecked();
  expect(await unexpected).toBe(false);
  expect(requests).toBe(before);
  await crt.getByRole("button",{name:/^HIGH SWEPT RECLAIMED/}).click();
  await expect(crt.getByLabel("Selected CRT event")).toContainText("BOS");
  await page.screenshot({path:info.outputPath("shared-context.png")});
  const updated=shared(2);
  await page.getByRole("group",{name:"Confirmed market structure"}).getByLabel("Left bars").fill("2");
  const changed=await (await updated).json();
  expect(changed.diagnostics.executions.structure).toBe(2);
  await expect(crt.locator("pre")).toContainText('"left": 2');
});

test("strict FVG timing exposes a straddling replay observation and rewinds",async ({page},info)=>{
  const start=Date.parse("2026-11-02T00:00:00Z")/1000;
  const market={source:"DEMO",synthetic:true,price_basis:"SIMULATED",feed_id:"demo-v1",
    candles:[[99,100,98,99],[100,106,100,105],[105,110,105,108],[106,107,103.75,106]].map(
      ([open,high,low,close],index)=>({open,high,low,close,time:start+index*300,
        available_at:start+(index+1)*300+(index===2?120:0)}))};
  await page.route("**/research/api/replay/sessions",route=>route.fulfill({status:201,
    json:{id:"strict-timing-fixture",market,checkpoint:{position:1,bookmarks:[]},views:{}}}));
  await terminal(page);
  await page.getByText("Indicator library",{exact:true}).click();
  const policy=page.getByLabel("Evidence timing policy");
  await expect(policy).toHaveValue("LEGACY_RESEARCH");
  await expect(page.getByText("Research-only evidence",{exact:true})).toBeVisible();
  await enable(page,"fair value gap","fair_value_gap");
  await policy.selectOption("STRICT_CAUSAL");
  await expect(page.getByText(/^Strict causal evidence/)).toBeVisible();
  await page.getByRole("button",{name:"Bar replay",exact:true}).click();
  const replay=page.getByLabel("Historical replay");
  const evidence=page.getByLabel("FVG evidence",{exact:true});
  const formed=evidence.getByRole("button",{name:"BULLISH · ACTIVE · 0.0%"});
  const uncertain=evidence.getByRole("button",{name:"BULLISH · UNCERTAIN · 0.0%"});
  await expect(formed).toHaveCount(0);
  await replay.getByRole("button",{name:"Next candle"}).click();
  await expect(formed).toBeVisible();
  const observed=page.waitForResponse(res=>res.url().endsWith("/indicators/evaluate")&&
    res.request().postDataJSON().timing_policy==="STRICT_CAUSAL"&&
    res.request().postDataJSON().cutoff===start+1200);
  await replay.getByRole("button",{name:"Next candle"}).click();
  const result=(await (await observed).json()).results[0];
  expect(result.revisions[0].timing).toMatchObject({observation_start:start+900,observation_end:start+1200,
    dependency_available_at:start+1020,strategy_eligibility:"STRADDLING_OBSERVATION"});
  await uncertain.click();
  await expect(evidence.getByLabel("Selected FVG")).toContainText("STRADDLING OBSERVATION");
  await evidence.getByLabel("Selected FVG").screenshot({path:info.outputPath("strict-straddling-replay.png")});
  await replay.getByRole("button",{name:"Previous candle"}).click();
  await expect(uncertain).toHaveCount(0);
  await expect(formed).toBeVisible();
  await page.reload();
  await page.getByText("Indicator library",{exact:true}).click();
  await expect(policy).toHaveValue("STRICT_CAUSAL");
});

test("flat M5 CCI renders exact zero on the real indicator response", async ({page}, info) => {
  const start = 1704067200;
  const price = 1.60003;
  const candles = Array.from({length: 21}, (_, index) => ({
    time: start + 300 * index, open: price, high: price, low: price, close: price,
  }));
  await page.route("**/research/api/market/candles?*", route => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get("source") !== "DEMO" || params.get("timeframe") !== "M5") return route.continue();
    return route.fulfill({json: {symbol:"EURUSD", timeframe:"M5", source:"DEMO", candles}});
  });
  await terminal(page);
  await page.getByText("Indicator library", {exact:true}).click();
  const evaluated = page.waitForResponse(response => response.url().endsWith("/indicators/evaluate") &&
    response.request().postDataJSON().indicators.some((indicator:{id:string}) => indicator.id === "cci"));
  await enable(page, "Commodity Channel Index", "cci");
  const response = await evaluated;
  expect(response.ok()).toBe(true);
  const {results} = await response.json();
  expect(results.find((result:{id:string}) => result.id === "cci").series.CCI
    .map(({time,value}:{time:number;value:number}) => ({time,value})))
    .toEqual([{time: start + 19 * 300, value: 0}, {time: start + 20 * 300, value: 0}]);
  await expect(page.locator(primary + " tr")).toHaveCount(4);
  await page.locator(primary).scrollIntoViewIfNeeded();
  await page.screenshot({path:info.outputPath("cci-flat-zero.png")});
});

test("New York Midnight Open can be added, verified and removed", async ({page}) => {
  await terminal(page);
  await useHourlyDemo(page);
  await page.getByText("Indicator library",{exact:true}).click();
  const evaluated = page.waitForResponse(r => r.url().endsWith("/indicators/evaluate") &&
    r.request().postDataJSON().indicators.some((i:{id:string}) => i.id==="midnight_open"));
  await enable(page,"midnight","midnight_open");
  const response = await evaluated;
  expect(response.ok()).toBe(true);
  const result = (await response.json()).results.find((r:{id:string})=>r.id==="midnight_open");
  const points = result.series["NY midnight open"] as {time:number;value:number;reference_start:number}[];
  const bars = response.request().postDataJSON().candles as {time:number;open:number}[];
  const anchor = bars.find(b=>points.some(p=>p.reference_start===b.time));
  expect(anchor).toBeDefined();
  const day = points.filter(p=>p.reference_start===anchor!.time);
  expect(day.length).toBeGreaterThan(1);
  expect(day.every(p=>p.value===anchor!.open)).toBe(true);
  const group=page.getByRole("group",{name:"New York Midnight Open"});
  await expect(group).toBeVisible();
  await group.getByRole("button",{name:"Disable New York Midnight Open"}).click();
  await expect(group).toHaveCount(0);
});
