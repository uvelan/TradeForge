// Render the real pin parser, modal and reader. Only public detail responses are permitted.
import {chromium} from '@playwright/test';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {build} from 'vite';
import {journalControls} from './journal-vite.mjs';
const {digest,rows}=JSON.parse(readFileSync(0,'utf8'));
const entry=resolve('src/VerifiedJournalProbe.tsx');
const built=await build({configFile:false,logLevel:'silent',publicDir:false,
 define:{'process.env.NODE_ENV':'"production"'},
 plugins:[journalControls(),{name:'isolated-entry',resolveId(id){if(id===entry)return entry},
 load(id){if(id===entry)return `
 import {createRoot} from "react-dom/client";
 import {ContextHelp,pinned} from "./ContextHelp";
 const root=createRoot(document.getElementById("root"));
 window.renderLesson=hash=>root.render(<ContextHelp key={hash} initial={pinned(hash)}/>);
 `}}],
 build:{write:false,lib:{entry,name:'ReadOnly',formats:['iife']}}});
const output=[built].flatMap(b=>Array.isArray(b)?b.flatMap(v=>v.output):b.output);
const js=output.find(asset=>asset.type==='chunk'&&asset.isEntry).code;
const css=output.filter(asset=>asset.fileName.endsWith('.css')).map(asset=>asset.source).join('\n');
const browser=await chromium.launch({headless:true});
const reads=new Set(),errors=[];
let passed=0,aliases=0;
try {
 const page=await browser.newPage({viewport:{width:1180,height:990},serviceWorkers:'block'});
 page.on("pageerror",e=>{errors.push(e.name);console.log(e.name,e.message.slice(0,100))});
 await page.route('**/*',async r=>{
   const url=new URL(r.request().url());
   if(url.origin==='http://127.0.0.1:18080'&&r.request().method()==='GET'){
    if(url.pathname==='/')return r.fulfill({contentType:'text/html',body:'<main id="root"></main>'});
    if(url.pathname==='/research/api/markets/methods/lesson'&&[...url.searchParams.keys()].join()==='id'&&Object.hasOwn(rows,url.searchParams.get('id'))){
      reads.add(url.searchParams.get('id'));
      return r.fulfill({json:rows[url.searchParams.get('id')]});
    }
   }
   errors.push('unexpected request');return r.abort();
 });
 await page.goto('http://127.0.0.1:18080/');
 await page.addStyleTag({content:css});
 await page.addScriptTag({content:js});
 const items=Object.values(rows);
 for(let start=0;start<items.length;start+=100){
   const group=items.slice(start,start+100);
   await page.evaluate(async group=>{
     for(const row of group){
       const link='/#journal/'+row.id+'/'+row.revision;
       history.replaceState(null,'',link);
       await new Promise((ok,bad)=>{
         const observer=new MutationObserver(()=>{
           const article=document.querySelector('dialog[open] article.ml-reading');
           if(article?.querySelector('h3')?.textContent!==row.title||article.querySelector('.ml-source code')?.textContent!==row.id)return;
           observer.disconnect();clearTimeout(timer);
           const source=article.querySelector('.ml-source');
           const text=article.textContent;
           const checks=[article.getBoundingClientRect().width>0,text.includes(row.market),text.includes(row.example),text.includes(row.near_miss),row.aliases.every(x=>text.includes(x)),source.textContent.includes(row.revision),article.querySelector('a[href]')?.getAttribute('href')===link,!!article.querySelector('details.cu'),!article.querySelector('textarea')];
           if(checks.includes(false))bad(new Error(row.id+' check '+checks.indexOf(false)));else ok();
         });
         observer.observe(document.body,{childList:true,subtree:true});
         const timer=setTimeout(()=>bad(Error('missing '+row.id)),6000);
         window.renderLesson(location.hash);
       });
     }
   },group);
   passed+=group.length;
   aliases+=group.reduce((n,row)=>n+row.aliases.length,0);
   if(errors.length||reads.size!==passed)throw Error('unexpected traffic or render errors');
 }
 if(!passed||errors.length||reads.size!==passed)throw Error('Incomplete public review');
 console.log(JSON.stringify({digest,passed,aliases,errors}));
}finally{await browser.close()}
