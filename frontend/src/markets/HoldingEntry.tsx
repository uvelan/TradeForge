import {useState,type FormEvent} from 'react';

const labels:Record<string,string>={SIGNAL:'Plan a trade',SESSION:'Record a session',CANCEL:'Cancel a plan',
  ADVANCE:'Advance settlement',ACTION:'Corporate action',COMPANY:'Apply dated evidence',CONVERT:'Convert cash'};
const kinds=['DIVIDEND','SPLIT','BONUS','RIGHTS','MERGER','SYMBOL_CHANGE','DELISTED'];
const words=(v:string)=>v.toLowerCase().replaceAll('_',' ');
const scaled=(v:string,digits:number)=>{
  const [whole,part='']=v.replace(/^-/,'').split('.');
  if(!/^-?\d+(\.\d+)?$/.test(v)||part.length>digits)throw Error();
  const n=Number(whole+part.padEnd(digits,'0'));
  if(!Number.isSafeInteger(n))throw Error();
  return v.startsWith('-')?-n:n;
};

export function HoldingEntry({empty,day,save,busy}:{empty:boolean;day:string|null;busy:boolean;save:(event:object)=>void}){
  const [kind,select]=useState(empty?'OPEN':'SIGNAL');
  const [venue,market]=useState('NSE');
  const [side,direction]=useState('BUY');
  const [horizon,change]=useState('INVEST');
  const [action,choose]=useState('DIVIDEND');
  const [err,fail]=useState(false);
  const [ok,confirm]=useState(false);
  const usesVenue=['SESSION','SIGNAL','CANCEL','COMPANY','ACTION'].includes(kind);
  const isCash=kind==='COMPANY'||kind==='ACTION';
  const fx=venue==='FX'&&!isCash;
  const term=fx?'SWING':horizon;
  const currency=fx?'USD':'INR';
  const fields=(name:string,label:string,mode:'amount'|'integer'|'day'|'text'|'price',optional=false,initial?:string)=>
    <label>{label}<input name={name} type={mode==='day'?'date':'text'} autoComplete="off"
      inputMode={mode==='integer'?'numeric':mode==='price'||mode==='amount'?'decimal':undefined}
      required={!optional} defaultValue={initial} data-digits={mode==='price'?(fx?5:2):mode==='amount'?2:mode==='integer'?0:undefined}
      maxLength={mode==='text'?64:18}/></label>;
  function submit(e:FormEvent<HTMLFormElement>){
    e.preventDefault();
    if(!ok||busy)return;
    const event:Record<string,unknown>={kind,key:crypto.randomUUID()};
    try{
      const form=e.currentTarget;
      for(const [name,value] of new FormData(form)){
        if(name==='consent')continue;
        const item=form.elements.namedItem(name) as HTMLInputElement;
        const raw=String(value).trim();
        if(raw==='')continue;
        event[name]=item.type==='checkbox'?true:item.dataset.digits!==undefined?scaled(raw,Number(item.dataset.digits)):raw;
      }
      if(usesVenue){
        event.venue=isCash&&venue==='FX'?'NSE':venue;
        event.symbol=String(event.symbol).toUpperCase();
      }
      if(kind==='SIGNAL'||kind==='CANCEL')event.horizon=term;
      if(kind==='SIGNAL')event.side=side;
      if(kind==='ACTION')event.action=action;
      fail(false);confirm(false);save(event);
    }catch{fail(true);}
  }
  return <form onSubmit={submit} onChange={e=>{if(e.target.name!=='consent')confirm(false);}}>
    <fieldset disabled={busy}>
      <legend>{empty?'Start with simulated cash':'Add a portfolio event'}</legend>
      <div className="ph-fields">
        {!empty&&<label>Instruction<select value={kind} onChange={e=>select(e.target.value)}>
          {Object.entries(labels).map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>}
        {fields('day','Simulation day','day',false,day??undefined)}
        {usesVenue&&<>
          <label>Market<select value={isCash&&venue==='FX'?'NSE':venue} onChange={e=>market(e.target.value)}>
            <option>NSE</option><option>BSE</option>{!isCash&&<option>FX</option>}</select></label>
          {fields('symbol','Symbol','text')}
        </>}
        {kind==='OPEN'&&<>{fields('inr','Opening INR','amount',false,'100000')}{fields('usd','Opening USD','amount',false,'10000')}</>}
        {(kind==='SIGNAL'||kind==='CANCEL')&&<label>Holding period<select value={term} disabled={fx} onChange={e=>change(e.target.value)}>
          {!fx&&<option value="INVEST">Investment</option>}<option value="SWING">Swing</option></select></label>}
        {kind==='SIGNAL'&&<>
          {!fx&&fields('isin','Listing ISIN','text')}
          <label>Side<select value={side} onChange={e=>direction(e.target.value)}><option>BUY</option><option>SELL</option></select></label>
          <label>Decision period<select name="period"><option value="D1">Daily</option><option value="W1">Weekly</option></select></label>
          {fields('quantity',fx?'Units · steps of 1,000':'Shares','integer')}
          {fields('limit',(side==='BUY'?'Maximum price':'Minimum price')+' · '+currency,'price')}
          {fields('fee','Fee · '+currency,'amount',false,'0')}
          {side==='BUY'&&(term==='INVEST'?fields('review_date','Review date','day'):<>
            {fields('stop','Protective stop','price')}{fields('trail','Trailing distance · optional','price',true)}
            {fields('max_sessions','Maximum sessions','integer')}
            {fx&&fields('financing_per_day','USD carry per day per 1,000 units · signed','amount')}
          </>)}
        </>}
        {kind==='SESSION'&&<>
          {['open','high','low','close'].map(name=><div key={name}>{fields(name,'Raw '+name+(fx?' bid':''),'price')}</div>)}
          {fx&&fields('ask','Opening ask','price')}
          {fields('exit_fee','Exit fee · '+currency,'amount',false,'0')}
          {fields('adjusted_close','Adjusted close · research only','price',true)}
          <label className="ph-check"><input type="checkbox" name="event_risk"/>Event risk</label>
        </>}
        {kind==='COMPANY'&&<>{fields('issuer_id','Issuer ID','text')}{fields('receipt','Company evidence receipt','text')}</>}
        {kind==='CONVERT'&&<>
          <label>From<select name="source"><option>INR</option><option>USD</option></select></label>
          {fields('amount','Source amount','amount')}{fields('fee','Conversion fee','amount',false,'0')}
          {fields('rate_num','INR per USD · numerator','integer')}{fields('rate_den','Denominator','integer')}
        </>}
        {kind==='ACTION'&&<>
          <label>Event<select value={action} onChange={e=>choose(e.target.value)}>
            {kinds.map(k=><option key={k} value={k}>{words(k)}</option>)}</select></label>
          {fields('action_id','Action ID','text')}{fields('ex_date','Ex-date','day')}
          {fields('record_date','Record date · optional','day',true)}
          {action==='DIVIDEND'&&<>{fields('payment_date','Payment date','day')}{fields('cash_paise','INR per share','amount')}</>}
          {['SPLIT','BONUS','RIGHTS','MERGER'].includes(action)&&<>
            {fields('old_units','Old shares','integer')}{fields('new_units',['SPLIT','MERGER'].includes(action)?'Resulting shares':'Additional shares','integer')}
          </>}
          {action==='MERGER'&&fields('target_isin','Target ISIN','text')}
          {action==='RIGHTS'&&fields('price_paise','Rights price · INR','price')}
          {action==='SYMBOL_CHANGE'&&fields('new_symbol','New symbol','text')}
          {fields('replaces','Superseded action reference · optional','text',true)}
        </>}
      </div>
      <p>Use simulated dates and raw prices. Enter money to two decimal places and FX prices to five. New instructions append to this local history.</p>
      {kind==='SIGNAL'&&<p>This plan waits for a later eligible opening. Record its session before entering the next decision.</p>}
      {err&&<p role="alert">Check numeric precision. Use a decimal point without grouping separators.</p>}
      <label className="ph-check"><input type="checkbox" name="consent" checked={ok}
        onChange={e=>confirm(e.target.checked)}/>Record this event in my simulated portfolio</label>
      <button type="submit" disabled={!ok}>{empty?'Create paper portfolio':'Record paper event'}</button>
    </fieldset>
  </form>;
}
