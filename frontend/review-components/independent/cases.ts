import {local,type Market,type Desk,type Subject,type Evidence,type View} from './Investigate';

type Snapshot = {scope:{venue:string;subject:string;horizon:string;cutoff_ms:number};profile:string;expires_ms:number};
type Case = {snapshot:Snapshot;case_id:string;version:number;portfolio:string;review_version:number;
  decision:string;reasons:string[];claims:{citation:string}[];missing:string[];changed:string[]};
export type Binding={profile:string;portfolio:string;market:Market};
export type Selection = {subject:Subject;review:number};
export function caseDesk(binding:Binding, resolve:(s:Subject,view:View)=>Selection,listen:Desk['listen']):Desk{
  return {listen,clock:Date.now,async read(subject,view,signal):Promise<Evidence>{
    const within=(s:Subject)=>local(s,binding.market)&&s.profile===binding.profile&&s.portfolio===binding.portfolio;
    if(!within(subject))throw Error('Foreign request');
    const {subject:s,review}=resolve(subject,view);
    if(!within(s)||s.instrument!==subject.instrument||s.horizon!==subject.horizon||s.venue!==subject.venue||
      s.id!==subject.id||!Number.isSafeInteger(review)||review<0||!/^[a-zA-Z0-9][a-zA-Z0-9_&.-]{0,127}$/.test(s.id)||
      (view==='original' && (s.cutoff!==subject.cutoff||s.version!==subject.version)) ||
      (view!=='original' && (s.cutoff<subject.cutoff||s.version<subject.version)))throw Error('Invalid revision');
    const q=new URLSearchParams({venue:s.venue,subject:s.instrument,horizon:s.horizon,cutoff_ms:String(s.cutoff),
      version:String(s.version),portfolio:s.portfolio,review_version:String(review)});
    const response=await fetch('/v2/research/cases/'+encodeURIComponent(s.id)+'/evidence?'+q,
      {redirect:'error',credentials:'same-origin',cache:'no-store',signal});
    if(!response.ok)throw Error('Refresh required');
    const c:Case=await response.json(),snap=c.snapshot,scope=snap.scope;
    if(snap.profile!==s.profile||scope.venue!==s.venue||scope.subject!==s.instrument||scope.horizon!==s.horizon||
      scope.cutoff_ms!==s.cutoff||c.portfolio!==s.portfolio||c.version!==s.version||c.case_id!==s.id||
      c.review_version!==review||snap.expires_ms<=Date.now()||signal.aborted)throw Error('Case changed');
    return {subject,view,lease:snap.expires_ms,status:view==='latest'?'current':'historical',revision:c.version,
      reason:c.decision,alternative:c.reasons[0]??'No alternative recorded',changed:c.changed,missing:c.missing,
      references:c.claims.map(item=>item.citation),prior:c.reasons.filter(r=>!/^([a-f0-9]{64})$/.test(r)),
      model:'unavailable',series:[]};
  }};
}
