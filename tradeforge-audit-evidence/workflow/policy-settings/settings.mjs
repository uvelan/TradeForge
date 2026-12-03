import { chromium } from '../../../frontend/node_modules/playwright/index.mjs';
import { writeFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const browser = await chromium.launch();
const context = await browser.newContext({viewport:{width:1440,height:900},timezoneId:'UTC'});
const page = await context.newPage();
page.setDefaultTimeout(7000);
const endpoint = '/research/api/strategies/v1';
const results = {};
const visible = text => page.getByText(text,{exact:true});
const btn = name => page.getByRole('button',{name,exact:true});
const control = name => page.getByLabel(name);
const get = (obj,key) => {
  if (key.startsWith('risk.') && key.endsWith('.instrument_limit')) {
    return obj?.risk?.instrument_limits?.find(item=>item.role===key.split('.')[1].toUpperCase())?.max_risk_percent;
  }
  return key.split('.').reduce((parent,part)=>parent?.[part],obj);
};
const record = () => writeFileSync(new URL('./receipt.json',import.meta.url),JSON.stringify(results,null,2));
const interact = async (label,value) => {
  const item = control(label);
  if (await item.evaluate(e=>e.tagName)==='SELECT') await item.selectOption(String(value));
  else await item.fill(String(value));
  return item.inputValue();
};
const ev = async (path,action) => {
  const pending = page.waitForResponse(r=>new URL(r.url()).pathname===endpoint+path && r.request().method()==='POST');
  await btn(action).click();
  const response = await pending;
  return {http:response.status(), sent:response.request().postDataJSON(), body:await response.json()};
};
const chooseTemplate = async (name) => {
  await page.goto('http://127.0.0.1:4397/');
  if (!(await btn('Use Bearish CRT / SMT template').isVisible())) await btn('Strategy Builder').click();
  await btn('Use Bearish CRT / SMT template').click();
  if(await btn('Revise as schema 2').isVisible()) await btn('Revise as schema 2').click();
  await interact('Strategy name',name);
};
const scope = [
 ['instruments.primary.symbol','Primary symbol','GBPUSD'],
 ['instruments.comparison.symbol','Comparison symbol','EURUSD'],
 ['instruments.primary.source','Primary source','MT5_SAVED'],
 ['instruments.comparison.source','Comparison source','MT5_SAVED'],
 ['instruments.primary.price_basis','Primary basis','ASK'],
 ['instruments.comparison.price_basis','Comparison basis','ASK'],
 ['instruments.primary.modeled_delay_seconds','Primary modeled delay (seconds)',2],
 ['instruments.comparison.modeled_delay_seconds','Comparison modeled delay (seconds)',15],
 ['timeframes.context','Context timeframe','M1'],
 ['timeframes.trigger','Trigger timeframe','M1'],
];
const calendar = [
 ['instruments.calendar.timezone','Calendar timezone','Europe/London'],
 ['instruments.calendar.sunday_open','sunday open','22:15'],
 ['instruments.calendar.friday_close','friday close','21:45'],
];
const management = [
 ['attempt.context_mode','Context activation','CONTINUOUS'],
 ['attempt.expiry_origin','Expiry origin','SETUP_ACTIVATION'],
 ['attempt.candidate_limit','Candidate limit',11],
 ['attempt.crt_reference_alias','Tracked CRT family','crt_reference'],
 ['trade_intent.role','Traded instrument','COMPARISON'],
 ['trade_intent.direction','Trade direction','LONG'],
 ['trade_intent.entry.kind','Entry intent','LIMIT'],
 ['trade_intent.entry.price.value','Fixed absolute entry price',1.29851],
 ['trade_intent.entry.price.basis','Entry price basis','BID'],
 ['trade_intent.earliest','Earliest execution','AFTER_CAUSAL_AVAILABILITY'],
 ['trade_intent.expiry.unit','Order expiry unit','ELIGIBLE_BARS'],
 ['trade_intent.expiry.count','Order expiry count',3],
 ['trade_intent.expiry.timeframe','Order expiry timeframe','M1'],
 ['risk.account_risk_pct','Account risk per trade (%)',0.5],
 ['risk.max_simultaneous_exposure_pct','Simultaneous exposure (%)',2],
 ['risk.max_session_loss_pct','Session loss limit (%)',3],
 ['risk.min_reward_risk','Minimum reward / risk',1.75],
 ['risk.primary.instrument_limit','PRIMARY instrument risk cap (%)',0.6],
 ['risk.comparison.instrument_limit','COMPARISON instrument risk cap (%)',0.8],
 ['execution.price_basis','Execution price basis','BID'],
 ['execution.intrabar','Intrabar ambiguity','ADVERSE_FIRST'],
 ['execution.spread_bps','spread bps',1.25],
 ['execution.slippage_bps','slippage bps',0.13],
 ['execution.commission_bps','commission bps',0.75],
 ['management.initial_stop.distance','Initial stop distance (pips)',11.5],
 ['management.target.multiple','Target (R multiple)',2.5],
 ['management.break_even_at_r','Break-even (R multiple)',0.8],
 ['management.trailing_pips','Trailing stop (pips)',9.25],
 ['management.partial_exit.at_r','Partial exit at (R multiple)',1.2],
 ['management.partial_exit.percent','Partial exit size (%)',35],
 ['management.time_exit.unit','Time-based exit unit','ELIGIBLE_BARS'],
 ['management.time_exit.count','Time-based exit count',12],
 ['management.time_exit.timeframe','Time-based exit timeframe','M1'],
];
const fields = async items => {
  const output = {};
  for(const [id,label,val] of items){
    const before = await control(label).inputValue().catch(()=>null);
    output[id] = {label,before,after:await interact(label,val),expected:val};
  }
  return output;
};
const run = async (key,name,items,setup,readiness=false) => {
  await chooseTemplate(name);
  const result = results[key]={name,fields:{}};
  if(setup) await setup();
  result.fields = await fields(items);
  const validate = result.validate=await ev('/validate','Validate definition');
  if(readiness) result.readiness=await ev('/validate','Check readiness');
  if(validate.body.valid){
    result.save=await ev('','Save strategy');
    if(result.save.http===201){
      const id = result.save.body.strategy_id;
      await page.reload();
      if (!(await btn('Use Bearish CRT / SMT template').isVisible())) await btn('Strategy Builder').click();
      const pending = page.waitForResponse(r=>new URL(r.url()).pathname===endpoint+'/'+id && r.request().method()==='GET');
      await btn(name).click();
      const response=await pending;
      result.reopen={http:response.status(),body:await response.json()};
    }
  }
  if(key==='invalid-dependencies') result.rejectedSave=await ev('','Save strategy');
  for(const [id,row] of Object.entries(result.fields)){
    row.sent=get(validate.sent,id);
    row.validated=get(validate.body.definition,id);
    row.saved=get(result.save?.body.definition,id);
    row.reopened=get(result.reopen?.body.definition,id);
    if(result.reopen && row.label) row.reopenedControl=await control(row.label).inputValue().catch(()=>null);
  }
  if(['management','unbound'].includes(key)){
    const id='management.partial_exit';
    result.fields[id]={label:'Configure partial exit',before:null,after:{at_r:1.2,percent:35},
      expected:{at_r:1.2,percent:35},sent:get(validate.sent,id),validated:get(validate.body.definition,id),
      saved:get(result.save?.body.definition,id),reopened:get(result.reopen?.body.definition,id),
      reopenedControl:result.reopen ? await btn('Remove partial exit').isVisible() : null};
  }
  record();
};
const partial = async()=>{if(await btn('Configure partial exit').isVisible()) await btn('Configure partial exit').click();};
try {
  await run('unbound','Audit unbound order and exit timeframe',management,partial,true);
  const boundManagement = management.map(row=>row);
  const managementBase = async()=>{
    await partial();
    await interact('Context timeframe','M1');
    await interact('Tracked CRT family','');
    await interact('Earliest execution','');
  };
  await run('management','Audit management draft',boundManagement,managementBase,true);
  await run('invalid-dependencies','Audit invalid risk and exits',boundManagement.map(row=>{
    const override = {'Trade direction':'SHORT','Minimum reward / risk':2.45,'COMPARISON instrument risk cap (%)':0.25,'Break-even (R multiple)':2.5};
    return [row[0],row[1],override[row[1]]??row[2]];
  }),managementBase);
  await run('missing-price','Audit fixed entry missing price',boundManagement.filter(row=>!row[0].includes('trade_intent.entry.price')),managementBase,true);
  await run('scope','Audit incompatible scope draft',scope,null,true);
  await run('scope-mt5','Audit MT5 source draft',scope.filter(row=>!row[0].includes('price_basis')&&!row[0].startsWith('timeframes.')),null);
  await run('scope-ask','Audit Dukascopy ASK draft',scope.filter(row=>row[0].includes('price_basis')),null);
  await run('scope-context','Audit M1 context draft',scope.filter(row=>row[0]==='timeframes.context'),null);
  await run('scope-trigger','Audit M1 trigger draft',scope.filter(row=>row[0]==='timeframes.trigger'),null);
  await run('strict-compatible','Audit strict MT5 mode draft',[['availability_modes','Evaluation purpose','STRICT_RECORDED']],async()=>{
    await interact('Primary source','MT5_SAVED');
    await interact('Comparison source','MT5_SAVED');
  },true);
  await run('calendar-hours','Audit weekly calendar draft',calendar,null);
  await run('calendar-kind','Audit continuous calendar draft',[['instruments.calendar.kind','Market calendar','continuous']],null);
  await run('strict','Audit strict mode draft',[['availability_modes','Evaluation purpose','STRICT_RECORDED']],null,true);
  await run('invalid','Audit invalid fixed entry',[
    ['trade_intent.entry.kind','Entry intent','STOP'],
    ['management.target.multiple','Target (R multiple)',0],
    ['attempt.candidate_limit','Candidate limit',129],
  ],null,true);
} catch(error) {
  results.error=String(error);
  record();
  throw error;
} finally {
  await browser.close();
}


