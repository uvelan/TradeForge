import {SearchableDropdowns} from './SearchableDropdowns';
import {ContextHelp,pinned} from './ContextHelp';
import {ErrorBoundary} from './ErrorBoundary';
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
const EvaluationReport = React.lazy(()=>import('./v31/Report'));
const evaluationOnly = new URLSearchParams(location.search).has('v31');
const lesson=location.search ? undefined : pinned(location.hash);
if(!lesson && !evaluationOnly)await completeKiteLogin();

function Terminal(){
  const [reading,select]=React.useState(lesson);
  const params=new URLSearchParams(location.search);
  if(evaluationOnly)return <ErrorBoundary label="Paper evaluation" fullPage>
    <React.Suspense fallback={<p role="status">Loading evaluation…</p>}>
      <EvaluationReport/>
    </React.Suspense>
  </ErrorBoundary>;
  if(params.has('midnight-study'))return <ErrorBoundary label="Midnight Study" resetKey={params.toString()}>
    <React.Suspense fallback={<p>Loading chart…</p>}>
      <ContextHelp/><MidnightStudy/>
    </React.Suspense>
  </ErrorBoundary>;
  return <TimezoneProvider><CandleColorsProvider><SearchableDropdowns/>
    <ContextHelp initial={reading} onDismiss={reading?()=>{
      history.replaceState(null,'',location.pathname);
      select(undefined);
    }:undefined}/>
    {!reading&&<ErrorBoundary label={params.has('practice')?'practice review':'workspace'} resetKey={params.toString()}>
      {params.has('practice')?<DecisionReview/>:<App/>}
    </ErrorBoundary>}
  </CandleColorsProvider></TimezoneProvider>;
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><ErrorBoundary label="TradeForge" fullPage><Terminal/></ErrorBoundary></React.StrictMode>);
