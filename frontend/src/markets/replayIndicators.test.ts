import {it,expect} from 'vitest';
import type {Bar} from './model';
import {replayIndicators} from './replayIndicators';

const bars=Array.from({length:30},(_,i):Bar=>[i,i+1,i+2,i,i+1,100]);

it('seeds EMA and MACD from full windows in scaled price units',()=>{
  const values=replayIndicators(bars,18);
  expect(values[17].VWAP).toBeNull();
  expect(values[18].EMA).toBeNull();
  expect(values[19].EMA).toBe(10.5);
  expect(values[24].MACD).toBeNull();
  expect(values[25]).toMatchObject({EMA:16.5,MACD:7,RSI:100,VWAP:22.5});
  expect(values[25].ATR).toBeCloseTo(2);
});

it('leaves a gap for an incomplete bar without affecting later readings',()=>{
  const mixed=bars.slice();
  mixed.splice(15,0,[14.5,300,500,100,200,500]);
  const result=replayIndicators(mixed,0,i=>i===15);
  expect(Object.values(result[15]).every(value=>value===null)).toBe(true);
  expect(result.filter((_,i)=>i!==15)).toEqual(replayIndicators(bars,0));
});
