export const queues = ['review-required','buy','add','hold','partial-sell','sell','research'] as const;
export type Queue = typeof queues[number];
export type Decision = 'accept'|'reject'|'defer';
type Scope = {venue:'NSE'|'BSE';subject:string;horizon:'ownership';cutoff_ms:number};
type Key = {case_id:string;portfolio:string;version:number;review_version:number};
type Snapshot = {id:string;profile:string;scope:Scope;expires_ms:number};
type Item = {id:string;title:string;citation:string;version:string;published_ms:number;scope:Scope};
export type Panel = {
  queue:Queue;issuer:string;vector:string;shares:number|null;review_quantity:number;
  urgent:boolean;allocation_paise:0;allocation_reason:string;
  case:Key & {snapshot:Snapshot;claims:Item[];decision:Queue;changed:string[];missing:string[]};
  factor:{issuer:string;quality:number|null;value:number|null;score:number|null;reason:string};
  thesis:{issuer:string;summary:string;contrary:string;indicators:string[];low_paise:number;high_paise:number;
    next_review_ms:number;invalidation:string;governance:string};
  history:{decision:Decision;recorded_ms:number}[];
};
export type Intent = Key & {scope:Scope;snapshot_id:string;vector:string;key:string;decision:Decision};
export type Receipt = Pick<Intent,'key'|'decision'|'review_version'>;
export type Client = {
  load(signal:AbortSignal):Promise<Panel[]>;
  review(intent:Intent,signal:AbortSignal):Promise<Receipt>;
  subscribe(clear:()=>void):()=>void;
  now():number;
};

export function bound(p:Panel,now:number) {
  const c=p.case,s=c.snapshot,a=s.scope;
  return queues.includes(p.queue) && c.decision===p.queue && p.allocation_paise===0 &&
    /^[a-f0-9]{64}$/.test(p.vector) && p.issuer===a.subject && p.thesis.issuer===p.issuer &&
    p.factor.issuer===p.issuer && a.horizon==='ownership' && ['NSE','BSE'].includes(a.venue) &&
    Number.isSafeInteger(now) && a.cutoff_ms<=now && now<s.expires_ms &&
    p.history.length===c.review_version && (p.queue!=='partial-sell' ||
    (p.shares!==null && p.review_quantity>0 && p.review_quantity<p.shares)) &&
    c.claims.every(i=>i.scope.venue===a.venue && i.scope.subject===p.issuer &&
      i.scope.horizon===a.horizon && i.scope.cutoff_ms===a.cutoff_ms && i.published_ms<=a.cutoff_ms);
}

export function intent(p:Panel,decision:Decision):Intent {
  const {snapshot,portfolio,case_id,version,review_version}=p.case;
  return {portfolio,case_id,version,review_version,scope:snapshot.scope,
    snapshot_id:snapshot.id,vector:p.vector,key:crypto.randomUUID(),decision};
}

export function ownershipClient(profile:string,portfolio:string,subscribe:Client['subscribe']):Client {
  async function send(path:string,signal:AbortSignal,body?:Intent) {
    const result=await fetch('/v2/ownership/'+path,{signal,method:body?'POST':'GET',
      credentials:'same-origin',redirect:'error',cache:'no-store',headers:{'Content-Type':'application/json'},
      body:body?JSON.stringify(body):undefined});
    if(!result.ok) throw Error('Review unavailable');
    return result.json();
  }
  return {subscribe,now:Date.now,review:(i,s)=>send('reviews',s,i),
    async load(signal) {
      const rows:Panel[]=await send('cases',signal);
      if(!rows.every(p=>p.case.snapshot.profile===profile && p.case.portfolio===portfolio)) throw Error('Wrong portfolio');
      return rows;
    }};
}
