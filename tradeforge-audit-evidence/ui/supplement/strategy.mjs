import {chromium} from '../../../frontend/node_modules/playwright/index.mjs';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
const out=new URL('.',import.meta.url).pathname.replace(/^\/(?=[A-Za-z]:)/,'');
const base='http://127.0.0.1:4296', root='/research/api/strategies/v1';
const browser=await chromium.launch();
const p=await browser.newPage({viewport:{width:1440,height:900}});
p.setDefaultTimeout(6000);
await p.goto(base,{waitUntil:'domcontentloaded',timeout:25000});
const button=n=>p.getByRole('button',{name:n,exact:true});
const save=n=>p.screenshot({path:out+n+'.png'});
const post=(path,action)=>Promise.all([p.waitForResponse(r=>new URL(r.url()).pathname===root+path&&r.request().method()==='POST'),action()]);
const catalog=await (await p.request.get(base+root+'/capabilities')).json();
await button('Strategy Builder').click();
const familyArea=p.locator('section').filter({has:p.getByRole('heading',{name:'Indicator dependencies',exact:true})}).filter({has:button('Add indicator')}).last();
const report={browser:browser.version(),fields:[],draft:{},errors:[]};
async function run(id,fn){try{report.draft[id]=await fn();}catch(e){report.errors.push([id,String(e)]);}}
const start=()=>button('Use Bearish CRT / SMT template').click();
const label=(container,name)=>container.locator('label').filter({hasText:new RegExp('^'+name.replace(/[.*+?^$(){}|[\]\\]/g,'\\$&'))}).first().locator('input,select');
const editor=()=>p.locator('.strategy-editor').first();
await start();
await run('capability-fields',async()=>{
 const families=Object.entries(catalog.indicators);
 await button('Add indicator').click();
 const row=familyArea.locator('details.strategy-subgroup').last();await row.locator('summary').click();
 const current=await row.locator('summary').textContent();const added=current.split(' · ').at(-1);
 for(const [type,producer] of families){
  await label(row,'Indicator type').selectOption(type);
  const changed={};
  for(const [key,schema] of Object.entries(producer.parameters)){
   try{
    const field=schema.anyOf?.find(o=>o.type!=='null')??schema;
    const c=label(row,key.replaceAll('_',' '));
    const def=producer.defaults[key];
    let planned;
    if(field.enum){
     planned=field.enum.find(x=>x!==def);
     if(planned!==undefined){planned=String(planned);await c.selectOption(planned);}
    }else if(field.type==='boolean'){
     planned=!Boolean(def);await c.setChecked(planned);
    }else if(field.type==='integer'||field.type==='number'){
     const max=field.maximum??10000;const min=field.minimum??field.exclusiveMinimum??0;const prev=Number(def??min);
     const step=field.type==='integer'?1:0.25;
     planned=prev+step<=max?prev+step:prev-step>=min?prev-step:undefined;
     if(planned!==undefined)await c.fill(String(planned));
    }else{
     planned=key.includes('timezone')?'Etc/UTC':key.includes('open')||key.includes('close')||key.includes('boundary')?'12:00':'audit';
     if(planned===def)planned='UTC';
     await c.fill(planned);
    }
    changed[key]={def,planned:planned??null,hasAlternative:planned!==undefined};
   }catch(e){report.errors.push([type+'.'+key,String(e)]);}
  }
  const [r]=await post('/validate',()=>button('Validate definition').click());const payload=r.request().postDataJSON();
  const dep=payload.indicators.find(dep=>dep.id===added);
  const verdict=await r.json();
  for(const [key,v] of Object.entries(changed)){
   const actual=dep?.settings?.[key];
   if(v.hasAlternative)assert.equal(actual,v.planned,type+'.'+key);
   report.fields.push({id:'STRAT-SET.'+type+'.'+key, ...v, actual:actual??null, submittedType:dep?.indicator??null, http:r.status(), validation:verdict.errors??verdict.issues??verdict.status??null});
  }
 }
 return {families:families.map(([kind])=>kind),fields:report.fields.length};
});
await run('draft-revision',async()=>{
 await p.reload({waitUntil:'domcontentloaded'});await start();
 await p.getByLabel('Strategy name').fill('Audit strategy definition '+process.pid);
 const context=p.getByRole('region',{name:'context phase'});
 await context.getByRole('button',{name:'Add nested group',exact:true}).click();
 const nested=context.locator('.strategy-group').last();
 await nested.getByRole('button',{name:'Add condition',exact:true}).click();
 const age=nested.getByLabel('Evidence age in seconds');
 await age.fill('0');let [r]=await post('/validate',()=>button('Validate definition').click());const invalid=await r.json();
 const v=p.getByRole('region',{name:'Definition validation'});await v.getByRole('alert').filter({hasText:'max_age_seconds'}).first().waitFor();
 await v.scrollIntoViewIfNeeded();await save('strategy-invalid-age');
 await age.fill('3600'); await nested.getByLabel('Rule dependency').selectOption('smt'); await nested.getByLabel('Observation selection').selectOption('EARLIEST_ELIGIBLE');
 const smtRow=familyArea.locator('details').filter({hasText:'SMT v'}).first();await smtRow.locator('summary').click();
 const period=label(smtRow,'period');const initial=await period.inputValue();await period.fill('4');
 const [cr]=await post('',()=>button('Save strategy').click());assert.equal(cr.status(),201,await cr.text());
 const first=await cr.json();assert.equal(first.definition.indicators.find(x=>x.indicator==='SMT').settings.period,4);
 await p.setViewportSize({width:1366,height:768});await p.reload({waitUntil:'domcontentloaded'});
 await button('Audit strategy definition '+process.pid).click();await smtRow.locator('summary').click();assert.equal(await period.inputValue(),'4');
 const desc=p.getByLabel('Description');const prior=await desc.inputValue();await desc.fill('Unsaved temporary edit');
 await button('Reload saved definition').click();await p.waitForTimeout(300);assert.equal(await desc.inputValue(),prior);
 await desc.fill('Audit revision makes the rule document explicit.');
 const [rr]=await post('/'+first.strategy_id+'/revisions',()=>button('Save revision').click());assert.equal(rr.status(),201,await rr.text());
 const second=await rr.json();assert.equal(second.version,2);
 await button('Compare versions').click();await p.getByText('Audit revision makes the rule document explicit.',{exact:false}).last().waitFor();
 await button('Compare versions').scrollIntoViewIfNeeded();await save('strategy-version-diff');
 return {first:{id:first.strategy_id,version:first.version,settings:first.definition.indicators.find(x=>x.indicator==='SMT').settings},second:{id:second.strategy_id,version:second.version,description:second.definition.description},initialPeriod:initial,invalid,reloadDiscardsUnsaved:true};
});
await run('numeric-enum-repro',async()=>{
 await start();
 const row=familyArea.locator('details').filter({hasText:'CRT v'}).first();await row.locator('summary').click();
 const control=label(row,'history bars');
 const before=await control.inputValue();
 const assertPayload = async(value)=>{
  await control.selectOption(value);
  const [response]=await post('/validate',()=>button('Validate definition').click());
  const payload=response.request().postDataJSON();
  const actual=payload.indicators.find(x=>x.indicator==='CRT').settings.history_bars;
  const result=await response.json();
  assert.equal(typeof actual,'string');
  assert.ok(result.errors.some(item=>item.code==='INVALID_INDICATOR_PARAMETER'&&item.path.endsWith('.history_bars')));
  return {actual,errors:result.errors};
 };
 const forbidden=await assertPayload('10000');
 const allowed=await assertPayload('2000');
 const validation=p.getByRole('region',{name:'Definition validation'});
 await validation.scrollIntoViewIfNeeded();await save('strategy-allowed-history-rejected');
 return {before,forbidden,allowed};
});
await browser.close();await fs.writeFile(out+'strategy.json',JSON.stringify(report,null,2));console.log(JSON.stringify({draft:report.draft,errors:report.errors,fields:report.fields.length},null,2));