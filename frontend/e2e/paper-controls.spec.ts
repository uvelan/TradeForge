import {expect, test, type Page} from '@playwright/test';

const path='**/research/api/markets/paper-controls';
const fx={venue:'FX',symbol:'EURUSD',identity:'a'.repeat(64)};
const cash={venue:'NSE',symbol:'SYNTH',identity:'b'.repeat(64)};
const plan='c'.repeat(64),registry_id='d'.repeat(64);
const policy={win_target:1,max_attempts:3,retry_ms:60000,min_rr_bps:15000,usd_cents:1000000,inr_paise:10000000};
const pin=(n:number)=>String(n).repeat(64);
function snapshot(state:string,n:number,selected=[fx,cash]){
  const configured=state!=='OFF';
  return {mode:'PAPER',order_authority:false,revision:pin(n),plan,registry_id,state,
    health:configured?'MONITORING':'OFF',configured,policy:configured?policy:null,available:[fx,cash],
    lanes:configured?selected.map(m=>({...m,currency:m===fx?'USD':'INR',
      attempts:2,wins:1,targets:0,net:m===fx?-250:1550,quantity:0,status:'BLOCKED',
      evaluation:m===fx?{cutoff_ms:1704067200000,receipt:pin(1),lane_receipt:pin(2),features:2,
        calculations:4,side:'BUY',reason:'SIGNAL',members:[{version:'FX_GAP_V1',disposition:'WINNER'}]}:null,
      reason:'WIN_TARGET_REACHED',win_target:1,max_attempts:3})):[]};
}
async function openPanel(page:Page){
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  await page.goto('/');
  await page.locator('.market-desk').getByRole('button',{name:'Data and practice'}).click();
  const desk=page.locator('.instrument-check');
  await desk.locator('summary').first().click();
  const panel=desk.locator('.paper-controls');
  await panel.getByText('Paper trading controls',{exact:true}).click();
  return panel;
}

test('paper selection requires distinct consent and sends exact policy units on a narrow screen',async({page})=>{
  await page.setViewportSize({width:390,height:844});
  const writes:unknown[]=[];
  const edited={...policy,min_rr_bps:20751,retry_ms:60501,usd_cents:1000029,inr_paise:10000001};
  let data=snapshot('OFF',0);
  await page.route(path,route=>{
    if(route.request().method()==='POST'){
      writes.push(route.request().postDataJSON());
      data={...snapshot('RUNNING',1),policy:edited};
    }
    return route.fulfill({json:data});
  });
  const panel=await openPanel(page);
  const start=panel.getByRole('button',{name:'Enable paper trading'});
  const consent=panel.getByLabel(/I approve automatic paper simulation/);
  await expect(start).toBeDisabled();
  await expect(consent).toBeDisabled();
  await panel.getByLabel('FX EURUSD').check();
  await consent.check();
  await panel.getByLabel('NSE SYNTH').check();
  await expect(consent).not.toBeChecked();
  await consent.check();
  await panel.getByLabel('Wins per session').fill('4');
  await expect(panel.getByText(/Allow at least one/)).toBeVisible();
  await expect(consent).not.toBeChecked();
  await expect(consent).toBeDisabled();
  await panel.getByLabel('Wins per session').fill('1');
  await panel.getByLabel(/Retry delay/).fill('60.501');
  await panel.getByLabel(/Minimum reward/).fill('2.0751');
  await panel.getByLabel(/Cash capital/).fill('100000.01');
  const dollars=panel.getByLabel(/FX capital/);
  for(const value of ['1e4','10000.291','99.99','100000000.01','']){
    await dollars.fill(value);
    await expect(consent).toBeDisabled();
  }
  await dollars.fill('10000.29');
  await consent.check();
  expect(writes).toEqual([]);
  expect(await panel.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await start.click();
  await expect(panel.getByText('Running',{exact:true})).toBeVisible();
  expect(writes).toEqual([{action:'ENABLE',revision:pin(0),consent:true,policy:edited,
    plan,registry_id,identities:[fx.identity,cash.identity]}]);
  await expect(panel.getByText('-$2.50',{exact:true})).toBeVisible();
  await expect(panel.getByText('₹15.50',{exact:true})).toBeVisible();
  await expect(panel.getByText('win target reached',{exact:true})).toHaveCount(2);
  await expect(panel.getByText('Target hits',{exact:true})).toHaveCount(2);
  await panel.getByText(/Last strategy check · buy signal/).click();
  await expect(panel.getByText('FX_GAP_V1 · Selected for risk checks')).toBeVisible();
  await expect(panel.getByText(/Batch of 2 instruments · 4 calculations/)).toBeVisible();
  expect(await panel.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
});

test('emergency exits remain available after capture stops, then rebind requires a separate resume',async({page})=>{
  const writes:unknown[]=[];
  let restored=false;
  let data=snapshot('RUNNING',1);
  await page.route(path,route=>{
    if(route.request().method()==='POST'){
      const body=route.request().postDataJSON();
      writes.push(body);
      const states:Record<string,string>={EMERGENCY:'EMERGENCY',PAUSE:'PAUSED',REBIND:'PAUSED',RESUME:'RUNNING'};
      data=snapshot(states[body.action],writes.length+1,writes.length>=3?[cash]:[fx,cash]);
    }
    if(restored)return route.fulfill({json:data});
    return route.fulfill({json:{...data,plan:null,registry_id:null,available:[],health:'CHECK_OBSERVATION',
      lanes:data.lanes.map(l=>({...l,quantity:l.venue==='FX'?1000:0}))}});
  });
  const panel=await openPanel(page);
  await expect(panel.getByText(/Observation stopped/)).toBeVisible();
  await panel.getByRole('button',{name:'Emergency stop'}).click();
  const resume=panel.getByRole('button',{name:'Resume paper trading'});
  await expect(resume).toBeDisabled();
  await expect(panel.getByText(/Exits are pending/)).toBeVisible();
  const pause=panel.getByRole('button',{name:'Pause paper trading'});
  await expect(pause).toHaveCount(0);
  restored=true;
  await panel.getByRole('button',{name:'Refresh paper status'}).click();
  await pause.click();
  const save=panel.getByRole('button',{name:'Save paper symbols'});
  await expect(save).toBeDisabled();
  await panel.getByLabel('NSE SYNTH').check();
  await panel.getByLabel(/I approve automatic/).check();
  await save.click();
  await expect(panel.locator('.pc-ledger li')).toHaveCount(1);
  await expect(panel.getByText('Paused',{exact:true})).toBeVisible();
  await expect(panel.getByLabel(/FX capital/)).toHaveCount(0);
  await resume.click();
  await expect(panel.getByText('Running',{exact:true})).toBeVisible();
  expect(writes).toEqual([{action:'EMERGENCY',revision:pin(1)},{action:'PAUSE',revision:pin(2)},
    {action:'REBIND',revision:pin(3),plan,registry_id,identities:[cash.identity],consent:true},
    {action:'RESUME',revision:pin(4)}]);
});

test('an old reading cannot overwrite pause and a changed plan clears the confirmed selection',async({page})=>{
  let hold=false,revision=1;
  let release!:()=>void,entered!:()=>void;
  const delayed=new Promise<void>(done=>{release=done;});
  const pending=new Promise<void>(done=>{entered=done;});
  const writes:unknown[]=[];
  await page.route(path,async route=>{
    if(route.request().method()==='POST'){
      writes.push(route.request().postDataJSON());
      revision=2;
    }
    const data=snapshot(revision===1?'RUNNING':'PAUSED',revision);
    if(revision===3)data.plan='e'.repeat(64);
    if(hold&&revision===1){
      hold=false;
      entered();
      await delayed;
      return route.fulfill({json:data,headers:{'X-Paper-Delayed':'yes'}});
    }
    return route.fulfill({json:data});
  });
  const panel=await openPanel(page);
  const pause=panel.getByRole('button',{name:'Pause paper trading'});
  await expect(pause).toBeEnabled();
  hold=true;
  await panel.getByRole('button',{name:'Refresh paper status'}).click();
  await pending;
  await panel.getByRole('button',{name:'Refresh paper status'}).click();
  await pause.click();
  const paused=panel.getByText('Paused',{exact:true});
  await expect(paused).toBeVisible();
  const old=page.waitForResponse(r=>r.headers()['x-paper-delayed']==='yes');
  release();
  await old;
  await expect(paused).toBeVisible();
  const consent=panel.getByLabel(/I approve automatic/);
  await panel.getByLabel('FX EURUSD').check();
  await consent.check();
  revision=3;
  await expect(consent).not.toBeChecked({timeout:9000});
  await expect(panel.getByRole('button',{name:'Save paper symbols'})).toBeDisabled();
  expect(writes).toEqual([{action:'PAUSE',revision:pin(1)}]);
});

test('reject authority mismatches and never display unverified controls',async({page})=>{
  const writes:unknown[]=[];
  await page.route(path,route=>{
    if(route.request().method()==='POST')writes.push(route.request().postDataJSON());
    return route.fulfill({json:{...snapshot('RUNNING',1),order_authority:true}});
  });
  const panel=await openPanel(page);
  await expect(panel.getByRole('alert')).toContainText('Paper status unavailable');
  await expect(panel.getByRole('button')).toHaveCount(1);
  await expect(panel.getByRole('button',{name:'Refresh paper status'})).toBeVisible();
  expect(writes).toEqual([]);
});
