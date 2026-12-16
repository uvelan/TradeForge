import {describe,expect,it} from 'vitest';
import {appendSample,checkedPolicy,defaults} from './providerPolicy';

describe('market provider preferences',()=>{
  it('isolates exchange priorities and rejects malformed or duplicate choices',()=>{
    const india=defaults('NSE');
    expect(checkedPolicy('FX',india)).toEqual(defaults('FX'));
    expect(checkedPolicy('BSE',{...india,live:['Kite','Kite']})).toEqual(india);
    expect(checkedPolicy('NSE',{...india,threshold:-1})).toEqual(india);
    expect(checkedPolicy('NSE',{...india,live:['Upstox','Kite']}).live[0]).toBe('Upstox');
  });
  it('never connects two sources, outages or duplicate observations on a line',()=>{
    const row={provider:'MT5',midpoint:1,observed:1};
    const series=[row];
    expect(appendSample(series,row)).toBe(series);
    expect(appendSample(series,{...row,observed:2})).toHaveLength(2);
    expect(appendSample(series,{...row,observed:20000})).toHaveLength(1);
    expect(appendSample(series,{...row,provider:'Swissquote'})).toHaveLength(1);
    expect(appendSample(series)).toEqual([]);
  });
});
