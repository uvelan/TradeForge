import {expect,test,type Page} from '@playwright/test';

const root='/research/api/markets/walk';
const route='**'+root;

async function openReview(page:Page){
  await page.goto('/');
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.getByRole('button',{name:'Browse methods'}).click();
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  await expect(dialog).toBeVisible();
  const writes:string[]=[];
  page.on('request',r=>{
    if(r.method()!=='GET'&&r.url().includes('/markets/'))writes.push(r.url());
  });
  const first=page.waitForResponse(r=>r.url().endsWith(root+'/example?case=PASS'));
  await dialog.getByRole('button',{name:'Walk-forward review',exact:true}).click();
  const ui=dialog.getByRole('region',{name:'Walk-forward review'});
  await expect(ui.getByRole('heading',{name:'Passed the research checks'})).toBeVisible();
  const example=await (await first).json();
  const sample=ui.getByLabel('Walk-forward example');
  const button=(name:string)=>ui.getByRole('button',{name,exact:true});
  return {dialog,ui,sample,button,writes,example};
}

test('walk-forward examples explain the holdout, additional costs, drift and invalid evidence',async({page},info)=>{
  await page.setViewportSize({width:1280,height:1320});
  const {ui,sample,button,writes,dialog}=await openReview(page);
  await expect(ui).toContainText('Synthetic example');
  await expect(ui).toContainText('128 resolved pairs across 32 sessions');
  const detail=ui.locator('.wr-inspect');
  const chart=ui.getByRole('group',{name:'Inspect each period'});
  await expect(chart.getByRole('button')).toHaveCount(5);
  await expect(detail).toContainText('Holdout');
  await expect(detail).toContainText('0.0787R');
  await expect(detail).toContainText('32 pairs across 8 sessions');
  await page.mouse.move(1,1);
  await dialog.screenshot({path:info.outputPath('walk-forward.png'),animations:'disabled'});
  await chart.getByRole('button',{name:/Inspect Development/}).press('Enter');
  await expect(detail).toContainText('excluded from the combined score');
  await chart.getByRole('button',{name:/Inspect Test 1/}).click();
  await expect(detail).toContainText('2025-05-05 to 2025-05-14');
  await button('Extra cost').click();
  await expect(detail).toContainText('0.0712R');
  await ui.getByText('Risk and trading activity',{exact:true}).click();
  await expect(ui.getByText('75.00%',{exact:true})).toBeVisible();
  await ui.getByText('How the review works',{exact:true}).click();
  await expect(ui.getByText(/8,192 times/)).toContainText('13 trials and two comparisons');
  await sample.selectOption('STRESS');
  await expect(ui.getByRole('heading',{name:'Keep the current rule'})).toBeVisible();
  await expect(ui).toContainText('Extra trading costs removed the advantage');
  await expect(detail).toContainText('-0.0113R');
  await button('Normal costs').click();
  await expect(detail).toContainText('0.0787R');
  await expect(ui).toContainText('Keep the current rule');
  await page.setViewportSize({width:390,height:844});
  await sample.selectOption('DRIFT');
  await expect(ui).toContainText('holdout advantage fell below half');
  await chart.scrollIntoViewIfNeeded();
  expect(await dialog.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  expect(await chart.evaluate(el=>el.scrollWidth-el.clientWidth)).toBeLessThanOrEqual(1);
  await page.screenshot({path:info.outputPath('walk-forward-phone.png'),animations:'disabled'});
  for(const [id,reason] of [['REPEATED','same opportunity appears more than once'],['LATE','input arrived after the decision']]){
    await sample.selectOption(id);
    await expect(ui).toContainText(reason);
    await expect(chart).toHaveCount(0);
    await expect(ui).not.toContainText('0.0787R');
  }
  await sample.selectOption('UNKNOWN');
  await expect(ui.getByRole('heading',{name:'Insufficient evidence'})).toBeVisible();
  await expect(ui).toContainText('An unknown return cannot count as zero');
  await ui.getByText('Evidence and timing',{exact:true}).click();
  await expect(ui.getByText(/160 submitted observations/)).toContainText('1 unresolved');
  await button('Saved reviews').click();
  await expect(ui.getByText(/No saved reviews/)).toBeVisible();
  expect(writes).toEqual([]);
});

test('review history keeps its cursor, marks archived results and checks worker status',async({page})=>{
  const {ui,button,writes,example}=await openReview(page);
  const a='a'.repeat(64),b='b'.repeat(64);
  const row={id:a,symbol:'SAMPLE',venue:'NSE',verdict:'PASS',at_ms:example.report.as_of_ms};
  await page.route(route,r=>r.fulfill({json:{items:[row],state:'OFF',order_authority:false,next:a}}));
  await page.route(route+'?before='+a,r=>r.fulfill({json:{items:[{...row,id:b,symbol:'SECOND'}],
    state:'CHECK_EVIDENCE',order_authority:false,next:null}}));
  const archive={...example,digest:b,mode:'FORWARD',matched:null,registered_ms:example.report.as_of_ms-86400000,venue:'NSE'};
  await page.route(route+'/'+b,r=>r.fulfill({json:archive}));
  await button('Saved reviews').click();
  await expect(ui.getByRole('alert')).toContainText('Updates are off');
  await button('Older reviews').click();
  await expect(ui.getByRole('alert')).toContainText('Updates paused');
  await ui.getByRole('button',{name:/NSE · SECOND/}).click();
  await expect(ui.getByRole('alert')).toContainText('could not be reproduced');
  await expect(ui.getByRole('heading',{name:'Archived result only'})).toBeVisible();
  await expect(ui).toContainText('3-tick minimum move');
  await expect(ui).toContainText('150 sessions. Unused slots stay empty.');
  await expect(ui).not.toContainText('Synthetic example');
  await button('Back to reviews').click();
  await expect(ui.getByRole('button',{name:/NSE · SECOND/})).toBeVisible();
  await button('Newer reviews').click();
  await expect(ui.getByRole('button',{name:/NSE · SAMPLE/})).toBeVisible();
  await page.route(route+'/'+a,r=>r.fulfill({json:{...archive,matched:true}}));
  await ui.getByRole('button',{name:/NSE · SAMPLE/}).click();
  await expect(ui.getByRole('alert')).toContainText('Could not verify this review');
  expect(writes).toEqual([]);
});

test('stale reads and invalid authority never become a passing review',async({page})=>{
  const {ui,sample,example,writes}=await openReview(page);
  let release!:()=>void;
  const pending=new Promise<void>(resolve=>{release=resolve;});
  await page.route(route+'/example?case=STRESS',async r=>{
    await pending;
    await r.fulfill({json:example});
  });
  const started=page.waitForRequest(r=>r.url().endsWith('/walk/example?case=STRESS'));
  await sample.selectOption('STRESS');
  await started;
  await expect(ui.getByRole('status')).toHaveText(/Checking review/);
  await expect(ui).not.toContainText('Passed the research checks');
  await sample.selectOption('LATE');
  await expect(ui).toContainText('input arrived after the decision');
  release();
  for(const [id,broken] of Object.entries({
    REPEATED:{...example,order_authority:true},
    PASS:{...example,report:{...example.report,promotion_authority:true}},
    UNKNOWN:{...example,mode:'FORWARD'},
    DRIFT:{...example,report:{...example.report,drift:true}},
  })){
    await page.route(route+'/example?case='+id,r=>r.fulfill({json:broken}));
    await sample.selectOption(id);
    await expect(ui.getByRole('alert')).toContainText('Could not verify this review');
    await expect(ui.getByRole('group',{name:'Inspect each period'})).toHaveCount(0);
  }
  expect(writes).toEqual([]);
});
