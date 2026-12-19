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
  if(bars.length<14||!bars.slice(0,14).every(hasCandles))return 0;
  const sum=bars.slice(0,14).reduce((s,b,i)=>{
    const prev=bars[i-1]?.close??b.close;
    return s+Math.max(b.high!-b.low!,Math.abs(b.high!-prev),Math.abs(b.low!-prev));
  },0);
  return Math.max(1,Math.round(scale*sum/14))/scale;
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
  const auto=!prefs.box;
  const step=Math.round((prefs.box||boxSize(bars,precision))*factor);
  const threshold=renko?2:prefs.reversal;
  const start=auto?13:0;
  const result=(reason='')=>({blocks,box:step/factor,reason});
  if(!step||!Number.isSafeInteger(step))return result('Set a fixed box or load 14 completed OHLC bars for ATR.');
  if(!bars[start])return result('Waiting for closed prices.');
  let base=Math.round(bars[start].close*factor),direction=0,column=-1;
  for(let i=start+1;i<bars.length;i++){
    const b=bars[i],value=Math.round(b.close*factor);
    if(!Number.isSafeInteger(value))return result('Price exceeds instrument precision.');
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
