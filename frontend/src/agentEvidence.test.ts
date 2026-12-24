import {expect,it} from 'vitest';
import {combine,freshSelections,includesMarket,marketDay,performance,replayDates,restoredMarket,retainReceipts,stateFor,type Observation,type Snapshot} from './agentEvidence';
const event:Observation={id:'a',agent:'rank',symbol:'EURUSD',venue:'FX',action:'SELECTED',at:99000,recorded:100001};
it('restores deliberate exchange and global filters but keeps a cash workspace out of Forex',()=>{
  expect(restoredMarket('BSE','FX')).toBe('BSE');
  expect(restoredMarket('NSE','FX')).toBe('NSE');
  expect(restoredMarket('NSE','BSE')).toBe('BSE');
  expect(restoredMarket('BSE','ALL')).toBe('ALL');
  expect(restoredMarket('FX','ALL')).toBe('ALL');
  expect(restoredMarket('BSE','unknown')).toBe('BSE');
});
it('counts decisions and offers previous dates using the same market day',()=>{
  const midnight=Date.parse('2026-12-24T18:30:00Z');
  for(const scope of ['NSE','BSE','INDIA'] as const){
    expect(marketDay(scope,midnight)).toBe(marketDay(scope,midnight-1)+1);
    expect(replayDates(scope,midnight)).toEqual({max:'2026-12-24',weekday:'2026-12-24'});
  }
  for(const scope of ['FX','ALL'] as const){
    expect(marketDay(scope,midnight)).toBe(marketDay(scope,midnight-1));
    expect(replayDates(scope,midnight).max).toBe('2026-12-23');
    expect(replayDates(scope,Date.parse('2026-12-25T00:00:00Z')).max).toBe('2026-12-24');
  }
  expect(replayDates('NSE',Date.parse('2026-12-27T18:30:00Z'))).toEqual({max:'2026-12-27',weekday:'2026-12-25'});
  expect(replayDates('BSE',Date.parse('2024-02-29T18:30:00Z')).weekday).toBe('2024-02-29');
});
it('keeps Indian venues distinct while aggregating India',()=>{
  expect(includesMarket('INDIA','BSE')).toBe(true);
  expect(includesMarket('NSE','BSE')).toBe(false);
  expect(includesMarket('INDIA','FX')).toBe(false);
  const health={desk_fx_v1:'WAITING',desk_india_v1:'CHECK_EVIDENCE'};
  expect(stateFor(health,'ALL')).toBe('CHECK_EVIDENCE');
  expect(stateFor(health,'FX')).toBe('WAITING');
});
it('ignores duplicates, backlogs and future selections',()=>{
  const prior={now:100000,events:[event]} as Snapshot;
  const fresh={...event,id:'b'};
  const rows=[event,fresh,{...fresh,id:'old',at:1},{...fresh,id:'future',at:110000},{...fresh,id:'backlog',recorded:99999}];
  expect(freshSelections(rows,prior,101000)).toEqual([fresh]);
  expect(combine(rows,[event])).toHaveLength(5);
});
it('announces recently committed selections once even when stamped before the last poll',()=>{
  const prior={now:100010,events:[{...event,recorded:99990}]} as Snapshot;
  const late={...event,id:'later',recorded:100000};
  expect(freshSelections([late],prior,105010)).toEqual([late]);
  expect(freshSelections([late],{...prior,events:[late]},110010)).toEqual([]);
});
it('retains immutable receipts as the head advances and drops withdrawn signals',()=>{
  const page=(end:number)=>Array.from({length:25},(_,i)=>({...event,id:String(end-i)}));
  let older=retainReceipts([...page(50),...page(25)],[]);
  for(let end=50;end<=75;end++)older=retainReceipts([...page(end),{...event,agent:'smt'}],older);
  expect(combine(page(76),older)).toHaveLength(76);
  expect(older.some(e=>e.agent==='smt')).toBe(false);
});
it('computes chronological shadow drawdown and excludes missing outcomes and ranking rows',()=>{
  const rows=[20000,-5000,-8000,4000,null].map((net,i):Observation=>({...event,agent:'shadow',at:i,net}));
  expect(performance([...rows.reverse(),event])).toMatchObject({total:11000,n:4,winRate:'50.0%',drawdown:13000,expectancy:2750,factor:'1.85',streak:1});
  expect(performance([]).total).toBeNull();
});
