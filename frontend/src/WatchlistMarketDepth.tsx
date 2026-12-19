import {PriceView} from './PriceView';
import type {Candle} from './types';
import {SearchInput, SelectControl} from './FormControls';
import {useEffect, useState} from 'react';
import {Activity, Download, ListFilter, RefreshCw, TrendingUp} from 'lucide-react';
import {api} from './api';
import {DataTable, EquityCurve, KpiCard, Sparkline, StatusPill} from './ObsidianComponents';
import {MarketDepth} from './MarketDepth';
import type {MarketQuote, Timeframe} from './types';

const instruments = [
  {symbol: 'EURUSD', name: 'Euro / US Dollar', sector: 'FX', digits: 5, pipFactor: 10000},
  {symbol: 'GBPUSD', name: 'Pound / US Dollar', sector: 'FX', digits: 5, pipFactor: 10000},
  {symbol: 'USDJPY', name: 'US Dollar / Japanese Yen', sector: 'FX', digits: 3, pipFactor: 100},
  {symbol: 'XAUUSD', name: 'Gold / US Dollar', sector: 'METAL', digits: 2, pipFactor: 10},
] as const;

type Row = Omit<(typeof instruments)[number], 'digits'> & {
  digits: number;
  brokerSymbol: string;
  quote?: MarketQuote;
  spread: number | null;
  change: number | null;
  range: [number, number] | null;
  trend: number[];
  bars:Candle[];
};

const percent = (value: number | null) => value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(2)}%`;

export default function WatchlistMarketDepth({onOpenChart}: {
  onOpenChart: (location: {symbol: string; timeframe: Timeframe; source: 'MT5'}) => void;
}) {
  const [sector, setSector] = useState('All pairs');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('change');
  const [symbol, setSymbol] = useState<string>('EURUSD');
  const [rows, setRows] = useState<Row[]>();
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let live = true;
    let timer: number;
    async function load() {
      const brokerSymbols = await api.brokerSymbols().catch(() => []);
      if (!live) return;
      const universe = instruments.map(item => {
        const broker = brokerSymbols.find(b => b.name.toUpperCase() === item.symbol)
          ?? brokerSymbols.find(b => b.name.toUpperCase().startsWith(item.symbol));
        return {...item, brokerSymbol: broker?.name ?? item.symbol, digits: broker?.digits ?? item.digits};
      });

      async function refresh() {
        const next = await Promise.all(universe.map(async (item): Promise<Row> => {
          const [quote, candles] = await Promise.all([
            api.quote(item.brokerSymbol, 'MT5').catch(() => undefined),
            api.candles(item.brokerSymbol, 'M5', 'MT5', 24).then(value => value.candles).catch(() => []),
          ]);
          const first = candles[0];
          const last = candles.at(-1);
          return {
            ...item, quote,
            spread: quote ? (quote.ask - quote.bid) * item.pipFactor : null,
            change: first && last && first.open > 0 ? (last.close / first.open - 1) * 100 : null,
            range: candles.length ? [Math.min(...candles.map(c => c.low)), Math.max(...candles.map(c => c.high))] : null,
            bars:candles,
            trend: candles.map(c => c.close),
          };
        }));
        if (live) {
          setRows(next);
          timer = window.setTimeout(refresh, 15000);
        }
      }
      await refresh();
    }
    void load();
    return () => {live = false; window.clearTimeout(timer);};
  }, [revision]);

  const visible = (rows ?? []).filter(row =>
    (sector === 'All pairs' || sector === row.sector) &&
    `${row.symbol} ${row.name} ${row.brokerSymbol}`.toLowerCase().includes(query.trim().toLowerCase())
  ).sort((a, b) => {
    if (sort === 'symbol') return a.symbol.localeCompare(b.symbol);
    if (sort === 'spread') return (a.spread ?? Infinity) - (b.spread ?? Infinity);
    return Math.abs(b.change ?? 0) - Math.abs(a.change ?? 0);
  });
  const selected = visible.find(row => row.symbol === symbol) ?? visible[0];
  const fresh = rows?.filter(row => row.quote && !row.quote.stale).length ?? 0;
  const quoted = rows?.filter(row => row.quote).length ?? 0;

  function exportCsv() {
    const lines = ['Instrument,BrokerSymbol,Bid,Ask,SpreadPips,Last24M5BarsChangePct,QuoteTimeUTC,Stale', ...visible.map(row => [
      row.symbol, row.brokerSymbol, row.quote?.bid, row.quote?.ask, row.spread?.toFixed(1), row.change?.toFixed(3),
      row.quote?.as_of, row.quote?.stale,
    ].map(value => '"' + String(value ?? '').replaceAll('"', '""') + '"').join(','))];
    const url = URL.createObjectURL(new Blob([lines.join('\n')], {type: 'text/csv;charset=utf-8'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'watchlist-depth.csv';
    link.click();
    URL.revokeObjectURL(url);
  }

  return <div className="obsidian-page obsidian-watchlist-page">
    <h1 className="obsidian-visually-hidden">Watchlist &amp; Order Book</h1>
    <div className="obsidian-filter-bar">
      <div className="obsidian-header-actions" role="group" aria-label="Filter by sector">
        {['All pairs', 'FX', 'METAL'].map(value => <button key={value} type="button"
          className={`obsidian-chip ${sector === value ? 'active' : ''}`} aria-pressed={sector === value}
          onClick={() => setSector(value)}>{value === 'METAL' ? 'Metals' : value}</button>)}
      </div>
      <div className="obsidian-header-actions">
        <SearchInput aria-label="Filter instruments" placeholder="Filter instruments…" value={query} onValueChange={setQuery}/>
        <SelectControl value={sort} aria-label="Sort watchlist" onChange={event => setSort(event.target.value)}>
          <option value="change">Sort by movement</option><option value="spread">Sort by spread</option><option value="symbol">Sort by symbol</option>
        </SelectControl>
        <StatusPill label={!rows ? 'Connecting to MT5' : fresh ? 'MT5 quotes' : quoted ? 'MT5 quotes stale' : 'MT5 quotes unavailable'}
          tone={fresh ? 'green' : 'amber'} pulse={fresh > 0}/>
        <button type="button" className="small-tool" aria-label="Refresh watchlist" onClick={() => setRevision(value => value + 1)}><RefreshCw size={14}/></button>
      </div>
    </div>
    <section className="obsidian-panel watchlist-quotes">
      <div className="obsidian-panel-head">
        <h2 className="obsidian-panel-title"><ListFilter size={15}/> Institutional Watchlist &amp; Tickers</h2>
        <button type="button" className="small-tool" disabled={!visible.length} onClick={exportCsv}><Download size={14}/> CSV</button>
      </div>
      <DataTable
        columns={[
          {key:'instrument', label:'Instrument'}, {key:'trend', label:'Trend'},
          {key:'bid', label:'Bid', align:'right', mono:true}, {key:'ask', label:'Ask', align:'right', mono:true},
          {key:'spread', label:'Spread (pips)', align:'right', mono:true}, {key:'change', label:'24 M5 bars Δ', align:'right', mono:true},
          {key:'range', label:'24 M5 bars L / H', align:'right', mono:true}, {key:'quote', label:'Quote UTC', mono:true},
        ]}
        rows={visible.map(row => ({
          instrument: <><strong>{row.symbol}</strong><small className="obsidian-instrument-subtitle">{row.name}</small></>,
          trend: <Sparkline values={row.trend} positive={(row.change ?? 0) >= 0}/>,
          bid: row.quote?.bid.toFixed(row.digits) ?? '—', ask: row.quote?.ask.toFixed(row.digits) ?? '—',
          spread: row.spread?.toFixed(1) ?? '—',
          change: <span className={row.change == null ? 'muted' : row.change >= 0 ? 'positive' : 'negative'}>{percent(row.change)}</span>,
          range: row.range?.map(price => price.toFixed(row.digits)).join(' / ') ?? '—',
          quote: row.quote ? <time dateTime={row.quote.as_of}>{row.quote.as_of.slice(11, 19)}{row.quote.stale && ' · stale'}</time> : '—',
        }))}
        loading={!rows} activeRow={selected && visible.indexOf(selected)} onRowClick={index => setSymbol(visible[index].symbol)}
        emptyTitle="No matching instruments" emptyBody="Change the search or sector filter." ariaLabel="Institutional watchlist"/>
    </section>
    <div className="obsidian-split-12">
      <div className="obsidian-col-7">
        {selected && <div className="obsidian-kpi-grid">
          <KpiCard label="Selected instrument" value={selected.symbol} detail={selected.brokerSymbol} icon={<Activity size={14}/>}/>
          <KpiCard label="24 M5 bars change" value={percent(selected.change)} icon={<TrendingUp size={14}/>}/>
          <KpiCard label="Quoted spread" value={selected.spread == null ? '—' : `${selected.spread.toFixed(1)} pips`}
            detail={selected.quote ? (selected.quote.stale ? 'Stale quote' : 'MT5 quote') : 'Quote unavailable'}/>
        </div>}
        {selected && <section className="obsidian-panel">
          <div className="obsidian-panel-head">
            <h2 className="obsidian-panel-title"><TrendingUp size={14}/> {selected.symbol} intraday price structure</h2>
            <span className="mono muted">MT5 · closed M5 bars</span>
          </div>
          {selected.bars.length?<PriceView scope={"watch."+selected.symbol} label={selected.symbol} digits={selected.digits} bars={selected.bars.map(b=>({...b,time:b.time*1000}))}/>:<EquityCurve data={selected.trend} height={130} ariaLabel={`${selected.symbol} close prices`}
            emptyTitle="No broker candles" emptyBody="MT5 candle history is unavailable for this instrument."/>}
        </section>}
      </div>
      <div className="obsidian-col-5">
        {selected && <MarketDepth symbol={selected.brokerSymbol} quote={selected.quote} digits={selected.digits}
          openChart={() => onOpenChart({symbol:selected.brokerSymbol, timeframe:'M5', source:'MT5'})}/>}
      </div>
    </div>
  </div>;
}
