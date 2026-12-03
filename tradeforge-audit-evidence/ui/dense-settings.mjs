import {chromium} from '../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
const url='http://127.0.0.1:4298';
const dir=new URL('.',import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/,'');
const browser=await chromium.launch();
const outcome={reads:{},cases:{},faults:[]};
const by=(p,n)=>p.getByRole('button',{name:n,exact:true});
const nav=(p,n)=>p.locator('aside.sidebar').getByRole('button',{name:n,exact:true}).click();
const density=p=>p.locator('select').filter({has:p.locator('option[value=comfortable]')});
const zone=p=>p.locator('.timezone-picker select');
const rects=p=>p.evaluate(()=>({
 viewport:[innerWidth,innerHeight,devicePixelRatio,visualViewport.scale],scrollX,
 nodes:[...document.querySelectorAll('.topbar,#terminal-layout-slot,.workspace-dock-controls button,.workspace-panel-options[open]>div,.terminal-chart-zone,.primary-chart,.terminal-dock,.rail-menu')].filter(e=>e.checkVisibility()).map(e=>{
 const r=e.getBoundingClientRect();return [e.getAttribute('aria-label')||e.className||e.textContent.trim(),...['left','top','width','height'].map(k=>Math.round(r[k]))];}),
 canvas:document.querySelectorAll('.primary-chart canvas').length
}));
const run=async(p,id,fn)=>{try{const values=await fn();outcome.cases[id]={values,layout:await rects(p)};await p.screenshot({path:dir+id+'.png',timeout:6000});}catch(e){outcome.faults.push([id,String(e)]);}};
const context=await browser.newContext({viewport:{width:1366,height:768}}); const p=await context.newPage();
p.setDefaultTimeout(6000);
await p.goto(url,{waitUntil:'domcontentloaded',timeout:25000}); await nav(p,'Settings');
await run(p,'settings-apply',async()=>{
 const start=[await density(p).inputValue(),await zone(p).inputValue()];
 await density(p).selectOption('comfortable');await zone(p).selectOption('UTC'); 
 const applied=[await p.locator('.app-shell').getAttribute('data-density'),(await p.locator('footer').innerText()).split('·').at(-1).trim()];
 await p.reload({waitUntil:'domcontentloaded'});return {start,applied,reloaded:[await density(p).inputValue(),await zone(p).inputValue()]};
});
await run(p,'settings-preset-cancel-reset',async()=>{
 await p.getByLabel('Preset name',{exact:true}).fill('Audit comfortable UTC'); await by(p,'Save current workspace').click();
 const preset=await p.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.presets.v1'))[0].preferences);
 const values=async()=>[await density(p).inputValue(),await zone(p).inputValue()];
 p.once('dialog',d=>d.dismiss());await by(p,'Restore default preferences').click();const cancelled=await values();
 p.once('dialog',d=>d.accept());await Promise.all([p.waitForNavigation({waitUntil:'domcontentloaded'}),by(p,'Restore default preferences').click()]);
 return {presetDensity:preset.density??null,presetTimezone:preset.timezone,cancelled,reset:await values()};
});
await run(p,'settings-legacy',async()=>{
 await p.evaluate(()=>{localStorage.setItem('tradeforge.workspace.timezone','not-a-zone');localStorage.setItem('tradeforge.workspace.density','spacious');localStorage.setItem('tradeforge.workspace.candles-up','invalid');});
 await p.reload({waitUntil:'domcontentloaded'});
 return [await zone(p).inputValue(),await density(p).inputValue(),await p.getByLabel('Rising candle',{exact:true}).inputValue()];
});
await nav(p,'Market Terminal');
await run(p,'chart-dock-left',async()=>{
 const menu=p.locator('.workspace-panel-options > summary');await menu.click();
 const bounds=await rects(p);
 await p.getByLabel('Inspector dock side',{exact:true}).selectOption('left');
 await menu.press('Escape');return {openBounds:bounds,dock:await p.locator('.panel-workspace').getAttribute('data-dock-side')};
});
await run(p,'chart-dock-reset',async()=>{
 await p.locator('.workspace-panel-options > summary').click();
 await by(p,'Collapse inspector').click();const collapsed=await by(p,'Restore inspector').count();await by(p,'Restore inspector').click();
 await by(p,'Reset layout').click();return {collapsed,side:await p.locator('.panel-workspace').getAttribute('data-dock-side')};
});
await run(p,'chart-native-context',async()=>{
 await p.locator('.primary-chart canvas').first().waitFor({timeout:12000});
 const chart=p.locator('.primary-chart');const b=await chart.boundingBox();await p.mouse.click(b.x+b.width/2,b.y+b.height/2,{button:'right'});
 return await p.locator('body').innerText().then(s=>s.split('\n').filter(l=>/Copy price|Horizontal level|Chart action|Add level/.test(l)));
});
for(const [name,width,height,scale] of [['1440-crowded',1440,900,1],['1366-crowded',1366,768,1],['1280-crowded',1280,720,1],['1280-zoom-125-emulated',1024,576,1.25]]){
 const ctx=await browser.newContext({viewport:{width,height},deviceScaleFactor:scale});const pg=await ctx.newPage();pg.setDefaultTimeout(7500);
 await pg.goto(url,{waitUntil:'domcontentloaded',timeout:25000}); await nav(pg,'Market Terminal');
 await run(pg,name,async()=>{
  await pg.getByLabel('Market data source',{exact:true}).selectOption('DEMO');
  await pg.locator('.primary-chart canvas').first().waitFor();await pg.getByLabel('Chart layout',{exact:true}).selectOption('4');
  await by(pg,'Inspect evidence').click();await pg.locator('.workspace-panel-options > summary').click();
  const menuOpen=await rects(pg);await pg.locator('.workspace-panel-options > summary').press('Escape');
  return {menuOpen,panes:await pg.locator('.terminal-chart-columns [role=region]').count(),chartFooter:await pg.locator('.terminal-footer-info').textContent(),layoutFocus:await pg.evaluate(()=>document.activeElement?.textContent)};
 });
 await run(pg,name+'-layers',async()=>{const b=by(pg,'Indicators & layers');if(await b.isEnabled()){await b.click();return await pg.getByRole('dialog',{name:'Indicators & layers'}).getAttribute('open');}return await b.getAttribute('title');});
 await ctx.close();
}
await context.close();await browser.close();
await fs.writeFile(dir+'dense-settings.json',JSON.stringify(outcome,null,2));
console.log(JSON.stringify({faults:outcome.faults,keys:Object.keys(outcome.cases),checks:Object.fromEntries(Object.entries(outcome.cases).slice(0,5).map(([k,v])=>[k,v.values]))},null,2));
