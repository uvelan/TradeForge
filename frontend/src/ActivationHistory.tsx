import {useEffect,useRef,useState} from 'react';
import {ChevronLeft,ChevronRight,RotateCw} from 'lucide-react';
import {api} from './api';
import './activationHistory.css';

const root='/markets/activation';
const labels={STAGED:'Staged',ACTIVATED:'Activated',RETAINED:'Retained',ROLLED_BACK:'Rolled back',SUSPENDED:'Suspended'};
const health={OFF:'Worker off',WAITING:'Waiting for a review',RECORDED:'Review recorded',CHECK_EVIDENCE:'Check evidence'};
type Action=keyof typeof labels;
type Change={id:string;at_ms:number;action:Action;reason:string;symbol:string;identity:string;venue:'FX'|'NSE'|'BSE';
  session:string;report:string;from_rule:string;to_rule:string};
type Snapshot={mode:'PAPER';order_authority:false;configured:boolean;running:boolean;enabled:boolean;revision:string;
  health:keyof typeof health;items:Change[];current:Change[];next:string|null};
type Command={action:'ENABLE'|'DISABLE'}|{action:'ROLLBACK';identity:string};
const hash=(v:string)=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v);
const stamp=(ms:number)=>new Date(ms).toLocaleString('en-GB',{timeZone:'Asia/Kolkata'})+' IST';
const words=(s:string)=>s.toLowerCase().replaceAll('_',' ');
const baseline=(e:Change)=>e.venue==='FX'?'FX_GAP_V1':'CASH_TREND_V1';

function validEvent(e:Change){
  const rules=[baseline(e),baseline(e)+'_MOVE'];
  return [e.id,e.identity,e.report].every(hash)&&typeof e.action==='string'&&Object.hasOwn(labels,e.action)&&
    [e.from_rule,e.to_rule].every(s=>rules.includes(s))&&typeof e.reason==='string'&&/^[A-Z][A-Z0-9_]{0,63}$/.test(e.reason)&&
    (e.action==='STAGED'||e.action==='ACTIVATED'?e.from_rule===rules[0]&&e.to_rule===rules[1]:
      e.action==='RETAINED'?e.from_rule===e.to_rule:e.to_rule===rules[0])&&
    Number.isSafeInteger(e.at_ms)&&e.at_ms>=0&&e.at_ms<8640000000000000&&['FX','NSE','BSE'].includes(e.venue)&&
    typeof e.symbol==='string'&&/^[A-Z0-9][A-Z0-9&.-]{0,19}$/.test(e.symbol)&&
    typeof e.session==='string'&&e.session.startsWith(e.venue+':')&&/^(FX|NSE|BSE):\d{4}-\d\d-\d\d$/.test(e.session);
}
function verify(s:Snapshot){
  if(s.mode!=='PAPER'||s.order_authority!==false||typeof s.configured!=='boolean'||typeof s.enabled!=='boolean'||
    typeof s.running!=='boolean'||s.running&&!s.configured||
    !hash(s.revision)||!(s.next===null||hash(s.next))||typeof s.health!=='string'||!Object.hasOwn(health,s.health)||
    !Array.isArray(s.items)||s.items.length>100||!s.items.every(validEvent)||
    new Set(s.items.map(e=>e.id)).size!==s.items.length||!Array.isArray(s.current)||s.current.length>4||
    !s.current.every(e=>validEvent(e)&&['STAGED','ACTIVATED'].includes(e.action)&&e.to_rule===baseline(e)+'_MOVE')||
    new Set(s.current.map(e=>e.identity)).size!==s.current.length||s.enabled&&!s.configured||!s.enabled&&s.current.length)
    throw Error();
  return s;
}

function MoveExample(){
  const [ticks,change]=useState(2);
  const prices=[0,1,1,1,1,1,ticks];
  const y=(n:number)=>106-n*29;
  const points=prices.map((n,i)=>(15+46*i)+','+y(n)).join(' ');
  return <>
    <p>The original trend test passes in both examples. The added check measures the absolute move from the
      first to the seventh one-minute bid close.</p>
    <svg viewBox="0 0 380 126" role="img" aria-label={`Seven closes. From ₹100.00 to ₹100.${ticks===2?'10':'15'}. Threshold ₹100.15.`}>
      <path d="M15 19H306" stroke="#f5bb78" strokeDasharray="4 5"/>
      <path d="M15 106H306" stroke="#547384"/>
      <text x="314" y="23" fill="#f5bb78">₹100.15</text>
      <text x="314" y="110" fill="#b2cad4">₹100.00</text>
      <polyline points={points} fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinejoin="round"/>
      {prices.map((n,i)=><circle key={i} cx={15+i*46} cy={y(n)} r={i===6?5:3} fill="currentColor"/>)}
    </svg>
    <div className="ah-row" role="group" aria-label="Example movement">
      {[2,3].map(n=><button key={n} type="button" aria-pressed={ticks===n} onClick={()=>change(n)}>{n} ticks</button>)}
      <small>One tick is ₹0.05 here</small>
    </div>
    <p role="status">{ticks===2?'₹0.10 is two ticks. The filter skips this signal.':
      '₹0.15 meets the three-tick minimum. Quote and risk checks still apply.'}</p>
  </>;
}

function Lesson(){
  const [passed,outcome]=useState(true);
  const [step,select]=useState(1);
  const [rollback,choose]=useState(false);
  const states=passed?['Staged','Activated',rollback?'Rolled back':'Suspended']:['Retained','Unchanged','Awaiting evidence'];
  return <>
    <p>In this synthetic NSE example, the operator has allowed automatic changes. Explore what happens
      to a cash trend rule when the evidence changes.</p>
    <div className="ah-row" role="group" aria-label="Example review">
      <button type="button" aria-pressed={passed} onClick={()=>{outcome(true);select(0);}}>Passed review</button>
      <button type="button" aria-pressed={!passed} onClick={()=>{outcome(false);select(0);}}>Insufficient evidence</button>
    </div>
    <div className="ah-lesson">
      <ol aria-label="Rule timeline">
        {['At review','Next eligible session','Later safeguards'].map((label,i)=>
          <li key={label}><button type="button" aria-pressed={step===i} onClick={()=>select(i)}>
            <span>{label}</span><strong>{states[i]}</strong></button></li>)}
      </ol>
      <div className="ah-reading" aria-live="polite">
        <small>Synthetic example · NSE</small>
        {!passed?<>
          <h4>{['Keep the original rule','No change at the open','Wait for a fresh review'][step]}</h4>
          <p>{['An unresolved outcome blocks the change. A missing quote cannot stand in for a zero return.',
            'The original cash trend rule still applies. Starting a new session cannot turn incomplete evidence into a pass.',
            'The operator can inspect the retained decision and the evidence behind it. A later review needs its own eligible observations.'][step]}</p>
        </>:step===0?<>
          <h4>Stage the movement filter</h4>
          <p>The walk-forward checks passed. The current session keeps the original rule.
            The proposed filter waits until the next eligible session.</p>
          <p>It adds one condition to new entries and leaves open positions under their existing management rules.</p>
        </>:step===1?<>
          <h4>Test the new entry condition</h4>
          <MoveExample/>
        </>:<>
          <h4>Return to the original rule</h4>
          <div className="ah-row" role="group" aria-label="Example safeguard">
            <button type="button" aria-pressed={!rollback} onClick={()=>choose(false)}>Drift detected</button>
            <button type="button" aria-pressed={rollback} onClick={()=>choose(true)}>Manual rollback</button>
          </div>
          <p>{rollback?'The operator rolls back this symbol in one action. Automatic review stays enabled for future studies.':
            'New evidence shows that the improvement has faded. The worker suspends the filter for future entries.'}</p>
          <p>Three consecutive closed losses or a net loss across the last ten completed trades under this
            filter also suspend it for the symbol. Existing positions keep their exits and limits.</p>
        </>}
      </div>
    </div>
    <p>Only the configured paper panel can enable automatic changes. This lesson never saves a rule or sends an order.</p>
  </>;
}

function Timeline({items}:{items:Change[]}){
  return <ol className="ah-events">{items.map(e=><li key={e.id}>
    <details>
      <summary><strong>{e.venue} · {e.symbol}</strong> <span>{labels[e.action]}</span>
        <small>{stamp(e.at_ms)}</small></summary>
      <p>Session {e.session}. Recorded reason · {words(e.reason)}</p>
      <p>From {e.from_rule} to {e.to_rule}</p>
      <small>Review or retention receipt</small><code>{e.report}</code>
      <small>Change receipt</small><code>{e.id}</code>
    </details>
  </li>)}</ol>;
}

function HistoryPage({pages,move}:{pages:string[];move:(v:string[])=>void}){
  const [data,show]=useState<Snapshot>();
  const [error,fail]=useState(false);
  useEffect(()=>{
    const abort=new AbortController();
    async function load(){
      try{
        const end=pages.at(-1);
        const s=verify(await api.get<Snapshot>(root+(end?'?before='+end:''),{signal:abort.signal}));
        if(s.next&&pages.includes(s.next))throw Error();
        if(!abort.signal.aborted)show(s);
      }catch{if(!abort.signal.aborted)fail(true);}
    }
    void load();
    return ()=>abort.abort();
  },[pages]);
  if(error)return <p role="alert">Could not verify rule history. Refresh and check the local service.</p>;
  if(!data)return <p role="status">Reading paper rule changes…</p>;
  return <>
    <p>Automatic rule changes {data.enabled?'enabled':'disabled'}. {health[data.health]}.</p>
    {data.items.length?<Timeline items={data.items}/>:<p>No recorded changes on this page.</p>}
    <div className="ah-row">
      {!!pages.length&&<button type="button" onClick={()=>move(pages.slice(0,-1))}><ChevronLeft size={14}/>Newer changes</button>}
      {data.next&&<button type="button" onClick={()=>move([...pages,data.next!])}>Older changes<ChevronRight size={14}/></button>}
    </div>
  </>;
}

export function ActivationHistory(){
  const [history,browse]=useState(false);
  const [pages,move]=useState<string[]>([]);
  const [refresh,bump]=useState(0);
  return <section className="ah" aria-label="Rule changes">
    <h3>Rule changes</h3>
    <div className="ml-tags">
      <button type="button" aria-pressed={!history} onClick={()=>browse(false)}>Worked example</button>
      <button type="button" aria-pressed={history} onClick={()=>browse(true)}>Paper history</button>
      {history&&<button type="button" onClick={()=>bump(v=>v+1)}><RotateCw size={14}/>Refresh history</button>}
    </div>
    {history?<HistoryPage key={JSON.stringify([pages,refresh])} pages={pages} move={move}/>:<Lesson/>}
  </section>;
}

function Commands({data,busy,send}:{data:Snapshot;busy:boolean;send:(c:Command)=>void}){
  const [consent,agree]=useState(false);
  const ready=data.running&&['WAITING','RECORDED'].includes(data.health);
  return <>
    <div className="ah-row"><strong>Automatic changes {data.enabled?'enabled':'disabled'}</strong>
      <span>{health[data.health]}</span></div>
    {!data.configured&&<p>Configure paper trading first.</p>}
    {!data.running&&data.configured&&!data.enabled&&<p>Start or resume paper trading before enabling changes.</p>}
    {!ready&&data.running&&<p className="pc-reason">Check the local review worker before relying on updates.</p>}
    {data.enabled?<>
      {data.current.length?<ul>{data.current.map(e=><li key={e.identity}>
        <div><strong>{e.venue} · {e.symbol}</strong><span>{e.action==='STAGED'?'Staged for a later session':'Active for new entries'}</span>
          <small>{e.to_rule} · {e.session}</small></div>
        <button type="button" disabled={busy} onClick={()=>send({action:'ROLLBACK',identity:e.identity})}>
          {e.action==='STAGED'?'Cancel staged change for':'Roll back'} {e.venue} {e.symbol}
        </button>
      </li>)}</ul>:<p>No staged or active filters.</p>}
      <p>Rolling back one symbol leaves automatic changes enabled for future reviews.
        Disabling cancels all staged changes and restores the original rules for new entries.</p>
      <button type="button" disabled={busy} onClick={()=>send({action:'DISABLE'})}>Disable automatic changes</button>
    </>:<>
      <label className="mx-check pc-consent"><input type="checkbox" disabled={!ready||busy} checked={consent}
        onChange={e=>agree(e.target.checked)}/>Allow future paper entries to use the movement filter automatically,
        including after a restart.</label>
      <button type="button" disabled={!ready||!consent||busy} onClick={()=>send({action:'ENABLE'})}>
        Enable automatic changes
      </button>
    </>}
  </>;
}

export function ActivationControls(){
  const [data,show]=useState<Snapshot>();
  const [busy,lock]=useState(false);
  const [error,fail]=useState('');
  const [notice,notify]=useState('');
  const [reload,bump]=useState(0);
  const epoch=useRef(0);
  const writing=useRef(false);
  const updated=useRef(false);
  useEffect(()=>{
    if(busy||error)return;
    const id=++epoch.current;
    let timer:number;
    async function read(){
      try{
        const s=verify(await api.get<Snapshot>(root,{signal:AbortSignal.timeout(10000)}));
        if(epoch.current!==id)return;
        show(s);
        notify('');
        timer=window.setTimeout(read,5000);
      }catch{
        if(epoch.current===id){
          show(undefined);notify('');fail('Rule status unavailable. Refresh to check the current settings.');
        }
      }
    }
    if(updated.current){
      updated.current=false;
      timer=window.setTimeout(read,5000);
    }else void read();
    return ()=>{window.clearTimeout(timer);if(epoch.current===id)epoch.current++;};
  },[reload,busy,error]);

  async function send(command:Command){
    if(!data||busy||writing.current)return;
    writing.current=true;
    const id=++epoch.current;
    lock(true);notify('');
    try{
      const s=verify(await api.post<Snapshot>(root,{...command,revision:data.revision},{signal:AbortSignal.timeout(15000)}));
      if(s.revision===data.revision||s.enabled!==(command.action!=='DISABLE')||
        (command.action==='ROLLBACK'&&s.current.some(e=>e.identity===command.identity)))throw Error();
      if(id===epoch.current){
        show(s);
        notify(command.action==='ROLLBACK'?'Original rule restored for this symbol.':'Paper rule settings updated.');
        updated.current=true;
      }
    }catch{
      if(id===epoch.current){
        show(undefined);fail('Change unconfirmed. Refresh rule status before taking another action.');
      }
    }finally{
      writing.current=false;
      if(id===epoch.current)lock(false);
    }
  }

  return <section className="ah-controls" aria-label="Automatic paper rule changes">
    <div className="ah-row">
      <h4>Automatic paper rule changes</h4>
      <button type="button" disabled={busy} onClick={()=>{
        epoch.current++;show(undefined);notify('');fail('');bump(v=>v+1);
      }}><RotateCw size={14}/>Refresh rule status</button>
    </div>
    <p>A passed review can add one filter per symbol in the next eligible session.
      It requires a move of at least 20 ticks for FX or 3 ticks for Indian cash.
      Open positions keep their original exits and risk limits.</p>
    <p>Before new entries, the worker checks each symbol separately. Three consecutive losses or a net loss
      on the last ten completed trades under its filter suspend the change. Rebinding paper symbols clears
      all selections and turns automatic changes off.</p>
    <p>Each book (FX in USD or cash in INR) allows one staged or active filter at a time.
      All four paper symbols can still run.</p>
    {error?<p role="alert">{error}</p>:data?<Commands
      key={JSON.stringify([data.revision,data.configured,data.running,data.enabled,data.health])} data={data} busy={busy} send={send}/>:
      <p role="status">Checking rule status…</p>}
    {(busy||notice)&&<p role="status">{busy?'Saving paper rule settings…':notice}</p>}
  </section>;
}
