import {chromium} from '../../../frontend/node_modules/playwright/index.mjs';
import {installProbe} from '../../../frontend/e2e/workspace-probe.ts';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
const out=new URL('.',import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/,'');
const base='http://127.0.0.1:4295';
const b=await chromium.launch();const p=await b.newPage({viewport:{width:1440,height:900}});
await installProbe(p);p.setDefaultTimeout(8500);
const log={browser:b.version(),checks:{},errors:[]};
const run=async(id,fn)=>{try{log.checks[id]=await fn();}catch(e){log.errors.push([id,String(e)]);}};
const nav=n=>p.locator('.sidebar').getByRole('button',{name:n,exact:true}).click();
const btn=(n,scope=p)=>scope.getByRole('button',{name:n,exact:true});
const tab=n=>p.getByRole('tab',{name:n,exact:true});
const value=key=>p.evaluate(k=>localStorage.getItem('tradeforge.workspace.'+k),key);
const shot=n=>p.screenshot({path:out+n+'.png'});
const reload=()=>p.reload({waitUntil:'domcontentloaded'});
const menu=p.locator('.workspace-panel-options > summary');const area=p.locator('.panel-workspace').first();
const opened=async()=>{if(await menu.locator('..').getAttribute('open')===null)await menu.click();};
const close=async()=>{if(await menu.locator('..').getAttribute('open')!==null)await menu.press('Escape');};
const chart=()=>p.locator('.primary-chart .chart-input').waitFor();
await p.goto(base,{waitUntil:'domcontentloaded',timeout:25000});
await run('UI-01.page',async()=>{
 await nav('Strategy Lab');assert.equal(await value('page'),'lab');await reload();
 await p.getByRole('heading',{name:'Historical strategy evaluation',exact:true}).waitFor();
 const navPage=await p.locator('.breadcrumb strong').innerText();assert.equal(navPage,'Strategy Lab');return {stored:'lab',navPage};
});
await run('UI-02.terminal-tab',async()=>{
 await nav('Market Terminal');await tab('Watchlist & Order Book').click();assert.equal(await value('terminal-tab'),'watchlist');await reload();
 await p.getByRole('heading',{name:'Institutional Watchlist & Tickers'}).waitFor();
 const selected=await tab('Watchlist & Order Book').getAttribute('aria-selected');assert.equal(selected,'true');return {stored:'watchlist',selected};
});
await run('SET-05.preset-new-name',async()=>{
 await nav('Settings');
 const name=p.getByLabel('Preset name',{exact:true});
 for(const n of ['Audit original','Audit conflict']){await name.fill(n);await btn('Save current workspace').click();}
 const original=p.locator('.research-controls').filter({has:p.getByText('Audit original',{exact:true})});
 await btn('Rename',original).click();const field=p.getByLabel('New name',{exact:true});
 await field.fill('Audit conflict');await btn('Save name',original).click();await p.getByRole('alert').filter({hasText:'already exists'}).waitFor();
 await field.fill('Audit cancelled');await btn('Cancel rename',original).click();await p.getByText('Audit original',{exact:true}).waitFor();
 await btn('Rename',original).click();await field.fill('Audit renamed');await btn('Save name',original).click();await reload();
 await p.getByText('Audit renamed',{exact:true}).waitFor();
 return await p.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.presets.v1')).map(o=>o.name));
});
await nav('Market Terminal');await tab('Terminal (Chart & Orders)').click();
await p.getByLabel('Market data source',{exact:true}).selectOption('DEMO');await chart();
for(const [id,name,size,selector,measure] of [['watchlist','Watchlist','220','.market-watchlist','width'],['toolbar','Toolbar','112','.terminal-controls','height'],['inspector','Evidence Inspector','280','.terminal-dock','width'],['tools','Chart tools','68','.chart-tool-rail','width']]){
 const show=p.getByLabel('Show '+name,{exact:true});const chooser=p.getByLabel(name+' size',{exact:true});
 const get=()=>p.locator(selector).first();
 const box=async()=>Math.round((await get().boundingBox())?.[measure]??0);
 await run('SET-06.panel-'+id+'-size',async()=>{
  await opened();const initial=await box();await chooser.selectOption(size);const after=await box();const css=await area.evaluate((el,id)=>el.style.getPropertyValue('--panel-'+id),id);
  await reload();await opened();const reloaded=await box();assert.equal(await chooser.inputValue(),size);
  assert.equal(await value('panel-'+id+'-size'),size);await close();
  return {measure,initial,after,reloaded,css,changed:initial!==after};
 });
 await run('SET-06.panel-'+id,async()=>{
  await opened();await show.uncheck();const hidden=!(await get().isVisible());
  await reload();const reloadHidden=!(await get().isVisible());
  await opened();assert.equal(await show.isChecked(),false);await show.check();const restored=await get().isVisible();
  await close();return {hidden,reloadHidden,restored};
 });
}
await p.getByLabel('Chart layout',{exact:true}).selectOption('4');
await p.waitForTimeout(400);
for(const [n,symbol,frame] of [[2,'GBPUSD','M15'],[3,'USDJPY','M30'],[4,'XAUUSD','H1']]){
 for(const [id,label,choice] of [['symbol','instrument',symbol],['timeframe','timeframe',frame]]){
  await run('SET-10.view-'+n+'-'+id,async()=>{
   const control=p.getByLabel('View '+n+' '+label,{exact:true});
   const region=p.getByRole('region',{name:'Chart view '+n,exact:true});
   const response=p.waitForResponse(r=>{const u=new URL(r.url());return u.pathname.endsWith('/market/candles')&&u.searchParams.get('source')==='DEMO'&&u.searchParams.get(id==='symbol'?'symbol':'timeframe')===choice;});
   await control.selectOption(choice);const r=await response;assert.equal(r.status(),200);
   await region.locator('canvas').first().waitFor({state:'attached'});
   await reload();assert.equal(await control.inputValue(),choice); await region.locator('canvas').first().waitFor({state:'attached'});
   return {choice,requested:new URL(r.url()).search,canvas:await region.locator('canvas').count()};
  });
 }
}
await p.getByLabel('Chart layout',{exact:true}).selectOption('2');await chart();
const sync=p.locator('details').filter({has:p.getByText('Chart synchronization',{exact:true})}).last();
const toggle=async label=>{const marker=sync.locator('summary');if(await sync.getAttribute('open')===null)await marker.click();return sync.getByRole('checkbox',{name:label,exact:true});};
const afterState=async(label,on)=>{await reload();const check=await toggle(label);assert.equal(await check.isChecked(),on);return check;};
for(const [id,label] of [['instrument','Instrument'],['timeframe','Timeframe']]){
 await run('SET-11.link-'+id,async()=>{
  const key=id==='instrument'?'Primary instrument':'View 2 timeframe';
  const original=await p.getByLabel(id==='instrument'?'View 2 instrument':key,{exact:true}).inputValue();
  const chosen=id==='instrument'?'USDJPY':'M30';
  const control=await toggle(label);await control.check();
  if(id==='instrument')await p.getByLabel(key,{exact:true}).selectOption(chosen);else await btn(chosen).first().click();
  const secondary=p.getByRole('region',{name:'Chart view 2',exact:true});
  await secondary.getByText(chosen,{exact:true}).first().waitFor({state:'attached'});
  const checked=await afterState(label,true);
  await checked.uncheck();
  assert.equal(await p.getByLabel('View 2 '+(id==='instrument'?'instrument':'timeframe'),{exact:true}).inputValue(),original);
  return {original,linked:chosen,restoredStandalone:original};
 });
}
await p.getByLabel('View 2 timeframe',{exact:true}).selectOption('M30');for(const [id,name] of [['crosshair','Crosshair'],['range','Time range'],['zoom','Zoom']]){
 await run('SET-11.link-'+id,async()=>{
  const ctl=await toggle(name);await ctl.check();
  await p.waitForTimeout(350);
  const view=p.locator('.primary-chart .chart-input');await view.scrollIntoViewIfNeeded();
  const count=()=>p.evaluate(()=>({cursor:window.workspaceProbe.linkedCursor,range:window.workspaceProbe.linkedRange,primary:window.workspaceProbe.range(),peer:window.workspaceProbe.range('.secondary-chart .chart-input')}));
  await p.locator('.secondary-chart .chart-input').first().waitFor({state:'attached'}); const initial=await count();
  const bounds=await view.boundingBox();const x=bounds.x+bounds.width*.62,y=bounds.y+bounds.height*.52;
  if(id==='crosshair'){await p.mouse.move(x-12,y);await p.mouse.move(x,y);}
  if(id==='range'){await p.mouse.move(200,25);await p.mouse.move(x,y);await p.evaluate(()=>{const rows=window.workspaceProbe.bars()[0];window.workspaceProbe.viewRange(rows.at(-230).time,rows.at(-140).time);});}
  if(id==='zoom'){await p.mouse.move(x,y);await p.mouse.wheel(0,-200);}
  await p.waitForTimeout(400);
  const after=await count();const checked=await afterState(name,true);await checked.uncheck();
  return {initial,after,peerChanged:JSON.stringify(after.peer)!==JSON.stringify(initial.peer),delta:id==='crosshair'?after.cursor-initial.cursor:after.range-initial.range};
 });
}
await run('SET-11.link-replay',async()=>{
 async function launch(){
  const started=p.waitForResponse(r=>r.url().endsWith('/replay/sessions')&&r.request().method()==='POST');
  await btn('Bar replay').click();
  const r=await started;assert.ok(r.ok(),await r.text());
  await btn('Exit replay').waitFor();
  const views=r.request().postDataJSON().views;
  await btn('Exit replay').click(); return views;
 }
 await (await toggle('Replay')).uncheck();let checked=await afterState('Replay',false);
 const off=await value('link-replay'),offViews=await launch();
 await checked.check();checked=await afterState('Replay',true);
 const onViews=await launch();
 assert.ok(!offViews.some(o=>o.view==='2'));assert.ok(onViews.some(o=>o.view==='2'));
 return {off,on:await value('link-replay'),offViews,onViews};
});
await shot('pane-settings');
await b.close();await fs.writeFile(out+'workspace.json',JSON.stringify(log,null,2));console.log(JSON.stringify(log,null,2));