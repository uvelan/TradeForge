import type {Venue} from './model';

export type DailyBar = {date:string;open:number;high:number;low:number;close:number;volume?:number};
export const yahooTicker=(venue:Venue,symbol:string)=>symbol+({FX:'=X',NSE:'.NS',BSE:'.BO'}[venue]);

// A Yahoo daily export has no instrument column. Confirm the instrument in the UI too.
export function parseDaily(csv:string,ticker:string,filename:string,today:string) {
  const named=filename.match(/^(.+(?:\.NS|\.BO|=X))(?: \(\d+\))?\.csv$/i);
  if(named&&named[1].toUpperCase()!==ticker)throw Error('This file belongs to '+named[1]+'. Select '+ticker+' history.');
  const lines=csv.trim().split(/\r?\n/);
  const fields=(line:string)=>line.split(',').map(x=>x.trim().replace(/^"([^"]*)"$/,'$1'));
  const header=fields(lines[0]).map(x=>x.toLowerCase());
  const columns=['date','open','high','low','close'].map(name=>header.indexOf(name));
  const volumeColumn=header.indexOf('volume');
  if(columns.includes(-1)||new Set(header).size!==header.length)throw Error('Expected Yahoo daily columns Date, Open, High, Low and Close.');
  if(lines.length<3||lines.length>30001)throw Error('Choose a file with 2 to 30,000 daily bars.');
  const dates=new Set<string>();
  return lines.slice(1).map((line,i)=>{
    const row=fields(line);
    const [date,...prices]=columns.map(c=>row[c]);
    const time=Date.parse(date);
    if(row.length!==header.length||!/^\d{4}-\d{2}-\d{2}$/.test(date)||!Number.isFinite(time)||
      new Date(time).toISOString().slice(0,10)!==date||date>=today||dates.has(date))
      throw Error('Row '+(i+2)+' needs a unique completed day before '+today+' and matching columns.');
    dates.add(date);
    const [open,high,low,close]=prices.map(Number);
    if(!prices.every(p=>/^\d+(?:\.\d+)?$/.test(p)&&Number(p)>0&&Number(p)<=1e12)||
        low>Math.min(open,close)||high<Math.max(open,close))
      throw Error('Invalid daily prices on '+date+'. Check missing values and the high/low range.');
    const raw=row[volumeColumn];
    const volume=raw&&/^\d+(?:\.0+)?$/.test(raw)&&Number.isSafeInteger(+raw)?+raw:undefined;
    return {date,open,high,low,close,volume};
  }).sort((a,b)=>a.date.localeCompare(b.date));
}

export function dailyTest(bars:DailyBar[],fast:number,slow:number,bps:number) {
  if(!Number.isInteger(fast)||!Number.isInteger(slow)||fast<1||fast>=slow||slow>500)
    throw Error('Use whole periods with 1 ≤ fast < slow ≤ 500.');
  if(!Number.isFinite(bps)||bps<0||bps>500)throw Error('Use 0 to 500 basis points per side.');
  if(bars.length<=slow)throw Error('Select at least '+(slow+1)+' daily bars for these periods.');
  const sum=[0];
  for(const bar of bars)sum.push(sum[sum.length-1]+bar.close);
  const mean=(i:number,n:number)=>(sum[i]-sum[i-n])/n;
  const trades:{entry:string;exit:string;buy:number;sell:number;net:number;end:boolean}[]=[];
  let equity=1,peak=1,drawdown=0;
  let position:DailyBar|undefined;
  const fee=bps/10000;
  const curve=[1];
  function sell(bar:DailyBar,end:boolean) {
    if(!position)return;
    const sell=end?bar.close:bar.open;
    const net=sell*(1-fee)/(position.open*(1+fee))-1;
    trades.push({entry:position.date,exit:bar.date,buy:position.open,sell,net,end});
    equity*=1+net;
    position=undefined;
  }
  for(let i=slow;i<bars.length;i++){
    // The signal uses only closes strictly before the execution bar.
    const bar=bars[i];
    const long=mean(i,fast)>mean(i,slow);
    if(long&&!position)position=bar;
    if(!long)sell(bar,false);
    if(i===bars.length-1)sell(bar,true);
    const value=position?equity*bar.close/(position.open*(1+fee)):equity;
    if(!Number.isFinite(value)||value<=0)throw Error('Extreme prices prevent a reliable result.');
    peak=Math.max(peak,value);
    drawdown=Math.max(drawdown,1-value/peak);
    curve.push(value);
  }
  return {curve,trades,drawdown,net:equity-1,benchmark:bars[bars.length-1].close*(1-fee)/(bars[slow].open*(1+fee))-1};
}
