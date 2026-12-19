import {SearchableDropdowns} from './SearchableDropdowns';
import {ContextHelp,pinned} from './ContextHelp';
import './local-fonts.css';
import './scrollbars.css';
import React from 'react';
import {createRoot} from 'react-dom/client';
import './tokens.css';
import App from './App';
import DecisionReview from './DecisionReview';
import {TimezoneProvider} from './timezone';
import {CandleColorsProvider} from './candleColors';
import './formControls.css';
import './workspaceDensity.css';

import {completeKiteLogin} from './markets/kiteCallback';

const MidnightStudy = React.lazy(()=>import('./MidnightStudy'));
const lesson=location.search ? undefined : pinned(location.hash);
if(!lesson)await completeKiteLogin();

function Terminal(){
  const [reading,select]=React.useState(lesson);
  const params=new URLSearchParams(location.search);
  if(params.has('midnight-study'))return <React.Suspense fallback={<p>Loading chart…</p>}>
    <ContextHelp/><MidnightStudy/>
  </React.Suspense>;
  return <TimezoneProvider><CandleColorsProvider><SearchableDropdowns/>
    <ContextHelp initial={reading} onDismiss={reading?()=>{
      history.replaceState(null,'',location.pathname);
      select(undefined);
    }:undefined}/>
    {!reading&&(params.has('practice')?<DecisionReview/>:<App/>)}
  </CandleColorsProvider></TimezoneProvider>;
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><Terminal/></React.StrictMode>);
