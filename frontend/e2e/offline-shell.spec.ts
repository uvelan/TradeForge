import {expect,test} from '@playwright/test';

for (const width of [320,375,768,1440]) {
  test('local fonts and keyboard navigation at '+width+'px',async({page})=>{
    await page.setViewportSize({width,height:850});
    const external:string[]=[];
    await page.route('**/*',route=>{
      const url=new URL(route.request().url());
      if(!['localhost','127.0.0.1'].includes(url.hostname)){
        external.push(url.hostname);
        return route.abort();
      }
      return route.continue();
    });
    await page.goto('/');
    await page.keyboard.press('Tab');
    await expect(page.getByRole('link',{name:'Skip to workspace content'})).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page.locator('#workspace-content')).toBeFocused();
    const navigation=page.getByRole('button',{name:'Open navigation'});
    if(await navigation.isVisible())await navigation.click();
    await page.getByRole('button',{name:'Settings',exact:true}).click();
    await page.getByLabel('Workspace density').selectOption('comfortable');
    await page.reload();
    await expect(page.getByLabel('Workspace density')).toHaveValue('comfortable');
    const counts=await page.evaluate(async()=>{
      return Promise.all(['DM Sans','Space Grotesk','JetBrains Mono'].map(async family=>
        (await document.fonts.load('16px "'+family+'"')).length));
    });
    expect(counts).toEqual([1,1,1]);
    if(await navigation.isVisible())await navigation.click();
    await page.getByRole('button',{name:'Market Terminal',exact:true}).click();
    if(width<=375){
      const inspect=page.getByRole('button',{name:'Inspect evidence',exact:true});
      await expect(inspect).toBeVisible();
      // A failed broker request swaps the live chart for its historical view.
      // Resolve the visible control after the swap instead of measuring a detached node.
      await expect.poll(async()=>{
        const bounds=await inspect.boundingBox();
        return bounds?Math.min(bounds.width,bounds.height):0;
      }).toBeGreaterThanOrEqual(44);
    }
    expect(external).toEqual([]);
  });
}
