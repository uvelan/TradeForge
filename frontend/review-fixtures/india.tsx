import {createRoot} from 'react-dom/client';
import '../src/tokens.css';
import '../src/local-fonts.css';
import { IndiaReview } from '../review-components/independent/india';
import type {Desk,Subject} from '../review-components/independent/Investigate';

const subject:Subject={market:'INDIA',profile:'Local',venue:'NSE',instrument:'SAMPLE',portfolio:'Offline',
  horizon:'swing',cutoff:Date.UTC(2026,11,31,9),id:'example',version:1};
const desk:Desk={
 clock:Date.now,
 listen(f){window.addEventListener('withdraw',f);return ()=>window.removeEventListener('withdraw',f)},
 async read(s,view) {
   if(view==='changes') await new Promise(resolve=>window.addEventListener('release-old',resolve,{once:true}));
   return {subject:s,view,lease:Date.now()+30000,status:'historical',revision:s.version,model:'unavailable',
     reason:view==='latest'?'Updated rationale':view==='original'?'Original rationale':'Stale response',
     alternative:'The filing describes a bid that has yet to be awarded.',
     changed:[],missing:['Signed order'],references:['source-1'],
     prior:['Held for review'],series:[{at:s.cutoff,bid:100,ask:102}]};
 }
};
createRoot(document.getElementById('root')!).render(<IndiaReview subject={subject} desk={desk}/>);
