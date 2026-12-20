import {expect,it} from 'vitest';
import type {Bar} from './markets/model';
import {applyRule,book,defaults,lossReason,minute,timeline,type Session} from './replayTrades';

it('applies estimated charges once, separates cost losses and permits a zero override',()=>{
  const s:Session={...pair,signals:[{...pair.signals[0],charges:{commission:8,spread:25},reserve:11}]};
  const ledger=book(s,5,defaults.USD);
  expect(ledger).toMatchObject({net:-3,costs:33,gains:30});
  expect(lossReason(s,bars,ledger.trades[0])).toBe('Charges exceeded gain');
  expect(book(s,5,{...defaults.USD,cost:0}).net).toBe(30);
});

const bars:Bar[]=[130000,129990,129980,129970,129980,129960,129950,129940].map((p,i)=>
  [minute*i,p,p+2,p-2,p,10]);
const pair:Session={id:'fx',scale:100000,first:0,last:8*minute,venue:'FX',symbol:'GBPUSD',
  provider:'MT5',basis:'BID',rule:'FX_GAP_V1',checks:6,count:8,missing:0,
  signals:[{at:3*minute,side:'SELL',opening:129970,closing:129940},
           {at:5*minute,side:'SELL',skip:'Overlap'}]};
const settings={...defaults.USD,cost:8};
it('shows model abstentions at the decision minute and never reserves capital for them',()=>{
  const s=applyRule({...pair,model:{checks:4,slots:4,available:true,rejected:{model_skip:1},cooldown:15,cooling:0,overlapping:0,
    horizon:5,signals:[],decisions:[{at:3*minute,side:'SELL',key:'m15_m1',action:'SKIP',provider:'ollama',
      model:'local',reason:'Momentum faded',target:null}]}},'model');
  const ledger=book(s,5,settings);
  const frames=timeline(s,bars,ledger,settings,5);
  expect(ledger.trades).toHaveLength(0);
  expect(frames.filter(f=>f.text.includes('Momentum faded')).map(f=>[f.at,f.phase])).toEqual([[3*minute,'Skip']]);
});
it('shows targeted protection only at settlement and includes fees in net P&L',()=>{
  const s=applyRule({...pair,targeted:{checks:4,slots:4,available:true,rejected:{},cooldown:15,cooling:0,overlapping:0,
    horizon:5,signals:[{...pair.signals[0],held:2,exit_reason:'protect',exit_mark:129965,closing:129960,
      pair:{bias_open:130000,bias_close:129985,close:129980,edge:129995,room:30,estimate:8,expected_net:13,minimum_net:12}}]}},'targeted');
  const path:Bar[]=[...bars.slice(0,3),[3*minute,129970,129970,129950,129950,10],
    [4*minute,129950,129965,129950,129965,10],...bars.slice(5)];
  const frames=timeline(s,path,book(s,5,settings),settings,5);
  expect(frames.find(f=>f.phase==='Hold')?.text).toContain('4m to time limit');
  expect(frames.filter(f=>f.text.includes('Gain faded')).map(f=>f.phase)).toEqual(['Exit']);
  expect(frames.find(f=>f.phase==='Exit')?.text).toContain('cost $0.08 · net $0.02');
});
it('does not disclose a future early exit and settles at the next open with a fresh cooldown',()=>{
  const s=applyRule({...pair,managed:{checks:4,slots:4,available:true,rejected:{},cooldown:15,cooling:0,overlapping:0,
    horizon:5,signals:[{...pair.signals[0],held:2,exit_reason:'breakout',exit_mark:129980,closing:129960,
      pair:{bias_open:130000,bias_close:129985,close:129980,edge:129985,room:30,estimate:8,expected_net:13,minimum_net:8}}]}},'managed');
  const ledger=book(s,5,settings);
  expect(ledger.trades[0]).toMatchObject({end:5*minute,exit:129960,net:2,reason:'breakout'});
  const frames=timeline(s,bars,ledger,settings,5);
  expect(frames.find(f=>f.phase==='Signal')?.text).toContain('Estimated net reward $0.13');
  expect(frames.find(f=>f.phase==='Hold')?.text).toContain('4m to time limit');
  expect(frames.find(f=>f.phase==='Exit')?.text).toContain('Breakout failed after 2m');
  expect(frames.find(f=>f.at===6*minute)?.text).toContain('14m until');
  expect(timeline(s,bars,{...ledger,trades:[{...ledger.trades[0],exit:129980}]},settings,5)).toEqual([]);
});
it('uses the aligned range in the feed without changing the screened schedule',()=>{
  const common={checks:5,slots:5,cooldown:15,cooling:0,overlapping:0,rejected:{}};
  const s:Session={...pair,venue:'NSE',scale:100,screened:{...common,signals:[]},
    aligned:{...common,signals:[{...pair.signals[0],side:'BUY',pair:{bias_open:129000,bias_close:130000,
      edge:129800,close:129980,room:1100,estimate:128,vwap:129780,range15:250,support:['M15','H1','D1']}}]}};
  const active=applyRule(s,'aligned');
  const signal=timeline(active,bars,book(active,5,defaults.INR),defaults.INR,5).find(f=>f.phase==='Signal');
  expect(signal?.text).toMatch(/M15, H1, D1.*15m range 2.50.*VWAP estimate 1297.80/);
  expect(applyRule(s,'screened').signals).toHaveLength(0);
});
it('shows sector, volume, liquidity and estimated clearance in a screened replay',()=>{
  const s=applyRule({...pair,venue:'NSE',scale:100,screened:{checks:3,slots:3,available:true,
    cooldown:15,cooling:0,overlapping:0,rejected:{},signals:[{...pair.signals[0],side:'BUY',
      pair:{bias_open:129000,bias_close:130000,edge:129800,close:129980,room:1100,estimate:128,
        sector:'Nifty IT',excess_bps:18.5,rvol:1.65,turnover:120000000,participation:0.25,clearance:180}}]}},'screened');
  const frames=timeline(s,bars,book(s,5,defaults.INR),defaults.INR,5);
  expect(frames.find(f=>f.phase==='Signal')?.text).toMatch(/Nifty IT by 18.50 bps.*1.65×.*0.25%.*₹1.80.*₹1.28/);
});
it('shows a single combined trade with the winning timeframe and merged votes',()=>{
  const s=applyRule({...pair,combined:{checks:5,slots:5,cooldown:15,cooling:0,overlapping:0,rejected:{duplicate:1},
    signals:[{...pair.signals[0],pair:{bias_open:131000,bias_close:130000,edge:130005,close:129980,room:1100,estimate:8,
      source:'d1_h1',sources:['d1_h1','m15_m1'],typical_range:30,impulse:20}}]}},'combined');
  const ledger=book(s,5,settings);
  const frames=timeline(s,bars,ledger,settings,5);
  expect(ledger.trades).toHaveLength(1);
  expect(frames.find(f=>f.phase==='Signal')?.text).toMatch(/1D → 1h.*2 signals merged.*London and New York/);
});
it('uses the paired breakout evidence and its own schedule in the agent feed',()=>{
  const s=applyRule({...pair,d1_h1:{checks:1,slots:2,cooling:0,cooldown:15,overlapping:0,rejected:{},
    signals:[{...pair.signals[0],pair:{bias_open:131000,bias_close:130000,edge:130005,close:129980,room:1100,estimate:8}}]}},'d1_h1');
  const frames=timeline(s,bars,book(s,5,settings),settings,5);
  expect(s.checks).toBe(1);
  expect(frames.find(f=>f.phase==='Signal')?.text).toContain('1D → 1h · bias 1.31000 → 1.30000 · close 1.29980 below prior low 1.30005');
  expect(frames.at(-1)?.phase).toBe('Exit');
});
it('reserves the USD notional, marks shorts in cents and charges the exit once',()=>{
  const ledger=book(pair,5,settings);
  expect(ledger).toMatchObject({peak:129970,gains:30,losses:0,costs:8,net:22,balance:1000022});
  const frames=timeline(pair,bars,ledger,settings,5);
  expect(frames.filter(f=>f.at===3*minute).map(f=>f.phase)).toEqual(['Signal','Size','Entry']);
  expect(frames.find(f=>f.phase==='Entry')).toMatchObject({bar:2,open:0,closed:0,unrealized:0});
  expect(frames.find(f=>f.phase==='Skip')).toMatchObject({open:0,unrealized:-10,closed:0});
  expect(frames.at(-1)).toMatchObject({phase:'Exit',unrealized:0,closed:1,open:undefined});
});
it('does not expose a later closing price or profit in earlier frames',()=>{
  const changed:Session={...pair,signals:[{...pair.signals[0],closing:130000},pair.signals[1]]};
  const changedBars:Bar[]=[...bars.slice(0,-1),[7*minute,129940,130000,129940,130000,10]];
  const play=(s:Session,data:Bar[])=>timeline(s,data,book(s,5,settings),settings,5);
  expect(play(pair,bars).slice(0,-1)).toEqual(play(changed,changedBars).slice(0,-1));
  expect(play(changed,bars)).toEqual([]);
  expect(play(pair,bars.filter((_,i)=>i!==5))).toEqual([]);
});
it('keeps funds untouched for missing windows and unaffordable orders',()=>{
  const s:Session={...pair,signals:[pair.signals[0],{at:8*minute,side:'SELL',skip:'Gap or session end'}]};
  const low={...settings,capital:129977};
  const ledger=book(s,5,low);
  expect(ledger.trades).toHaveLength(0);
  expect(ledger.balance).toBe(low.capital);
  expect(timeline(s,bars,ledger,low,5).filter(f=>f.phase==='Skip')).toHaveLength(2);
});
it('keeps paise exact and reports gross profits and gross losses separately',()=>{
  const s:Session={...pair,symbol:'INFY',venue:'NSE',scale:100,signals:[
    {at:7*minute,side:'BUY',opening:110220,closing:110330},
    {at:12*minute,side:'BUY',opening:110330,closing:110200}]};
  const ledger=book(s,5,{capital:2000000,quantity:10,cost:25});
  expect(ledger).toMatchObject({gains:1100,losses:-1300,peak:1103300,net:-250,costs:50,balance:1999750});
});
