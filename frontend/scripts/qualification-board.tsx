import React from 'react';
import {createRoot} from 'react-dom/client';
import {ChartButton} from '../src/PaperCharts';

createRoot(document.getElementById('root')!).render(<React.StrictMode><ChartButton/></React.StrictMode>);
