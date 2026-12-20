import {expect,test} from '@playwright/test';

test('Forex recording thresholds keep their symbol, notify once and retain review history',async({page},info)=>{
  const now=Date.now(),id='a'.repeat(32);
  const capture={id,venue:'FX',state:'RUNNING',started:now-1000,deadline:now+60000,server_ms:now,
    symbols:['EURUSD','GBPUSD'],quotes:[],observations:0,gaps:0,mode:'Offline test'};
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.terminal-tab','markets');
    Object.assign(window,{Notification:class {
      static permission='granted';
      static async requestPermission(){return 'granted';}
      constructor(title:string){sessionStorage.setItem('notices',(sessionStorage.getItem('notices')||'')+title);}
    }});
  });
  await page.route('**/markets/captures?venue=FX',route=>route.fulfill({json:[capture]}));
  await page.route('**/markets/captures/'+id,route=>route.fulfill({json:capture}));
  await page.route('**/markets/live/**',route=>route.fulfill({json:{bars:[]}}));
  const rule={id:'r1',symbol:'EURUSD',level:110000,edge:'ABOVE',revision:'v1',status:'ARMED',price:0,observed:null as number|null};
  const history={...rule,id:'r0',status:'FIRED',observed:now-1000,price:110000};
  let armed=false;
  await page.route('**/markets/alerts**',async route=>{
    const request=route.request();
    if(request.method()==='GET')return route.fulfill({json:armed?[rule,history]:[history]});
    const action=new URL(request.url()).pathname.split('/').at(-1);
    if(action==='alerts'){
      expect(request.postDataJSON()).toEqual({symbol:'EURUSD',session:id,edge:'ABOVE',price:'1.10000'});
      armed=true;
    }else if(action==='edit'){
      expect(request.postDataJSON()).toEqual({symbol:'EURUSD',session:id,edge:'ABOVE',price:'1.10200',revision:'v1'});
      rule.level=110200;
    }else if(action==='pause')rule.status='PAUSED';
    else if(action==='resume')rule.status='ARMED';
    else if(action==='acknowledge')rule.status='ACKNOWLEDGED';
    else throw Error('Unexpected alert action');
    return route.fulfill({json:{id:rule.id}});
  });
  await page.goto('/');
  const panel=page.locator('.price-alerts');
  await panel.locator('summary').click();
  const button=(name:string)=>panel.getByRole('button',{name,exact:true});
  await button('Desktop alerts').click();
  await expect(button('Desktop alerts')).toHaveAttribute('aria-pressed','true');
  await panel.getByLabel('Price',{exact:true}).fill('1.10000');
  await button('Arm').click();
  const first=panel.locator('.price-rule').first();
  await first.getByText('Pause',{exact:true}).click();
  await expect(first).toContainText('paused');
  await button('Edit').click();
  await first.getByLabel('Price').fill('1.10200');
  await button('Save threshold').click();
  await expect(first).toContainText('1.10200');
  await button('Resume').click();
  await expect(first).toContainText('armed');
  Object.assign(rule,{status:'FIRED',observed:now+1,price:110201});
  await expect(first).toContainText('Triggered at 1.10201');
  await panel.screenshot({path:info.outputPath('thresholds.png')});
  await page.setViewportSize({width:390,height:844});
  await panel.screenshot({path:info.outputPath('thresholds-mobile.png')});
  expect(await panel.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await page.waitForResponse(r=>r.url().includes('alerts?session='));
  await first.getByText('Acknowledge',{exact:true}).click();
  await expect(first).toContainText('acknowledged');
  expect(await page.evaluate(()=>sessionStorage.getItem('notices'))).toBe('TradeForge · FX · EURUSD');
  // The terminal poll can overtake the alerts poll at the recording deadline.
  const finalRule={...rule,id:'r2',status:'FIRED',observed:capture.deadline-1};
  await page.route('**/markets/alerts?session=*',async route=>{
    if(await button('Desktop alerts').count())return route.fallback();
    return route.fulfill({json:[finalRule,rule,history]});
  });
  Object.assign(capture,{state:'COMPLETE',server_ms:capture.deadline});
  await expect(button('Desktop alerts')).toHaveCount(0);
  await expect.poll(()=>page.evaluate(()=>sessionStorage.getItem('notices'))).toBe('TradeForge · FX · EURUSDTradeForge · FX · EURUSD');
});
