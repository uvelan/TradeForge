import {useEffect,useState} from 'react';
import {ChevronRight} from 'lucide-react';
import {time,words} from './agentEvidence';
import './pairedPaper.css';

type Trade={symbol:string;side:'BUY'|'SELL';opened_ms:number;closed_ms:number|null;cents:number|null;mark_ms:number|null};
type Counts={passed:number;reserved:number;cancelled:number;no_retest:number;invalidated:number;stale:number};
type Row={arm:string;priced:boolean;pending:number;trades:Trade[];counts?:Counts|null};
type Book={status:string;updated_ms:number;started_ms:number;ready:number;setups:number;rows:Row[]};
export type Pair={diagnostic_only:true;order_authority:false;updated_ms:number;current:Book;trained:Book};

const clock=(ms:number)=>time(ms).slice(11);
export function heartbeatStamp(ms:number,now:number){
  const seconds=Math.floor((now-ms)/1000);
  const age=seconds<0?'clock ahead':seconds<60?seconds+'s old':
    seconds<3600?Math.floor(seconds/60)+'m old':Math.floor(seconds/3600)+'h old';
  return time(ms)+' UTC · '+age;
}
const names=['Rules','LightGBM','ML + Gemma','ML + both reviewers','Gemma','Bonsai','Directional debate',
  'Quant model','Consensus','Risk check','Trend / reversal','Weighted votes'];
function amount(v:number|null){
  return <span className={v===null?'pp-missing':v>0?'pp-positive':v<0?'pp-negative':''}>
    {v===null?'Unpriced':(v<0?'−':'')+'$'+(Math.abs(v)/100).toFixed(2)}
  </span>;
}
function summarize(row:Row,from:number,now:number,stale:boolean){
  const trades=row.trades.filter(t=>t.opened_ms>=from);
  const open=trades.filter(t=>t.closed_ms===null);
  const closed=trades.filter(t=>t.closed_ms!==null);
  const valid=(t:Trade)=>!stale&&t.mark_ms!=null&&t.mark_ms<=now&&now-t.mark_ms<=10000&&t.cents!=null;
  const realized=closed.reduce((n,t)=>n+t.cents!,0);
  // The full book can be unpriced solely because a carry-in has no mark.
  const excluded=row.trades.filter(t=>t.closed_ms===null&&t.opened_ms<from);
  const priced=row.priced||excluded.some(t=>t.cents===null||t.mark_ms===null);
  const floating=excluded.length&&!open.length?0:
    !priced||!open.every(valid)?null:open.reduce((n,t)=>n+t.cents!,0);
  return {
    figures:<span className="pp-values"><span>{open.length} / {closed.length}</span>
      {amount(floating)}{amount(realized)}<strong>{amount(floating===null?null:floating+realized)}</strong></span>,
    detail:<div>{trades.length===0&&<small>No trades in this window</small>}
      {trades.map((t,i)=><div className="pp-fill" key={i}>
        <b>{t.symbol} · {t.side}</b>
        {amount(t.closed_ms!==null||valid(t)?t.cents:null)}
        <small>{clock(t.opened_ms)} → {t.closed_ms===null?'Open':clock(t.closed_ms)} UTC</small>
      </div>)}
      {excluded.length>0&&<small>{excluded.length} earlier open position{excluded.length===1?'':'s'} excluded</small>}
      {row.pending>0&&<small>{row.pending} pending now</small>}
      {row.counts&&<small className="pp-checks">
        Full session · {row.arm!=='A'&&<>{row.counts.passed} filter passes · </>}
        {row.counts.reserved} reserved · {row.counts.cancelled} cancelled<br/>
        {row.counts.no_retest} expired without a retest · {row.counts.invalidated} invalidated · {row.counts.stale} stale quote blocks
      </small>}
    </div>
  };
}

export function PairedPaper({pair,offline}:{pair:Pair;offline:boolean}){
  const [shared,change]=useState(false);
  // A newly delivered book may be newer than the most recent interval tick.
  const [,tick]=useState(0);
  const now=Date.now();
  useEffect(()=>{
    const id=window.setInterval(()=>tick(n=>n+1),500);
    return ()=>window.clearInterval(id);
  },[]);
  const books=[pair.current,pair.trained];
  if(pair.diagnostic_only!==true||pair.order_authority!==false||
     books.some(b=>b?.rows?.map(r=>r.arm).join('')!=='ABCDEFGHIJKL'))return null;
  const from=shared?pair.trained.started_ms:0;
  const stale=(b:Book)=>offline||b.status==='STALE'||!b.updated_ms||b.updated_ms>now||now-b.updated_ms>10000;
  return <section className="ag-panel pp" aria-label="Current and trained paper agents">
    <div className="ag-line"><h2>Current vs trained · MT5 paper</h2>
      <div className="ag-tools" role="group" aria-label="Trade window">
        <button aria-pressed={!shared} onClick={()=>change(false)}>Full sessions</button>
        <button aria-pressed={shared} onClick={()=>change(true)}>Shared window</button>
      </div>
    </div>
    <div className="pp-grid pp-head">
      <div><b>12 agent pairs</b><small>USD · UTC</small></div>
      {books.map((b,i)=><div key={i}>
        <b>{i?'Trained':'Current'} · Started {clock(b.started_ms)} UTC</b>
        <small className={stale(b)?'pp-missing':''}>{offline?'Display offline':stale(b)?'Stale':words(b.status)} · {b.ready}/4 pairs · {b.setups} setups</small>
        <small>{b.updated_ms?'Updated '+heartbeatStamp(b.updated_ms,now):'No heartbeat'}</small>
      </div>)}
    </div>
    <div className="pp-grid pp-caption"><span>Agent</span>
      {books.map((_,i)=><span key={i} className="pp-values"><span>Open / closed</span><span>Floating</span><span>Realized</span><span>Net P&amp;L</span></span>)}
    </div>
    {pair.current.rows.map((r,i)=>{
      const [a,b]=books.map(book=>summarize(book.rows[i],from,now,stale(book)));
      return <details key={r.arm}>
        <summary className="pp-grid">
          <span><ChevronRight size={14}/><b>{r.arm}</b><span>{names[i]}</span></span>
          {a.figures}{b.figures}
        </summary>
        <div className="pp-grid pp-trades"><span>{names[i]}</span>{a.detail}{b.detail}</div>
      </details>;
    })}
    <p>{shared?'Both sides include trades opened since '+clock(from)+' UTC. Earlier positions still affect available risk.':
      'Each side starts at its own launch time. Use Shared window to exclude earlier trades.'} Expand an agent for trade details. Independent simulations · no broker orders.</p>
  </section>;
}
