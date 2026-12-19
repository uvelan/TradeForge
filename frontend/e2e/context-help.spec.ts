import {expect, test, type Locator, type Page} from '@playwright/test';

async function checkHelp(page:Page, control:Locator){
  const id=await control.getAttribute('data-tf-method');
  expect(id).toMatch(/^control\./);
  await page.keyboard.press('F1');
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  await dialog.getByText('Method, revision and source').click();
  await expect(dialog.getByText(id!,{exact:true})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
}

test('F1 follows the latest hover or focus without triggering catalog actions',async({page})=>{
  const writes:string[]=[];
  await page.route('**/api/mt5',route=>route.fulfill({json:{status:'OFFLINE'}}));
  await page.route('**/api/datasets',route=>route.fulfill({json:[]}));
  await page.route('**/api/datasets/*',route=>{
    writes.push(route.request().method());
    return route.abort();
  });
  await page.goto('/catalog.html');
  const input=page.getByLabel('MT5 symbol');
  const generate=page.getByRole('button',{name:'Generate EURUSD simulation'});
  const submit=page.getByRole('button',{name:'Import MT5 candles'});
  await expect(generate).toBeEnabled();
  await input.fill('DEMOONLY');
  await generate.hover();
  await expect(input).toBeFocused();
  await checkHelp(page,generate);
  await expect(input).toBeFocused();
  await submit.hover();
  await generate.focus();
  await checkHelp(page,generate);
  await expect(generate).toBeFocused();
  await input.focus();
  await checkHelp(page,input);
  await expect(input).toHaveValue('DEMOONLY');
  expect(writes).toEqual([]);
  await expect(page).toHaveURL(/\/catalog\.html$/);
});

test('F1 in a detached evidence editor opens and dismisses in the same document',async({page})=>{
  await page.setViewportSize({width:1376,height:880});
  await page.addInitScript(()=>{
    localStorage.setItem('tradeforge.workspace.page','terminal');
    localStorage.setItem('tradeforge.workspace.source','DEMO');
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Drawing layers',exact:true}).click();
  await page.getByRole('button',{name:'Close Drawing layers settings'}).click();
  await page.getByRole('navigation',{name:'Inspector views'}).getByRole('button',{name:'Evidence',exact:true}).click();
  const evidence=page.getByRole('dialog',{name:'Evidence settings'});
  const opened=page.waitForEvent('popup');
  await evidence.getByRole('button',{name:'Open in separate window'}).click();
  const popup=await opened;
  const selector=popup.getByLabel('SMT comparison');
  const before=await selector.inputValue();
  await selector.focus();
  await checkHelp(popup,selector);
  await expect(selector).toBeFocused();
  await expect(selector).toHaveValue(before);
  await expect(page.getByRole('dialog',{name:'Methods and Strategies'})).toHaveCount(0);
  await popup.close();
});

test('a public revision link keeps slash IDs and opens no note or event automatically',async({page,context})=>{
  const id='crt.study.frames.h4/m15';
  await page.goto('/');
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.getByRole('button',{name:'Browse methods'}).click();
  const library=page.getByRole('dialog',{name:'Methods and Strategies'});
  await library.getByLabel('Search methods').fill(id);
  await library.locator('button.ml-row').filter({hasText:id}).first().click();
  const link=library.getByRole('link',{name:'Open this lesson revision in a new tab'});
  await expect(link).toHaveAttribute('href',/^\/#journal\/crt\.study\.frames\.h4\/m15\/[a-f0-9]{64}$/);
  const href=(await link.getAttribute('href'))!;
  await expect(library.getByLabel('My reasoning')).toBeVisible();
  const privateReads:string[]=[];
  context.on('request',request=>{
    if(request.url().includes('/methods/notes')||request.url().includes('event_key='))privateReads.push(request.url());
  });
  const opened=context.waitForEvent('page');
  await link.click();
  const tab=await opened;
  await expect(tab).toHaveURL(new URL(href,page.url()).href);
  const dialog=tab.getByRole('dialog',{name:'Methods and Strategies'});
  await expect(dialog.getByRole('button',{name:'Open my notes for this lesson'})).toBeVisible();
  await dialog.getByText('Method, revision and source').click();
  await expect(dialog.getByText(id,{exact:true})).toBeVisible();
  await expect(dialog.getByText(href.slice(-64),{exact:true})).toBeVisible();
  await expect(dialog.getByLabel('My reasoning')).toHaveCount(0);
  expect(privateReads).toEqual([]);
  expect(await tab.evaluate(()=>window.opener===null)).toBe(true);
  await tab.close();
  await expect(library).toBeVisible();
});

test('a stale link never substitutes the latest revision or disables subsequent F1',async({page})=>{
  const requests:string[]=[];
  page.on('request',r=>{
    const path=new URL(r.url()).pathname;
    if(path.includes('/api/')&&!path.endsWith('/api/markets/methods/lesson'))requests.push(path);
  });
  await page.goto('/#journal/indicator.sma/'+'0'.repeat(64));
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  await expect(dialog.getByRole('alert')).toContainText('lesson link is stale');
  await expect(dialog.locator('.ml-reading')).toHaveCount(0);
  await dialog.getByRole('button',{name:'Read the current revision'}).click();
  await expect(dialog.getByText('Worked example · simulated')).toBeVisible();
  await expect(page.locator('nav')).toHaveCount(0);
  await expect(dialog.getByRole('button',{name:'Open my notes for this lesson'})).toBeVisible();
  expect(requests).toEqual([]);
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  const menu=page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true});
  await menu.focus();
  await checkHelp(page,menu);
});

test('malformed fragments cannot request a lesson or redirect',async({page})=>{
  const lookups:string[]=[];
  page.on('request',request=>{
    if(request.url().includes('/methods/lesson?'))lookups.push(request.url());
  });
  for(const invalid of ['indicator.sma/'+'A'.repeat(64),'saved.private/'+'1'.repeat(64),
    'indicator.sma%3Fevent_key=bad/'+'2'.repeat(64),'indicator.sma/'+'3'.repeat(63)]){
    await page.goto('about:blank');
    const path='/#journal/'+invalid;
    await page.goto(path);
    await expect(page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true})).toBeVisible();
    expect(new URL(page.url()).hash).toBe(path.slice(1));
    await expect(page.getByRole('dialog',{name:'Methods and Strategies'})).toHaveCount(0);
  }
  expect(lookups).toEqual([]);
});

test('saved notes and pinned events never offer a public link',async({page})=>{
  const lesson={id:'paper.reservations.v1',title:'Example paper lesson',revision:'a'.repeat(64),
    source:'public.py',aliases:[],market:'FX',prerequisites:[],settings:{},status:'REFERENCE'};
  const note={id:'b'.repeat(64),method_id:lesson.id,method_revision:lesson.revision,version:1,
    text:'Example local reasoning',created_ms:1730000000000,title:lesson.title,tags:[],event_key:'c'.repeat(64)};
  await page.route('**/methods/notes?*',route=>route.fulfill({json:{items:[note],next:null}}));
  await page.route('**/methods/notes/'+note.id,route=>route.fulfill({json:{...note,lesson}}));
  await page.route('**/methods/lesson?*',route=>route.fulfill({json:lesson}));
  await page.goto('/');
  await page.locator('nav').getByRole('button',{name:'Learning Journal',exact:true}).click();
  await page.getByRole('button',{name:'Browse methods'}).click();
  const dialog=page.getByRole('dialog',{name:'Methods and Strategies'});
  await dialog.getByRole('button',{name:'My notes',exact:true}).click();
  await dialog.getByText('Example local reasoning').click();
  await expect(dialog.getByText('My note · version 1')).toBeVisible();
  const link=dialog.getByRole('link',{name:'Open this lesson revision in a new tab'});
  await expect(link).toHaveCount(0);
  await dialog.getByRole('button',{name:'Open latest note editor'}).click();
  await expect(dialog.getByLabel('My reasoning')).toHaveValue(note.text);
  await expect(dialog.getByText(note.event_key)).toBeVisible();
  await expect(link).toHaveCount(0);
});
