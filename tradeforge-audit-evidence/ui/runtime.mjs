import { chromium } from '../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const dir=path.dirname(fileURLToPath(import.meta.url));
const url='http://127.0.0.1:4298';
const sizes=[[1440,900,'1440'],[1366,768,'1366'],[1280,720,'1280'],[390,844,'mobile']];
const navs=['Overview','Market Terminal','Signal Explorer','Trade Planner','AI Review Center','Strategy Lab','Strategy Builder','Learning Journal','Data Library','Settings'];
const tabs=['Terminal (Chart & Orders)','Evidence & SMT Matrix','Watchlist & Order Book','Trade Journal & Analytics'];
const slug=s=>s.toLowerCase().replace(/[^a-z]+/g,'-').replace(/-$/,'');
const browser=await chromium.launch({headless:true});
const result={browser:browser.version(),url,cases:{},errors:[]};
const doc=async page=>await page.evaluate(()=>{
 const rect=e=>{const b=e.getBoundingClientRect();return [Math.round(b.left),Math.round(b.top),Math.round(b.width),Math.round(b.height)];};
 const ls=[...document.querySelectorAll('h1,h2, [role=alert], .chart-loading')].filter(e=>e.checkVisibility()).map(e=>e.textContent.trim());
 return {headings:ls, viewport:[innerWidth,innerHeight,devicePixelRatio], bodyWidth:document.documentElement.scrollWidth,
 chart:[...document.querySelectorAll('.primary-chart, .terminal-dock, .terminal-chart-zone, .workspace-panel-options[open] > div')].map(e=>[e.className,rect(e)]),
 controls:[...document.querySelectorAll('#workspace-content select,#workspace-content input,#workspace-content summary')].filter(e=>e.checkVisibility()).map(e=>({label:e.getAttribute('aria-label')||e.getAttribute('title')||e.closest('label')?.innerText.trim()||e.innerText.trim(),val:e.value,options:e.options?.length,rect:rect(e)}))};
});
async function run(page,id,fn,shots=true){
 try{await fn();await page.waitForTimeout(220);result.cases[id]=await doc(page);if(shots)await page.screenshot({path:path.join(dir,id+'.png'),timeout:6000});}
 catch(e){result.errors.push([id,String(e)]);}
}
const button=(p,n)=>p.getByRole('button',{name:n,exact:true});
async function nav(p,n){const m=button(p,'Open navigation');if(await m.isVisible()) await m.click();await p.locator('aside.sidebar').getByRole('button',{name:n,exact:true}).click({timeout:2500});}
for(const [width,height,size] of sizes){
 const ctx=await browser.newContext({viewport:{width,height},isMobile:size==='mobile',hasTouch:size==='mobile'});
 const p=await ctx.newPage();p.setDefaultTimeout(2500);p.on('pageerror',e=>result.errors.push([size,'pageerror',String(e)]));
 await p.goto(url,{timeout:25000,waitUntil:"domcontentloaded"});await p.locator('#workspace-content').waitFor();
 for(const n of navs){
  await run(p,size+'-'+slug(n),()=>nav(p,n),true);
  if(n==='Market Terminal') for(const t of tabs.slice(1))await run(p,size+'-'+slug(t),async()=>{await p.getByRole('tab',{name:t,exact:true}).click();});
 }
 if(size==='1440'){
  for(const [id,route] of [['practice','/?practice'],['practice-invalid','/?practice&trade=TF-AUDIT-MISSING&v=1'],['catalog','/catalog.html']])await run(p,'1440-'+id,async()=>{await p.goto(url+route,{timeout:25000,waitUntil:"domcontentloaded"});await p.locator('h1').first().waitFor();});
 }
 await ctx.close();
}
const ctx=await browser.newContext({viewport:{width:1366,height:768}});
const p=await ctx.newPage();p.setDefaultTimeout(2500);await p.goto(url,{timeout:25000,waitUntil:"domcontentloaded"});
await nav(p,'Settings');
const density=p.getByLabel('Workspace density',{exact:true});
const tz=p.getByLabel('Display timezone',{exact:true});
const resultValues={};
await run(p,'settings-apply',async()=>{
 resultValues.default=[await density.inputValue(),await tz.inputValue()];
 await density.selectOption('comfortable');await tz.selectOption('UTC');
 resultValues.applied=[await p.locator('.app-shell').getAttribute('data-density'),await p.locator('footer').innerText()];
 await p.reload();resultValues.reloaded=[await density.inputValue(),await tz.inputValue()];
});
await run(p,'settings-preset-reset',async()=>{
 await p.getByLabel('Preset name',{exact:true}).fill('UI audit test');
 await button(p,'Save current workspace').click();
 resultValues.preset=await p.evaluate(()=>JSON.parse(localStorage.getItem('tradeforge.presets.v1')));
 p.once('dialog',d=>d.accept());await button(p,'Restore default preferences').click();
 await p.waitForLoadState('domcontentloaded');
 resultValues.reset=[await density.inputValue(),await tz.inputValue()];
});
await run(p,'settings-invalid-preset',async()=>{
 await p.getByLabel('Import preset JSON',{exact:true}).setInputFiles({name:'invalid.json',mimeType:'application/json',buffer:Buffer.from('{"version":1,"name":"Invalid","preferences":{"timezone":"Nowhere/Error"}}')});
 resultValues.invalid=await p.getByRole('alert').last().innerText();
});
await run(p,'settings-command',async()=>{await p.keyboard.press('Control+k');await p.getByRole('dialog').waitFor();await p.keyboard.press('Escape'); resultValues.commandAfterEscape=await p.getByRole('dialog').count();});
await nav(p,'Market Terminal');
await run(p,'chart-layout-menu',()=>p.locator('.workspace-panel-options > summary').click());
await run(p,'chart-dock-left',async()=>{if(await p.locator('.workspace-panel-options').getAttribute('open')!==null)await p.locator('.workspace-panel-options > summary').press('Escape'); await button(p,'Dock inspector left').click();});
await run(p,'chart-splitter',async()=>{const sep=p.getByRole('separator');resultValues.dockBefore=await sep.getAttribute('aria-valuenow');await sep.press('ArrowRight');resultValues.dockAfter=await sep.getAttribute('aria-valuenow');});
await run(p,'chart-collapse',()=>button(p,'Collapse inspector').click());
await run(p,'chart-restore',()=>button(p,'Restore inspector').click());
await run(p,'chart-drawing-menu',()=>p.getByLabel('Choose drawing tool',{exact:true}).first().click());
await nav(p,'Trade Planner');
await run(p,'plan-builder',()=>p.getByRole('button',{name:/new.*plan|new.*hypothesis/i}).first().click());
result.settings=resultValues;
await ctx.close();await browser.close();
await fs.writeFile(path.join(dir,'runtime.json'),JSON.stringify(result,null,2));
console.log(JSON.stringify({browser:result.browser,cases:Object.keys(result.cases).length,errors:result.errors,settings:resultValues},null,2));
