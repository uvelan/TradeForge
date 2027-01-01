import React from 'react';
import {createRoot} from 'react-dom/client';
import '../src/tokens.css';
import '../src/local-fonts.css';
import {Ownership} from '../review-components/markets/ownership/Ownership';
import {ownershipClient} from '../review-components/markets/ownership/review';

const client=ownershipClient('india','A',fn=>{
  window.addEventListener('withdraw',fn);
  return ()=>window.removeEventListener('withdraw',fn)
});
createRoot(document.getElementById('root')!).render(<React.StrictMode><Ownership client={client}/></React.StrictMode>);
