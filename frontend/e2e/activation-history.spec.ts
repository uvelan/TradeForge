import {expect,test,type Page} from '@playwright/test';

const path='/research/api/markets/activation';
const route='**'+path;
const pin=(n:number)=>n.toString(16).padStart(64,'0');
const fx={identity:pin(101),symbol:'EURUSD',venue:'FX'};
const cash={identity:pin(102),symbol:'ALPHA',venue:'NSE'};
const staged={...cash,id:pin(11),report:pin(21),action:'STAGED',reason:'VALIDATED',at_ms:1770181623000,
  session:'NSE:2026-02-04',from_rule:'CASH_TREND_V1',to_rule:'CASH_TREND_V1_MOVE'};
const active={...fx,id:pin(12),report:pin(22),action:'ACTIVATED',reason:'NEXT_SESSION',at_ms:1770181624000,
  session:'FX:2026-02-03',from_rule:'FX_GAP_V1',to_rule:'FX_GAP_V1_MOVE'};
function state(rev:number,current:(typeof active)[]=[],enabled=false){
  return {mode:'PAPER',order_authority:false,revision:pin(rev),configured:true,running:true,health:'WAITING',
    current,items:current,next:null,enabled};
}

async function journal(page:Page){
  await page.goto('/');
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.getByRole('button',{name:'Browse methods'}).click();
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  await expect(dialog).toBeVisible();
  const writes:string[]=[],reads:string[]=[];
  page.on('request',r=>{
    if(r.method()!=='GET'&&r.url().includes('/markets/'))writes.push(r.url());
    if(r.url().includes(path))reads.push(r.method());
  });
  await dialog.getByRole('button',{name:'Rule changes',exact:true}).click();
  const ui=dialog.getByRole('region',{name:'Rule changes'});
  return {dialog,ui,writes,reads};
}

async function controls(page:Page){
  const paper={mode:'PAPER',order_authority:false,revision:pin(7),plan:pin(8),registry_id:pin(9),
    state:'RUNNING',health:'MONITORING',configured:true,available:[fx,cash],
    policy:{win_target:1,max_attempts:3,retry_ms:60000,min_rr_bps:15000,usd_cents:1000000,inr_paise:10000000},
    lanes:[fx,cash].map(i=>({...i,currency:i===fx?'USD':'INR',attempts:0,wins:0,targets:0,net:0,
      quantity:0,status:'WAIT_BAR',reason:null,win_target:1,max_attempts:3}))};
  await page.route('**/research/api/markets/paper-controls',r=>r.fulfill({json:paper}));
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  await page.goto('/');
  await page.locator('.market-desk').getByRole('button',{name:'Data and practice'}).click();
  const desk=page.locator('.instrument-check');
  await desk.locator('summary').first().click();
  await desk.getByText('Paper trading controls',{exact:true}).click();
  const ui=desk.getByRole('region',{name:'Automatic paper rule changes'});
  const button=(name:string)=>ui.getByRole('button',{name,exact:true});
  return {ui,button,consent:ui.getByLabel(/Allow future paper entries/)};
}

test('synthetic session lesson is local and the paper history stays read-only',async({page},info)=>{
  await page.setViewportSize({width:1280,height:1060});
  const {dialog,ui,writes,reads}=await journal(page);
  const button=(name:string|RegExp)=>ui.getByRole('button',{name});
  await expect(ui.getByRole('status')).toContainText('filter skips this signal');
  await button('3 ticks').click();
  await expect(ui.getByRole('status')).toContainText('meets the three-tick minimum');
  await dialog.screenshot({path:info.outputPath('rule-change-lesson.png'),animations:'disabled'});
  await button(/At review/).press('Enter');
  await expect(ui.getByRole('heading',{name:'Stage the movement filter'})).toBeVisible();
  await button('Insufficient evidence').click();
  await expect(button(/Retained/)).toHaveAttribute('aria-pressed','true');
  await button(/Next eligible session/).click();
  await expect(ui).toContainText('original cash trend rule still applies');
  await button('Passed review').click();
  await button(/Later safeguards/).click();
  await expect(ui).toContainText('worker suspends the filter');
  await button('Manual rollback').click();
  await expect(ui).toContainText('rolls back this symbol in one action');
  await expect(ui).toContainText('Three consecutive closed losses');
  await page.setViewportSize({width:390,height:844});
  await button(/Next eligible session/).click();
  await ui.getByRole('img').scrollIntoViewIfNeeded();
  expect(await dialog.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await page.screenshot({path:info.outputPath('rule-change-phone.png'),animations:'disabled'});
  expect(reads).toEqual([]);
  await button('Paper history').click();
  await expect(ui.getByText(/No recorded changes/)).toBeVisible();
  expect(reads).toContain('GET');
  expect(writes).toEqual([]);
});

test('paper history displays the rule and evidence for the selected cursor without exposing commands',async({page})=>{
  const {ui,writes}=await journal(page);
  await page.route(route,r=>r.fulfill({json:{...state(3,[active],true),next:active.id}}));
  await page.route(route+'?before='+active.id,r=>r.fulfill({json:{...state(3,[active],true),items:[staged]}}));
  await ui.getByRole('button',{name:'Paper history'}).click();
  await ui.getByText(/FX · EURUSD/).click();
  await expect(ui.getByText(active.report)).toBeVisible();
  await expect(ui).toContainText('From FX_GAP_V1 to FX_GAP_V1_MOVE');
  await ui.getByRole('button',{name:'Older changes'}).click();
  await ui.getByText(/NSE · ALPHA/).click();
  await expect(ui.getByText(staged.report)).toBeVisible();
  await expect(ui.getByRole('button',{name:/Roll back|Cancel staged|Enable automatic/})).toHaveCount(0);
  await ui.getByRole('button',{name:'Newer changes'}).click();
  await expect(ui.getByText(/FX · EURUSD/)).toBeVisible();
  expect(writes).toEqual([]);
});

test('paper opt-in binds the exact revision and individual reverts leave the other symbol intact',async({page},info)=>{
  await page.setViewportSize({width:390,height:844});
  let data=state(0);
  const writes:unknown[]=[];
  await page.route(route,r=>{
    if(r.request().method()==='POST'){
      const body=r.request().postDataJSON();
      writes.push(body);
      if(body.action==='ENABLE')data=state(1,[],true);
      if(body.action==='ROLLBACK')data=state(writes.length+1,data.current.filter(i=>i.identity!==body.identity),true);
      if(body.action==='DISABLE')data=state(5);
    }
    return r.fulfill({json:data});
  });
  const {ui,button,consent}=await controls(page);
  const enable=button('Enable automatic changes');
  await expect(enable).toBeDisabled();
  await consent.check();
  await expect(enable).toBeEnabled();
  expect(writes).toEqual([]);
  await enable.click();
  await expect(ui.getByText('No staged or active filters.')).toBeVisible();
  data={...state(2,[active,staged],true),running:false,health:'CHECK_EVIDENCE'};
  await button('Refresh rule status').click();
  const cancel=button('Cancel staged change for NSE ALPHA');
  const rollback=button('Roll back FX EURUSD');
  await expect(rollback).toBeEnabled();
  await expect(cancel).toBeEnabled();
  expect(await ui.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await ui.screenshot({path:info.outputPath('paper-filter-controls.png'),animations:'disabled'});
  await cancel.click();
  await expect(cancel).toHaveCount(0);
  await expect(rollback).toBeEnabled();
  await rollback.click();
  await expect(ui.getByText('No staged or active filters.')).toBeVisible();
  await button('Disable automatic changes').click();
  await expect(consent).not.toBeChecked();
  await expect(enable).toBeDisabled();
  expect(writes).toEqual([{action:'ENABLE',revision:pin(0)},
    {action:'ROLLBACK',revision:pin(2),identity:cash.identity},
    {action:'ROLLBACK',revision:pin(3),identity:fx.identity},
    {action:'DISABLE',revision:pin(4)}]);
});

test('paused, unverified or stale settings cannot enable the filter or silently repeat a command',async({page})=>{
  let data={...state(0),running:false};
  const writes:unknown[]=[];
  await page.route(route,r=>{
    if(r.request().method()==='POST'){
      writes.push(r.request().postDataJSON());
      return r.fulfill({status:409,json:{detail:'conflict'}});
    }
    return r.fulfill({json:data});
  });
  const {ui,button,consent}=await controls(page);
  const refresh=button('Refresh rule status');
  await expect(consent).toBeDisabled();
  data={...state(1),health:'OFF'};
  await refresh.click();
  await expect(ui.getByText('Worker off')).toBeVisible();
  await expect(consent).toBeDisabled();
  data={...state(2),order_authority:true};
  await refresh.click();
  await expect(ui.getByRole('alert')).toContainText('Rule status unavailable');
  await expect(consent).toHaveCount(0);
  data=state(3);
  await refresh.click();
  await consent.check();
  data=state(4);
  await expect(consent).not.toBeChecked({timeout:9000});
  await consent.check();
  await button('Enable automatic changes').click();
  await expect(ui.getByRole('alert')).toContainText('Change unconfirmed');
  await expect(consent).toHaveCount(0);
  await refresh.click();
  await expect(consent).not.toBeChecked();
  expect(writes).toEqual([{action:'ENABLE',revision:pin(4)}]);
});
