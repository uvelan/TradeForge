export type ChartType='Candlestick'|'Line'|'Renko'|'Point & Figure';
export type ChartPreferences={mode:ChartType;box:number;reversal:number};
export type PriceBar={time:number;close:number;open?:number;high?:number;low?:number;volume?:number;partial?:boolean;gap?:boolean};
export type ChartPointReference={index:number;time:number;close:number};
export type PriceSeries={symbol:string;source:string;precision:number;bars:PriceBar[]};
export type ChartCapabilities={ohlc:boolean;volume:boolean};
export type Block=ChartPointReference & {from:number;to:number;column:number};
export const chartTypes:ChartType[]=['Candlestick','Line','Renko','Point & Figure'];
export function hasCandles(b:PriceBar) {
  return [b.open,b.high,b.low,b.close].every(Number.isFinite)&&b.high!>=Math.max(b.open!,b.close)&&b.low!<=Math.min(b.open!,b.close);
}
// The first 14 completed bars define the scale once. Never size boxes from future volatility.
export function boxSize(bars:PriceBar[],precision:number) {
  const scale=10**precision;
  // Accumulate in ticks. Subtracting decimal prices can move half-tick ties
  // below the rounding boundary, changing every subsequent brick.
  let count=0,sum=0,prev:number|undefined;
  for(const b of bars){
    if(b.partial)continue;
    if(!hasCandles(b))return 0;
    const high=Math.round(b.high!*scale),low=Math.round(b.low!*scale);
    sum+=Math.max(high,prev??high)-Math.min(low,prev??low);
    prev=Math.round(b.close*scale);
    if(++count===14)return Math.max(1,Math.round(sum/14))/scale;
  }
  return 0;
}
export function projectPrices(input:PriceBar[],prefs:ChartPreferences,precision:number){
  const sourceIndices:number[]=[];
  const bars=input.filter((b,i)=>{
    if(b.partial)return false;
    sourceIndices.push(i);
    return true;
  });
  const blocks:Block[]=[];
  const factor=10**precision;
  const renko=prefs.mode==='Renko';
  const auto=prefs.box===0;
  const step=Math.round((auto?boxSize(bars,precision):prefs.box)*factor);
  const threshold=renko?2:prefs.reversal;
  const start=auto?13:0;
  const result=(reason='')=>({blocks,box:step/factor,reason});
  if(auto&&!step)return result('Set a fixed box or load 14 completed OHLC bars for ATR.');
  if(!Number.isSafeInteger(step)||step<1||(!auto&&step/factor!==prefs.box))
    return result('Box size must match instrument precision. Use increments of '+(1/factor).toFixed(precision)+'.');
  if(!bars[start])return result('Waiting for closed prices.');
  let base=Math.round(bars[start].close*factor),direction=0,column=-1;
  if(!Number.isSafeInteger(base))return result('Price exceeds instrument precision.');
  for(let i=start+1;i<bars.length;i++){
    const b=bars[i],value=Math.round(b.close*factor);
    if(!Number.isSafeInteger(value))return {...result('Price exceeds instrument precision.'),blocks:[]};
    const sign=Math.sign(value-base);
    const reversing=sign!==direction&&direction!==0;
    const count=Math.floor(Math.abs(value-base)/step);
    if(count<(reversing?threshold:1))continue;
    if(blocks.length+count>30000)return {blocks:[],box:step/factor,reason:'Increase the box size to show fewer than 30,000 steps.'};
    if(reversing&&renko)base+=sign*step;
    if(!renko&&sign!==direction)column++;
    direction=sign;
    for(let j=reversing&&renko?1:0;j<count;j++){
      if(renko)column++;
      const next=base+sign*step;
      blocks.push({from:base/factor,to:next/factor,column,time:b.time,close:b.close,index:sourceIndices[i]});
      base=next;
    }
  }
  return result(blocks.length?'':'No completed move of this size. Try a smaller box.');
}
