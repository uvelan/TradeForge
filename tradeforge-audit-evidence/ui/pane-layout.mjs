import {chromium} from '../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
const dir=new URL('.',import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/,'');
const b=await chromium.launch();
const summaries={};
for(const [width,height] of [[1440,900],[1366,768],[1280,720],[390,844]]){
 const c=await b.newContext({viewport:{width,height}});const p=await c.newPage();p.setDefaultTimeout(12000);
 await p.goto('http://127.0.0.1:4298/',{waitUntil:'domcontentloaded'});
 const n=p.getByRole('button',{name:'Open navigation',exact:true});if(await n.isVisible())await n.click();
 await p.locator('.sidebar .nav-item').filter({hasText:'Market Terminal'}).click(); 
 await p.getByLabel('Market data source',{exact:true}).selectOption('DEMO');await p.locator('.primary-chart canvas').first().waitFor();
 await p.getByLabel('Chart layout',{exact:true}).selectOption('4');await p.waitForTimeout(2200);
 await p.evaluate(()=>{document.querySelector('.terminal-chart-columns').scrollTop=0;window.scrollTo(0,0);});
 const measure=()=>p.evaluate(()=>{
 const d=document.querySelector('.terminal-chart-columns');const box=e=>{const r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height].map(Math.round);};
 const clip=d.getBoundingClientRect();
 return {box:box(d),scroll:[d.clientHeight,d.scrollHeight,d.scrollTop],children:[...d.children].map(e=>{const r=e.getBoundingClientRect();return {box:box(e),visibleHeight:Math.max(0,Math.round(Math.min(clip.bottom,r.bottom,innerHeight)-Math.max(clip.top,r.top,0))),canvas:e.querySelectorAll('canvas').length};})};
 });
 const start=await measure();await p.screenshot({path:dir+'panes-'+width+'-top.png'}); await p.evaluate(()=>document.querySelector('.terminal-chart-columns').scrollTop=10000);
 const scrolled=await measure();await p.screenshot({path:dir+'panes-'+width+'-scrolled.png'});
 summaries[width]={start,scrolled};await c.close();
}
await b.close();await fs.writeFile(dir+'pane-layout.json',JSON.stringify(summaries,null,2));