import {describe,expect,it} from 'vitest';
import {dailyTest,parseDaily,yahooTicker} from './daily';
const header='Date,Open,High,Low,Close,Adj Close,Volume';
const csv=[header,'2024-01-03,4,6,3,5,3,100','2024-01-02,2,4,1,3,1,100'].join('\n');
const parse=(value=csv,file='TCS.NS.csv')=>parseDaily(value,'TCS.NS',file,'2024-01-04');

describe('Yahoo daily files',()=>{
  it('distinguishes venues and sorts exported Close without blending adjustments',()=>{
    expect([yahooTicker('NSE','TCS'),yahooTicker('BSE','TCS'),yahooTicker('FX','EURUSD')]).toEqual(['TCS.NS','TCS.BO','EURUSD=X']);
    expect(parse().map(b=>b.close)).toEqual([3,5]);
    expect(()=>parse(csv,'TCS.BO.csv')).toThrow();
  });
  it('preserves volume and distinguishes zero from missing or invalid observations',()=>{
    expect(parse(csv.replace(',100\n',',0\n')).map(b=>b.volume)).toEqual([100,0]);
    for(const raw of ['','null','-10','1.05','9007199254740992'])
      expect(parse(csv.replace(',100\n',','+raw+'\n'))[1].volume).toBeUndefined();
  });
  for(const [key,bad] of [['2024-01-02','2024-01-03'],['2024-01-02','2024-01-04'],['2024-01-02','2023-02-29'],
    ['Open','Time'],['4,6,3','4,2,3'],['4,6,3','4,6,null'],['4,6,3','4,6,0']])
    it('rejects '+bad,()=>expect(()=>parse(csv.replace(key,bad))).toThrow());
});
describe('daily SMA research',()=>{
  const bars=[1,3,2,5,6].map((close,i)=>({date:String(i),open:i+1,close,high:6,low:1}));
  it('fills the next open, including overnight gaps and terminal liquidation',()=>{
    const {trades,net,drawdown}=dailyTest(bars,1,2,0);
    expect(trades.map(t=>[t.buy,t.sell,t.end])).toEqual([[3,4,false],[5,6,true]]);
    expect(net).toBeCloseTo(.6);
    expect(drawdown).toBeCloseTo(1/3);
    expect(dailyTest(bars,1,2,10).net).toBeLessThan(net);
  });
  it('rejects invalid settings and short history',()=>{
    for(const [fast,slow,cost] of [[0,3,0],[2,2,0],[1,5,0],[1,2,-1],[1,2,Infinity],[1.1,3,0]])
      expect(()=>dailyTest(bars,fast,slow,cost)).toThrow();
  });
});
