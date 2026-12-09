import {openInspector} from './inspector';
import { drawingLayer, selectedDrawing, selectDrawing } from './drawing-layers.mjs';
import {installProbe} from './workspace-probe';
import {expect, test, type Page} from '@playwright/test';
import type {Candle, ReplaySession, Timeframe} from '../src/types';

const start = Date.parse('2026-01-05T06:00:00Z') / 1000;
const partition = {id:'frozen-test-partition',sha256:'f'.repeat(64)};
const stamp = (time: number) => new Date(time * 1000).toISOString();

function capture(rangeStart = start): ReplaySession {
  const bar = (minute: number, release: number, price: number): Candle => ({
    time:rangeStart+minute*60, available_at:rangeStart+release*60,
    open:price,high:price+.001,low:price-.001,close:price+.0001,
    availability_basis:'ARCHIVE_SUPPLIED',source_partition_indexes:[0],
  });
  const metadata = {
    source:'DUKASCOPY_SAVED' as const, synthetic:false, feed_id:'fixture-feed', price_basis:'BID',
    partitions:[partition], latest_unconfirmed:false,
    coverage:{start:rangeStart,end:rangeStart+1020,slot_start:rangeStart,slot_end:rangeStart+900,
      gaps:[],duplicate_bars:0,truncated:false},
  };
  const candles = [bar(0,15,1.13),bar(5,10,1.14),bar(10,15,1.15)];
  return {
    id:'archive-'+rangeStart,
    request:{start:rangeStart,end:rangeStart+1020,window_bars:5000},
    market:{...metadata,candles,replay_cutoffs:[rangeStart+600,rangeStart+900,rangeStart+900]},
    views:{
      '2':{...metadata,symbol:'GBPUSD',timeframe:'M5',candles:[bar(0,5,1.30),bar(10,15,1.31)],
        coverage:{...metadata.coverage,gaps:[{start:rangeStart+300,end:rangeStart+600}]}},
      '3':{symbol:'USDJPY',timeframe:'M5',error:'No verified archive for this pane'},
      '4':{...metadata,symbol:'XAUUSD',timeframe:'M5',candles:[bar(0,5,2013),bar(5,15,2014),bar(10,15,2015)]},
    },
    checkpoint:null,
  };
}

async function openArchive(page: Page, preferences: Record<string,string> = {}) {
  await page.addInitScript(preferences => {
    for (const [setting,value] of Object.entries({
      source:'DUKASCOPY_SAVED', timeframe:'M5','chart-views':'4','chart-comparison':'none','link-replay':'off',
      'view-2-symbol':'GBPUSD','view-3-symbol':'USDJPY','view-4-symbol':'XAUUSD',
      'secondary-timeframe':'M5','view-3-frame':'M5','view-4-frame':'M5',...preferences,
    })) localStorage.setItem('tradeforge.workspace.'+setting,value);
    if (sessionStorage.getItem('different-replay-layout')) localStorage.setItem('tradeforge.workspace.chart-views','1');
  },preferences);
  await page.route('**/research/api/market/candles?*', route => route.fulfill({
    status:404,json:{detail:'Archive preview unavailable'},
  }));
  await page.goto('/');
  const menu=page.getByRole('button',{name:'Open navigation'});
  if(await menu.isVisible())await menu.click();
  await page.getByRole('button',{name:'Market Terminal',exact:true}).press('Enter');
}

async function openRange(page:Page, day = '2026-01-05', minutes = 17) {
  const until=stamp(Date.parse(day+'T06:00Z')/1000+minutes*60);
  await page.getByLabel('From UTC',{exact:true}).fill(day);
  await page.getByLabel('Until UTC (exclusive)',{exact:true}).fill(until.slice(0,10));
  await page.getByLabel('From time (UTC)',{exact:true}).fill('06:00');
  await page.getByLabel('Until time (UTC)',{exact:true}).fill(until.slice(11,16));
  await page.getByRole('button',{name:'Load saved range'}).press('Enter');
}

test('completed London range rewinds its high to the original unswept price',async({page})=>{
  const session=capture();
  await page.route('**/research/api/replay/sessions',route=>route.fulfill({status:201,json:session}));
  await openArchive(page,{'session-v1-london':'06:05-06:10','levels-v1-london':'on'});
  await openRange(page);
  await page.getByRole('button',{name:'Freeze range for replay'}).click();
  const sessions=page.locator('details').filter({has:page.locator('summary').filter({hasText:/^Sessions ·/})}).last();
  await sessions.locator('summary').first().click();
  const text=sessions.getByText(/London high · 1.14100/);
  await expect(text).toContainText('Pierced without reclaim');
  await page.getByRole('region',{name:'Historical replay'}).getByRole('button',{name:'Restart',exact:true}).click();
  await expect(text).toContainText('Active');
});

test('inspects and restores the selected frozen candle without exposing out-of-cutoff bars',async({page})=>{
  const session = capture();
  const captured = Promise.withResolvers<void>();
  const respond = Promise.withResolvers<void>();
  await page.route('**/research/api/replay/sessions', async route=>{
    const body = route.request().postDataJSON();
    captured.resolve();
    expect(body).toMatchObject({
      start,end:start+1020,window_bars:5000,
      views:[
        {view:'2',symbol:'GBPUSD',timeframe:'M5' satisfies Timeframe},
        {view:'3',symbol:'USDJPY',timeframe:'M5' satisfies Timeframe},
        {view:'4',symbol:'XAUUSD',timeframe:'M5' satisfies Timeframe},
      ],
    });
    await respond.promise;
    await route.fulfill({status:201,json:session});
  });
  await page.route('**/research/api/replay/sessions?*',route=>route.fulfill({
    json:session.checkpoint?[{id:session.id,position:session.checkpoint.position,updated_at:stamp(start)}]:[],
  }));
  await page.route('**/replay/sessions/'+session.id,route=>route.fulfill({json:session}));
  await page.route('**/replay/sessions/'+session.id+'/checkpoint',route=>{
    session.checkpoint=route.request().postDataJSON();
    expect(session.checkpoint).toEqual({position:0,bookmarks:[],selected:null});
    return route.fulfill({json:{ok:true}});
  });
  await openArchive(page);
  await openRange(page);
  const freeze=page.getByRole('button',{name:'Freeze range for replay'});
  await expect(freeze).toBeEnabled();
  try {
    await freeze.press('Enter');
    await captured.promise;
    await expect(freeze).toBeDisabled();
    await expect(page.getByText('Freezing selected range…')).toBeVisible();
  } finally { respond.resolve(); }

  await openInspector(page, 'Provenance');
  const coverage=page.getByRole('region',{name:'Frozen replay coverage'});
  await expect(coverage.getByText('Partial coverage · 1 UTC gap')).toBeVisible();
  await expect(coverage.getByText('No verified archive for this pane')).toBeVisible();
  await expect(page.getByRole('region',{name:'Chart view 3'})).toContainText('No verified archive');
  const picker=page.getByRole('combobox',{name:'Inspection pane'});
  const edge=coverage.getByText('Partial edge coverage',{exact:true}).first();
  await edge.press('Enter');
  await expect(edge.locator('..').locator('time').last()).toHaveAttribute('dateTime',stamp(start+900));
  await openInspector(page, 'Evidence');
  await expect(picker).toBeFocused();
  await picker.press('End');
  await expect(picker).toHaveValue('4');
  const slider=page.getByRole('slider',{name:'Inspect candle'});
  await slider.press('ArrowLeft');
  await expect(slider).toHaveAttribute('aria-valuetext',stamp(start+300));
  const selected=page.getByRole('region',{name:'Selected candle',exact:true});
  await expect(selected.getByLabel('Selected candle OHLC')).toContainText('2014.000');
  await selected.getByText('Selected candle source',{exact:true}).press('Enter');
  await expect(selected.getByText('SHA-256 '+partition.sha256)).toBeVisible();

  const controls=page.getByLabel('Historical replay',{exact:true});
  await controls.getByRole('button',{name:'Restart',exact:true}).press('Enter');
  await expect(picker).toHaveValue('4');
  await expect(selected).toContainText('The selected candle is beyond the replay cutoff.');
  await expect(selected.getByLabel('Selected candle OHLC')).toHaveCount(0);
  const primary=page.getByRole('region',{name:'Primary chart',exact:true});
  await primary.getByRole('button',{name:'Chart legend',expanded:false}).click();
  await expect(primary.getByLabel('Chart data')).toContainText('1.14010');
  await controls.getByRole('button',{name:'Save replay position'}).press('Enter');
  await expect(controls.getByText('Replay position saved')).toBeVisible();

  await page.evaluate(()=>sessionStorage.setItem('different-replay-layout','yes'));
  await page.reload();
  const layout=page.getByRole('combobox',{name:'Chart layout',exact:true});
  await expect(layout).toHaveValue('1');
  await page.getByRole('combobox',{name:'Resume saved replay'}).press('End');
  await expect(layout).toHaveValue('4');
  await openInspector(page, 'Evidence');
  await expect(picker).toHaveValue('primary');
  await expect(page.getByRole('combobox',{name:'H1 chart pane'}).locator('option[value="2"]')).toHaveText(/GBPUSD/);
  await expect(selected).toContainText('1.14010');
  await controls.getByRole('button',{name:'Last candle'}).press('Enter');
  await picker.selectOption('4');
  await slider.press('ArrowLeft');
  await expect(slider).toHaveAttribute('aria-valuetext',stamp(start+300));
  await expect(selected.getByLabel('Selected candle OHLC')).toContainText('2014.000');
});

test('discards an old capture after the operator leaves and returns to the same scope',async({page})=>{
  const session = capture();
  const requested = Promise.withResolvers<void>();
  const publish = Promise.withResolvers<void>();
  await page.route('**/research/api/replay/sessions',async route=>{
    requested.resolve();
    await publish.promise;
    await route.fulfill({status:201,json:session});
  });
  await openArchive(page);
  await openRange(page);
  const freeze=page.getByRole('button',{name:'Freeze range for replay'});
  try{
    await freeze.press('Enter');
    await requested.promise;
    const layout=page.getByRole('combobox',{name:'Chart layout'});
    await layout.press('Home');
    await expect(layout).toHaveValue('1');
    await layout.press('End');
    await expect(layout).toHaveValue('4');
    await expect(freeze).toBeEnabled();
  }finally {publish.resolve();}
  await page.unrouteAll({behavior:'wait'});
  await expect(page.getByLabel('Frozen replay coverage')).toHaveCount(0);
  await expect(freeze).toBeEnabled();

  await page.route('**/research/api/replay/sessions',route=>route.fulfill({
    status:422,json:{detail:'Select a replay range of at most 5,000 bars per pane.'},
  }));
  await freeze.press('Enter');
  await expect(page.getByRole('alert').filter({hasText:'Select a replay range of at most 5,000 bars per pane.'})).toBeVisible();
  await expect(freeze).toBeEnabled();
});

test('reports existing analysis limits without submitting out-of-bounds overlays',async({page})=>{
  const session=capture();
  const count=2001;
  const interval=300;
  const end=start+count*interval;
  const candles=Array.from({length:count},(_,index)=>({
    ...session.market.candles[0],time:start+index*interval,available_at:start+(index+1)*interval,
  }));
  session.request={...session.request,end};
  session.market={...session.market,candles,replay_cutoffs:candles.map(bar=>bar.available_at),
    coverage:{...session.market.coverage!,end,slot_end:end}};
  session.views.comparison={...session.market,symbol:'GBPUSD',timeframe:'M5',
    partitions:Array.from({length:51},(_,index)=>({...partition,id:'comparison-'+index}))};
  await page.route('**/research/api/replay/sessions',route=>route.fulfill({status:201,json:session}));
  const indicatorLengths: number[]=[];
  let smtRequests=0;
  await page.route('**/indicators/evaluate',route=>{
    indicatorLengths.push(route.request().postDataJSON().candles.length);
    return route.fulfill({json:{results:[]}});
  });
  await page.route('**/indicators/smt',route=>{
    smtRequests++;
    return route.fulfill({json:{events:[],alerts:[]}});
  });
  await page.route('**/indicators/smt/strict',route=>{
    smtRequests++;
    return route.fulfill({status:400,json:{detail:'Unexpected out-of-bounds SMT request'}});
  });

  await openArchive(page, {indicator:'ema','chart-comparison':'GBPUSD'});
  await openRange(page, '2026-01-05', count*5);
  await page.getByRole('button',{name:'Freeze range for replay'}).press('Enter');
  await page.getByRole('button',{name:'Indicators & layers',exact:true}).click();
  await expect(page.getByText('Indicators unavailable at this cutoff. Evaluation accepts up to 2,000 candles.')).toBeVisible();
  await page.getByRole('button',{name:'Close Indicators & layers',exact:true}).click();
  await openInspector(page, 'Evidence');
  await expect(page.getByText('SMT overlay unavailable. Each archive must contain at most 2,000 candles.')).toBeVisible();
  await page.getByText('SMT monitor',{exact:true}).press('Enter');
  await page.getByRole('combobox',{name:'SMT evidence mode'}).press('End');
  await expect(page.getByText('Strict SMT unavailable. Each archive must contain at most 50 source partitions.')).toBeVisible();
  expect(indicatorLengths).toEqual([]);
  expect(smtRequests).toBe(0);

  await page.getByRole('slider',{name:'Replay timeline'}).press('Home');
  await expect.poll(()=>indicatorLengths).toEqual([1]);
  expect(smtRequests).toBe(0);
});


test('duplicate frozen markets share revisions while selection, undo and late candle visibility stay with the pane',async({page})=>{
  const session=capture();
  session.views['2']={...session.market,symbol:'EURUSD',timeframe:'M5'};
  await page.route('**/research/api/replay/sessions',route=>route.fulfill({status:201,json:session}));
  const seed={id:'00000000-0000-4000-8000-000000000001',kind:'horizontal',label:'Late source bar',
    anchors:[{time:start,price:'1.14010'}],color:'#ab639e',visible:true,locked:false,created_at:start,updated_at:start};
  let scene={schema_version:1,revision:1,items:[seed]};
  const pending=Promise.withResolvers<void>();
  const release=Promise.withResolvers<void>();
  await page.route('**/research/api/drawings?**',async route=>{
    if(new URL(route.request().url()).searchParams.get('scope')!=='DUKASCOPY_SAVED:EURUSD:M5'){
      await route.fulfill({json:{schema_version:1,revision:0,items:[]}});return;
    }
    if(route.request().method()==='POST'){
      const update=route.request().postDataJSON();
      expect(update.revision).toBe(scene.revision);
      scene={...update,revision:scene.revision+1};
      if(scene.revision===2){pending.resolve();await release.promise;}
    }
    await route.fulfill({json:scene});
  });
  await openArchive(page);
  await openRange(page);
  await page.getByRole('button',{name:'Freeze range for replay'}).click();
  const inspected=page.getByLabel('Inspection pane');
  await expect(inspected).toHaveValue('primary');
  await openInspector(page, 'Drawing layers');
  await selectDrawing(page, seed.id);
  const undo=page.getByRole('button',{name:'Undo drawing edit'});
  try {
    await page.getByRole('button',{name:'Duplicate drawing'}).click();
    await pending.promise;
    await openInspector(page, 'Evidence');
    await inspected.selectOption('2');
    await expect(selectedDrawing(page)).toHaveCount(0);
    await openInspector(page, 'Drawing layers');
    await selectDrawing(page, seed.id);
  }finally{release.resolve();}
  const copy=scene.items[1].id;
  await expect(drawingLayer(page, copy)).toHaveCount(1);
  await expect(selectedDrawing(page)).toHaveAttribute('data-drawing-id', seed.id);
  await expect(undo).toBeDisabled();
  await openInspector(page, 'Evidence');
  await inspected.selectOption('primary');
  await expect(selectedDrawing(page)).toHaveAttribute('data-drawing-id', copy);
  await openInspector(page, 'Drawing layers');
  await undo.click();
  await expect(drawingLayer(page, copy)).toHaveCount(0);
  await openInspector(page, 'Evidence');
  await inspected.selectOption('2');
  await expect(selectedDrawing(page)).toHaveAttribute('data-drawing-id', seed.id);

  const painted=async (region:string)=>page.getByRole('region',{name:region,exact:true}).locator('canvas').evaluateAll(canvases=>
    canvases.some(node=>{
      const canvas=node as HTMLCanvasElement;
      if(!canvas.width||!canvas.height)return false;
      const pixels=canvas.getContext('2d')!.getImageData(0,0,canvas.width,canvas.height).data;
      for(let i=0;i<pixels.length;i+=4)if(pixels[i]===171&&pixels[i+1]===99&&pixels[i+2]===158)return true;
      return false;
    }));
  const controls=page.getByLabel('Historical replay',{exact:true});
  for(const [action,visible] of [['',true],['Restart',false],['Next candle',true]] as const){
    if(action)await controls.getByRole('button',{name:action,exact:true}).click();
    for(const pane of ['Primary chart','Chart view 2'])await expect.poll(()=>painted(pane)).toBe(visible);
  }

  const timeline=controls.getByRole('slider',{name:'Replay timeline'});
  const position=await timeline.inputValue();
  await openInspector(page, 'Drawing layers');
  await page.getByRole('button',{name:'Focus on Late source bar'}).click();
  await expect(page.locator('[aria-label="Chart view 2"] .chart-input')).toBeFocused();
  await expect(timeline).toHaveValue(position);
  await page.getByRole('button',{name:'Draw',exact:true}).click();
  await expect(page.locator('[aria-label="Chart view 2"] .drawing-prompt')).toBeVisible();
  await page.getByTitle('Place horizontal level (Alt+H)').click();
  await expect(inspected).toHaveValue('primary');
  await expect(page.locator('.drawing-prompt')).toHaveCount(1);
  await page.keyboard.press('Escape');
  await expect(page.locator('.drawing-prompt')).toHaveCount(0);
});

test('inspects the comparison candle without targeting another pane’s drawing book',async({page})=>{
  const session=capture();
  session.views.comparison=session.views['2'];
  await page.route('**/research/api/replay/sessions',route=>route.fulfill({status:201,json:session}));
  await openArchive(page,{'chart-comparison':'GBPUSD'});
  await openRange(page);
  await page.getByRole('button',{name:'Freeze range for replay'}).click();
  await openInspector(page, 'Evidence');
  const pane=page.getByRole('combobox',{name:'Inspection pane'});
  await pane.selectOption('comparison');
  await expect(pane).toHaveValue('comparison');
  const selected=page.getByRole('region',{name:'Selected candle',exact:true});
  await expect(selected.getByLabel('Selected candle OHLC')).toContainText(/1\.3[01]000/);
  await expect(page.locator('#terminal-drawings .inspector-settings > summary')).toHaveCount(0);
  await pane.selectOption('primary');
  await expect(page.locator('#terminal-drawings .inspector-settings > summary')).toBeVisible();
});


test('workspace surfaces preserve the cutoff and never publish a drawing or decision on inspection',async({page})=>{
  const session=capture();
  await page.route('**/research/api/replay/sessions',route=>route.fulfill({status:201,json:session}));
  await openArchive(page);
  await openRange(page);
  await page.getByRole('button',{name:'Freeze range for replay'}).click();
  const timeline=page.getByLabel('Replay timeline');
  await expect(timeline).toBeVisible();
  await timeline.fill("0");
  const position=await timeline.inputValue();
  const writes:string[]=[];
  page.on('request',request=>{
    const path=new URL(request.url()).pathname;
    if(request.method()==='POST' && /\/(drawings|chart-snapshots|trades|journal)$/.test(path))writes.push(path);
  });
  for(const [button,title] of [['Indicators & layers','Indicators & layers'],['Sessions','Session settings'],['Record decision','Record decision']]){
    const trigger=page.getByRole('button',{name:button,exact:true});
    await trigger.press('Enter');
    await expect(page.getByRole('dialog',{name:title,exact:true})).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(trigger).toBeFocused();
    await expect(timeline).toHaveValue(position);
  }
  await page.setViewportSize({width:390,height:844});
  const inspect=page.getByRole('button',{name:'Inspect evidence'});
  await inspect.press('Enter');
  const sheet=page.getByRole('dialog',{name:'Inspector',exact:true});
  await expect(sheet).toBeVisible();
  await sheet.getByLabel('Inspection pane').selectOption('2');
  await expect(sheet.getByLabel('Selected candle',{exact:true})).toContainText('1.30010');
  await page.keyboard.press('Escape');
  await expect(sheet.getByRole('dialog',{name:'Evidence settings'})).toBeHidden();
  await page.keyboard.press('Escape');
  await expect(inspect).toBeFocused();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  expect(writes).toEqual([]);
});


async function reviewReplay(page:Page,session=capture()){
  await page.route('**/research/api/replay/sessions',route=>route.fulfill({status:201,json:session}));
  await openArchive(page);
  await openRange(page);
  await page.getByRole('button',{name:'Freeze range for replay'}).click();
  await expect(page.getByLabel('Replay timeline')).toBeVisible();
  await page.route('**/research/api/chart-snapshots',route=>{
    const ref=route.request().postDataJSON().decision_replay;
    return route.fulfill({status:201,json:{id:'capture-'+ref.time}});
  });
}

async function attachDecision(page:Page){
  await page.getByRole('button',{name:'Record decision',exact:true}).click();
  const drawer=page.getByRole('dialog',{name:'Record decision'});
  await drawer.getByRole('button',{name:'Attach chart capture'}).click();
  await expect(drawer.getByLabel('Reason to pass')).toBeVisible();
  return drawer;
}

for(const scenario of ['other decision','late rejection','same draft edit']){
  test('decision response belongs to its submitted draft: '+scenario,async({page})=>{
    await reviewReplay(page);
    const received=Promise.withResolvers<void>(),release=Promise.withResolvers<void>();
    const writes:{snapshot_id:string;content:string}[]=[];
    let requests=0,reads=0,paper=0;
    page.on('request',r=>{if(r.method()==='POST'&&r.url().includes('/paper/'))paper++;});
    await page.route('**/research/api/journal',async route=>{
      if(route.request().method()==='GET'){reads++;return route.fulfill({json:[]});}
      const body=route.request().postDataJSON();
      if(++requests===1){received.resolve();await release.promise;
        if(scenario==='late rejection')return route.fulfill({status:503,json:{detail:'A unavailable'}});
      }
      writes.push(body);return route.fulfill({status:201,json:{id:'entry-'+requests}});
    });
    await page.getByRole('navigation',{name:'Inspector views'}).getByRole('button',{name:'Journal'}).click();
    await expect(page.locator("#terminal-journal")).toContainText("No journal entries");
    const slider=page.getByLabel('Inspect candle',{exact:true});
    await openInspector(page, 'Evidence');
    await slider.fill('0');const timeA=await slider.getAttribute('aria-valuetext');
    await openInspector(page, 'Journal');
    let drawer=await attachDecision(page);
    await drawer.getByLabel('Reason to pass').fill('Original reason A');
    await drawer.getByText('Save pass to journal',{exact:true}).click();await received.promise;
    let timeB=timeA;
    if(scenario!=='same draft edit'){
      await page.keyboard.press('Escape');await openInspector(page, 'Evidence');await slider.fill('1');timeB=await slider.getAttribute('aria-valuetext');
      expect(timeB).not.toBe(timeA);await openInspector(page, 'Journal');drawer=await attachDecision(page);
    }
    await drawer.getByLabel('Reason to pass').fill('New observation B');
    const done=page.waitForResponse(r=>r.url().endsWith('/journal')&&r.request().method()==='POST');
    const readsBeforeResponse=reads;
    release.resolve();await done;
    if(scenario!=='late rejection')await expect.poll(()=>reads).toBeGreaterThan(readsBeforeResponse);
    await expect(drawer.getByLabel('Reason to pass')).toHaveValue('New observation B');
    if(scenario==='same draft edit')await expect(drawer.getByRole('status').filter({hasText:'earlier text'})).toBeVisible();
    else await expect(drawer).not.toContainText(/Pass saved|A unavailable/);
    expect(writes.map(x=>x.snapshot_id)).toEqual(scenario==='late rejection'?[]:['capture-'+Date.parse(timeA!)/1000]);
    await drawer.getByText('Save pass to journal',{exact:true}).click();await expect(drawer).toContainText('Pass saved');
    expect(writes.at(-1)).toMatchObject({snapshot_id:'capture-'+Date.parse(timeB!)/1000,content:'New observation B'});
    expect(writes).toHaveLength(scenario==='late rejection'?1:2);expect(paper).toBe(0);
  });
}

test('numbered H1 decision keeps its own feed and basis',async({page})=>{
  const session=capture(),h1=session.views['2']!;
  if(!('candles' in h1))throw Error('Missing test lane');
  Object.assign(h1,{timeframe:'H1',feed_id:'peer-hour-export',price_basis:'ASK',
    candles:[{...h1.candles[0],time:start-3600,available_at:start}]});
  await reviewReplay(page,session);await openInspector(page, 'Evidence');await page.getByLabel('Inspection pane').selectOption('2');
  const snapshot=page.waitForRequest(r=>r.url().endsWith('/chart-snapshots')&&r.method()==='POST');
  const drawer=await attachDecision(page);
  expect((await snapshot).postDataJSON()).toMatchObject({symbol:'EURUSD',timeframe:'M5',decision_replay:{view:'2',time:start-3600}});
  await expect(drawer).toContainText('GBPUSD · H1');
  await expect(drawer.getByRole('button',{name:'Select plan levels'})).toBeDisabled();
  await expect(drawer.getByRole('button',{name:'Create trade plan'})).toHaveAccessibleDescription(/GBPUSD/);
  await drawer.getByText('Create trade plan',{exact:true}).click();
  await expect(page.getByLabel(/01 · Context/)).toHaveValue(/peer-hour-export · ASK/);
});

for(const populated of [true,false]){
  test('journal read recovers in place '+(populated?'with entries':'empty'),async({page})=>{
    await reviewReplay(page);
    let gets=0,writes=0,recover=false;
    const hold=Promise.withResolvers<void>(),started=Promise.withResolvers<void>();
    await page.route('**/research/api/journal',async route=>{
      if(route.request().method()!=='GET')writes++;
      if(!recover)return route.fulfill({status:503,json:{detail:'Journal storage unavailable'}});
      if(++gets===1){started.resolve();await hold.promise;return route.fulfill({json:[{id:'old',snapshot_id:'old',title:'Obsolete entry'}]});}
      return route.fulfill({json:populated?[{id:'J1',snapshot_id:'current',title:'Pinned decision'}]:[]});
    });
    const journal=page.locator('#terminal-journal');
    const open=page.getByRole('navigation',{name:'Inspector views'}).getByRole('button',{name:'Journal'});
    await open.click();await expect(journal.getByRole('alert')).toBeVisible();
    recover=true;await journal.getByRole('button',{name:'Retry journal'}).click({timeout:3000});await started.promise;
    await open.click();await expect(journal).toContainText(populated?'Pinned decision':'No journal entries');
    hold.resolve();await expect(journal.getByRole('alert')).toHaveCount(0);await expect(journal).not.toContainText('Obsolete');
    if(populated){
      await page.route('**/chart-snapshots/current',r=>r.fulfill({json:{symbol:'EURUSD',source:'DUKASCOPY_SAVED',timeframe:'M5',cutoff:start}}));
      await journal.getByRole('dialog',{name:'Journal settings'}).locator('summary').click();
      await expect(journal).toContainText('Frozen chart cutoff: '+new Date(start*1000).toISOString());
    }
    expect(writes).toBe(0);
  });
}

for(const width of [390,1280]){
  test('phone chart bounds from '+width,async({page},info)=>{
    await page.setViewportSize({width,height:width===390?844:800});
    await installProbe(page);
    const drawing={id:'00000000-0000-4000-8000-000000000046',kind:'horizontal',label:'Saved level',
      anchors:[{time:start,price:'1.14010'}],color:'#ab639e',visible:true,locked:false,created_at:start,updated_at:start};
    const writes:string[]=[];
    await page.route('**/research/api/drawings?**',route=>{
      if(route.request().method()==='POST')writes.push(route.request().url());
      return route.fulfill({json:{schema_version:1,revision:3,items:[drawing]}});
    });
    await reviewReplay(page);
    await page.getByRole('button',{name:'Drawing layers',exact:true}).click();
    await selectDrawing(page, drawing.id);
    if(width===390)await page.getByRole('button',{name:'Close Inspector'}).click();

    const plot=page.locator('.primary-chart .chart-input');
    const size=()=>plot.evaluate(host=>{
      const table=host.querySelector('table')!,scale=table.rows[0].cells[2];
      return {host:host.getBoundingClientRect().right,axis:scale.getBoundingClientRect().right,
        scale:scale.clientWidth,viewport:innerWidth};
    });
    const cutoff=await page.getByLabel('Replay timeline').inputValue();
    if(width!==390)await page.setViewportSize({width:390,height:844});
    await expect.poll(async()=>{const r=await size();return r.scale>0&&r.axis<=391&&Math.abs(r.host-r.axis)<3;}).toBe(true);
    const point=await page.evaluate(({selector,time,price})=>window.workspaceProbe.candlePoint(selector,time,price),
      {selector:'.primary-chart .chart-input',time:start+600,price:1.1501});
    expect(point.x).toBeGreaterThan(0);expect(point.x).toBeLessThan((await size()).axis-(await size()).scale);
    await expect(selectedDrawing(page)).toHaveAttribute('data-drawing-id', drawing.id);
    console.log('Phone plot settled',width,await size(),point);
    await openInspector(page, 'Evidence');await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog',{name:'Evidence settings'})).toBeHidden();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('button',{name:'Inspect evidence'})).toBeFocused();await expect(page.getByLabel('Replay timeline')).toHaveValue(cutoff!);
    expect(writes).toEqual([]);
    await page.screenshot({path:info.outputPath('phone.png')});
  });
}

test('primary decision levels cancel without writes and seed all three graphical prices',async({page})=>{
  await installProbe(page);await reviewReplay(page);
  await openInspector(page, 'Evidence');
  const pane=page.getByLabel('Inspection pane');
  await pane.selectOption('2');await pane.selectOption('primary');
  const shot=page.waitForRequest(r=>r.url().endsWith('/chart-snapshots')&&r.method()==='POST');
  await attachDecision(page);
  const ref=(await shot).postDataJSON().decision_replay;
  const writes:string[]=[];
  page.on('request',r=>{if(r.method()==='POST')writes.push(new URL(r.url()).pathname);});
  const action=(name:string)=>page.getByRole('button',{name,exact:true});
  const plot='.primary-chart .chart-input';
  async function pick(fraction:number){
    await page.locator(plot).scrollIntoViewIfNeeded();
    const point=await page.evaluate(({plot,fraction})=>window.workspaceProbe.drawingPoint(plot,.6,fraction),{plot,fraction});
    await page.mouse.click(point.x,point.y);return point.price;
  }
  await action('Select plan levels').click();await pick(.55);
  await action('Record decision').click();await action('Cancel level selection').click();
  expect(writes).toEqual([]);
  await action('Record decision').click();await action('Select plan levels').press('Enter');
  const prices=[];
  for(const fraction of [.55,.72,.27])prices.push(await pick(fraction));
  await action('Record decision').click();await action('Create trade plan').click();
  for(const [i,label] of ['Entry','Stop','Target'].entries())
    await expect(page.getByLabel(label,{exact:true})).toHaveValue(prices[i]);
  for(const field of ['Observation','Evidence','Hypothesis','Setup','Trigger','Invalidation','Management plan'])
    await page.getByRole('textbox',{name:new RegExp(field+'$')}).fill('Primary replay '+field);
  await page.route('**/research/api/trades',r=>r.fulfill({status:201,json:{id:'primary-plan'}}));
  const post=page.waitForRequest(r=>r.url().endsWith('/trades')&&r.method()==='POST');
  await action('Save plan').click();
  expect((await post).postDataJSON()).toMatchObject({symbol:'EURUSD',timeframe:'M5',snapshot_id:'capture-'+ref.time,
    entry:prices[0],stop:prices[1],target:prices[2]});
  expect(writes).toEqual(['/research/api/trades']);
});

test('elapsed market clock waits through closures and releases coincident cutoffs together',async({page})=>{
  const friday=Date.parse('2026-01-09T22:00:00Z')/1000;
  const sunday=friday+48*3600+300;
  const session=capture(friday-600);
  session.market.candles=session.market.candles.map((bar,i)=>({...bar,
    time:[friday-600,friday-300,sunday-300][i],available_at:i===0?friday:sunday}));
  session.market.replay_cutoffs=[friday,sunday,sunday];
  session.views={};
  session.request={start:friday-600,end:sunday,window_bars:5000};
  await page.route('**/research/api/replay/sessions',route=>route.fulfill({status:201,json:session}));
  await openArchive(page,{'chart-views':'1'});
  await page.getByLabel('From UTC',{exact:true}).fill('2026-01-09');
  await page.getByLabel('Until UTC (exclusive)',{exact:true}).fill('2026-01-11');
  await page.getByLabel('From time (UTC)',{exact:true}).fill('21:50');
  await page.getByLabel('Until time (UTC)',{exact:true}).fill('22:05');
  await page.getByRole('button',{name:'Load saved range'}).click();
  await page.getByRole('button',{name:'Freeze range for replay'}).click();
  const controls=page.getByRole('region',{name:'Historical replay'});
  await controls.getByRole('button',{name:'Restart',exact:true}).click();
  await controls.getByLabel('Playback clock').selectOption('elapsed');
  await controls.getByLabel('Speed').selectOption('10');
  await page.clock.install();
  await controls.getByRole('button',{name:'Play',exact:true}).click();
  await page.clock.fastForward((sunday-friday)*100-1000);
  await expect(controls.locator('output')).toContainText('1 / 3');
  await page.clock.fastForward(1100);
  await expect(controls.locator('output')).toContainText('3 / 3');
  await controls.getByRole('button',{name:'Previous candle'}).click();
  await expect(controls.locator('output')).toContainText('2 / 3');
});
