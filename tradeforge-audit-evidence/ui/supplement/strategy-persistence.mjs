import {chromium} from '../../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
const out=new URL('.',import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/,'');
const base='http://127.0.0.1:4296', root='/research/api/strategies/v1';
const browser=await chromium.launch();
const p=await browser.newPage({viewport:{width:1440,height:900}});
p.setDefaultTimeout(5500);
await p.goto(base,{waitUntil:'domcontentloaded',timeout:25000});
const btn=n=>p.getByRole('button',{name:n,exact:true});
const post=(path,action)=>Promise.all([p.waitForResponse(r=>new URL(r.url()).pathname===root+path&&r.request().method()==='POST'),action()]);
const catalog=await (await p.request.get(base+root+'/capabilities')).json();
await btn('Strategy Builder').click();
const deps=p.getByRole('heading',{name:'Indicator dependencies'}).locator('../..');
const control=(row,k)=>row.locator('label').filter({hasText:new RegExp('^'+k.replace(/[.*+?^$(){}|[\]\\]/g,'\\$&'))}).first().locator('input,select');
const settingsPolicy=new Set(['history_bars','algorithm_version','reference_frame','reference_mode','include_context','relationship','atr_multiple']);
const log={browser:browser.version(),checks:[],families:[],errors:[]};
async function makeRow(type){
 await btn('Add indicator').click();
 const row=deps.locator('details').last();await row.locator('summary').click();
 await control(row,'Indicator type').selectOption(type);
 return row;
}
for(const [family,producer] of Object.entries(catalog.indicators)){
 try{
  await btn('Use Bearish CRT / SMT template').click();
  const title='Audit persisted '+family+' '+process.pid;
  await p.getByLabel('Strategy name').fill(title);
  let structureId='';
  if(producer.required_producers.includes('STRUCTURE')){
   const structure=await makeRow('STRUCTURE');
   structureId=(await structure.locator('summary').textContent()).split(' · ').at(-1);
  }
  const row=await makeRow(family);
  const id=(await row.locator('summary').textContent()).split(' · ').at(-1);
  if(structureId)await control(row,'STRUCTURE producer').selectOption(structureId);
  const results=[];
  for(const [key,schema] of Object.entries(producer.parameters)){
   if(settingsPolicy.has(key))continue;
   const label=key.replaceAll('_',' ');
   const element=control(row,label);
   const field=schema.anyOf?.find(x=>x.type!=='null')??schema;
   const before=producer.defaults[key];
   let expected;
   if(field.enum&&field.enum.every(x=>typeof x==='string')){
    expected=field.enum.find(x=>x!==before);
    if(expected!==undefined)await element.selectOption(expected);
   }else if(field.type==='boolean'){
    expected=!before;await element.setChecked(expected);
   }else if(field.type==='number'||field.type==='integer'){
    const current=Number(before??field.minimum??0), min=field.minimum??field.exclusiveMinimum??0, max=field.maximum??10000;
    const d=field.type==='integer'?1:0.25;
    expected=current+d<=max?current+d:current-d>=min?current-d:undefined;
    if(key==='tick_size')expected=0.00001; if(expected!==undefined)await element.fill(String(expected));
   }else if(key==='daily_timezone'||key==='daily_boundary'||key==='session_start'||key==='session_end'){
    expected=key==='daily_timezone'?'Etc/UTC':'12:00';
    await element.fill(expected);
   }
   if(expected!==undefined)results.push({id:'STRAT-SET.'+family+'.'+key,key,before,expected});
  }
  let [evidence]=await post('/validate',()=>btn('Validate definition').click());
  let validation=await evidence.json(); if(family==='FVG'){ const failure=validation.errors.find(v=>v.expected.includes('declared reference')); assert.ok(failure); log.fvgMissingTickReference=failure; const expected='Audit fixture tick-size declaration'; await control(row,'tick size reference').fill(expected); results.push({id:'STRAT-SET.FVG.tick_size_reference',key:'tick_size_reference',before:null,expected}); [evidence]=await post('/validate',()=>btn('Validate definition').click());validation=await evidence.json();}
  if(!validation.valid){log.families.push({family,validation,results});continue;}
  const [saved]=await post('',()=>btn('Save strategy').click());
  if(saved.status()!==201){log.families.push({family,code:saved.status(),response:await saved.json(),results});continue;}
  const record=await saved.json();const persisted=record.definition.indicators.find(x=>x.id===id);
  await p.reload({waitUntil:'domcontentloaded'});
  await btn(title).click();
  const reopened=deps.locator('details').filter({hasText:id});await reopened.locator('summary').click();
  for(const record of results){
   const field=control(reopened,record.key.replaceAll('_',' '));
   const after=typeof record.expected==='boolean'?await field.isChecked():await field.inputValue();
   assert.equal(persisted.settings[record.key],record.expected);
   assert.equal(after,typeof record.expected==='boolean'?record.expected:String(record.expected));
   log.checks.push({...record,after,persisted:persisted.settings[record.key],producerId:id});
  }
  log.families.push({family,version:record.version,strategyId:record.strategy_id,persisted:results.length,structureId});
 }catch(e){log.errors.push([family,String(e)]);}
}
await browser.close();await fs.writeFile(out+'strategy-persistence.json',JSON.stringify(log,null,2));
console.log(JSON.stringify({families:log.families.map(({family,persisted,validation})=>[family,persisted,validation?.errors]),errors:log.errors,checks:log.checks.length},null,2));