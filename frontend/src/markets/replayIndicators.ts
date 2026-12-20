import type {Bar} from './model';

// Use the same SMA seed as the indicator registry. Prices remain in the
// instrument's integer units until the chart formats a reading.
function ema(period:number) {
  let value=0, count=0;
  return (close:number)=>{
    count++;
    if(count<=period){
      value+=close;
      if(count===period)value/=period;
    }else value+=(close-value)*2/(period+1);
    return value;
  };
}

export function replayIndicators(bars:Bar[],anchor:number,partial?:(index:number)=>boolean) {
  const trend=ema(20),fast=ema(12),slow=ema(26);
  let volume=0,weighted=0,gain=0,loss=0,atr=0,count=0,previous:number|undefined;
  return bars.map(([time,,high,low,close,v],index)=>{
    if(partial?.(index))return {EMA:null,VWAP:null,RSI:null,ATR:null,MACD:null};
    const prev=previous??close;
    previous=close;
    const delta=close-prev;
    const tr=Math.max(high,prev)-Math.min(low,prev);
    if(time>=anchor){volume+=v; weighted+=(high+low+close)*v/3;}
    const i=count++;
    gain=i<=14?gain+Math.max(delta,0)/14:(gain*13+Math.max(delta,0))/14;
    loss=i<=14?loss+Math.max(-delta,0)/14:(loss*13+Math.max(-delta,0))/14;
    atr=i<14?atr+tr/14:(atr*13+tr)/14;
    const average=trend(close),macd=fast(close)-slow(close);
    return {EMA:i>=19?average:null,VWAP:volume?weighted/volume:null,
      RSI:i>=14?(gain+loss?100*gain/(gain+loss):50):null,ATR:i>=13?atr:null,MACD:i>=25?macd:null};
  });
}
