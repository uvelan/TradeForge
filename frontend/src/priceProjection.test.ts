import {describe,it,expect} from 'vitest';
import {boxSize,projectPrices,type ChartPreferences} from './priceProjection';
const prices=(p:number[])=>p.map((close,time)=>({close,time}));
const prefs:ChartPreferences={mode:'Renko',box:1,reversal:3};
describe('price projections',()=>{
  it('uses exact instrument ticks for the initial ATR, including half-tick ties',()=>{
    const rows=prices(Array(14).fill(1)).map((b,i)=>({...b,open:1,high:i<7?1.00001:1.00002,low:1}));
    expect(boxSize(rows,5)).toBe(.00002);
    expect(boxSize([{...rows[0],high:10,partial:true},...rows],5)).toBe(.00002);
  });
  it('rejects fractional ticks and invalid starting prices instead of silently rounding',()=>{
    expect(projectPrices(prices([1,1.004]),{...prefs,box:.0015},3).reason).toMatch(/precision/);
    expect(projectPrices(prices([NaN,1]),prefs,5).reason).toMatch(/precision/);
  });
  it('reconstructs the same confirmed prefix for both synthetic modes at JPY precision',()=>{
    const bars=prices([153,153.002,152.999,153.004,152.998]);
    for(const mode of ['Renko','Point & Figure'] as const){
      const config={...prefs,mode,box:.001};
      const first=projectPrices(bars.slice(0,3),config,3);
      expect(first.blocks.map(b=>b.to)).toEqual(mode==='Renko'?[153.001,153.002,153,152.999]:[153.001,153.002,153.001,153,152.999]);
      expect(projectPrices(bars,config,3).blocks.slice(0,first.blocks.length)).toEqual(first.blocks);
    }
  });
  it('tracks gap moves, exact two-brick reversals and original closes',()=>{
    const out=projectPrices(prices([100,103,102,101,98]),prefs,2);
    expect(out.blocks.map(b=>[b.from,b.to,b.time])).toEqual([[100,101,1],[101,102,1],[102,103,1],[102,101,3],[101,100,4],[100,99,4],[99,98,4]]);
    expect(out.blocks[0].close).toBe(103);
  });
  it('requires three boxes before changing columns',()=>{
    const out=projectPrices(prices([100,102,100,99,98,101]),{...prefs,mode:'Point & Figure'},2);
    expect(out.blocks.map(b=>b.column)).toEqual([0,0,1,1,1,1,2,2,2]);
    expect(out.blocks.filter(b=>b.time===2)).toHaveLength(0);
  });
  it('excludes incomplete prices and stays deterministic at FX precision',()=>{
    const bars=[...prices([1.02,1.02003]),{close:1.02005,time:2,partial:true}];
    expect(projectPrices(bars,{...prefs,box:.00001},5).blocks.map(b=>b.to)).toEqual([1.02001,1.02002,1.02003]);
  });
  it('keeps the original source index across partial bars',()=>{
    const bars=prices([100,200,102]);
    for(const mode of ['Renko','Point & Figure'] as const){
      const projected=projectPrices([bars[0],{...bars[1],partial:true},bars[2]],{...prefs,mode},2);
      expect(projected.blocks.map(b=>b.index)).toEqual([2,2]);
    }
  });
  it('freezes the first ATR scale and caps excessive projections',()=>{
    const rows=prices(Array(14).fill(100)).map(b=>({...b,open:100,high:101,low:99}));
    expect(boxSize(rows,2)).toBe(2);
    expect(projectPrices([...rows,{time:14,close:110}],{...prefs,box:0},2).blocks).toHaveLength(5);
    expect(projectPrices(prices([1,100000]),prefs,2).reason).toMatch(/Increase/);
  });
});
