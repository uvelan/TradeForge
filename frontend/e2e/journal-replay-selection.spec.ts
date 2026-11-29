import {test,expect,type Route} from '@playwright/test';

for(const detailFirst of [false,true])for(const releaseFirst of ['A','B'])for(const outcome of ['open','reject','leave']){
  const rejectB=outcome==='reject';
  test(`latest journal selection: detail first=${detailFirst}, release ${releaseFirst}, outcome=${outcome}`,async({page})=>{
    const items=['A','B'].map(id=>({id,title:'Decision '+id,kind:'CHART',content:'reason',created_at:'2026-11-13',snapshot_id:id,
      decision_summary:{kind:'Pass',can_reopen:true}}));
    const choices={instrument:[],session:[],setup:[],kind:['Pass'],category:['CHART']};
    await page.route('**/journal/page?**',route=>route.fulfill({json:{items,choices,choice_after:{},matching:2,total:2}}));
    const pending=new Map<string,Route>(),navigations:string[]=[],writes:string[]=[];
    page.on('request',r=>{
      if(r.method()==='POST'&&/\/(journal|paper)(\/|$)/.test(r.url()))writes.push(r.url());
      if(r.url().includes('/replay/sessions/session-'))navigations.push(r.url().split('/').pop()!);
    });
    let hold=false;
    const metadata=(id:string)=>({symbol:'EURUSD',timeframe:'M5',source:'DUKASCOPY_SAVED',cutoff:600,
      decision_replay:{session_id:'session-'+id,view:'primary',time:300,position:0}});
    await page.route('**/chart-snapshots/*',async route=>{
      const id=route.request().url().split('/').pop()!;
      if(hold)pending.set(id,route);else await route.fulfill({json:metadata(id)});
    });
    await page.addInitScript(()=>localStorage.setItem('tradeforge.workspace.page','journal'));
    await page.goto('/');
    const rows=page.locator('.journal-item');
    const detailed=rows.nth(detailFirst?0:1);
    await detailed.getByText('Chart capture details').click();
    await expect(detailed.getByRole('button',{name:'Return to decision candle'})).toBeVisible();
    hold=true;
    for(const [i,name] of (detailFirst?['Return to decision candle','Reopen decision replay']:['Reopen decision replay','Return to decision candle']).entries()){
      await rows.nth(i).getByRole('button',{name}).click();
    }
    await expect.poll(()=>pending.size).toBe(2);
    if(outcome==='leave')await page.getByRole('button',{name:'Data Library',exact:true}).click();
    for(const id of [releaseFirst,releaseFirst==='A'?'B':'A']){
      const received=page.waitForResponse(r=>r.url().endsWith('/chart-snapshots/'+id));
      await pending.get(id)!.fulfill(id==='B'&&rejectB?{status:409,json:{detail:'B checksum mismatch'}}:{json:metadata(id)});
      await (await received).finished();
      await page.evaluate(()=>new Promise<void>(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
    }
    if(outcome==='leave'){
      await expect(page.locator('.breadcrumb strong')).toHaveText('Data Library');
      expect(navigations).toEqual([]);
    }else if(rejectB){
      await expect(rows.nth(1).getByRole('alert')).toContainText('B checksum mismatch');
      expect(navigations).toEqual([]);
    }else{
      await expect.poll(()=>navigations.includes('session-B')).toBeTruthy();
      expect(navigations).not.toContain('session-A');
    }
    expect(writes).toEqual([]);
  });
}
