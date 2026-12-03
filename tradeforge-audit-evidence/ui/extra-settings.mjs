import {chromium} from '../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
const url='http://127.0.0.1:4298';
const dir=new URL('.',import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/,'');
const browser=await chromium.launch();
const ctx=await browser.newContext({viewport:{width:1366,height:768}});
const p=await ctx.newPage();p.setDefaultTimeout(6000);
const result={};
const nav=n=>p.locator('aside.sidebar').getByRole('button',{name:n,exact:true}).click();
const btn=n=>p.getByRole('button',{name:n,exact:true});
const run=async(id,fn)=>{try{result[id]=await fn();}catch(e){result[id]={error:String(e)};}};
const chart=()=>p.locator('.primary-chart canvas').first().waitFor();
async function pixels(colors){
 return await p.evaluate(colors=>{const out=Object.fromEntries(colors.map(x=>[x,0]));
 for(const canvas of document.querySelectorAll('.primary-chart canvas')){
 const a=canvas.getContext('2d')?.getImageData(0,0,canvas.width,canvas.height).data;
 if(!a)continue;
 for(const color of colors){const r=parseInt(color.slice(1,3),16),g=parseInt(color.slice(3,5),16),b=parseInt(color.slice(5,7),16);
 for(let i=0;i<a.length;i+=4)if(a[i]===r&&a[i+1]===g&&a[i+2]===b&&a[i+3]===255)out[color]++;}
 }return out;},colors);
}
await p.goto(url,{timeout:25000,waitUntil:'domcontentloaded'});await nav('Market Terminal');
await p.getByLabel('Market data source',{exact:true}).selectOption('DEMO');await chart();
await run('candle-colors',async()=>{
 const original=['#2cd8ae','#ea6a80','#74a2ff','#c393f6'];
 const custom=['#ffd300','#fc8218','#11dd44','#7733fe'];
 await p.getByLabel("SMT comparison",{exact:true}).selectOption("GBPUSD"); await p.waitForTimeout(1100); const before=await pixels([...original,...custom]);
 await nav('Settings');
 const labels=['Rising candle','Falling candle','Rising comparison candle','Falling comparison candle'];
 for(const [i,label] of labels.entries())await p.getByLabel(label,{exact:true}).fill(custom[i]);
 await p.reload({waitUntil:'domcontentloaded'});
 const afterRefresh=await Promise.all(labels.map(label=>p.getByLabel(label,{exact:true}).inputValue()));
 await nav('Market Terminal');await chart();await p.waitForTimeout(650);const after=await pixels([...original,...custom]);
 await p.screenshot({path:dir+'chart-custom-colors.png'});
 await nav('Settings');await btn('Reset candle colors').click();
 const reset=await Promise.all(labels.map(label=>p.getByLabel(label,{exact:true}).inputValue()));return {before,after,afterRefresh,reset};
});
await run('shortcut',async()=>{
 await nav('Settings');
 const setting=p.locator('select').filter({has:p.locator('option[value="Alt+K"], option:text-is("Alt+K")')});
 await setting.selectOption('Alt+K'); await p.waitForTimeout(300);
 await p.keyboard.press('Control+k');const old=await p.getByRole('dialog').count(); if(old)await p.keyboard.press('Escape');
 await p.keyboard.press('Alt+k');await p.getByRole('dialog').waitFor();await p.keyboard.press('Escape');
 await p.reload({waitUntil:'domcontentloaded'});return {old,afterEscape:await p.getByRole('dialog').count(),afterRefresh:await setting.inputValue()};
});
await run('session-hours',async()=>{
 await nav('Market Terminal');await chart();await btn('Sessions').click();
 const details=p.locator('dialog[aria-label="Session settings"] details');
 if(await details.getAttribute('open')===null) await details.evaluate(el=>{el.open=true;});
 const field=details.locator('input[maxlength="11"]').first();
 const initial=await field.inputValue();await field.fill('bad');
 const invalid=await p.locator('.session-strip').innerText();await p.screenshot({path:dir+'invalid-session-hours.png'});
 await field.fill('10:00-12:00');
 const changed=await p.locator('.session-strip').innerText();await p.reload({waitUntil:'domcontentloaded'});await chart();await p.waitForTimeout(500);
 const reloaded=await p.locator('.session-strip').innerText();return {initial,invalid,changed,reloaded};
});
await run('command-back',async()=>{
 await p.goto(url,{waitUntil:'domcontentloaded'});await nav('Overview');await nav('Data Library');await nav('Signal Explorer');
 const before=await p.locator('.breadcrumb strong').innerText();const history=await p.evaluate(()=>history.length);return {before,history,url:p.url()};
});
await ctx.close();await browser.close();await fs.writeFile(dir+'extra-settings.json',JSON.stringify(result,null,2));console.log(result);
