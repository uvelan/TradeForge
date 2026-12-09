import { drawingLayer } from './drawing-layers.mjs';
import { expect, test, type Locator, type Page } from "@playwright/test";

test("desktop panels resize via drag and keyboard, dock left/right, collapse/restore/reset, clamp to viewport, and preserve chart on phone", async ({ page }) => {
  const start = 1700000400;
  const candles = Array.from({ length: 80 }, (_, i) => {
    const t = start + i * 300;
    const base = 1.08 + i * 0.0001;
    return { time: t, open: base, high: base + 0.0005, low: base - 0.0004, close: base + 0.0002, available_at: t + 300 };
  });
  const cutoffs = candles.map(b => b.time + 300);
  const inspectedIndex = 40;
  const inspectedIso = new Date(candles[inspectedIndex].time * 1000).toISOString();
  const cutoffIso = new Date(cutoffs[60] * 1000).toISOString();

  await page.route("**/research/api/**", async route => {
    const url = route.request().url();
    if (url.includes("/market/candles")) {
      return route.fulfill({
        json: { source: "DUKASCOPY_SAVED", synthetic: false, price_basis: "BID", feed_id: "duka", candles },
      });
    }
    if (url.includes("/drawings")) {
      return route.fulfill({
        json: {
          schema_version: 1,
          revision: 1,
          items: [
            {
              id: "00000000-0000-4000-8000-000000000123",
              kind: "horizontal",
              anchors: [{ time: candles[20].time, price: candles[20].close.toFixed(5) }],
              locked: false,
              visible: true,
              label: "Keep intact",
              color: "#55d9b5",
              created_at: 1,
              updated_at: 1,
            },
          ],
        },
      });
    }
    if (url.includes("/replay/sessions/panel-session/")) {
      return route.fulfill({ status: 404, json: { detail: "Skipped" } });
    }
    if (url.includes("/replay/sessions/panel-session")) {
      return route.fulfill({
        json: {
          id: "panel-session",
          market: {
            source: "DUKASCOPY_SAVED",
            synthetic: false,
            price_basis: "BID",
            feed_id: "duka",
            candles,
            replay_cutoffs: cutoffs,
            coverage: { start, end: start + 80 * 300, gaps: [], duplicate_bars: 0, truncated: false },
          },
          views: {},
          request: { start, end: start + 80 * 300, window_bars: 5000 },
          checkpoint: {
            position: 60,
            bookmarks: [],
            selected: { view: "primary", time: candles[inspectedIndex].time },
          },
        },
      });
    }
    if (url.includes("/replay/sessions")) {
      return route.fulfill({ json: [{ id: "panel-session", position: 60, updated_at: "2026-11-28T12:00:00Z" }] });
    }
    if (url.includes("/overview")) {
      return route.fulfill({
        json: { analytics: { trades: 0, active_plans: 0, closed: 0, win_rate: null, expectancy_r: null, net_pnl_usd: "0", profit_factor: null, note: "" }, mt5: { connected: false }, datasets: [], recent_trades: [], recent_reviews: [], journal_count: 0 },
      });
    }
    return route.fulfill({ json: [] });
  });

  await page.addInitScript(() => {
    localStorage.setItem("tradeforge.workspace.page", "terminal");
    localStorage.setItem("tradeforge.workspace.source", "DUKASCOPY_SAVED");
    localStorage.setItem("tradeforge.workspace.timeframe", "M5");
    localStorage.setItem("tradeforge.workspace.chart-comparison", "none");
  });

  await page.setViewportSize({ width: 1440, height: 960 });
  await page.goto("/");
  await page.getByLabel("Resume saved replay").selectOption("panel-session");

  const core = page.locator(".terminal-chart-zone");
  const dock = page.locator(".terminal-dock");
  const splitter = page.getByRole("separator", { name: "Resize inspector panel" });

  await expect(splitter).toBeVisible();
  await expect(page.locator(".cutoff-readout time")).toHaveAttribute("datetime", cutoffIso);
  await expect(page.locator(".archive-replay-readout time").first()).toHaveAttribute("datetime", inspectedIso);
  await expect(drawingLayer(page, '00000000-0000-4000-8000-000000000123')).toHaveCount(1);

  const initialCore = (await core.boundingBox())!;
  const initialDock = (await dock.boundingBox())!;
  expect(initialDock.x).toBeGreaterThan(initialCore.x);

  // Drag splitter left by 120px to widen right-docked inspector
  const splitBox = (await splitter.boundingBox())!;
  const cx = splitBox.x + splitBox.width / 2;
  const cy = splitBox.y + splitBox.height / 2;
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  await page.mouse.move(cx - 120, cy, { steps: 6 });
  await page.mouse.up();

  await expect.poll(async () => (await dock.boundingBox())!.width).toBeGreaterThan(initialDock.width + 90);
  const draggedVal = Number(await splitter.getAttribute("aria-valuenow"));

  // Keyboard resize (+Shift+ArrowLeft -> wider by 48, ArrowRight -> narrower by 16) without stepping replay
  await splitter.focus();
  await page.keyboard.press("Shift+ArrowLeft");
  await expect(splitter).toHaveAttribute("aria-valuenow", String(Math.min(640, draggedVal + 48)));
  await expect(page.locator(".cutoff-readout time")).toHaveAttribute("datetime", cutoffIso);
  await page.keyboard.press("Home");
  await expect(splitter).toHaveAttribute("aria-valuenow", "220");
  await page.keyboard.press("End");
  const endVal = Number(await splitter.getAttribute("aria-valuenow"));
  expect(endVal).toBeGreaterThanOrEqual(480);

  // Switch dock to left and reload to check persistence
  await page.getByText("Layout",{exact:true}).click();
  await page.getByRole("button", { name: "Dock inspector left" }).click();
  await page.getByText("Layout",{exact:true}).click();
  await expect.poll(async () => {
    const c = (await core.boundingBox())!;
    const d = (await dock.boundingBox())!;
    return d.x + d.width <= c.x;
  }).toBe(true);

  await page.reload();
  await page.getByLabel("Resume saved replay").selectOption("panel-session");
  await expect.poll(async () => {
    const c = (await core.boundingBox())!;
    const d = (await dock.boundingBox())!;
    return d.x + d.width <= c.x;
  }).toBe(true);
  expect(Number(await splitter.getAttribute("aria-valuenow"))).toBe(endVal);

  // Resize desktop window narrower (860px) -> saved dock width clamps so chart core stays >= 360px and price scale fits
  await page.setViewportSize({ width: 860, height: 780 });
  await expect.poll(async () => (await core.boundingBox())!.width).toBeGreaterThanOrEqual(360);
  const clampedDock = (await dock.boundingBox())!;
  expect(clampedDock.width).toBeLessThan(endVal);
  const narrowCore = (await core.boundingBox())!;
  expect(narrowCore.x + narrowCore.width).toBeLessThanOrEqual(860);

  // Back to desktop 1440: test Collapse -> Restore -> Reset layout
  await page.setViewportSize({ width: 1440, height: 960 });
  await page.getByText("Layout",{exact:true}).click();
  await page.getByRole("checkbox", { name: "Show Evidence Inspector" }).uncheck();
  await expect(dock).toBeHidden();
  await expect(splitter).toBeHidden();
  await page.reload();
  await expect(dock).toBeHidden();
  await page.getByText("Layout",{exact:true}).click();
  await page.getByRole("checkbox", { name: "Show Evidence Inspector" }).check();
  await page.getByRole("button", { name: "Close layout" }).click();
  await page.getByLabel("Resume saved replay").selectOption("panel-session");
  await expect(dock).toBeVisible();
  await expect(page.locator(".cutoff-readout time")).toHaveAttribute("datetime", cutoffIso);

  await page.getByRole("button", { name: "Layout", exact:true }).click();
  await page.getByRole("button", { name: "Reset layout" }).click();
  await page.getByRole("button", { name: "Close layout" }).click();
  await expect(splitter).toHaveAttribute("aria-valuenow", "320");
  await expect.poll(async () => {
    const c = (await core.boundingBox())!;
    const d = (await dock.boundingBox())!;
    return d.x > c.x;
  }).toBe(true);

  // Phone viewport (390x844): price scale, inspected candle, drawings, and cutoff stay intact
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(splitter).toBeHidden();
  const phoneChart = await page.getByRole("region", { name: "Primary chart" }).boundingBox();
  expect(phoneChart!.width).toBeGreaterThan(220);
  expect(phoneChart!.x + phoneChart!.width).toBeLessThanOrEqual(390);
  await expect(drawingLayer(page, '00000000-0000-4000-8000-000000000123')).toHaveCount(1);

  await page.getByRole("button", { name: "Inspect evidence" }).click();
  await expect(page.locator(".cutoff-readout time")).toHaveAttribute("datetime", cutoffIso);
  await expect(page.locator(".archive-replay-readout time").first()).toHaveAttribute("datetime", inspectedIso);
});

async function dragPanel(page:Page,handle:Locator,dx:number,dy:number) {
  await handle.scrollIntoViewIfNeeded();
  const box=(await handle.boundingBox())!;
  const x=box.x+box.width/2,y=box.y+box.height/2;
  await page.mouse.move(x,y);
  await page.mouse.down();
  await page.mouse.move(x+dx,y+dy,{steps:5});
  await page.mouse.up();
}

test('bottom panels retain independent heights and widths through reload and reset',async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','DEMO');
  });
  await page.goto('/');
  const names=['Watchlist','Sessions','Bar Replay','Indicators'];
  const tile=(name:string)=>page.getByRole('region',{name:name+' panel',exact:true});
  const chart=page.locator('.terminal-chart-zone');
  const originalChart=await chart.elementHandle();
  const chartBounds=await chart.boundingBox();
  const inspector=tile('Evidence Inspector');
  const inspectorBounds=await inspector.boundingBox();
  const indicators=tile('Indicators');
  const indicatorsBefore=(await indicators.boundingBox())!;
  const indicatorGrip=page.getByRole('separator',{name:'Resize Indicators height',exact:true});
  await dragPanel(page,indicatorGrip,0,-64);
  await expect.poll(async()=>(await inspector.boundingBox())!.height).toBe(inspectorBounds!.height-64);
  expect((await indicators.boundingBox())!.y).toBe(indicatorsBefore.y-64);
  expect(await chart.boundingBox()).toEqual(chartBounds);
  await dragPanel(page,indicatorGrip,0,64);
  await expect.poll(()=>inspector.boundingBox()).toEqual(inspectorBounds);
  for(const [i,name] of names.entries()) {
    const before=(await tile(name).boundingBox())!.width;
    const handle=page.getByRole('separator',{name:'Resize '+name+' width',exact:true});
    await dragPanel(page,handle,i===3?-28:28,0);
    await expect.poll(async()=>Math.abs((await tile(name).boundingBox())!.width-before-28)).toBeLessThanOrEqual(1);
  }
  const row=page.locator('.workspace-bottom-panels');
  const initial=(await row.boundingBox())!.height;
  const heights=()=>Promise.all(names.map(async name=>(await tile(name).boundingBox())!.height));
  const expected=await heights();
  const otherBounds=await Promise.all(names.map(name=>tile(name).boundingBox()));
  const gap=(await row.boundingBox())!.y-chartBounds!.y-chartBounds!.height;
  async function checkClearance(){
    const boxes=await Promise.all(names.map(name=>tile(name).boundingBox()));
    for(const [pane,original] of [[chart,chartBounds!],[inspector,inspectorBounds!]] as const){
      const highest=Math.min(...boxes.filter(b=>b!.x<original.x+original.width&&b!.x+b!.width>original.x).map(b=>b!.y));
      await expect.poll(async()=>{
        const bounds=(await pane.boundingBox())!;
        return bounds.y+bounds.height;
      }).toBeCloseTo(highest-gap,0);
    }
  }
  for(const [index,increase] of [16,24,64,-32].entries()){
    const handle=page.getByRole('separator',{name:'Resize '+names[index]+' height',exact:true});
    const grip=(await handle.boundingBox())!;
    const x=grip.x+grip.width/2,y=grip.y+grip.height/2;
    await page.mouse.move(x,y);
    await page.mouse.down();
    await page.mouse.move(x,y-increase,{steps:5});
    await checkClearance();
    for(const [i,name] of names.entries()){
      if(i!==index)expect(await tile(name).boundingBox()).toEqual(otherBounds[i]);
    }
    await page.mouse.up();
    otherBounds[index]=await tile(names[index]).boundingBox();
    expect(await handle.evaluate(el=>{
      const box=el.getBoundingClientRect();
      return el===document.elementFromPoint(box.x+box.width/2,box.y+box.height/2);
    })).toBe(true);
    expected[index]=Math.round(expected[index])+increase;
    await expect.poll(heights).toEqual([...expected]);
  }
  await expect.poll(async()=>(await row.boundingBox())!.height).toBe(initial);
  await checkClearance();
  expect(await originalChart!.evaluate(el=>el===document.querySelector('.terminal-chart-zone'))).toBe(true);
  const saved=await Promise.all(names.map(async name=>(await tile(name).boundingBox())!.width));
  await page.reload();
  for(const [i,name] of names.entries())await expect.poll(async()=>(await tile(name).boundingBox())!.width).toBeCloseTo(saved[i],0);
  await expect.poll(heights).toEqual(expected);
  await checkClearance();
  await page.getByRole('button',{name:'Layout',exact:true}).click();
  await expect(page.getByLabel('Indicators size',{exact:true})).toHaveValue(String(Math.round(saved[3])));
  await page.getByRole('button',{name:'Reset layout',exact:true}).click();
  await expect(page.getByLabel('Indicators size',{exact:true})).toHaveValue('auto');
  await expect.poll(async()=>(await row.boundingBox())!.height).toBeCloseTo(initial,0);
});

for(const viewport of [{width:1210,height:546},{width:1280,height:720}]){
  test('closing Evidence Inspector keeps the candle plot usable at '+viewport.width+'×'+viewport.height,async({page})=>{
    await page.setViewportSize(viewport);
    await page.addInitScript(()=>{
      localStorage.setItem('tradeforge.workspace.page','terminal');
      localStorage.setItem('tradeforge.workspace.source','DEMO');
    });
    await page.goto('/');
    await page.getByRole('button',{name:'Close Bar Replay',exact:true}).click();
    const indicators=page.getByRole('region',{name:'Indicators panel',exact:true});
    const grip=page.getByRole('separator',{name:'Resize Indicators height',exact:true});
    const plot=page.locator('.primary-chart .chart-input');
    await expect(plot).toBeVisible();
    await grip.press('End');
    const expanded=(await indicators.boundingBox())!;
    const originalPlot=(await plot.boundingBox())!;
    await page.getByRole('button',{name:'Close Evidence Inspector',exact:true}).click();
    async function checkClosed(){
      await expect.poll(async()=>(await plot.boundingBox())!.height).toBeGreaterThanOrEqual(originalPlot.height-1);
      expect((await plot.boundingBox())!.width).toBeGreaterThan(originalPlot.width);
      const chart=(await page.locator('.terminal-chart-zone').boundingBox())!;
      const bottom=(await indicators.boundingBox())!;
      expect(bottom.y).toBeGreaterThanOrEqual(chart.y+chart.height);
      expect(bottom.height).toBeLessThan(expanded.height);
    }
    await checkClosed();
    await page.reload();
    await expect(plot).toBeVisible();
    await checkClosed();
    await page.getByRole('button',{name:'Layout',exact:true}).click();
    await page.getByRole('checkbox',{name:'Show Evidence Inspector'}).check();
    await page.getByRole('button',{name:'Close layout'}).click();
    await expect.poll(async()=>(await indicators.boundingBox())!.height).toEqual(expanded.height);
  });
}

test('stacked panels resize by height with pointer and keyboard',async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await page.addInitScript(()=>{localStorage.setItem('tradeforge.workspace.page','terminal')});
  await page.goto('/');
  await page.getByRole('button',{name:'Layout',exact:true}).click();
  await page.getByLabel('Sessions position',{exact:true}).selectOption('side');
  await page.getByRole('button',{name:'Close layout'}).click();
  const session=page.locator('.tile-sessions'), inspector=page.locator('.tile-inspector');
  const handle=page.getByRole('separator',{name:'Resize Sessions height',exact:true});
  const initial=(await session.boundingBox())!,other=(await inspector.boundingBox())!;
  await dragPanel(page,handle,0,34);
  await expect.poll(async()=>(await session.boundingBox())!.height).toBeCloseTo(initial.height+34,0);
  expect((await inspector.boundingBox())!.height).toBeCloseTo(other.height,0);
  expect((await inspector.boundingBox())!.width).toBe(other.width);
  await handle.press('ArrowUp');
  await expect.poll(async()=>(await session.boundingBox())!.height).toBeCloseTo(initial.height+18,0);
  await page.setViewportSize({width:390,height:844});
  const phone=page.getByRole('separator',{name:'Resize Watchlist height',exact:true});
  const watch=page.locator('.tile-watchlist');
  await phone.scrollIntoViewIfNeeded();
  const original=(await watch.boundingBox())!;
  await dragPanel(page,phone,0,-38);
  await expect.poll(async()=>(await watch.boundingBox())!.height).toBeCloseTo(original.height-38,0);
  expect((await watch.boundingBox())!.width).toBe(original.width);
  await page.reload();
  await expect.poll(async()=>(await watch.boundingBox())!.height).toBeCloseTo(original.height-38,0);
});

test('dragging a compressed row preserves the widths of unrelated panels',async({page})=>{
  await page.setViewportSize({width:1024,height:768});
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    for(const [id,size] of Object.entries({watchlist:600,sessions:400,replay:400,indicators:600}))
      localStorage.setItem('tradeforge.workspace.panel-'+id+'-size',String(size));
  });
  await page.goto('/');
  const tiles=page.locator('.workspace-bottom-panels .workspace-tile');
  await expect(tiles).toHaveCount(4);
  const widths=()=>tiles.evaluateAll(els=>els.map(el=>el.getBoundingClientRect().width));
  const before=await widths();
  await dragPanel(page,page.getByRole('separator',{name:'Resize Watchlist width',exact:true}),12,0);
  const after=await widths();
  for(const [i,delta] of [12,-12,0,0].entries())
    expect(Math.abs(after[i]-before[i]-delta)).toBeLessThanOrEqual(1);
});

test('a previous shared height remains the default until each panel is resized',async({page})=>{
  await page.setViewportSize({width:1440,height:900});
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.bottom-row-height','240');
  });
  await page.goto('/');
  const panels=page.locator('.workspace-bottom-panels .workspace-tile');
  const heights=()=>panels.evaluateAll(els=>els.map(el=>el.getBoundingClientRect().height));
  await expect.poll(heights).toEqual([240,240,240,240]);
  const handle=page.getByRole('separator',{name:'Resize Sessions height',exact:true});
  await handle.press('ArrowDown');
  await expect.poll(heights).toEqual([240,224,240,240]);
  await page.reload();
  await expect.poll(heights).toEqual([240,224,240,240]);
});
