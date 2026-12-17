import {expect, test} from '@playwright/test';

const studies = [
  ['gbp-short','GBPUSD Sell','FP Markets · GBP short','1.34059','1.34108','1.33961','2R','03:30','1.33912'],
  ['aud-long','AUDUSD Buy','OANDA · AUD reversal long','0.70252','0.70212','0.70355','2.575R','04:21','0.70481'],
  ['aud-short','AUDUSD Sell','OANDA · AUD short','0.70360','0.70400','0.70280','2R','04:12','0.70340'],
];
for (const [key,button,label,entry,stop,target,rr,time,last] of studies) {
  test('Study and archived comparison · '+label, async ({page})=>{
    await page.goto('/?midnight-study=gbp-short');
    await page.getByRole('button',{name:new RegExp(button)}).click();
    await expect(page).toHaveURL(new RegExp('midnight-study='+key+'$'));
    const plot=page.locator('.study-plot');
    await expect(plot.getByRole('img')).toHaveAccessibleName(new RegExp(label));
    for(const text of [entry,stop,target,rr])await expect(page.locator('.midnight-study footer')).toContainText(text);
    await expect(page.locator('.study-tape')).toContainText(time);
    await expect(page.locator('.study-tape')).toContainText(last);
    for (const [name,layer] of [['Sessions','sessions'],['FVG','gap'],['Structure','structure'],['Trade plan','plan']]){
      const toggle=page.getByRole('button',{name,exact:true});
      await toggle.click();
      const drawing=plot.locator('[data-layer="'+layer+'"]');
      await expect(drawing).toHaveCount(0);
      await toggle.click();
      await expect(drawing.first()).toBeVisible();
    }
    await plot.press('ArrowLeft');
    await expect(page.locator('.study-tape')).not.toContainText(time);
    await page.getByRole('button',{name:'Zoom in'}).click();
    await expect(page.getByRole('button',{name:'Reset zoom'})).toHaveText('125%');
    await page.getByRole('link',{name:'Compare in replay'}).click();
    await expect(page.getByLabel('Post-session reference drawing')).toHaveValue(label);
    await expect(page.locator('.midnight-study-link')).toHaveAttribute('href','/?midnight-study='+key);
    await page.getByRole('button',{name:'Show model overlays'}).click();
    await expect(page.getByRole('button',{name:'Hide model overlays'})).toHaveAttribute('aria-pressed','true');
    await page.getByRole('button',{name:'Previous candle'}).click();
    await expect(page.locator('.midnight-study-link')).toHaveCount(0);
    await expect(page.getByRole('button',{name:/model overlays/})).toHaveCount(0);
    await expect(page).not.toHaveURL(/reference=/);
  });
}
