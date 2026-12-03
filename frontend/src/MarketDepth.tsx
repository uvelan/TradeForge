import {useEffect, useState} from 'react';
import {Activity, RefreshCw} from 'lucide-react';
import {api} from './api';
import {OrderBookLadder} from './ObsidianComponents';
import type {MarketDepth as Depth, MarketQuote} from './types';

export function MarketDepth({symbol, quote, digits, openChart}: {
  symbol: string;
  quote?: MarketQuote;
  digits?: number;
  openChart?: () => void;
}) {
  return <DepthPanel key={symbol} symbol={symbol} quote={quote} digits={digits} openChart={openChart}/>;
}

function DepthPanel({symbol, quote, digits, openChart}: {
  symbol: string;
  quote?: MarketQuote;
  digits?: number;
  openChart?: () => void;
}) {
  const [state, setState] = useState<{book?: Depth; error?: string}>();
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    let timer: number;
    async function refresh() {
      try {
        const book = await api.marketDepth(symbol);
        if (active) setState({book});
      } catch (error) {
        if (active) setState({error: (error as Error).message});
      } finally {
        if (active) timer = window.setTimeout(refresh, 5000);
      }
    }
    void refresh();
    return () => {active = false; window.clearTimeout(timer);};
  }, [symbol, revision]);

  const book = state?.book;
  const bestBid = book?.bids[0]?.price;
  const bestAsk = book?.asks[0]?.price;
  const spread = bestBid != null && bestAsk != null && book
    ? (bestAsk - bestBid).toFixed(book.digits)
    : undefined;
  const mid = bestBid != null && bestAsk != null ? (bestBid + bestAsk) / 2 : undefined;
  return <section className="obsidian-panel obsidian-depth">
    <div className="obsidian-panel-head">
      <h2 className="obsidian-panel-title"><Activity size={14}/> Level 2 Depth Ladder <span className="mono muted">{symbol}</span></h2>
      <div className="obsidian-header-actions">
        <button type="button" className="small-tool" aria-label="Refresh depth"
          onClick={() => {setState(undefined); setRevision(value => value + 1);}}><RefreshCw size={14}/></button>
        {openChart && <button type="button" className="small-tool" onClick={openChart}>Open chart</button>}
      </div>
    </div>
    {book && (book.bids.length > 0 || book.asks.length > 0)
      ? <OrderBookLadder bids={book.bids} asks={[...book.asks].reverse()} precision={book.digits} spread={spread} midPrice={mid}/>
      : <p className="obsidian-feed-message" role="status">{state?.error ??
        (book ? (book.supported ? 'The broker returned an empty book.' : 'The broker does not publish depth for this instrument.') : 'Loading broker depth…')}</p>}
    {book && <div className="obsidian-depth-meta mono">
      <span>MT5 · snapshot {book.as_of.slice(11, 19)} UTC</span>
    </div>}
    {quote && <div className="obsidian-quote-strip">
      <div><span>Bid</span><strong>{quote.bid.toFixed(book?.digits ?? digits ?? 5)}</strong></div>
      <div><span>Ask</span><strong>{quote.ask.toFixed(book?.digits ?? digits ?? 5)}</strong></div>
      <time dateTime={quote.as_of}>{quote.stale ? 'Stale quote' : 'Broker quote'} · {quote.as_of.slice(11, 19)} UTC</time>
    </div>}
  </section>;
}
