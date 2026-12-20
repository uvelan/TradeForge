import {expect,it} from 'vitest';
import {combine,freshSelections,includesMarket,performance,retainReceipts,stateFor,type Observation,type Snapshot} from './agentEvidence';
const event:Observation={id:'a',agent:'rank',symbol:'EURUSD',venue:'FX',action:'SELECTED',at:99000,recorded:100001};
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
