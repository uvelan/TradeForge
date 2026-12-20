import type {Bar,Day} from './markets/model';

type Confirmation={m5_end:number;m5_open:number;m5_close:number;m15_end:number;m15_close:number;prior_edge:number};
export const pairLabels={model:'Model · 5 pairs',adaptive:'Adaptive · 5 pairs',targeted:'Targeted · 5 pairs',managed:'Managed · 5 pairs',aligned:'Aligned · 5 pairs',screened:'Screened · 5 pairs',combined:'Combined · 5 pairs',m15_m1:'15m → 1m',h1_m5:'1h → 5m',h4_m15:'4h → 15m',d1_h1:'1D → 1h',w1_h4:'1W → 4h'};
export type Pair=keyof typeof pairLabels;
export const pairKeys=Object.keys(pairLabels) as Pair[];
export const isPair=(rule?:Rule):rule is Pair=>!!rule&&Object.hasOwn(pairLabels,rule);
export const usesScreen=(rule?:Rule):rule is 'model'|'adaptive'|'targeted'|'managed'|'aligned'|'screened'=>rule==='model'||rule==='adaptive'||rule==='targeted'||rule==='managed'||rule==='aligned'||rule==='screened';
export const isPooled=(rule?:Rule):rule is 'model'|'adaptive'|'targeted'|'managed'|'aligned'|'screened'|'combined'=>rule==='combined'||usesScreen(rule);
export const exitLabels={target:'Profit target',protect:'Gain faded',time:'Time exit',breakout:'Breakout failed',stop:'Loss stop',trail:'Trailing exit'};
type ExitReason=keyof typeof exitLabels;
export type Decision={provider:string;model:string;action:'SKIP'|'QUICK'|'RANGE';reason:string;target:number|null;
  review?:{move_pct_of_typical_5m:number;quick_hits:number;range_hits:number;range_available:boolean;exhaustion?:boolean;whipsaw?:boolean;
    quick_before_stop?:number;stop_before_quick?:number;last_bar_drove_move?:boolean;fragile_entry?:boolean;
    sector_edge_costs?:number;relative_volume?:number;sector_excess_bps?:number;thin_breakout?:boolean;room_in_costs?:number;limited_room?:boolean;
    declined_at?:number;original_target?:number;protective_target?:number}};
type PairEvidence={decision?:Decision;bias_open:number;bias_close:number;edge:number;close:number;room:number;estimate:number;support?:string[];
  gross_target?:number;expected_net?:number;minimum_net?:number;average_move?:number;reward_cap?:number;
  sector?:string;excess_bps?:number;rvol?:number;turnover?:number;participation?:number;clearance?:number;
  source?:Pair;sources?:Pair[];vwap?:number;range15?:number;pullback_low?:number;typical_range?:number;impulse?:number};
export type Signal={at:number;side:'BUY'|'SELL';skip?:string;opening?:number;closing?:number;bps?:number;confirmation?:Confirmation;
  held?:number;exit_reason?:ExitReason;exit_mark?:number;
  charges?:Record<string,number>;reserve?:number;estimate?:number;typical?:number;spread_source?:string;pair?:PairEvidence};
type Schedule={cooldown:number;overlapping:number;cooling:number;signals:Signal[];horizon?:number};
type Screened=Schedule&{rejected:Record<string,number>;paused_at?:number};
export type Rule='original'|'paced'|'mtf'|'selective'|'refined'|Pair;
export type Session=Pick<Day,'id'|'venue'|'symbol'|'provider'|'basis'|'scale'|'missing'>&
  Partial<Record<Pair,Screened&{checks:number;slots:number;required?:number;available?:boolean;sector?:string;
    decisions?:(Decision&{at:number;key:Pair;side:Signal['side']})[];reward_checks?:(PairEvidence&{at:number;key:Pair;side:Signal['side'];reason:string|null})[];
    candidates?:(PairEvidence&{at:number;key:Pair;reason:string|null})[]}>>&{
  first:number;last:number;count:number;rule:string;checks:number;signals:Signal[];
  paced?:Schedule;mtf?:Schedule&{rejected:{history:number;direction:number;breakout:number}};
  selective?:Screened;refined?:Screened;spread_minutes?:number;priced_quantity?:number;
  variant?:Rule;cooldown?:number;horizon?:number;pausedAt?:number};
export function applyRule(s:Session,variant:Rule):Session{
  if(variant==='original')return s;
  const schedule=s[variant];
  if(!schedule)throw Error('Replay rule unavailable');
  return {...s,variant,signals:schedule.signals,cooldown:schedule.cooldown,horizon:schedule.horizon,
    checks:isPair(variant)?s[variant]!.checks:s.checks,
    pausedAt:variant==='selective'||variant==='refined'||isPair(variant)?s[variant]?.paused_at:undefined};
}
export type Settings={capital:number;quantity:number;cost:number|null};
export const defaults:Record<'INR'|'USD',Settings>={
  INR:{capital:10_000_000,quantity:1,cost:null},
  USD:{capital:1_000_000,quantity:1000,cost:null}
};
export const minute=60_000;
export const currency=(s:Session)=>s.venue==='FX'?'USD':'INR';
export function cash(n:number,fx:boolean){
  return (n/100).toLocaleString(fx?'en-US':'en-IN',{style:'currency',currency:fx?'USD':'INR'});
}
export const price=(n:number,s:Session)=>(n/s.scale).toFixed(Math.log10(s.scale));

// Cents or paise. Whole shares and blocks of 1,000 base units keep every
// supported tick exact. Funds are reserved at full notional on either side.
export function amount(s:Session,settings:Settings,raw:number){
  return raw*(settings.quantity/(s.scale/100));
}
export function profit(s:Session,settings:Settings,side:Signal['side'],entry:number,mark:number){
  return amount(s,settings,side==='BUY'?mark-entry:entry-mark);
}

export type Trade={at:number;side:Signal['side'];entry:number;exit:number;end:number;cost:number;reserve:number;
  reason?:ExitReason;exitMark?:number;
  invested:number;gross:number;net:number;balance:number};
export function book(s:Session,horizon:number,settings:Settings){
  const trades:Trade[]=[];
  const skipped=new Map<number,string>();
  let balance=settings.capital,gains=0,losses=0,peak=0;
  for(const e of s.signals){
    if(e.skip||e.opening==null||e.closing==null){
      skipped.set(e.at,e.skip??'Unavailable prices');
      continue;
    }
    const invested=amount(s,settings,e.opening);
    const cost=settings.cost??Object.values(e.charges??{}).reduce((n,v)=>n+v,0);
    const reserve=settings.cost??e.reserve??0;
    if(invested+reserve>balance){
      skipped.set(e.at,'Insufficient capital for the requested quantity and cost');
      continue;
    }
    const gross=profit(s,settings,e.side,e.opening,e.closing);
    const net=gross-cost;
    balance+=net;
    gains+=Math.max(0,gross);
    losses+=Math.min(0,gross);
    peak=Math.max(peak,invested);
    trades.push({at:e.at,side:e.side,entry:e.opening,exit:e.closing,end:e.at+(e.held??s.horizon??horizon)*minute,
      reason:e.exit_reason,exitMark:e.exit_mark,
      invested,gross,net,balance,cost,reserve});
  }
  return {trades,skipped,peak,gains,losses,costs:trades.reduce((total,t)=>total+t.cost,0),net:balance-settings.capital,balance};
}
export type Book=ReturnType<typeof book>;
export function lossReason(s:Session,bars:Bar[],trade:Trade){
  if(trade.net>=0)return trade.net?'Net gain':'Break-even';
  if(trade.gross>=0)return trade.gross?'Charges exceeded gain':'Flat price plus charges';
  const side=trade.side==='BUY'?1:-1,event=s.signals.find(e=>e.at===trade.at);
  const edge=event?.confirmation?.prior_edge??event?.pair?.edge;
  const held=bars.filter(b=>b[0]>=trade.at&&b[0]<trade.end);
  if(!held.some(b=>side*(b[side===1?2:3]-trade.entry)>0))return 'No favourable move';
  if(edge!=null&&side*(trade.entry-edge)>0&&side*(trade.exit-edge)<=0)return 'Breakout reversed';
  return held.some(b=>side*(b[4]-trade.entry)*trade.invested>trade.cost*trade.entry)?
    'Profitable close reversed':'No minute close covered costs';
}
export type Frame={at:number;bar:number;phase:'Scan'|'Signal'|'Size'|'Entry'|'Hold'|'Exit'|'Skip'|'Gap';
  text:string;closed:number;open?:number;signal?:number;unrealized:number};
export function reason(s:Session,bars:Bar[],i:number,side:Signal['side']){
  const fmt=(p:number)=>price(p,s);
  if(s.venue==='FX'){
    const first=bars[i-2],last=bars[i];
    return side==='BUY'?'Bullish gap · low '+fmt(last[3])+' above first high '+fmt(first[2]):
      'Bearish gap · high '+fmt(last[2])+' below first low '+fmt(first[3]);
  }
  const avg=(size:number)=>(bars.slice(i-size,i).reduce((sum,b)=>sum+b[4],0)/size/s.scale).toFixed(4);
  return 'Prior SMA 5 '+avg(5)+' > SMA 6 '+avg(6)+' · close '+fmt(bars[i][4])+' > '+fmt(bars[i-1][4]);
}

// Build separate close/decision/open frames even when they share a timestamp.
// Each frame references only the closed prefix plus, at entry, the next open.
export function timeline(s:Session,bars:Bar[],ledger:Book,settings:Settings,horizon:number){
  const skips=new Map(s.variant==='model'?s.model?.decisions?.filter(d=>d.action==='SKIP').map(d=>[d.at,d]):[]);
  const frames:Frame[]=[],signals=new Map(s.signals.map(e=>[e.at,e]));
  const fx=s.venue==='FX',money=(n:number)=>cash(n,fx),fmt=(p:number)=>price(p,s);
  const qty=settings.quantity.toLocaleString('en-US')+(fx?' units':settings.quantity===1?' share':' shares');
  const pause=s.pausedAt;
  let closed=0,open:number|undefined,unrealized=0,segment=0,readyAt=0;
  for(let i=0;i<bars.length;i++){
    const at=bars[i][0]+minute,mark=bars[i][4];
    const push=(phase:Frame['phase'],text:string,signal?:number)=>{
      frames.push({at,bar:i,phase,text,closed,open,unrealized,signal});
    };
    if(i&&bars[i-1][0]+minute!==bars[i][0]){
      if(open!=null)return [];
      segment=i;
      push('Gap','Missing minutes · rebuilding the indicator window');
    }
    const before=frames.length;
    if(open!=null){
      const t=ledger.trades[open];
      unrealized=profit(s,settings,t.side,t.entry,mark);
      if(at===t.end){
        const early=t.reason&&t.reason!=='time';
        if(early?(t.exitMark!==mark||bars[i+1]?.[0]!==at||bars[i+1][1]!==t.exit):mark!==t.exit)return [];
        const why=early?exitLabels[t.reason!]+' after '+(at-t.at)/minute+'m · close '+fmt(mark)+' · next open':horizon+'m time exit';
        if(s.cooldown)readyAt=at+s.cooldown*minute;
        closed++;
        open=undefined;
        unrealized=0;
        push('Exit',(t.side==='BUY'?'Sell ':'Cover ')+qty+' at '+fmt(t.exit)+' · '+why+' · gross '+
          money(t.gross)+' · cost '+money(t.cost)+' · net '+money(t.net)+' · balance '+money(t.balance)+
          (at===pause?' · Two net losses in a row. Entries paused for this listing.':s.cooldown?' · '+s.cooldown+'m cooldown':''));
      }else push('Hold',fmt(mark)+' · open P&L '+money(unrealized)+' · '+(horizon-(at-t.at)/minute)+(s.variant==='managed'||s.variant==='targeted'||s.variant==='adaptive'||s.variant==='model'?'m to time limit':'m to exit'));
    }
    const declined=skips.get(at);
    if(declined)push('Skip',declined.model+' declined '+declined.side+' · '+declined.reason,at);
    const e=signals.get(at);
    if(e){
      if(isPair(s.variant)?!e.pair:i-segment<(fx?2:6))return [];
      if(s.cooldown)readyAt=at+(horizon+s.cooldown)*minute;
      const c=e.confirmation;
      if((s.variant==='mtf'||s.variant==='selective'||s.variant==='refined')&&(!c||c.m5_end>at||c.m15_end>at))return [];
      const clock=(t:number)=>new Date(t+(fx?0:19800000)).toISOString().slice(11,16);
      const context=c?' · M5 at '+clock(c.m5_end)+' '+fmt(c.m5_open)+' → '+fmt(c.m5_close)+
        ' · M15 at '+clock(c.m15_end)+' closed '+fmt(c.m15_close)+
        (e.side==='BUY'?' above prior high ':' below prior low ')+fmt(c.prior_edge):'';
      const screen=e.estimate==null?'':' · Strong close'+(fx?' after retest':'')+
        (s.variant==='refined'&&fx?' · M5 body ≥ 50% · within one median M5 range of breakout':'')+
        (s.variant==='refined'&&!fx?' · smaller M15 range ':' · median M5 range ')+money(e.typical!)+' vs estimated cost '+money(e.estimate);
      const p=e.pair;
      const detail=p?.vwap!=null?(p.range15!=null?' · 15m range '+fmt(p.range15):' · 15m low '+fmt(p.pullback_low!))+' · session VWAP estimate '+fmt(p.vwap)+(p.impulse==null?'':' · 5m move '+fmt(p.impulse)+' · median range '+fmt(p.typical_range!)):
        p?.typical_range!=null?' · London and New York overlap · 5m move '+fmt(p.impulse!)+' · median range '+fmt(p.typical_range):'';
      const participation=p?.sector?' · Beat '+p.sector+' by '+p.excess_bps!.toFixed(2)+' bps over 15m · Relative volume '+
        p.rvol!.toFixed(2)+'× · Median turnover '+money(p.turnover!)+'/min · Order share '+p.participation!.toPrecision(2)+'%':'';
      const decision=p&&isPair(s.variant)?pairLabels[p.source??s.variant]+' · bias '+fmt(p.bias_open)+' → '+fmt(p.bias_close)+
        (p.support?' · '+p.support.length+' agree ('+p.support.join(', ')+')':'')+
        (p.sources&&p.sources.length>1?' · '+p.sources.length+' signals merged into one entry':'')+detail+
        ' · close '+fmt(p.close)+(e.side==='BUY'?' above prior high ':' below prior low ')+fmt(p.edge)+
        participation+(p.clearance==null?' · higher range '+money(p.room):' · breakout clearance '+money(p.clearance))+' vs estimated cost '+money(p.estimate):
        (c?'M1 ':'')+reason(s,bars,i,e.side)+context+screen;
      const reward=p?.expected_net!=null?' · Estimated net reward '+money(p.expected_net)+' · Minimum '+money(p.minimum_net!):'';
      const review=p?.decision?.review;
      const protection=review?.declined_at!=null?' · Recent decline at '+clock(review.declined_at)+' · Range capped at '+money(review.protective_target!):'';
      const verdict=p?.decision?' · '+p.decision.model+' chose '+p.decision.action+' · '+p.decision.reason:'';
      const target=p?.gross_target==null?'':' · Gross profit target '+money(p.gross_target);
      push('Signal',e.side+' · '+decision+reward+target+protection+verdict,e.at);
      const skip=ledger.skipped.get(at);
      if(skip)push('Skip',skip==='Overlap'?'Overlapping signal · one position per listing':skip,e.at);
      else{
        const t=ledger.trades[closed],next=bars[i+1];
        if(open!=null||!t||t.at!==at||next?.[0]!==at||next[1]!==t.entry)return [];
        push('Size',qty+' · '+money(closed?ledger.trades[closed-1].balance:settings.capital)+' available · check next open',e.at);
        open=closed;
        push('Entry',(e.side==='BUY'?'Buy ':'Sell short ')+qty+' at '+fmt(t.entry)+' · '+money(t.invested)+
          ' invested · '+(s.variant==='managed'||s.variant==='targeted'||s.variant==='adaptive'||s.variant==='model'?'hold up to ':'close after ')+horizon+' minutes',e.at);
      }
    }
    if(before===frames.length)push('Scan','Close '+fmt(mark)+(pause&&at>=pause?' · paused after two losses':at<readyAt?
      ' · cooldown · '+(readyAt-at)/minute+'m until the next eligible signal':
      ' · watching for '+(isPair(s.variant)?pairLabels[s.variant]+' breakout':fx?'a fair value gap':'a rising cash trend')));
  }
  return closed===ledger.trades.length&&frames.filter(f=>f.phase==='Signal').length===s.signals.length?frames:[];
}
