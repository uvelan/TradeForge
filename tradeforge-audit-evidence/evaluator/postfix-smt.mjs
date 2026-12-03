import {chromium} from '../../frontend/node_modules/playwright/index.mjs';
const browser=await chromium.launch();
try{
 const page=await browser.newPage({viewport:{width:1440,height:900},timezoneId:'UTC'});page.setDefaultTimeout(12000);
 const b=n=>page.getByRole('button',{name:n,exact:true}); const l=n=>page.getByLabel(n,{exact:true});
 await page.goto('http://127.0.0.1:4377/?timezone=UTC');if(await b('Open navigation').isVisible())await b('Open navigation').click();
 await b('Market Terminal').click();await l('Market data source').selectOption('DUKASCOPY_SAVED');await b('M5').first().click();
 await l('SMT comparison').selectOption('GBPUSD');
 for(const [k,v] of Object.entries({'From UTC':'2026-11-13','From time (UTC)':'00:00','Until UTC (exclusive)':'2026-11-13','Until time (UTC)':'22:10'}))await l(k).fill(v);
 await b('Load saved range').click();await b('Bar replay').click();
 const replay=page.getByRole('region',{name:'Historical replay'});
 for(const hm of ['09:05','09:10','09:30','09:35','09:30']){
  await replay.getByLabel('Jump to UTC',{exact:true}).fill('2026-11-13T'+hm);
  const utc=Date.parse('2026-11-13T'+hm+'Z')/1000;
  const result=page.waitForResponse(r=>r.url().endsWith('/indicators/smt')&&r.request().postDataJSON()?.primary?.at(-1)?.time+300===utc);
  await replay.getByRole('button',{name:'Seek',exact:true}).click();
  const packet=await (await result).json(); const n=packet.events.filter(x=>x.status==='SMT_CANDIDATE').length;
  const legend=page.getByLabel('Chart data',{exact:true}).first(); if(!await legend.isVisible())await b('Chart legend').first().click();
  await legend.filter({hasText:n+' candidate'}).waitFor();
  console.log(hm,n,await legend.innerText());
 }
} finally{await browser.close();}


