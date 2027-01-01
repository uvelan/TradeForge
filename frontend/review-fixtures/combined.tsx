import {createRoot} from 'react-dom/client';
import '../src/tokens.css';
import '../src/local-fonts.css';
import {Combined,link,preference,resolveReview,type Reader} from '../review-components/market_profiles/Combined';
import {type Market,type Subject} from '../review-components/independent/Investigate';

function reader(market:Market):Reader{
 const fx=market==='FX';
 const subject:Subject={market,profile:market,venue:fx?'FX':'BSE',instrument:fx?'EURUSD':'EXAMPLE',
  portfolio:'sample',horizon:fx?'session':'ownership',cutoff:100,id:'case',version:1};
 const path=link(subject);
 if(resolveReview(path,market,market,'sample',[subject])!==subject ||
    resolveReview(path,market,market,'foreign',[{...subject,portfolio:'foreign'}])||
    resolveReview(path,market,market,'sample',[{...subject,instrument:'OTHER'}]) ||
    resolveReview(path+'&version=2',market,market,'sample',[subject]))throw Error('Unsafe link');
 return {market,profile:market,clock:()=>101,
  async summary(){return {market,profile:market,observed:100,expires:30101,reviews:[{subject,title:subject.instrument}]}},
  listen(fn){window.addEventListener('drop-'+market,fn);return ()=>window.removeEventListener('drop-'+market,fn)}}
}
const saved=new Map<string,string>();
const prefs={getItem:(k:string)=>saved.get(k)??null,setItem:(k:string,v:string)=>saved.set(k,v)};
preference(prefs,'FX','test','journal');
if(preference(prefs,'INDIA','test')!=='inbox'||preference(prefs,'FX','test')!=='journal')throw Error('Shared preference');
const root=createRoot(document.getElementById('root')!);
const india=reader('INDIA'),forex=reader('FX');
root.render(<Combined india={india} forex={forex}/>);
window.addEventListener('replace',()=>{
 const changed:Reader={...forex,summary:()=>new Promise(()=>{})};
 root.render(<Combined india={india} forex={changed}/>);
});

window.addEventListener('return-reader',()=>{
  forex.summary=()=>new Promise(()=>{});
  root.render(<Combined india={india} forex={forex}/>);
});
