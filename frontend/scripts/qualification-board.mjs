// No network listener. Every request is intercepted against the parent's synthetic snapshots.
import {chromium} from '@playwright/test';
import {build} from 'vite';
import {createInterface} from 'node:readline';
import {fileURLToPath} from 'node:url';
import {dirname,resolve} from 'node:path';

const dir=dirname(fileURLToPath(import.meta.url));
const built=await build({root:resolve(dir,'..'),configFile:false,logLevel:'silent',publicDir:false,
  define:{'process.env.NODE_ENV':'"production"'},
  build:{write:false,lib:{entry:resolve(dir,'qualification-board.tsx'),name:'Qualification',formats:['iife']}}});
const output=[built].flatMap(b=>Array.isArray(b)?b.flatMap(v=>v.output):b.output);
const js=output.find(asset=>asset.type==='chunk'&&asset.isEntry).code;
const css=output.filter(asset=>asset.fileName.endsWith('.css')).map(asset=>asset.source).join('\n');
const browser=await chromium.launch({headless:true});
const reply=obj=>process.stdout.write(JSON.stringify(obj)+'\n');
let page,frame,errors=[],reads=0;
async function open(){
  if(page)await page.close();
  page=await browser.newPage({viewport:{width:1600,height:1200},serviceWorkers:'block'});
  page.on('pageerror',error=>errors.push(error.name));
  await page.route('**/*',async route=>{
    const url=new URL(route.request().url());
    if(route.request().method()!=='GET'||url.origin!=='http://127.0.0.1:18080')return route.abort();
    if(url.pathname==='/')return route.fulfill({contentType:'text/html',body:'<main id="root"></main>'});
    if(url.pathname==='/research/api/markets/paper-charts'&&frame){
      reads++;
      return route.fulfill({json:frame});
    }
    return route.abort();
  });
  await page.goto('http://127.0.0.1:18080/');
  await page.addStyleTag({content:css});
  await page.addScriptTag({content:js});
  await page.getByRole('button',{name:'Paper charts',exact:true}).click({timeout:8000});
}
try{
  reply({ready:true});
  for await(const line of createInterface({input:process.stdin})){
    const cmd=JSON.parse(line);
    if(cmd.op==='quit')break;
    if(cmd.op==='detach'){
      if(page)await page.close();
      page=undefined;
      reply({detached:true});
      continue;
    }
    frame=cmd.frame;
    if(frame.mode!=='PAPER'||frame.order_authority!==false||frame.lanes.length!==4)throw Error('Not a four-lane snapshot');
    const before=reads;
    if(!page||cmd.reopen)await open();
    const target=frame.lanes.map(l=>[l.symbol,l.venue,l.status.toLowerCase().replaceAll('_',' '),
      l.bid==null?'—':(l.bid/l.scale).toFixed(Math.log10(l.scale))]);
    await page.waitForFunction(expected=>expected.every(([symbol,venue,status,bid])=>{
      const tile=[...document.querySelectorAll('.pb-tile')].find(t=>t.getAttribute('aria-label')===symbol+' '+venue+' paper chart');
      return tile?.querySelector('svg[role="img"]')&&tile.querySelector('.pb-stage')?.textContent.trim().toLowerCase()===status
        &&tile.querySelector('.pb-book strong')?.textContent.trim()===bid;
    }),target,{timeout:8500});
    if(cmd.mark){
      await page.waitForFunction(mark=>Array.from(document.querySelectorAll('.pb-trace button span'))
        .some(e=>e.textContent.trim()==='EURUSD · '+mark),cmd.mark,{timeout:3500});
      if(['open','closed'].includes(cmd.mark)){
        const titles=await page.locator('[aria-label="EURUSD FX paper chart"] .pb-marker title').allTextContents();
        if(!titles.some(t=>t.startsWith(cmd.mark+' · ')))throw Error('Missing execution marker');
      }
    }
    await page.evaluate(()=>new Promise(ok=>requestAnimationFrame(()=>requestAnimationFrame(()=>ok(true)))));
    if(errors.length||await page.locator('.pb-board [role=alert]').count())throw Error('Chart error');
    reply({rendered:4,requests:reads-before});
  }
}finally{
  await browser.close();
  process.stdin.destroy();
}
