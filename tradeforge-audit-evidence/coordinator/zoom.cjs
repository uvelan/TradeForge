const { chromium } = require('../../frontend/node_modules/playwright');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

(async () => {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'tradeforge-zoom-'));
  const ctx = await chromium.launchPersistentContext(path.join(work, 'profile'), {
    channel:'chrome', headless:true, viewport:null, args:['--window-size=1280,720'],
  });
  try {
    const p = ctx.pages()[0] || await ctx.newPage();
    const cdp=await ctx.newCDPSession(p);
    const {windowId}=await cdp.send('Browser.getWindowForTarget');
    await cdp.send('Browser.setContentsSize',{windowId,width:1280,height:720});
    await p.goto('http://127.0.0.1:4367/');
    await p.getByRole('button',{name:'Market Terminal',exact:true}).click();
    await p.getByLabel('Market data source').selectOption('DEMO');
    const snap=()=>p.evaluate(()=>({outer:[outerWidth,outerHeight],inner:[innerWidth,innerHeight],devicePixelRatio}));
    const before = await snap();
    const settings=await ctx.newPage();
    await settings.goto('chrome://settings/appearance');
    await settings.evaluate(()=>new Promise(done=>chrome.settingsPrivate.setDefaultZoom(1.25,done)));
    const realZoom=await settings.evaluate(()=>new Promise(done=>chrome.settingsPrivate.getDefaultZoom(done)));
    await settings.close();
    await p.waitForFunction(()=>devicePixelRatio>=1.25);
    await p.getByText('Layout',{exact:true}).filter({visible:true}).first().click();
    const geometry=await p.getByRole('button',{name:'Dock inspector left',exact:true}).evaluate(el=>el.getBoundingClientRect().toJSON());
    await p.screenshot({path:path.join(__dirname,'zoom125.png')});
    console.log(JSON.stringify({before,after:await snap(),realZoom,geometry,version:ctx.browser()?.version()},null,2));
  } finally {
    await ctx.close();
  }
})().catch(err=>{console.error(err);process.exitCode=1});
