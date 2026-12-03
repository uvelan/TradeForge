import {chromium} from '../../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
const out=new URL('.',import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/,'');
const base='http://127.0.0.1:4295';
const b=await chromium.launch();const p=await b.newPage({viewport:{width:1366,height:768}});
p.setDefaultTimeout(8500);
const log={browser:b.version(),checks:{},errors:[]};
const btn=(n,scope=p)=>scope.getByRole('button',{name:n,exact:true});
const nav=n=>p.locator('.sidebar').getByRole('button',{name:n,exact:true}).click();
const replay=p.getByRole('region',{name:'Historical replay'});
const run=async(id,fn)=>{try{log.checks[id]=await fn();}catch(e){log.errors.push([id,String(e)]);}};
const shot=n=>p.screenshot({path:out+n+'.png'});
const downloadMarkup=async()=>p.evaluate(()=>[...document.querySelectorAll('.primary-chart canvas')].map(c=>c.toDataURL()));
const hash=async()=>createHash('sha256').update(JSON.stringify(await downloadMarkup())).digest('hex');
const row=n=>p.locator('dialog[aria-label="Session settings"] section').filter({has:p.getByRole('heading',{name:n,exact:true})});
async function setup(){
 await nav('Market Terminal');
 await p.getByLabel('Market data source',{exact:true}).selectOption('DUKASCOPY_SAVED');
 await p.getByRole('combobox',{name:'SMT comparison',exact:true}).selectOption('none');
 for(const [label,v] of Object.entries({'From UTC':'2025-11-13','From time (UTC)':'13:00','Until UTC (exclusive)':'2025-11-13','Until time (UTC)':'14:00'}))await p.getByLabel(label,{exact:true}).fill(v);
 await btn('Load saved range').click();
 await btn('Freeze range for replay').click();
 await replay.getByLabel('Jump to UTC',{exact:true}).fill('2025-11-13T13:50');
 await btn('Seek',replay).click();
 await replay.locator('output').getByText('2025-11-13T13:50',{exact:false}).waitFor();
 await btn('Sessions').click();
 const details=p.locator('dialog[aria-label="Session settings"] details');
 if(await details.getAttribute('open')===null)await details.locator('summary').click();
}
try{
 await p.goto(base,{waitUntil:'domcontentloaded',timeout:25000});await setup();
 for(const [name,key,begin] of [['Asia','asia','22'],['London','london','13'],['New York','new-york','08']]){
  const s=row(name), hours=s.locator('input[maxlength="11"]').nth(0), kill=s.locator('input[maxlength="11"]').nth(1);
  const overlay=s.getByRole('checkbox',{name:'Show kill zone'}), levels=s.getByRole('checkbox',{name:'Track completed session high and low'});
  const current=begin+':00-'+begin+':20', initialKill=begin+':05-'+begin+':20', changedKill=begin+':10-'+begin+':25';
  await run('SET-15.session-v1-'+key,async()=>{
   await hours.fill('bad');await s.getByText(/Use same-day HH:MM-HH:MM/).waitFor();
   await hours.fill(current);await s.getByText(/Observed high/).waitFor();
   return {current,strip:await p.locator('.session-strip span').filter({hasText:name}).innerText(),description:await s.getByText(/Observed high/).innerText()};
  });
  await kill.fill(initialKill);
  await run('SET-15.overlay-v1-'+key,async()=>{
   const before=await hash();await overlay.check();await p.waitForTimeout(280);const after=await hash();
   return {before,after,changed:before!==after};
  });
  await run('SET-15.kill-v1-'+key,async()=>{
   const before=await hash();await kill.fill(changedKill);await p.waitForTimeout(280);const after=await hash();
   return {initialKill,changedKill,before,after,changed:before!==after};
  });
  await run('SET-15.levels-v1-'+key,async()=>{
   await levels.check();const high=await s.getByText(new RegExp('^'+name+' high')).innerText();
   const low=await s.getByText(new RegExp('^'+name+' low')).innerText();
   return {high,low};
  });
 }
 await shot('session-settings-1366');
 await p.reload({waitUntil:'domcontentloaded'});
 for(const [name,key,begin] of [['Asia','asia','22'],['London','london','13'],['New York','new-york','08']]){
  for(const [prefix,expected] of [['session',begin+':00-'+begin+':20'],['kill',begin+':10-'+begin+':25'],['overlay','on'],['levels','on']]){
   const short=prefix+'-v1-'+key;
   const stored=await p.evaluate(key=>localStorage.getItem('tradeforge.workspace.'+key),short);
   assert.equal(stored,expected);
   if(log.checks['SET-15.'+short])log.checks['SET-15.'+short].storedAfterRefresh=stored;
  }
 }
}catch(e){log.errors.push(['setup or refresh',String(e)]);}
await b.close();await fs.writeFile(out+'sessions.json',JSON.stringify(log,null,2));console.log(JSON.stringify(log,null,2));