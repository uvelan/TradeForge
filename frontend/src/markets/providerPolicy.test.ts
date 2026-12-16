import {referenceStatus,type YahooQuote} from './YahooReference';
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

describe('Indian reference safeguards',()=>{
  it('upgrades saved priorities without dropping order or an explicit opt-out',()=>{
    const old={live:['Upstox','Kite'],daily:['Yahoo','Kite'],extended:[],threshold:12};
    expect(checkedPolicy('NSE',old)).toEqual({...old,yahooFallback:true});
    expect(checkedPolicy('BSE',{...old,yahooFallback:false}).yahooFallback).toBe(false);
    expect(defaults('FX').yahooFallback).toBe(false);
  });
  it('ages the display between responses and never calls a BSE reference live',()=>{
    const quote:YahooQuote={provider:'Yahoo Finance',symbol:'INFY',venue:'NSE',ticker:'INFY.NS',
      observed:1000,received:1000,status:'LIVE',last:12400,previous:null,stale_at:91000,
      session_end:120000,live_until:31000,delay_minutes:0,gap_minutes:0,points:[],error:null,reference_only:true};
    expect(referenceStatus(quote,1000)).toBe('LIVE');
    expect(referenceStatus({...quote,venue:'BSE'},1000)).toBe('DELAYED');
    expect(referenceStatus({...quote,observed:9000},1000)).toBe('STALE');
    expect(referenceStatus(quote,31000)).toBe('DELAYED');
    expect(referenceStatus({...quote,error:'Rate limited'},4000)).toBe('STALE');
    expect(referenceStatus(quote,92000)).toBe('STALE');
    expect(referenceStatus(quote,120000)).toBe('MARKET CLOSED');
  });
});
