import {expect,test,type Page,type Locator} from '@playwright/test';

const choose=(page:Page,n:number)=>page.getByRole('button',{name:n===1?'1 pane':n+' panes',exact:true}).click();
const fxSymbols=['GBPUSD','USDJPY','XAUUSD','EURUSD'];
const fxFrames=['M15','H4','M30','H1'];
const indiaSymbols=['INFY','RELIANCE','TCS','HDFCBANK'];
const indiaFrames=['1D','1W','1M','Auto'];

async function setup(page:Page,market:string,terminal=true){
  await page.addInitScript(({market,terminal})=>{
    localStorage.setItem('tradeforge.workspace.market',market);
    localStorage.setItem('tradeforge.workspace.source','DEMO');
    localStorage.setItem('tradeforge.workspace.page',terminal?'terminal':'overview');
    localStorage.setItem('tf.desk.NSE',terminal?'Feed':'Overview');
    const names=['RELIANCE','HDFCBANK','INFY','TCS'];
    localStorage.setItem('markets.NSE',JSON.stringify(names));
    const csv=['Date,Open,High,Low,Close',...Array.from({length:90},(_,i)=>
      [new Date(Date.UTC(2025,0,i+1)).toISOString().slice(0,10),100+i,103+i,98+i,102+i].join(','))].join('\n');
    for(const name of names)for(const suffix of ['.NS','.BO'])localStorage.setItem('tf.yahoo.daily.v1.'+name+suffix,csv);
  },{market,terminal});
  await page.goto('/');
}

async function drag(page:Page,divider:Locator,x:number,y:number){
  await divider.scrollIntoViewIfNeeded();
  const box=(await divider.boundingBox())!;
  const left=box.x+box.width/2,top=box.y+box.height/2;
  await page.mouse.move(left,top);
  await page.mouse.down();
  await page.mouse.move(left+x,top+y,{steps:6});
  await page.mouse.up();
}

for(const market of ['forex','india']){
  test(market+' drags split borders and maximizes each chart without losing its settings',async({page},info)=>{
    test.setTimeout(60000);
    await page.setViewportSize({width:1440,height:900});
    await setup(page,market);
    const fx=market==='forex';
    const grid=page.locator(fx?'.terminal-chart-columns':'.ic-grid');
    const panels=grid.locator(':scope > :not([role=separator])');
    const divider=(name:string)=>grid.getByRole('separator',{name,exact:true});
    const dimensions=()=>panels.evaluateAll(els=>els.map(el=>[el.clientWidth,el.clientHeight]));
    await choose(page,4);
    await expect(grid.locator(fx?'.chart-input':'.pv-plot > svg')).toHaveCount(4);
    const instrument=page.getByLabel(fx?'View 2 instrument':'Pane 2 symbol',{exact:true});
    await instrument.selectOption(fx?'GBPUSD':'INFY');
    await page.evaluate(()=>document.fonts.ready);
    const before=await dimensions();
    await drag(page,divider('Resize top charts'),72,0);
    await expect.poll(async()=> (await dimensions())[0][0]).toBeGreaterThan(before[0][0]+60);
    expect((await dimensions())[2][0]).toBe(before[2][0]);
    await drag(page,divider('Resize bottom charts'),-50,0);
    expect((await dimensions())[2][0]).toBeLessThan(before[2][0]-40);
    const above=(await dimensions())[0][1];
    await drag(page,divider('Resize chart rows'),0,32);
    await expect.poll(async()=> (await dimensions())[0][1]).toBeGreaterThan(above+20);
    const resized=await dimensions();
    await page.screenshot({path:info.outputPath('resized.png')});
    for(const n of [1,2,3,4]){
      await grid.getByRole('button',{name:'Maximize pane '+n}).click();
      await expect(grid.getByRole('separator')).toHaveCount(0);
      const restore=grid.getByRole('button',{name:'Restore pane '+n});
      await expect(restore).toBeVisible();
      expect((await dimensions())[n-1][0]).toBeGreaterThan(resized[n-1][0]);
      expect((await dimensions()).filter(([w])=>w>0)).toHaveLength(1);
      if(n===2)await page.screenshot({path:info.outputPath('maximized.png')});
      if(n%2)await page.keyboard.press('Escape');else await restore.click();
      await expect.poll(dimensions).toEqual(resized);
    }
    await expect(instrument).toHaveValue(fx?'GBPUSD':'INFY');
    await page.reload();
    await expect.poll(async()=> (await dimensions()).map(([w])=>w)).toEqual(resized.map(([w])=>w));
    await divider('Resize top charts').dblclick();
    await expect.poll(async()=> (await dimensions())[0][0]).toBe(before[0][0]);
    await choose(page,2);
    await divider('Resize chart columns').press('ArrowLeft');
    expect((await dimensions())[0][0]).toBeLessThan(before[0][0]);
    await choose(page,3);
    await expect(divider('Resize bottom charts')).toBeVisible();
    await page.setViewportSize({width:390,height:844});
    await expect(divider('Resize pane 1')).toBeVisible();
    const stacked=(await dimensions())[0][1];
    await drag(page,divider('Resize pane 1'),0,45);
    await expect.poll(async()=> (await dimensions())[0][1]).toBeGreaterThan(stacked+30);
    await grid.getByRole('button',{name:'Maximize pane 3'}).click();
    await expect(grid.getByRole('button',{name:'Restore pane 3'})).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(divider('Resize pane 1')).toBeVisible();
  });
  test(market+' keeps independent instruments and intervals when changing pane one, resizing and reloading',async({page})=>{
    await setup(page,market);
    const fx=market==='forex';
    const symbols=fx?fxSymbols:indiaSymbols,frames=fx?fxFrames:indiaFrames;
    const instrument=(n:number)=>page.getByLabel(fx?'View '+n+' instrument':'Pane '+n+' symbol',{exact:true});
    const interval=(n:number)=>fx?page.getByLabel('View '+n+' timeframe',{exact:true}):page.locator('.ic-pane').nth(n-1).locator('select.ic-interval');
    await choose(page,4);
    for(const n of [4,3,2,1]){
      await interval(n).selectOption(frames[n-1]);
      await instrument(n).selectOption(symbols[n-1]);
    }
    for(const step of ['initial','resize','reload']){
      if(step==='resize'){await choose(page,1);await choose(page,4);}
      if(step==='reload')await page.reload();
      for(const n of [1,2,3,4]){
        await expect(instrument(n)).toHaveValue(symbols[n-1]);
        await expect(interval(n)).toHaveValue(frames[n-1]);
      }
      await expect(page.locator(fx?'.terminal-chart-columns .chart-input':'.ic-pane .pv-plot > svg')).toHaveCount(4);
    }
    if(!fx){
      const link=page.getByRole('button',{name:'Link interval & cursor'});
      await link.click();
      await expect(interval(3)).toHaveValue('1D');
      await link.click();
      await expect(interval(3)).toHaveValue('1M');
    }
  });
  for(const view of ['overview','terminal',market==='india'?'BSE':'Yahoo'])test(market+' '+view+' keeps controls and plots separate in all layouts',async({page},info)=>{
    test.setTimeout(120000);
    await setup(page,market,view!=='overview');
    if(view==='BSE'){
      await page.getByRole('button',{name:'BSE',exact:true}).click();
      await expect(page.locator('.ic-identity').first()).toContainText('BSE');
    }
    if(view==='Yahoo'){
      await page.route('**/markets/daily/forex/latest?*',r=>r.fulfill({json:null}));
      await page.route('**/markets/daily/history',r=>{
        const {symbol,venue}=r.request().postDataJSON();
        const bars=['2025-01-01','2025-01-02'].map(date=>({date,open:1,high:1.2,low:.99,close:1.1}));
        return r.fulfill({json:{venue,symbol,kind:'HISTORY',revision:1,data:{ticker:symbol+'=X',basis:'CLOSE',provider:'yfinance',interval:'1d',bars}}});
      });
      await page.getByLabel('Market data source',{exact:true}).selectOption('YAHOO');
    }
    const grid=page.locator(market==='india'?'.ic-grid':view==='Yahoo'?'.yt-grid':view==='terminal'?'.terminal-chart-columns':'.overview-chart-grid');
    const plot=market==='india'?'.pv-plot > svg':view==='Yahoo'?'.yt-chart':'.chart-input';
    for(const count of [1,2,3,4]){
      await choose(page,count);
      await expect(grid.locator(plot)).toHaveCount(count);
      for(const [width,height] of [[1440,900],[1366,768],[1024,800],[820,800],[390,844],[320,760]]){
        await page.setViewportSize({width,height});
        const errors=await grid.evaluate(async (root,plot)=>{
          await document.fonts.ready;
          await new Promise<void>(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve())));
          const errors:string[]=[];
          const panes=Array.from(root.querySelectorAll(':scope > :not([role=separator])'));
          if(panes.length!==Number(root.getAttribute('data-count')))errors.push('missing pane');
          function overlap(a:DOMRect,b:DOMRect){
            return Math.min(a.right,b.right)-Math.max(a.left,b.left)>1&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1;
          }
          for(const [i,pane] of panes.entries()){
            const area=pane.getBoundingClientRect();
            const chart=pane.querySelector(plot)!.getBoundingClientRect();
            if(area.width<100||chart.height<85)errors.push('pane '+i+' small '+area.width+' x '+chart.height);
            if(chart.bottom>area.bottom+2||chart.right>area.right+2||chart.left<area.left-2)errors.push('plot outside pane '+i);
            if(panes.slice(i+1).some(other=>overlap(area,other.getBoundingClientRect())))errors.push('panes overlap');
            const controls=[...pane.querySelectorAll('.pane-maximize, .pane-label select, .chart-viewport-actions button, .chart-viewport-actions select, .ic-line select, .ic-line button, .pv-info button, .secondary-chart > details > summary, .yt-pane select, .yt-line button')].filter(el=>el.getBoundingClientRect().width>0);
            for(const [k,el] of controls.entries()){
              const box=el.getBoundingClientRect();
              const label=el.getAttribute('aria-label')??el.textContent?.slice(0,25);
              if(box.left<area.left-2||box.right>area.right+2)errors.push(label+' outside '+i);
              if(overlap(box,chart))errors.push(label+' covers plot '+i);
              if(controls.slice(k+1).some(other=>overlap(box,other.getBoundingClientRect())))errors.push(label+' overlaps control '+i);
            }
          }
          if(root.scrollWidth>root.clientWidth+2)errors.push('grid overflow '+(root.scrollWidth-root.clientWidth));
          return errors;
        },plot);
        if(count===4&&[1440,390].includes(width)){
          await grid.scrollIntoViewIfNeeded();
          await page.screenshot({path:info.outputPath(market+'-'+width+'.png')});
        }
        expect.soft(errors,count+' panes at '+width+'px').toEqual([]);
        if(market==='forex'&&view==='overview'&&width===1440){
          // The renderer must finish resizing inside each pane after switching out of a phone stack.
          await expect.poll(()=>grid.locator('.chart-input').evaluateAll(inputs=>inputs.every(input=>
            Math.abs((input.firstElementChild?.clientWidth??0)-input.clientWidth)<=2))).toBe(true);
        }
        if(count===4&&width===1440&&view!=='terminal'){
          const top=grid.getByRole('separator',{name:'Resize top charts'});
          const first=grid.locator(':scope > :first-child');
          const initial=(await first.boundingBox())!.width;
          await drag(page,top,14,0);
          await expect.poll(async()=> (await first.boundingBox())!.width).toBeGreaterThan(initial+5);
          await grid.getByRole('button',{name:'Maximize pane 2'}).click();
          await expect(first).toBeHidden();
          await grid.getByRole('button',{name:'Restore pane 2'}).click();
          await expect(first).toBeVisible();
          await top.dblclick();
        }
      }
    }
  });
}
