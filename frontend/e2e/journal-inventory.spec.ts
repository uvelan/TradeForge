import {expect, test} from '@playwright/test';
import {menu} from '../src/workspaceMenu';

// Walk the actual navigation with a disposable profile. Never press an action in a workspace.
// Report counts only. Control contents may contain private notes or data in other profiles.
test('each Journal workspace target opens through the visible navigation', async ({page}, info)=>{
  await page.setViewportSize({width:1440,height:960});
  await page.goto('/');
  const screens: {target:string,visible:number,reviewLabels:number}[] = [];
  async function record(target:string) {
    const workspace = target.startsWith('terminal.')
      ? page.locator('#terminal-tab-content[aria-labelledby="terminal-tab-'+target.slice(9)+'"]')
      : page.locator('#workspace-content');
    await expect(workspace).toBeVisible();
    const controls = workspace.locator('button:visible, input:visible, textarea:visible, select:visible, summary:visible, a[href]:visible');
    await expect(controls.first()).toBeVisible();
    const summary = await controls.evaluateAll(nodes=>{
      const local = nodes.filter(n=>!n.closest('nav'));
      const unnamed = local.filter(n=>!(
        n.getAttribute('aria-label') || n.getAttribute('aria-labelledby') || n.getAttribute('title')
        || n.closest('label')?.textContent?.trim() || n.textContent?.trim()
        || ('labels' in n && (n as HTMLInputElement).labels?.length)
      ));
      return {visible:local.length, reviewLabels:unnamed.length};
    });
    screens.push({target,...summary});
  }
  for (const {name,id} of menu) {
    const link = page.locator('nav').getByRole('button',{name,exact:true});
    await link.click();
    await expect(link).toHaveClass(/\bselected\b/);
    if (id==='builder') await expect(page.getByRole('button',{name:'Use Bearish CRT / SMT template'})).toBeVisible();
    await record('workspace.'+id);
    if (id==='terminal') {
      const tabs = page.getByRole('tablist',{name:'Terminal workspace sections'}).getByRole('tab');
      const ids = ['chart','evidence','watchlist','journal','recordings','paper','lab','markets'];
      await expect(tabs).toHaveCount(ids.length);
      for (const [index,tab] of ids.entries()) {
        await expect(tabs.nth(index)).toHaveAttribute('id','terminal-tab-'+tab);
        await tabs.nth(index).click();
        await expect(tabs.nth(index)).toHaveAttribute('aria-selected','true');
        if (tab==='markets') await expect(page.locator('.market-desk')).toBeVisible();
        await record('terminal.'+tab);
      }
    }
  }
  await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.market','india'));
  await page.reload();
  for (const venue of ['NSE','BSE']) {
    const exchange = page.getByRole('group',{name:'Indian exchange'}).getByRole('button',{name:venue,exact:true});
    await exchange.click();
    await expect(exchange).toHaveAttribute('aria-pressed','true');
    for (const {id,name} of menu) {
      await page.locator('nav').getByRole('button',{name,exact:true}).click();
      await expect(page.getByRole('heading',{name,level:1,exact:true})).toBeVisible();
      await expect(page.locator('#workspace-content .in-heading')).toContainText(venue+' / INR / IST');
      await record('workspace.'+venue.toLowerCase()+'.'+id);
    }
  }
  await info.attach('Journal screen walkthrough',{body:JSON.stringify(screens),contentType:'application/json'});
  expect(screens).toHaveLength(3*menu.length+8);
  expect(screens.map(s=>s.target)).toEqual(expect.arrayContaining([
    'workspace.agents','workspace.nse.agents','workspace.bse.agents',
    'workspace.collection','workspace.nse.collection','workspace.bse.collection'
  ]));
  expect(screens.every(s=>s.visible>0)).toBe(true);
});
