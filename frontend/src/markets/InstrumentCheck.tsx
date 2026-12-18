import {useState, type FormEvent} from 'react';
import {api, ApiError} from '../api';
import {root, scale, stamp, useAction, type Venue} from './model';
import './instrumentCheck.css';
import {RollingCapture} from './RollingCapture';
import {PaperControls} from './PaperControls';

const base=root+'/instruments';
type Scope={venue:Venue; symbol:string};
type Declaration=Scope & {
  provider:string; provider_symbol:string; isin?:string|null;
  tick_size:number; lot_size:number; quantity_step:number; settlement:string; order_types:string[];
  permitted_use:string; publication_delay_ms:number|null; fx_schedule?:string;
};
type Listing=Declaration & {
  identity:string; mapping_version:string; issuer_id:string|null; scale:number; currency:string;
  reasons:string[];
  calendar:{status:string; reference:string|null; segments:[number,number][]; session_id:string};
};
type Registry={id:string;version:number;day:string;listings_id:string|null;instruments:Listing[]};
type Result=Scope & {identity:string; status:string; reasons:string[]; age_ms:number|null};
type Check={registry_id:string;at_ms:number;order_authority:false;results:Result[];
  evidence:string;verified_observation:boolean};
const human=(s:string)=>s.toLowerCase().replaceAll('_',' ');
const guidance:Record<string,string>={
  UNKNOWN_CALENDAR:'Check dated venue hours or the declared weekly schedule.',
  UNKNOWN_LISTING:'Attach a dated listing register that covers this exchange and ISIN.',
  UNVERIFIED_MAPPING:'Check the exact provider symbol against the listing register.',
  UNVERIFIED_SETTLEMENT_SEGMENT:'The selected settlement segment needs separate listing and session evidence.',
  USE_NOT_PERMITTED:'Check permitted usage with your provider before declaring paper access.',
  REGISTRY_REPLACED:'Reload the day to see the current mapping.',
  CALENDAR_CHANGED:'Review the changed hours and save a new version.',
  NO_QUOTE:'Enter both example prices to test a quote.',
  OUTSIDE_SESSION:'The current clock is outside the saved session.',
  TRANSPORT_UNAVAILABLE:'A continuous connection is required.',
  INVALID_CLOCK:'Check the quote time. Quotes must follow registration and precede evaluation.',
  STALE:'This example is over ten seconds old.',
  DELAYED:'Delayed quotes can only be used for research.',
  INVALID_BOOK:'The bid must be positive and no higher than the ask.',
  OFF_TICK:'Both prices must be multiples of the minimum price change.',
};
const name=(entry:Scope)=>entry.venue+' · '+entry.symbol;
const units=(text:string,factor:number)=>{
  const digits=Math.log10(factor);
  const [integer,fraction='']=text.split('.');
  if(!/^\d+(\.\d+)?$/.test(text)||fraction.length>digits)throw Error('Use positive prices with up to '+digits+' decimal places.');
  const n=Number(integer+fraction.padEnd(digits,'0'));
  if(!Number.isSafeInteger(n)||n<1)throw Error('Price is outside the supported range.');
  return n;
};

function declaration(row:Listing):Declaration {
  const {venue,symbol,provider,provider_symbol,tick_size,lot_size,quantity_step,
    settlement,order_types,permitted_use,publication_delay_ms}=row;
  return {venue,symbol,provider,provider_symbol,tick_size,lot_size,quantity_step,
    settlement,order_types,permitted_use,publication_delay_ms,
    ...(venue==='FX'?{fx_schedule:row.fx_schedule}:{isin:row.isin})};
}

function QuoteExercise({entry,registry}:{entry:Listing; registry:Registry}) {
  const {run,error,busy}=useAction();
  const [checked,show]=useState<Check>();
  const result=checked?.results.find(r=>r.identity===entry.identity);
  const submit=(event:FormEvent<HTMLFormElement>)=>{
    event.preventDefault();
    const form=new FormData(event.currentTarget);
    const value=(key:string)=>String(form.get(key)||'').trim();
    show(undefined);
    void run(async()=>{
      const at=Date.now();
      const quotes=value('bid')||value('ask')?[{
        identity:entry.identity,provider:entry.provider,provider_symbol:entry.provider_symbol,
        mapping_version:entry.mapping_version,transport:value('transport'),
        bid:units(value('bid'),entry.scale),ask:units(value('ask'),entry.scale),
        observed_ms:at-Number(value('age')), received_ms:at,
      }]:[];
      const response=await api.post<Check>(base+'/eligibility',{registry_id:registry.id,at_ms:at,quotes});
      const matches=response.results.filter(r=>r.identity===entry.identity);
      if(response.order_authority!==false||response.registry_id!==registry.id||response.at_ms!==at||
        response.evidence!=='HYPOTHETICAL'||response.verified_observation!==false||matches.length!==1||
        name(matches[0])!==name(entry)||!Array.isArray(matches[0].reasons)||
        (matches[0].status==='PAPER_CANDIDATE'&&(!quotes.length||matches[0].reasons.length)))
        throw Error('Could not verify the preview.');
      show(response);
    });
  };
  return <form onSubmit={submit} onChange={()=>show(undefined)}>
    <h4>Simulated quote · {name(entry)}</h4>
    <p>Use a made-up price or leave both prices empty to see what happens without a quote.
      The check uses the current clock. It never connects to a provider or places an order.</p>
    <fieldset className="ic-fields" disabled={busy}>
      <label>Example bid<input name="bid" inputMode="decimal" maxLength={24}/></label>
      <label>Example ask<input name="ask" inputMode="decimal" maxLength={24}/></label>
      <label>Quote age (ms)<input type="number" name="age" defaultValue="0" min="0" max="86400000" required/></label>
      <label>Connection<select name="transport"><option value="CONNECTED">Connected</option>
        <option value="GAP">Gap</option><option value="OFFLINE">Offline</option></select></label>
      <button type="submit">Check example</button>
    </fieldset>
    {error&&<p role="alert">{error}</p>}
    {checked&&result&&<div role="status" className="ic-result">
      <strong>{result.status==='PAPER_CANDIDATE'?'Simulated paper candidate':'Blocked'}</strong>
      <span>{stamp(entry.venue,checked.at_ms,true)} · {result.age_ms==null?'Age unknown':result.age_ms+' ms old'}</span>
      {result.reasons.length>0&&<p className="md-warn">{result.reasons.map(human).join(' · ')}</p>}
      {result.reasons.some(r=>guidance[r])&&<ul>{result.reasons.filter(r=>guidance[r]).map(r=>
        <li key={r}>{guidance[r]}</li>)}</ul>}
    </div>}
  </form>;
}

function EntryForm({scope,day,registry,saved,dirty}:{scope:Scope; day:string; registry:Registry|null;
  saved:(r:Registry)=>void;dirty:()=>void}) {
  const {venue,symbol}=scope;
  const currency=venue==='FX' ? symbol.slice(3) : 'INR';
  const multiplier=scale(venue,symbol);
  const cash=venue!=='FX';
  const current=registry?.instruments.find(item=>name(item)===name(scope));
  const others=registry?.instruments.filter(item=>item!==current)??[];
  const [provider,select]=useState(current?.provider??(cash?'UPSTOX':'MT5'));
  const [listings,register]=useState(registry?.listings_id??'');
  const {run,error,busy}=useAction();
  const [replace,choose]=useState('');
  const [confirmed,confirm]=useState(false);
  const changeRegister=!!registry?.instruments.some(x=>x.venue!=='FX')&&listings!== (registry?.listings_id??'');
  const submit=(event:FormEvent<HTMLFormElement>)=>{
    event.preventDefault();
    const form=new FormData(event.currentTarget);
    const value=(key:string)=>String(form.get(key)||'').trim();
    if(registry&&!confirmed)return;
    dirty();
    void run(async()=>{
      const isin=value('isin').toUpperCase();
      const alias=provider==='UPSTOX'?venue+'_EQ|'+isin:provider==='OANDA_PRACTICE'
        ?symbol.slice(0,3)+'_'+symbol.slice(3):value('alias');
      const entry:Declaration={venue,symbol,provider,provider_symbol:alias,
        tick_size:units(value('tick'),multiplier),lot_size:cash?1:Number(value('lot')),
        quantity_step:cash?1:Number(value('step')),settlement:value('settlement'),
        order_types:form.getAll('order').map(String),
        permitted_use:value('use'),publication_delay_ms:value('delay')===''?null:Number(value('delay')),
        ...(cash?{isin}:{fx_schedule:value('schedule')})};
      const remaining=others.filter(r=>r.identity!==replace).map(declaration);
      const response=await api.post<Registry>(base+'/register',{
        day, instruments:[...remaining,entry], listings_id:listings||null,
        ...(registry?{expected_id:registry.id}:{}), ...(changeRegister?{confirm_listings:true}:{}),
      });
      saved(response);
      confirm(false);
    });
  };
  return <form onSubmit={submit} onChange={event=>{
    if(event.target.getAttribute('name')!=='confirm'){confirm(false);dirty();}
  }}>
    <h4>{current?'Revise':'Add'} {name(scope)}</h4>
    <p>Use the provider’s instrument specification. Enter prices in {currency}. One scaled unit is {1/multiplier}.
      Leave unverified permissions and settlement unknown.</p>
    <fieldset disabled={busy}>
      <div className="ic-fields">
        {others.length===4&&<label>Replace instrument<select required value={replace} onChange={e=>choose(e.target.value)}>
          <option value="">Choose one</option>{others.map(x=><option key={x.identity} value={x.identity}>{name(x)}</option>)}
        </select></label>}
        <label>Quote provider<select value={provider} onChange={e=>select(e.target.value)}>
          {cash?<><option value="UPSTOX">Upstox</option><option value="KITE">Kite</option></>
            :<><option value="MT5">MT5</option><option value="OANDA_PRACTICE">OANDA practice</option></>}
        </select></label>
        {cash&&<label>Listing ISIN<input name="isin" required pattern="IN[A-Z0-9]{9}[0-9]" maxLength={12} defaultValue={current?.isin??''}/></label>}
        {(provider==='MT5'||provider==='KITE')&&<label key={provider}>{cash?'Kite instrument number':'Exact broker symbol'}
          <input name="alias" autoComplete="off" required maxLength={20} defaultValue={provider===current?.provider?current.provider_symbol:''}
            placeholder={cash?'Numeric instrument ID':symbol}/></label>}
        <label>Minimum price change<input inputMode="decimal" name="tick" required maxLength={24}
          defaultValue={current?String(current.tick_size/multiplier):''}/></label>
        {!cash&&<>
          <label>Units per lot<input name="lot" type="number" required min={1} defaultValue={current?.lot_size}/></label>
          <label>Quantity step<input name="step" type="number" required min={1} defaultValue={current?.quantity_step}/></label>
          <label>Weekly schedule<select name="schedule" defaultValue={current?.fx_schedule??'UNKNOWN'}>
            <option value="UNKNOWN">Unknown</option><option value="NEW_YORK_17">17:00 New York</option>
          </select></label>
        </>}
        <label>Settlement rule<select name="settlement" defaultValue={current?.settlement??'UNKNOWN'}>
          <option value="UNKNOWN">Unknown</option>{cash?<><option value="CASH_T1">Cash T+1</option>
            <option value="CASH_T0">Cash T+0 · blocked</option></>:<option value="FX_SPOT">FX spot</option>}
        </select></label>
        <label>Declared usage<select name="use" defaultValue={current?.permitted_use??'UNKNOWN'}>
          <option value="UNKNOWN">Unknown</option><option value="RESEARCH">Research only</option>
          <option value="PAPER">Paper simulation</option>
        </select></label>
        <label>Publication delay (ms)<input name="delay" type="number" min={0} placeholder="Unknown"
          defaultValue={current?.publication_delay_ms??''}/></label>
      </div>
      {cash&&<label>Listing register ID from Data and practice
        <input value={listings} onChange={e=>register(e.target.value.trim())} maxLength={64} pattern="[0-9a-f]{64}"
          placeholder="Optional · 64 hexadecimal characters"/></label>}
      <div className="md-inline">Supported order types
        {['MARKET','LIMIT','STOP'].map(type=><label className="mx-check" key={type}>
          <input type="checkbox" name="order" value={type} defaultChecked={current?.order_types.includes(type)}/>{human(type)}</label>)}
      </div>
      {registry&&<label className="mx-check"><input type="checkbox" name="confirm" required checked={confirmed}
        onChange={e=>confirm(e.target.checked)}/>Save a new version for {day}.
        {replace?' Replace '+name(others.find(x=>x.identity===replace)!)+' with '+name(scope)+'.':''}
        {changeRegister?' Recheck every cash listing against the changed register.':''}</label>}
      <button className="md-primary" disabled={!!registry&&!confirmed} type="submit">Save instrument version</button>
    </fieldset>
    {error&&<p role="alert">{error} Reload the day before retrying a changed version.</p>}
  </form>;
}

function RegistryDay({day,scope}:{day:string;scope:Scope}){
  const {run,error,busy}=useAction();
  const [registry,save]=useState<Registry|null>();
  const [editing,edit]=useState(false);
  const selected=registry?.instruments.find(row=>name(row)===name(scope));
  const read=()=>run(async()=>{
    save(undefined);edit(false);
    try{save(await api.get<Registry>(base+'?day='+encodeURIComponent(day)));}
    catch(err){if(err instanceof ApiError&&err.status===404)save(null);else throw err;}
  });
  return <>
    <button disabled={busy||!day} onClick={read}>{registry===undefined?'Load day':'Reload day'}</button>
    {error&&<p role="alert">{error}</p>}
    {registry===null&&<p role="status">No instruments saved for this date.</p>}
    {registry&&<div className="ic-registry">
      <div className="md-title"><strong>{registry.instruments.length} of 4 instruments</strong>
        <span>Declared by operator · {day}</span></div>
      {registry.instruments.map(row=><div key={row.identity} className="ic-pair">
        <b>{name(row)}</b><span>{row.provider} · {row.provider_symbol}</span>
        <span>{row.calendar.status==='OPEN'?'Session scheduled':row.calendar.status==='CLOSED'?'Closed':'Hours unknown'}</span>
        {row.reasons.length>0&&<span className="md-warn">{row.reasons.map(human).join(' · ')}</span>}
      </div>)}
      <details><summary>Version and session evidence</summary>
        <p>Registry ID <code>{registry.id}</code></p>
        {registry.listings_id&&<p>Listing register <code>{registry.listings_id}</code></p>}
        {registry.instruments.map(row=><div key={row.identity}>
          <h4>{name(row)} · {row.currency} · {row.venue==='FX'?'UTC':'IST'}</h4>
          <p>{row.calendar.reference??'No calendar evidence'} · Tick {row.tick_size/row.scale} · Lot {row.lot_size} · Step {row.quantity_step}</p>
          {row.calendar.segments.map(([a,b])=><p key={a}>{stamp(row.venue,a,true)} – {stamp(row.venue,b,true)}</p>)}
          <p>Identity <code>{row.identity}</code></p>
          <p>Mapping <code>{row.mapping_version}</code></p>
        </div>)}
      </details>
    </div>}
    <RollingCapture registry={editing?undefined:registry??undefined}/>
    <PaperControls/>
    {selected&&registry&&(editing?<p>Save or reload this day before checking another quote.</p>
      :<QuoteExercise key={'example-'+registry.id} entry={selected} registry={registry}/>)}
    {registry!==undefined&&<EntryForm key={registry?.id??'new'} day={day} registry={registry} scope={scope}
      dirty={()=>edit(true)} saved={receipt=>{save(receipt);edit(false);}}/>}
  </>;
}

export function InstrumentCheck(scope:Scope) {
  const cash=scope.venue!=='FX';
  const [day,edit]=useState(()=>new Date(Date.now()+(cash?19800000:0)).toISOString().slice(0,10));
  return <details className="instrument-check">
    <summary>Instrument and feed check · {name(scope)}</summary>
    <p>Pin up to four instrument definitions per date across FX, NSE and BSE. Choose a symbol on the watchlist to add it.
      This local registry has no order authority.</p>
    <label>Session date ({cash?'IST':'UTC'})<input type="date" value={day} onChange={e=>edit(e.target.value)}/></label>
    <RegistryDay key={day} day={day} scope={scope}/>
    <details data-lesson="instrument.mapping.v1"><summary>Why can a quote be blocked?</summary>
      <p>Simulated example · {cash?'A stock listed on NSE and BSE has the same ISIN but a different provider mapping on each exchange. A BSE quote cannot fill an NSE order.'
        :'A price from a different broker symbol needs a new mapping. A matching display name alone cannot establish its origin.'}</p>
      <p>With matching details and an open session, try a bid below the ask. Change the connection to Gap
        or make the quote 11,000 ms old. A break in continuity or a quote older than ten seconds blocks the example.
        Missing permissions, unverified hours and delayed data also prevent a paper candidate.</p>
    </details>
  </details>;
}
