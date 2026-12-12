import {openInspector} from './inspector';
import {randomUUID} from 'node:crypto';
import {expect,test} from '@playwright/test';
import {installProbe} from './workspace-probe';

for(const width of [390,1440]){
  test('focus frames a locked drawing without changing it at '+width,async({page,request})=>{
    const endpoint='/research/api/drawings?scope=DEMO%3AEURUSD%3AM5';
    const current=await (await request.get(endpoint)).json();
    const bars=(await (await request.get('/research/api/market/candles?source=DEMO&symbol=EURUSD&timeframe=M5&limit=600')).json()).candles;
    const anchors=[bars.at(-145),bars.at(-105)].map(bar=>({time:bar.time,price:(bar.high+.05).toFixed(5)}));
    const drawing={id:randomUUID(),kind:'trend',label:'Locked trend',color:'#55d9b5',visible:true,locked:true,
      created_at:anchors[1].time,updated_at:anchors[1].time,anchors};
    const saved=await request.post(endpoint,{data:{...current,items:[drawing]}});
    expect(saved.ok()).toBeTruthy();
    const before=await saved.json();
    await page.setViewportSize({width,height:850});
    await installProbe(page);
    await page.addInitScript(()=>{
      localStorage.setItem('tradeforge.workspace.page','terminal');
      localStorage.setItem('tradeforge.workspace.source','DEMO');
    });
    await page.goto('/');
    const chart=page.locator('.primary-chart .chart-input');
    await expect(chart).toBeVisible();
    await page.evaluate(([from,to])=>window.workspaceProbe.viewRange(from,to),[bars.at(-32).time,bars.at(-1).time]);
    await page.getByRole('button',{name:'Drawing layers',exact:true}).click();
    const remove=page.getByRole('button',{name:'Delete layer Locked trend'});
    await expect(remove).toBeDisabled();
    await page.getByRole('button',{name:'Focus on Locked trend'}).click();
    await expect(chart).toBeFocused();
    await expect.poll(()=>chart.evaluate((el,points)=>{
      const rect=el.getBoundingClientRect();
      return points.every(({time,price})=>{
        const point=window.workspaceProbe.candlePoint('.primary-chart .chart-input',time,Number(price));
        return point.y>rect.top && point.y<rect.bottom;
      });
    },anchors)).toBe(true);
    expect(await (await request.get(endpoint)).json()).toEqual(before);
    await openInspector(page, 'Drawing layers');
    await page.getByRole('button',{name:'Unlock layer Locked trend'}).click();
    await expect(remove).toBeEnabled();
    expect((await (await request.get(endpoint)).json()).items[0].locked).toBe(false);
  });
}
