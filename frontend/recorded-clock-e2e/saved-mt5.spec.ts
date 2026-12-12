import {inflateRawSync} from 'node:zlib';
function zipJson(bytes:Buffer,name:string){
  let at=0;
  while(bytes.readUInt32LE(at)===0x04034b50){
    const size=bytes.readUInt32LE(at+18),length=bytes.readUInt16LE(at+26),extra=bytes.readUInt16LE(at+28);
    const filename=bytes.subarray(at+30,at+30+length).toString();
    const start=at+30+length+extra,part=bytes.subarray(start,start+size);
    if(filename===name)return JSON.parse((bytes.readUInt16LE(at+8)===8?inflateRawSync(part):part).toString());
    at=start+size;
  }
  throw Error('Missing ZIP member '+name);
}
import {expect,test} from '@playwright/test';

import {openInspector} from '../e2e/inspector';

for(const [kind,attach,range] of [['winter',false,false],['winter',true,false],
    ['summer',true,false],['unknown',false,false],['ambiguous',false,false],['winter',true,true],['winter',true,'terminal'],['unknown',false,'terminal'],['summer',true,'terminal'],['winter',true,'companion']] as const)
test(`saved MT5 ${kind} attached=${attach} range=${range}`,async({page})=>{
  const symbol={winter:'EURUSD',summer:'GBPUSD',unknown:'USDJPY',ambiguous:'XAUUSD'}[kind],day=kind==='summer'?'2026-06-11':kind==='ambiguous'?'2026-10-25':'2026-12-09';
  const hour=kind==='summer'?13:kind==='ambiguous'?3:12, recorded=false;
  const terminalPosition=range==='terminal'||range==='companion';
  const prefix='/research/api';
  const stamp=(h:number,m:number)=>Date.parse(day+'T'+String(h).padStart(2,'0')+':'+m+':00Z')/1000;
  const native=stamp(hour,30), positionNative=native+(terminalPosition?60:0), utc=stamp(10,30)+(terminalPosition?60:0), unknown=kind==='unknown'||kind==='ambiguous';
  const archive=false,source='MT5_SAVED';
  const part=await (await page.request.post(prefix+'/test/saved-mt5-fixture?kind='+kind+'&companion='+(range==='companion'))).json();
  let id='';
  if(range){
    const r=await page.request.post(prefix+'/replay/sessions',{data:{symbol,source,timeframe:'M1',
      start:native-600,end:native+(terminalPosition?60:0),window_bars:5000,
      ...(range==='companion'?{views:[{view:'comparison',symbol:'GBPUSD',timeframe:'M1'}]}:{})}});
    expect(r.status(),await r.text()).toBe(201);
    id=(await r.json()).id;
    expect((await page.request.post(prefix+'/replay/sessions/'+id+'/checkpoint',{data:{position:terminalPosition?9:5,bookmarks:[]}})).ok()).toBe(true);
  }
  await page.addInitScript(({symbol,source})=>{
    // Read the actual candlestick series without replacing its data.
    const charts=new Set<any>();
    (window as any).workspaceProbe={chart:(factory:Function)=>(...args:unknown[])=>{
      const chart=factory(...args);charts.add(chart);
      const remove=chart.remove.bind(chart);chart.remove=()=>{charts.delete(chart);return remove()};
      return chart;
    }};
    (window as any).lastPlotted=()=>[...charts].flatMap(c=>c.panes().flatMap((p:any)=>
      p.getSeries().filter((s:any)=>s.seriesType()==='Candlestick').map((s:any)=>s.data().at(-1)?.time)));
    for(const [k,v] of Object.entries({page:'terminal',source,timeframe:'M1','broker-symbol':symbol,'forex-symbol':symbol,'chart-comparison':'none'}))
      localStorage.setItem('tradeforge.workspace.'+k,v);
  },{symbol,source});
  await page.goto('/');
  const button=(name:string)=>page.getByRole('button',{name,exact:true});
  if(range)await page.getByLabel('Resume saved replay').selectOption(id);
  else {
    const created=page.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
    await button('Bar replay').click();
    id=(await (await created).json()).id;
  }
  const replay=page.getByRole('region',{name:'Historical replay'});
  const errors:string[]=[];
  page.on('pageerror',e=>errors.push(e.message));
  if(terminalPosition&&!unknown)await expect(replay.locator('output')).toContainText('10 / 11 '+new Date((utc-60)*1000).toISOString());
  await replay.getByRole('slider').press('End');
  if(terminalPosition&&!unknown){
    await expect(replay.locator('output')).toContainText('11 / 11 '+new Date(utc*1000).toISOString());
    expect(errors).toEqual([]);
    await replay.getByRole('button',{name:'Previous candle'}).click();
    await expect(replay.locator('output')).toContainText('10 / 11 '+new Date((utc-60)*1000).toISOString());
    await replay.getByRole('button',{name:'Next candle'}).click();
    await replay.getByRole('button',{name:'Save replay position'}).click();
    await expect(replay.getByText('Replay position saved')).toBeVisible();
    await page.reload();
    await page.getByLabel('Resume saved replay').selectOption(id);
    await expect(replay.getByRole('slider')).toHaveValue('10');
    await expect(replay.locator('output')).toContainText('11 / 11 '+new Date(utc*1000).toISOString());
    expect(errors).toEqual([]);
  }
  await openInspector(page,'Evidence');
  await button('Bookmark candle (E)').click();
  await expect(page.getByRole('status').filter({hasText:'Bookmarked '+symbol})).toBeVisible();
  const cutoffField=page.locator('.cutoff-readout time');
  const datetime=await cutoffField.getAttribute('datetime');
  await button('Close Evidence settings').click();
  await expect.poll(()=>page.evaluate(()=>(window as any).lastPlotted())).toContain(native-60);
  const session=await (await page.request.get(prefix+'/replay/sessions/'+id)).json();
  expect(session.id).toBe(id);
  expect(session.checkpoint).toMatchObject({position:terminalPosition?10:9,bookmarks:[terminalPosition?10:9]});
  expect(session.market.feed_id).toBe(part.feed_id);
  expect(session.market.candles[9].time).toBe(native-60);
  const bookmark=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.workspace.evidence-bookmarks.v1')!)[0]);
  expect(bookmark).toMatchObject({session_id:id,time:native-60,cutoff:positionNative});
  const output=await replay.locator('output').innerText();
  if(unknown){
    await expect(button('Create trade plan')).toBeDisabled();
    await expect(button('Save chart evidence')).toBeDisabled();
    await expect(page.getByText(/broker clock is unverified/i).first()).toBeVisible();

    expect(datetime).toBeNull();
    expect(output).toContain('broker time (UTC unverified)');
    return;
  }
  let sid:string|undefined;
  if(attach){
    const saving=page.waitForResponse(r=>r.url().endsWith('/chart-snapshots')&&r.request().method()==='POST');
    await button('Save chart evidence').click();
    const r=await saving, request=r.request().postDataJSON();
    expect(r.status()).toBe(201);
    expect(request.cutoff).toBe(utc);
    expect(request.chart_cutoff_native).toBe(archive?undefined:positionNative);
    sid=(await r.json()).id;
    if(range==='companion'){
      const metadata=await (await page.request.get(prefix+'/chart-snapshots/'+sid)).json();
      expect(metadata.lanes.map((l:any)=>l.bar_times.length)).toEqual([10,1]);
    }
    expect(await (await page.request.get(prefix+'/chart-snapshots/'+sid)).json()).toMatchObject({cutoff:utc,...(archive?{}:{chart_cutoff_native:positionNative})});
    expect((await (await page.request.get(prefix+'/chart-snapshots/'+sid+'/image')).body()).toString('base64')).toBe(request.png.replace(/^data:image\/png;base64,/, ''));
    await expect(page.getByText('Chart capture saved',{exact:true}).first()).toBeVisible();
  }
  await button('Create trade plan').click();
  const drawer=page.getByRole('dialog',{name:'Trade plan builder'});
  await expect(drawer.getByText('Decision cutoff ·',{exact:false})).toContainText(new Date(utc*1000).toISOString());
  const draft=await page.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.planner.draft.v1')!));
  await drawer.getByRole('button',{name:/Fill example wording/}).click();
  for(const [field,value] of Object.entries({Entry:'1.12',Stop:'1.11',Target:'1.14'}))await drawer.getByLabel(field,{exact:true}).fill(value);
  const saving=page.waitForResponse(r=>r.url().endsWith('/trades') && r.request().method()==='POST');
  await button('Save plan').click();
  const r=await saving, payload=r.request().postDataJSON();
  expect(r.status(),await r.text()).toBe(201);
  const trade=await (await page.request.get(prefix+'/trades/'+(await r.json()).id)).json();
  const saved=trade.versions[0];
  console.log('TERMINAL_HANDOFF',JSON.stringify({id,output,bookmark,sid,draft,payload,saved}));
  const iso=new Date(utc*1000).toISOString();
  expect(saved.version).toBe(1);
  expect(saved.plan.knowledge_cutoff_utc).toBe(iso);
  expect(payload.knowledge_cutoff_utc).toBe(iso);
  expect(draft.plan?.knowledge_cutoff_utc??draft.knowledge_cutoff_utc).toBe(iso);
  expect(payload.snapshot_id).toBe(sid);
  expect(saved.plan.snapshot_id).toBe(sid??null);
  expect(datetime).toBe(iso);
  expect(output).toContain(iso);
  const pack=await page.request.post(prefix+'/ai/exports/'+trade.id);
  expect(pack.status(),await pack.text()).toBe(201);
  const file=await page.request.get('/research'+(await pack.json()).download_url.replace(/^\/research/,''));
  expect(file.status()).toBe(200);
  const manifest=zipJson(await file.body(),'manifest.json');
  expect(Date.parse(manifest.knowledge_cutoff_utc)).toBe(utc*1000);
  console.log('SAVED_EXPORT',JSON.stringify({kind,range,partition:part,id,payload,manifest,page_errors:errors,snapshot:sid?await (await page.request.get(prefix+'/chart-snapshots/'+sid)).json():null,checkpoint:session.checkpoint,cutoff:iso,bytes:(await file.body()).length}));

});
