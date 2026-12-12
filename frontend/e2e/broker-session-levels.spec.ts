import {expect,test} from '@playwright/test';
import {installProbe} from './workspace-probe';

const frames={M1:1,M3:3,M5:5,M15:15,M30:30,H1:60,H4:240};
const day=Date.UTC(2026,11,3)/1000;
// Local sessions in December, expressed as real UTC hours.
const sessions=[
  {id:'session_asia',start:0,end:9,snapshot:8},
  {id:'session_london',start:8,end:17,snapshot:16},
  {id:'session_new_york',start:13,end:22,snapshot:20},
];

for(const {id,start,end,snapshot} of sessions){
  for(const [frame,minutes] of Object.entries(frames)){
    test(`${id} reaches the last closed MT5 ${frame} candle while open`,async({page})=>{
      const step=minutes*60;
      const offset=2*3600;
      const now=day+snapshot*3600+15*60;
      const brokerNow=now+offset;
      const forming=Math.floor(brokerNow/step)*step;
      const first=Math.floor((day+(start-4)*3600)/step)*step;
      const bars=Array.from({length:Math.floor((forming-first)/step)+1},(_,i)=>{
        const t=first+i*step;
        const outside=t-offset<day+start*3600 || t===forming;
        return {time:t,session_utc_open:t-offset,open:100,close:100,high:outside?200:100+i/1000,low:outside?1:100-i/1000};
      });
      const inside=bars.slice(0,-1).filter(b=>b.time-offset>=day+start*3600 && b.time-offset+step<=day+end*3600);
      const expected=Object.fromEntries(['High','Low'].map(channel=>[channel,inside.map(b=>({
        time:b.time,value:channel==='High'?b.high:b.low
      }))]));
      await installProbe(page);
      await page.clock.setFixedTime(new Date(now*1000));
      await page.addInitScript(({frame,id})=>{
        localStorage.setItem('tradeforge.workspace.page','terminal');
        localStorage.setItem('tradeforge.workspace.source','MT5');
        localStorage.setItem('tradeforge.workspace.timeframe',frame);
        localStorage.setItem('tradeforge.workspace.indicators-v1',JSON.stringify([{id}]));
        Object.assign(window,{EventSource:class extends EventTarget {close(){}}});
      },{frame,id});
      await page.route('**/market/mt5/symbols',r=>r.fulfill({json:[{name:'EURUSD',digits:5}]}));
      await page.route('**/market/candles?**',r=>r.fulfill({json:{source:'MT5',feed_id:'mt5:MetaQuotes-Demo',session_clock_zone:'Europe/Helsinki',price_basis:'BID',
        timestamp_policy:'UNVERIFIED_TIMESTAMP_DOMAIN',latest_unconfirmed:true,synthetic:false,candles:bars}}));
      const evidence=page.waitForResponse(r=>r.url().endsWith('/indicators/evaluate') &&
        r.request().postDataJSON().indicators.some((s:{id:string})=>s.id===id));
      await page.goto('/');
      const response=await evidence;
      expect(response.ok()).toBe(true);
      expect(response.request().postDataJSON().cutoff).toBeLessThanOrEqual(now);
      const eligible=inside.map(b=>b.time-offset);
      expect((await response.json()).results[0].series.High.map((p:{time:number})=>p.time)).toEqual(eligible);
      const chart=()=>page.evaluate(prefix=>Object.fromEntries(window.workspaceProbe.series('.primary-chart .chart-input')
        .flat().filter((s:{title:string})=>s.title.startsWith(prefix) && s.title.endsWith(' (developing)'))
        .map((s:{title:string;data:{time:number;value?:number}[]})=>[
          s.title.slice(prefix.length).split(' ')[0],s.data.filter(p=>p.value!==undefined)
        ])),id.replaceAll('_',' ')+' ');
      await expect.poll(chart).toEqual(expected);
    });
  }
}
