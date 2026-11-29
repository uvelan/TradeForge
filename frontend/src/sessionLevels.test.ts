import {expect,it} from 'vitest';
import {sessionLevels} from './sessionLevels';

const bar=(time:number,low:number,high:number,close:number,available_at=time+60)=>({time,low,high,open:close,close,available_at});
const rows=[bar(0,5,8,7),bar(60,6,10,8),bar(120,5,10,8),bar(180,4,11,8,260)];
it('publishes complete extremes, treats equality as a touch, then restores the earlier state on rewind',()=>{
  expect(sessionLevels(rows,60,119,[0,120])).toBeUndefined();
  const at=(cutoff:number)=>sessionLevels(rows,60,cutoff,[0,120]);
  expect(at(120)?.high).toEqual({price:10,state:'Active',anchor:60});
  expect(at(180)?.low.state).toBe('Active');
  expect(at(259)?.low.state).toBe('Coverage unavailable');
  expect(at(260)?.low).toEqual({price:5,state:'Swept and reclaimed',anchor:0,observation:180,available:260});
  expect(at(260)?.high.state).toBe('Swept and reclaimed');
  expect(at(180)?.high.state).toBe('Active');
});
it('requires complete source and follow-through, preserving a certain sweep across a later hole',()=>{
  expect(sessionLevels(rows.slice(1),60,500,[0,120])).toBeUndefined();
  expect(sessionLevels(rows.filter(b=>b.time!==120),60,500,[0,120])?.high.state).toBe('Coverage unavailable');
  expect(sessionLevels(rows,60,500,[0,120])?.low.state).toBe('Swept and reclaimed');
  expect(sessionLevels([...rows.slice(0,3),bar(180,6,11,10)],60,240,[0,120])?.high.state).toBe('Pierced without reclaim');
});
