import {SearchableDropdowns} from './SearchableDropdowns';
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

import {completeKiteLogin} from './markets/kiteCallback';

const MidnightStudy = React.lazy(()=>import('./MidnightStudy'));
await completeKiteLogin();
createRoot(document.getElementById('root')!).render(<React.StrictMode>{new URLSearchParams(location.search).has('midnight-study')
  ? <React.Suspense fallback={<p>Loading chart…</p>}><MidnightStudy/></React.Suspense>
  : <TimezoneProvider><CandleColorsProvider><SearchableDropdowns/>{new URLSearchParams(location.search).has('practice') ? <DecisionReview/> : <App/>}</CandleColorsProvider></TimezoneProvider>}</React.StrictMode>);
