import {openInspector} from './inspector';
import {stageIndicator,addIndicator} from './indicator-picker';
import { chooseDrawingTool, clearDemoDrawingFixture, drawingLayer, selectedDrawing } from './drawing-layers.mjs';
import {writeFile} from "node:fs/promises";
import {expect,test,type Page} from "@playwright/test";

test.use({trace:"on"});

type Anchor={time:number;price:string};
type Drawing={id:string;kind:string;anchors:Anchor[];locked:boolean;visible:boolean;label:string;color:string;created_at:number;updated_at:number};
type Scene={revision:number;schema_version:number;items:Drawing[]};
type Point={x:number;y:number};
const path=(frame?:string)=>"/research/api/drawings?scope="+encodeURIComponent("DEMO:EURUSD:"+(frame??"M3"))+
  (frame===undefined?"&shared=true":"");
const scene=async(page:Page,frame?:string):Promise<Scene>=>(await page.request.get(path(frame))).json();
const posted=(page:Page)=>page.waitForResponse(res=>res.request().method()==="POST"&&res.url().includes("/drawings?"));
async function saved(response:ReturnType<typeof posted>):Promise<Scene>{
  const res=await response;expect(res.status(),await res.text()).toBe(200);return res.json();
}

async function instrument(page:Page){
  await page.addInitScript(()=>{
    const handles=new WeakMap<HTMLCanvasElement,{x:number;y:number}[]>();
    const strokes=new WeakMap<HTMLCanvasElement,Point[]>();
    const {clearRect,arc,moveTo,lineTo}=CanvasRenderingContext2D.prototype;
    CanvasRenderingContext2D.prototype.moveTo=function(x,y){
      if(this.lineWidth===1.5)strokes.set(this.canvas,[{x,y}]);
      moveTo.call(this,x,y);
    };
    CanvasRenderingContext2D.prototype.lineTo=function(x,y){
      if(this.lineWidth===1.5)strokes.get(this.canvas)?.push({x,y});
      lineTo.call(this,x,y);
    };
    CanvasRenderingContext2D.prototype.clearRect=function(x,y,width,height){
      handles.delete(this.canvas);strokes.delete(this.canvas);clearRect.call(this,x,y,width,height);
    };
    CanvasRenderingContext2D.prototype.arc=function(x,y,r,start,stop,ccw){
      if(r===5&&(this.strokeStyle==="#fff0b8"||this.strokeStyle==="#9caab9")){
        const points=handles.get(this.canvas)??[];
        points.push({x,y});handles.set(this.canvas,points);
      }
      arc.call(this,x,y,r,start,stop,ccw);
    };
    Object.assign(window,{drawingHandleProbe:(canvas:HTMLCanvasElement)=>handles.get(canvas)??[],drawingStrokeProbe:(canvas:HTMLCanvasElement)=>strokes.get(canvas)??[]});
    document.addEventListener("pointerdown",event=>{
      if((event.target as Element).closest(".primary-chart .chart-input"))
        Object.assign(window,{drawingPointer:event.pointerId});
    },true);
  });
}

async function plot(page:Page){
  const row=page.locator(".primary-chart .chart-input tr").first();
  await expect(row.locator("canvas").first()).toBeVisible();
  const widths=await row.locator("td").evaluateAll(cells=>cells.map(cell=>cell.getBoundingClientRect().width));
  return row.locator("td").nth(widths.indexOf(Math.max(...widths))).locator("canvas").first();
}
async function plotBox(page:Page){
  const canvas=await plot(page);
  await canvas.evaluate(node=>{if(!document.fullscreenElement)node.scrollIntoView({block:"center",inline:"center"});});
  const box=await canvas.boundingBox();
  if(!box)throw Error("Plot not rendered");
  return box;
}
async function clickAt(page:Page,x:number,y:number){
  const box=await plotBox(page);
  await page.mouse.click(box.x+box.width*x,box.y+box.height*y);
}
async function handles(page:Page,count:number):Promise<Point[]>{
  await plotBox(page);
  const canvas=(await plot(page)).locator("xpath=following-sibling::canvas[1]");
  const read=(node:HTMLCanvasElement)=>{
    const rect=node.getBoundingClientRect();
    const points=(window as unknown as {drawingHandleProbe:(canvas:HTMLCanvasElement)=>Point[]}).drawingHandleProbe(node);
    return points.map(p=>({x:p.x+rect.left,y:p.y+rect.top}));
  };
  let points:Point[]=[];
  await expect.poll(async ()=>{
    points=await canvas.evaluate(read);
    return points.length;
  }).toBe(count);
  return points;
}
async function clickStroke(page:Page){
  const box=await plotBox(page);
  const canvas=await plot(page);
  const read=(node:HTMLCanvasElement)=>(window as unknown as {drawingStrokeProbe:(canvas:HTMLCanvasElement)=>Point[]}).drawingStrokeProbe(node);
  await expect.poll(()=>canvas.evaluate(read)).toHaveLength(2);
  const [a,b]=await canvas.evaluate(read);
  const point=midpoint(a,b);
  await page.mouse.click(box.x+point.x,box.y+point.y);
}
async function drag(page:Page,start:Point,end:Point){
  await page.mouse.move(start.x,start.y);
  await page.mouse.down();
  await page.mouse.move(end.x,end.y,{steps:8});
  await page.mouse.up();
}
function shifted(start:Point,x:number,y:number){return {x:start.x+x,y:start.y+y};}

async function setup(page:Page,kind:string,points:number[][],withEma=false,frame="M3"){
  await clearDemoDrawingFixture(page.request);
  await instrument(page);
  await page.setViewportSize({width:1536,height:900});
  await page.goto("/");
  await page.getByRole("button",{name:"Market Terminal",exact:true}).click();
  await page.getByRole("combobox",{name:"Market data source"}).selectOption("DEMO");
  await page.getByRole("button",{name:frame,exact:true}).click();
  if(withEma){
    const evaluated=page.waitForResponse(res=>res.url().endsWith("/indicators/evaluate"));
    await addIndicator(page,'ema');
    const response=await evaluated;
    expect((await response.json()).results[0].series.EMA.length).toBeGreaterThan(0);
  }
  await openInspector(page, 'Drawing layers');
  await chooseDrawingTool(page, kind);
  await page.getByRole("button",{name:"Draw",exact:true}).click();
  for(const [x,y] of points.slice(0,-1))await clickAt(page,x,y);
  const response=posted(page);
  const [x,y]=points.at(-1)!;
  await clickAt(page,x,y);
  const created=await saved(response);
  const item=created.items.at(-1)!;
  await expect(selectedDrawing(page)).toHaveAttribute("data-drawing-id", item.id);
  return {created,item};
}
function itemAt(version:Scene,id:string){return version.items.find(item=>item.id===id)!;}
function midpoint(a:Point,b:Point){return {x:(a.x+b.x)/2,y:(a.y+b.y)/2};}
function immutableFields(drawing:Drawing){
  const {anchors,updated_at,...fields}=drawing;
  return fields;
}

test("select, move and resize a trendline; reload and undo/redo exact revisions",async ({page},info)=>{
  const {created,item}=await setup(page,"trend",[[.39,.37],[.64,.58]]);
  await clickAt(page,.75,.81);
  await expect(selectedDrawing(page)).toHaveCount(0);
  await clickStroke(page);
  await expect(selectedDrawing(page)).toHaveAttribute("data-drawing-id", item.id);
  let position=await handles(page,2);
  const start=midpoint(...position as [Point,Point]);
  await page.mouse.move(start.x,start.y);await page.mouse.down();
  const end=shifted(start,54,26);
  await page.mouse.move(end.x,end.y,{steps:10});
  expect(await scene(page)).toEqual(created);
  await page.screenshot({path:info.outputPath("trend-preview.png")});
  const body=posted(page);
  await page.mouse.up();
  let previous=await saved(body);
  expect(previous.revision).toBe(created.revision+1);
  const moved=itemAt(previous,item.id);
  expect(immutableFields(moved)).toEqual(immutableFields(item));
  const delta=moved.anchors.map((anchor,i)=>[anchor.time-item.anchors[i].time,Number(anchor.price)-Number(item.anchors[i].price)]);
  expect(delta[0][0]).toBeGreaterThan(0);
  expect(delta[1][0]).toBe(delta[0][0]);
  expect(delta[0][1]).toBeLessThan(0);
  expect(delta[1][1]).toBeCloseTo(delta[0][1],5);

  for(const index of [0,1]){
    position=await handles(page,2);
    const response=posted(page);
    await drag(page,position[index],shifted(position[index],34,index===0?-34:27));
    const next=await saved(response);
    expect(next.revision).toBe(previous.revision+1);
    expect(itemAt(next,item.id).anchors[1-index]).toEqual(itemAt(previous,item.id).anchors[1-index]);
    expect(itemAt(next,item.id).anchors[index]).not.toEqual(itemAt(previous,item.id).anchors[index]);
    if(index===1){
      const undo=posted(page);await page.getByRole("button",{name:"Undo drawing edit"}).click();
      const undone=await saved(undo);expect(undone.items).toEqual(previous.items);expect(undone.revision).toBe(next.revision+1);
      const redo=posted(page);await page.getByRole("button",{name:"Redo drawing edit"}).click();
      const redone=await saved(redo);expect(redone.items).toEqual(next.items);expect(redone.revision).toBe(undone.revision+1);
      previous=redone;
    }else previous=next;
  }
  const same=await handles(page,2);
  await page.mouse.click(same[0].x,same[0].y);
  expect(await scene(page)).toEqual(previous);
  await writeFile(info.outputPath("persisted-trendline.json"),JSON.stringify({before:created,after:previous},null,2)+"\n");
  await page.reload();
  await expect(page.getByLabel("Choose drawing tool")).toBeVisible();
  await expect(drawingLayer(page, item.id)).toHaveCount(1);
  expect(await scene(page)).toEqual(previous);
});

test("all four rectangle handles edit only their corresponding boundaries",async ({page},info)=>{
  const {created,item}=await setup(page,"rectangle",[[.40,.32],[.65,.66]]);
  let version=created;
  for(const [index,timeIndex,priceIndex,x,y] of [[0,0,0,-20,-20],[1,1,1,20,20],[2,0,1,-18,18],[3,1,0,18,-18]]){
    const points=await handles(page,4);
    const response=posted(page);
    await drag(page,points[index],shifted(points[index],x,y));
    const next=await saved(response);
    expect(next.revision).toBe(version.revision+1);
    const before=itemAt(version,item.id).anchors,after=itemAt(next,item.id).anchors;
    expect(after[1-timeIndex].time).toBe(before[1-timeIndex].time);
    expect(after[1-priceIndex].price).toBe(before[1-priceIndex].price);
    expect(after[timeIndex].time).not.toBe(before[timeIndex].time);
    expect(after[priceIndex].price).not.toBe(before[priceIndex].price);
    version=next;
  }
  await page.screenshot({path:info.outputPath("rectangle-handles.png")});
});

for(const direction of ["long","short"]){
  test(direction+" position rejects crossed handles and preserves direction on a valid resize",async ({page},info)=>{
    const long=direction==="long";
    const {created,item}=await setup(page,"risk-reward",[[.39,.49],[.61,long ? .69 : .25],[.68,long ? .25 : .69]]);
    const writes:string[]=[];
    page.on("request",request=>{if(request.method()==="POST"&&request.url().includes("/drawings?"))writes.push(request.url());});
    for(const index of [1,2]){
      const points=await handles(page,3);
      const crossed={x:points[index].x,y:points[0].y+(points[index].y>points[0].y?-14:14)};
      await drag(page,points[index],crossed);
      expect(await scene(page)).toEqual(created);
      expect(writes).toHaveLength(0);
    }
    const points=await handles(page,3);
    const response=posted(page);
    await drag(page,points[2],shifted(points[2],24,long?-24:24));
    const changed=await saved(response);
    expect(changed.revision).toBe(created.revision+1);
    expect(writes).toHaveLength(1);
    const anchors=itemAt(changed,item.id).anchors;
    expect(anchors.slice(0,2)).toEqual(item.anchors.slice(0,2));
    const [entry,stop,target]=anchors.map(p=>Number(p.price));
    expect(long?stop<entry&&entry<target:target<entry&&entry<stop).toBe(true);
    await page.screenshot({path:info.outputPath(direction+"-handles.png")});
  });
}

test("vertical horizontal edit works after zoom, resize and fullscreen with left scale and comparison pane",async ({page},info)=>{
  const {created,item}=await setup(page,"horizontal",[[.47,.42]]);
  await openInspector(page, 'Evidence');
  await page.getByLabel("SMT comparison",{exact:true}).selectOption("GBPUSD");
  await page.getByRole('button', {name: 'Close Evidence settings'}).click();
  await expect(page.getByLabel("Comparison placement")).toHaveValue("Overlay");
  await page.getByLabel("Chart layout").selectOption("2");
  await page.setViewportSize({width:1920,height:1080});
  const surface=page.locator(".primary-chart .chart-surface");
  await surface.getByRole("button",{name:"Fullscreen chart"}).click();
  await expect(surface.getByRole("button",{name:"Exit fullscreen"})).toBeVisible();
  const box=await plotBox(page);
  expect(box.x).toBeGreaterThan(0); // GBPUSD price scale occupies the left gutter in fullscreen.
  await page.mouse.move(box.x+box.width*.6,box.y+box.height*.35);
  await page.mouse.wheel(0,-200);
  const [handle]=await handles(page,1);
  const response=posted(page);
  await drag(page,handle,shifted(handle,60,83));
  const moved=await saved(response);
  expect(moved.revision).toBe(created.revision+1);
  const anchor=itemAt(moved,item.id).anchors[0];
  expect(anchor.time).toBe(item.anchors[0].time);
  expect(Number(anchor.price)).toBeLessThan(Number(item.anchors[0].price));
  await page.screenshot({path:info.outputPath("horizontal-fullscreen.png")});
  await surface.getByRole("button",{name:"Exit fullscreen"}).click();
  await expect(surface.getByRole("button",{name:"Fullscreen chart"})).toBeVisible();
  expect(await scene(page)).toEqual(moved);
});

test("overlapping strokes prefer the later item; locked and hidden drawings cannot drag",async ({page})=>{
  const {item}=await setup(page,"horizontal",[[.48,.53]]);
  const duplicate=posted(page);
  await page.getByRole("button",{name:"Duplicate drawing",exact:true}).click();
  const doubled=await saved(duplicate),top=doubled.items.at(-1)!;
  await clickAt(page,.77,.15);
  await clickStroke(page);
  await expect(selectedDrawing(page)).toHaveAttribute("data-drawing-id", top.id);

  const lock=posted(page);
  await page.locator(".drawing-layer-list li.selected").getByRole("button",{name:/^Lock layer /}).click();
  const locked=await saved(lock);
  const [lockedHandle]=await handles(page,1);
  await drag(page,lockedHandle,shifted(lockedHandle,0,40));
  expect(await scene(page)).toEqual(locked);
  const hide=posted(page);
  await page.locator(".drawing-layer-list li.selected").getByRole("button",{name:/^Hide layer /}).click();
  const hidden=await saved(hide);
  expect(itemAt(hidden,top.id).visible).toBe(false);
  await clickAt(page,.77,.15);
  await clickStroke(page);
  await expect(selectedDrawing(page)).toHaveAttribute("data-drawing-id", item.id);
  expect(await scene(page)).toEqual(hidden);
});

test("Escape and pointer cancellation discard edits; a scope change cannot save an obsolete gesture",async ({page},info)=>{
  const {created}=await setup(page,"trend",[[.41,.36],[.63,.59]]);
  const other=await scene(page,"M15");
  const input=page.locator(".primary-chart .chart-input");
  for(const cancel of ["escape","pointercancel","scope"]){
    const [a,b]=await handles(page,2);
    const start=midpoint(a,b),end=shifted(start,47,37);
    await page.mouse.move(start.x,start.y);await page.mouse.down();
    const pointerId=await page.evaluate(()=>(window as unknown as {drawingPointer:number}).drawingPointer);
    expect(await input.evaluate((el,id)=>el.hasPointerCapture(id),pointerId)).toBe(true);
    await page.mouse.move(end.x,end.y,{steps:7});
    if(cancel==="escape"){
      await page.keyboard.press("Escape");
      expect(await input.evaluate((el,id)=>el.hasPointerCapture(id),pointerId)).toBe(false);
    }else if(cancel==="pointercancel"){
      await input.dispatchEvent("pointercancel",{pointerId,pointerType:"touch",isPrimary:true});
      expect(await input.evaluate((el,id)=>el.hasPointerCapture(id),pointerId)).toBe(false);
    }else{
      const old=await input.elementHandle();
      await page.getByRole("button",{name:"M15",exact:true}).evaluate((button:HTMLButtonElement)=>button.click());
      await expect.poll(()=>old!.evaluate(el=>el.isConnected)).toBe(false);
      expect(await old!.evaluate((el,id)=>el.hasPointerCapture(id),pointerId)).toBe(false);
    }
    await page.mouse.up();
    expect(await scene(page)).toEqual(created);
    expect(await scene(page,"M15")).toEqual(other);
  }
  await expect(page.locator(".primary-chart .pane-label")).toContainText("M15");
  await page.screenshot({path:info.outputPath("canceled-scope.png")});
});

test("a native touchscreen cancel releases the selected drawing without writing",async ({page})=>{
  const {created}=await setup(page,"horizontal",[[.45,.52]]);
  const [point]=await handles(page,1);
  const session=await page.context().newCDPSession(page);
  await session.send("Emulation.setTouchEmulationEnabled",{enabled:true,maxTouchPoints:1});
  const input=page.locator(".primary-chart .chart-input");
  await session.send("Input.dispatchTouchEvent",{type:"touchStart",touchPoints:[point]});
  const pointerId=await page.evaluate(()=>(window as unknown as {drawingPointer:number}).drawingPointer);
  expect(await input.evaluate((el,id)=>el.hasPointerCapture(id),pointerId)).toBe(true);
  await session.send("Input.dispatchTouchEvent",{type:"touchMove",touchPoints:[shifted(point,0,34)]});
  await session.send("Input.dispatchTouchEvent",{type:"touchCancel",touchPoints:[]});
  expect(await input.evaluate((el,id)=>el.hasPointerCapture(id),pointerId)).toBe(false);
  expect(await scene(page)).toEqual(created);
});

test("a real 409 blocks further edits and reload preserves the competing drawing",async ({page},info)=>{
  const {created,item}=await setup(page,"horizontal",[[.47,.43]]);
  const [point]=await handles(page,1);
  const response=await page.request.post(path(),{data:{...created,
    items:created.items.map(row=>row.id===item.id?{...row,label:"Competing edit"}:row)}});
  expect(response.status()).toBe(200);
  const remote=await response.json();
  const conflict=posted(page);
  await drag(page,point,shifted(point,0,46));
  expect((await conflict).status()).toBe(409);
  await expect(page.getByRole("alert")).toContainText("Drawings changed in another window");
  await expect(page.getByRole("button",{name:"Draw",exact:true})).toBeDisabled();
  const unexpected:string[]=[];
  page.on("request",request=>{if(request.method()==="POST"&&request.url().includes("/drawings?"))unexpected.push(request.url());});
  const [stillSaved]=await handles(page,1);
  await drag(page,stillSaved,shifted(stillSaved,0,34));
  expect(unexpected).toHaveLength(0);
  expect(await scene(page)).toEqual(remote);
  await page.screenshot({path:info.outputPath("conflict.png")});
  await page.getByRole("button",{name:"Reload drawings"}).click();
  await expect(page.getByRole("button",{name:"Draw",exact:true})).toBeEnabled();
  await expect(drawingLayer(page, item.id)).toContainText("Competing edit");
  expect(await scene(page)).toEqual(remote);
});

test("a canonical EMA overlay leaves creating and editing a drawing functional",async ({page},info)=>{
  const {created,item}=await setup(page,"horizontal",[[.48,.53]],true);
  const [handle]=await handles(page,1);
  const response=posted(page);
  await drag(page,handle,shifted(handle,0,31));
  const edited=await saved(response);
  expect(edited.revision).toBe(created.revision+1);
  expect(itemAt(edited,item.id).anchors[0].time).toBe(item.anchors[0].time);
  expect(itemAt(edited,item.id).anchors[0].price).not.toBe(item.anchors[0].price);
  await page.screenshot({path:info.outputPath("drawing-with-ema.png")});
});

test("market structure overlays preserve ownership of a saved drawing handle",async ({page})=>{
  const {created,item}=await setup(page,"horizontal",[[.49,.55]]);
  await page.getByRole('button',{name:'Close Drawing layers settings'}).click();
  await page.getByText("Indicator library",{exact:true}).click();
  await stageIndicator(page, "market_structure", "confirmed market structure");
  const calculated=page.waitForResponse(res=>res.url().endsWith("/indicators/evaluate")&&
    res.request().postDataJSON().indicators.some((entry:{id:string})=>entry.id==="market_structure"));
  await page.getByRole("button",{name:"Enable indicator",exact:true}).click();
  expect((await (await calculated).json()).results[0].pivots.length).toBeGreaterThan(0);
  await expect(page.getByLabel("Recent structure events")).toBeVisible();
  await page.getByRole('button',{name:'Close indicator settings',exact:true}).click();
  const [start]=await handles(page,1);
  const postedEdit=posted(page);
  await drag(page,start,shifted(start,0,30));
  const moved=await saved(postedEdit);
  expect(moved.revision).toBe(created.revision+1);
  expect(itemAt(moved,item.id).anchors[0].time).toBe(item.anchors[0].time);
  expect(itemAt(moved,item.id).anchors[0].price).not.toBe(item.anchors[0].price);
});

for(const [title,query,id] of [["Liquidity","liquidity pools","liquidity_sweeps"],
  ["FVG","fair value gap","fair_value_gap"],["Order block","order blocks","order_blocks"],["CRT","candle range theory","candle_range_theory"]]){
test(title+" overlays preserve a saved drawing handle gesture",async ({page})=>{
  if(id==="order_blocks"){
    const start=1793577600,step=180;
    const candles=Array.from({length:100},(_,i)=>{
      const [open,high,low,close]=i<90?[9,10,8,9]:
        ([[9,10,8,9],[11,13,10,12],[11,12,9,10],[12,15,11,14]][i-90]??[14,15,13,14]);
      return {time:start+i*step,open,high,low,close};
    });
    await page.route("**/research/api/market/candles?**",route=>route.fulfill({json:{
      source:"DEMO",synthetic:true,price_basis:"SIMULATED",feed_id:"demo-v1",candles,
    }}));
  }
  if(id==="candle_range_theory"){
    const start=1793577600,step=300;
    const candles=Array.from({length:100},(_,i)=>({
      time:start+i*step,open:102,high:105,low:100,close:103,
    }));
    await page.route("**/research/api/market/candles?**",route=>route.fulfill({json:{
      source:"DEMO",synthetic:true,price_basis:"SIMULATED",feed_id:"demo-v1",candles,
    }}));
  }
  const {created,item}=await setup(page,"horizontal",[[.49,.55]],false,id==="candle_range_theory"?"M5":"M3");
  await page.getByRole('button',{name:'Close Drawing layers settings'}).click();
  await page.getByText("Indicator library",{exact:true}).click();
  await stageIndicator(page, id, query);
  await page.getByRole("button",{name:"Enable indicator",exact:true}).click();
  const evidence=page.getByLabel(title+" evidence",{exact:true});
  if(id==="order_blocks"){
    const group=page.getByRole("group",{name:"Confirmed Order Blocks (OB)"});
    await group.getByLabel("Left bars").fill("1");
    await group.getByLabel("Right confirmation bars").fill("1");
    await expect(evidence.getByRole("button",{name:"BULLISH · ACTIVE · 0.0%"})).toBeVisible();
  }else if(id==="candle_range_theory"){
    await expect(evidence.getByRole("button",{name:/^ACTIVE/}).first()).toBeVisible();
  }else{
    await expect(evidence).toBeVisible();
  }
  await page.getByRole('button',{name:'Close indicator settings',exact:true}).click();
  const [start]=await handles(page,1);
  const postedEdit=posted(page);
  await drag(page,start,shifted(start,0,30));
  const moved=await saved(postedEdit);
  expect(moved.revision).toBe(created.revision+1);
  expect(itemAt(moved,item.id).anchors[0].time).toBe(item.anchors[0].time);
  expect(itemAt(moved,item.id).anchors[0].price).not.toBe(item.anchors[0].price);
});
}
