const {chromium}=require('../../../frontend/node_modules/playwright');
const fs=require('node:fs'), os=require('node:os'), path=require('node:path'), assert=require('node:assert/strict');
const url='http://127.0.0.1:4278/';
const out=__dirname;
(async()=>{
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'tradeforge-ui-fix-zoom-'));
 const ctx=await chromium.launchPersistentContext(path.join(temp,'profile'),{channel:'chrome',headless:true,viewport:null,args:['--window-size=1440,900']});
 try{
  const p=ctx.pages()[0]||await ctx.newPage();p.setDefaultTimeout(16000);p.on('pageerror',e=>console.log('Page error',e.message));p.on('response',r=>{if(r.url().includes('/market/candles'))console.log(r.status(),r.url());});
  const cdp=await ctx.newCDPSession(p);const {windowId}=await cdp.send('Browser.getWindowForTarget');
  await p.goto(url);
  await p.locator('.sidebar').getByRole('button',{name:'Market Terminal',exact:true}).click();
  await p.getByLabel('Market data source',{exact:true}).selectOption('DEMO');
  await p.locator('.terminal-footer-info').filter({hasText:/SIMULATED/}).waitFor();await p.getByLabel('Chart layout',{exact:true}).selectOption('4');
  await p.locator('.terminal-chart-columns .chart-input').nth(3).waitFor({state:'attached'}).catch(async error=>{console.log(await p.locator('.terminal-chart-columns').innerText());await p.screenshot({path:path.join(out,'geometry-interrupted.png')});throw error;});
  const results=[];
  const nativeCaptures=[];
  async function captureNative(name){
   const {cssVisualViewport}=await cdp.send('Page.getLayoutMetrics');
   const {clientWidth:width,clientHeight:height}=cssVisualViewport;
   const ratio=await p.evaluate(()=>devicePixelRatio); const {data}=await cdp.send('Page.captureScreenshot',{format:'png',captureBeyondViewport:true,clip:{x:0,y:0,width:Math.round(width*ratio),height:Math.round(height*ratio),scale:1}});
   const png=Buffer.from(data,'base64');
   const physical=[png.readUInt32BE(16),png.readUInt32BE(20)];
   fs.writeFileSync(path.join(out,name+'.png'),png);
   nativeCaptures.push({name,cssViewport:[width,height],physical});
   assert.deepEqual(physical,[1280,720]);
  }
  for(const [width,height,zoom] of [[1440,900,1],[1366,768,1],[1280,720,1],[1280,720,1.25]]){
   await cdp.send('Browser.setContentsSize',{windowId,width,height});
   if(zoom===1.25){
    const settings=await ctx.newPage();await settings.goto('chrome://settings/appearance');
    await settings.evaluate(()=>new Promise(done=>chrome.settingsPrivate.setDefaultZoom(1.25,done)));
    const actual=await settings.evaluate(()=>new Promise(done=>chrome.settingsPrivate.getDefaultZoom(done)));
    assert.equal(actual,zoom);await settings.close();await p.waitForFunction(()=>devicePixelRatio>=1.25);
   }
   await p.waitForTimeout(140);
   const geometry=await p.evaluate(()=>{
    const box=e=>e.getBoundingClientRect().toJSON();
    const zone=document.querySelector('.terminal-chart-columns');
    return {screen:{width:innerWidth,height:innerHeight,ratio:devicePixelRatio},zone:box(zone),scrollHeight:zone.scrollHeight,clientHeight:zone.clientHeight,
     panes:[...zone.querySelectorAll('.chart-input')].map(e=>{const value=box(e);
      return {...value,hit:Boolean(document.elementFromPoint(value.left+value.width/2,value.top+value.height/2)?.closest('.chart-input')),canvas:e.querySelectorAll('canvas').length,plotHeight:Math.max(0,...[...e.querySelectorAll('canvas')].map(box).filter(c=>c.width>value.width/2).map(c=>c.height))};})};
   });
   await p.screenshot({path:path.join(out,'four-panes-'+width+'-zoom-'+zoom+'.png')}); if(zoom===1.25)await captureNative('four-panes-native125-full');
   const layout=p.locator('#terminal-layout-slot summary');await layout.click();
   const actions=await p.getByRole('group',{name:'Desktop panel controls'}).getByRole('button').evaluateAll(buttons=>buttons.map(b=>{const r=b.getBoundingClientRect();return {text:b.textContent.trim(),top:r.top,right:r.right,bottom:r.bottom,left:r.left,hit:b.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2))};}));
   await p.screenshot({path:path.join(out,'layout-'+width+'-zoom-'+zoom+'.png')}); if(zoom===1.25)await captureNative('layout-native125-full');
   await layout.press('Escape');
   assert.equal(await layout.evaluate(e=>e===document.activeElement),true);
   results.push({width,height,zoom,geometry,actions});
  }
  fs.writeFileSync(path.join(out,'native125-full-screenshots.json'),JSON.stringify(nativeCaptures,null,2)); fs.writeFileSync(path.join(out,'geometry.json'),JSON.stringify(results,null,2));
  const table=results.map(({width,height,zoom,geometry,actions})=>({width,height,zoom,screen:geometry.screen,plotHeights:geometry.panes.map(p=>Math.round(p.plotHeight)),hitAreas:geometry.panes.map(p=>p.hit),actionTops:actions.map(a=>Math.round(a.top)),actionHit:actions.map(a=>a.hit)}));
  console.log(JSON.stringify(table,null,2));
  for(const {geometry,actions} of results) {
   assert.equal(geometry.panes.length,4);
   assert.ok(geometry.panes.every(p=>p.plotHeight>=65&&p.left>=geometry.zone.left-1&&p.bottom<=geometry.zone.bottom+1&&p.hit&&p.canvas>0));
   assert.ok(actions.length===4&&actions.every(a=>a.top>=0&&a.bottom<=geometry.screen.height&&a.left>=0&&a.right<=geometry.screen.width&&a.hit));
  }
 }finally{await ctx.close();}
})().catch(e=>{console.error(e);process.exitCode=1});