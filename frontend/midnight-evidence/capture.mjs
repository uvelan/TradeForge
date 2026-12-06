// Capture the real local terminal. The evidence browser never posts a paper action.
import {chromium} from '@playwright/test';
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

const out=fileURLToPath(new URL('../../docs/midnight-fvg/',import.meta.url));
const rows=async name=>(await readFile(resolve(out,'run-v1',name),'utf8')).trim().split('\n').map(x=>JSON.parse(x));
const cases=await rows('candidates.jsonl'),sessions=await rows('sessions.jsonl');
const root=process.env.TRADEFORGE_MIDNIGHT_URL??'http://127.0.0.1:4543';
if(new URL(root).hostname!=='127.0.0.1')throw Error('Capture requires a local terminal');
const stages=new Map();
for(const c of cases){
  const last=c.events.at(-1);
  if(c.events.some(e=>e.state==='filled'))stages.set(c.id,c);
  if(c.split==='holdout'&&['rejected','unfilled','closed','invalidated'].includes(last.state)){
    const key=[c.symbol,c.variant,c.branch,last.state].join('.');
    if(!stages.has(key))stages.set(key,c);
  }
}
const selected=new Map([...stages.values()].map(c=>[c.id,c]));
for(const s of sessions.filter(s=>s.split==='reference'||(s.split==='holdout'&&s.complete&&s.candidates===0))){
  const key=s.split==='reference'?s.session:s.symbol+'/'+s.variant+'/no-setup';
  if(!selected.has(key))selected.set(key,{...s,id:key.replaceAll('/','-'),sessionOnly:true});
}
const browser=await chromium.launch();
const ctx=await browser.newContext({viewport:{width:1280,height:830},deviceScaleFactor:1,reducedMotion:'reduce'});
const page=await ctx.newPage(),sheet=await ctx.newPage();
await mkdir(resolve(out,'charts'),{recursive:true});
const review=[];
try{
  for(const c of selected.values()){
    const start=Date.parse(c.day+'T00:00:00Z')/1000;
    const offset=Number(new Intl.DateTimeFormat('en',{timeZone:'America/New_York',timeZoneName:'shortOffset'}).formatToParts(new Date((start+43200)*1000)).find(p=>p.type==='timeZoneName').value.replace('GMT',''));
    const end=start-offset*3600+18000;
    const last=c.events?.at(-1);
    const decision=c.decision??c.arm??end;
    const resolution=Math.min(end+60,Math.ceil((last?.ms??(last?.at??end)*1000)/1000));
    const fields=c.sessionOnly?[['Session open',end-10800],['Mid-session',end-5400],['Session end',end]]:
      [['Before confirmation',(c.mss?.at??decision)-1],['Decision',decision],['Resolution',resolution]];
    const captures=[];
    for(const [label,t] of fields){
      const url=new URL(root);url.searchParams.set('midnight',c.session);url.searchParams.set('at',t);
      if(!c.sessionOnly)url.searchParams.set('case',c.id);
      await page.goto(url.href,{waitUntil:'domcontentloaded'});
      await page.locator('.midnight-replay[data-ready="true"][data-cutoff="'+t+'"]').waitFor();
      const plot=page.locator('.midnight-plot');
      await plot.locator('canvas').first().waitFor();
      await page.evaluate(async()=>{await document.fonts.ready;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));});
      const plan=c.plan?.target && t>=decision ? ['Entry '+(c.plan.entry/1e5).toFixed(5),'Stop '+(c.plan.stop/1e5).toFixed(5),'Target '+(c.plan.target/1e5).toFixed(5)].join('   ·   ') : '';
      const verdict=label==='Resolution'&&last ? [last.state,last.reason,last.net_R!=null?last.net_R.toFixed(3)+'R':''].filter(Boolean).join(' · ') : '';
      captures.push({label,caption:[plan,verdict].filter(Boolean).join('   |   '),image:'data:image/jpeg;base64,'+(await plot.screenshot({type:'jpeg',quality:78})).toString('base64')});
    }
    const img=await sheet.evaluate(async({captures,title})=>{
      const canvas=document.createElement('canvas');canvas.width=910;canvas.height=3*548;
      const g=canvas.getContext('2d');g.fillStyle='#101923';g.fillRect(0,0,canvas.width,canvas.height);
      for(const [i,p] of captures.entries()){
        const image=new Image();image.src=p.image;await image.decode();
        g.fillStyle='#e3eaf3';g.font='bold 17px sans-serif';g.fillText(title+'  ·  '+p.label,14,i*548+23);
        g.drawImage(image,0,i*548+30,910,482);
        g.font='15px sans-serif';g.fillText(p.caption,14,i*548+535);
      }
      return canvas.toDataURL('image/jpeg',0.76).split(',')[1];
    },{captures,title:c.symbol+'  '+c.day+'  '+c.variant});
    const file=c.id+'.jpg';
    await writeFile(resolve(out,'charts',file),Buffer.from(img,'base64'));
    review.push({id:c.id,session:c.session,branch:c.branch??null,split:c.split,stages:fields,chart:'charts/'+file,
      replay:c.sessionOnly?'/?midnight='+c.session+'&at='+decision:c.replay,state:last?.state??'session',reason:last?.reason??null});
    if(review.length%20===0)console.log(review.length,'/',selected.size);
  }
  await writeFile(resolve(out,'chart-index.json'),JSON.stringify(review,null,2)+'\n');
  console.log('Captured',review.length,'real chart sequences');
}finally{await browser.close();}
