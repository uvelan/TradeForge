import {Activity, Landmark, ShieldCheck, TrendingUp, X} from 'lucide-react';
import {lazy, Suspense, useRef, useState} from 'react';
import {api} from '../api';
import type {JournalEntry} from '../types';
import {JournalNavigation} from './JournalLink';
import './marketWorkspace.css';

const MarketDesk = lazy(() => import('./MarketDesk'));

export type Market = 'forex' | 'india';
type SwitchProps = {market: Market; select: (next: Market) => void};

export function MarketSwitch({market, select}: SwitchProps) {
  return <div role="group" aria-label="Market workspace" className="market-switch">
    <button type="button" aria-pressed={market==='forex'} onClick={()=>select('forex')}>
      <Activity size={15} aria-hidden/>Forex
    </button>
    <button type="button" aria-pressed={market==='india'} onClick={()=>select('india')}>
      <Landmark size={15} aria-hidden/>India
    </button>
  </div>;
}

export function MarketWorkspace({market,select,preview=false}:SwitchProps & {preview?:boolean}) {
  const journal=useRef<HTMLDialogElement>(null);
  const [entry,setEntry]=useState<JournalEntry>();
  async function openJournal(id:string) {
    const record=await api.get<JournalEntry>('/journal/entries/'+encodeURIComponent(id));
    setEntry(record);
    journal.current?.showModal();
  }

  const full=market==='india'&&!preview;
  return <div className={full?'india-root':preview?'market-preview':'market-workspace'}>
    {!full&&<header className="market-header">
      <div className="market-wordmark"><TrendingUp aria-hidden size={21}/>Trade<span>Forge</span></div>
      <MarketSwitch market={market} select={select}/>
      {!preview&&<span className="market-safety"><ShieldCheck size={16} aria-hidden/>Paper research only</span>}
    </header>}
    <div className={full?undefined:'market-body'} role={preview||full?undefined:'main'}>
      <JournalNavigation.Provider value={preview?undefined:openJournal}>
        <Suspense fallback={<p role="status">Loading market desk…</p>}>
          <MarketDesk market={market} switchMarket={full?select:undefined}/>
        </Suspense>
      </JournalNavigation.Provider>
    </div>
    {!preview&&<dialog ref={journal} className="market-journal" aria-labelledby="market-note-title">
      <button type="button" aria-label="Close journal entry" onClick={()=>journal.current?.close()}><X size={18}/></button>
      <small>Learning Journal · {entry?.id}</small>
      <h2 id="market-note-title">{entry?.title}</h2>
      <p>{entry?.content}</p>
    </dialog>}
  </div>;
}
