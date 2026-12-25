import { useCallback, useEffect, useState } from 'react';
import { FlaskConical, Zap } from 'lucide-react';
import { api } from '../api';
import { Badge, Card, Empty, Notice, SectionTitle, Select, Spinner } from '../components';
import { Input, SelectControl } from '../FormControls';
import { HistoricalResearch } from '../HistoricalResearch';
import { policy } from '../markets/providerPolicy';
import { YahooDaily } from '../markets/YahooDaily';
import { MonthReplay } from '../MonthReplay';
import { mt5Disabled } from '../providerMode';
import { SavedRange } from '../SavedRange';
import { SimulationEvidence } from '../SimulationEvidence';
import { ThreeCandleCrt } from '../ThreeCandleCrt';
import { useTimestampFormat } from '../timezone';
import type { BacktestResult, BacktestRun, BacktestRunSummary, CandleRange, Dataset, SourceName, SymbolName, Timeframe } from '../types';
import { PageHeading, localSources, type ChartLocation } from './shared';

export function StrategyLab() {
  const formatDate = useTimestampFormat();
  const [range, setRange] = useState<CandleRange>();
  const [symbol, setSymbol] = useState<SymbolName>('EURUSD');
  const [timeframe, setTimeframe] = useState<Timeframe>('M5');
  const [source, setSource] = useState<SourceName | 'AUTO'>(mt5Disabled ? 'MT5_SAVED' : 'AUTO');
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [savedRun, setSavedRun] = useState<BacktestRun>();
  const [runs, setRuns] = useState<BacktestRunSummary[]>([]);
  const [compareRun, setCompareRun] = useState('');
  const [archiveError, setArchiveError] = useState('');
  const refreshRuns = useCallback(
    () =>
      api
        .backtestRuns()
        .then(value => {
          setRuns(value);
          setArchiveError('');
        })
        .catch(error => setArchiveError(error.message)),
    [],
  );
  useEffect(() => {
    void refreshRuns();
  }, [refreshRuns]);
  async function openRun(id: string) {
    if (!id) return;
    setLoading(true);
    setError('');
    try {
      const snapshot = await api.backtestRun(id);
      setSavedRun(snapshot);
      setResult(snapshot.result);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setLoading(false);
    }
  }
  const [tickArchives, setTickArchives] = useState<Dataset[]>([]);
  const [tickId, setTickId] = useState('');
  const [slippage, setSlippage] = useState('0');
  const [commission, setCommission] = useState('0');
  const [maxGap, setMaxGap] = useState('60');
  const saved = source.endsWith('_SAVED');
  useEffect(() => {
    if (!saved) return;
    let active = true;
    api
      .datasets()
      .then(data => {
        if (active) setTickArchives(data);
      })
      .catch(error => {
        if (active) setError(error.message);
      });
    return () => {
      active = false;
    };
  }, [saved]);
  const choices = tickArchives.filter(
    dataset => dataset.kind === 'ticks' && dataset.symbol === symbol && dataset.provider + '_SAVED' === source,
  );
  const tick =
    saved && (tickId === 'archive-range' || choices.some(dataset => dataset.id === tickId))
      ? { id: tickId, slippage, commission, maxGap }
      : undefined;
  const validGap = Number.isInteger(Number(maxGap)) && Number(maxGap) >= 1 && Number(maxGap) <= 60;
  const validCosts = [slippage, commission].every(value => value.trim() !== '' && Number(value) >= 0 && Number(value) <= 100);
  async function run() {
    setLoading(true);
    setError('');
    setResult(null);
    setSavedRun(undefined);
    try {
      const snapshot =
        source === 'AUTO'
          ? await api.post<BacktestRun>('/markets/breakout', { venue: 'FX', symbol, timeframe, priority: policy('FX').daily })
          : await api.saveBacktest(symbol, timeframe, source, saved ? range : undefined, tick);
      setSavedRun(snapshot);
      setResult(snapshot.result);
      void refreshRuns();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  const comparisonRun = runs.find(item => item.id === compareRun);
  const currentRun = runs.find(item => item.id === savedRun?.id);
  return (
    <>
      <Notice tone="amber">
        This laboratory tests one breakout rule. Bid/ask replay supports slippage and commission. OHLC simulation excludes execution
        costs.
      </Notice>
      <div className="two-column lab-layout">
        <Card>
          <SectionTitle eyebrow="SIMULATION SETUP" title="Research parameters" />
          <label className="field">
            <span>Instrument</span>
            <Select
              value={symbol}
              onChange={v => {
                setSymbol(v as SymbolName);
                if (v === 'XAUUSD' && source === 'AUTO') setSource('MT5');
              }}
              options={['EURUSD', 'GBPUSD', 'USDJPY', 'XAUUSD']}
            />
          </label>
          <label className="field">
            <span>Timeframe</span>
            <Select value={timeframe} onChange={v => setTimeframe(v as Timeframe)} options={['M1', 'M3', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1']} />
          </label>
          <label className="field">
            <span>Data source</span>
            <Select
              value={source}
              onChange={v => setSource(v as SourceName | 'AUTO')}
              options={mt5Disabled ? localSources : [...(symbol === 'XAUUSD' ? [] : ['AUTO']), 'DEMO', 'MT5', 'MT5_SAVED', 'DUKASCOPY_SAVED']}
            />
          </label>
          {source === 'AUTO' && (
            <p>
              {policy('FX').daily.join(' → ')} ·{' '}
              {timeframe === 'D1'
                ? 'Two years of completed daily sessions.'
                : 'Longest continuous run of up to 700 complete bars over the last ' +
                  (timeframe === 'H4'
                    ? 'complete Monday–Friday UTC window'
                    : timeframe === 'H1'
                      ? 'two consecutive UTC weekdays'
                      : 'UTC weekday') +
                  '.'}
            </p>
          )}
          {source.endsWith('_SAVED') && <SavedRange range={range} onChange={setRange} />}
          {saved && (
            <label className="field">
              <span>Execution data</span>
              <div className="select-wrap">
                <SelectControl value={tick?.id ?? ''} onChange={event => setTickId(event.target.value)}>
                  <option value="">OHLC candles</option>
                  <option value="archive-range">Bid/ask ticks across saved range</option>
                  {choices.map(dataset => (
                    <option key={dataset.id} value={dataset.id}>
                      Bid/ask ticks · {dataset.rows_count.toLocaleString()} · {dataset.id.slice(0, 8)}
                    </option>
                  ))}
                </SelectControl>
              </div>
            </label>
          )}
          {tick && (
            <div className="two-column">
              <label className="field">
                <span>Slippage per side (bps)</span>
                <Input type="number" min="0" max="100" step="any" value={slippage} onChange={event => setSlippage(event.target.value)} />
              </label>
              <label className="field">
                <span>Commission per side (bps)</span>
                <Input type="number" min="0" max="100" step="any" value={commission} onChange={event => setCommission(event.target.value)} />
              </label>
              <label className="field">
                <span>Maximum quote gap (seconds)</span>
                <Input type="number" min="1" max="60" step="1" value={maxGap} onChange={event => setMaxGap(event.target.value)} />
              </label>
            </div>
          )}
          <div className="lab-model">
            <strong>Mechanical baseline</strong>
            <p>
              Previous-bar breakout → enter at next bar open → 2R target → stop at recent extreme → max 12 bars. Ambiguous exits
              contribute to expectancy bounds.
            </p>
          </div>
          <button
            className="btn btn-primary full"
            disabled={loading || Boolean(tick && (!validCosts || !validGap))}
            onClick={() => void run()}
          >
            {loading ? <Spinner /> : <Zap size={17} />} Run historical simulation
          </button>
        </Card>
        <Card className="lab-results">
          <SectionTitle eyebrow="RESEARCH OUTPUT" title="Simulation summary" />
          {result ? (
            <>
              <p>
                {result.source} · {result.symbol} · {result.timeframe}{' '}
                {result.bars && result.first_bar && result.last_bar
                  ? ' · ' +
                    result.bars +
                    ' bars · ' +
                    new Date(result.first_bar * 1000).toISOString().slice(0, 16) +
                    ' – ' +
                    new Date(result.last_bar * 1000).toISOString().slice(0, 16)
                  : ''}
              </p>
              {result.warnings?.map(w => (
                <Notice key={w} tone="amber">
                  {w}
                </Notice>
              ))}
              {!!result.omitted_intervals && (
                <Notice tone="amber">
                  {result.omitted_intervals} missing or incomplete intervals in the requested window. No prices were filled.
                </Notice>
              )}
              <div className="lab-metrics">
                <div>
                  <span>Eligible signals</span>
                  <strong>{result.eligible_signals}</strong>
                </div>
                <div>
                  <span>Win rate</span>
                  <strong>{result.win_rate == null ? '—' : result.win_rate + '%'}</strong>
                </div>
                <div>
                  <span>Expectancy</span>
                  <strong className={result.expectancy_r != null && result.expectancy_r >= 0 ? 'positive' : 'negative'}>
                    {result.expectancy_r == null ? '—' : `${result.expectancy_r} R`}
                  </strong>
                </div>
                <div>
                  <span>Ambiguous exits</span>
                  <strong>
                    {result.ambiguous_excluded}
                    {result.ambiguous_rate == null ? '' : ` (${result.ambiguous_rate}%)`}
                  </strong>
                </div>
              </div>
              <Badge tone={result.synthetic ? 'amber' : 'blue'}>
                {result.synthetic ? 'SYNTHETIC · NOT EVIDENCE' : 'BROKER/DATASET SOURCE'}
              </Badge>
              <p className="muted small">{result.data_note}</p>
              {result.unresolved_outcomes?.map(outcome => (
                <Notice key={outcome.signal_time}>
                  Replay stopped at {new Date(outcome.signal_time * 1000).toISOString()}.{' '}
                  {outcome.reason.toLowerCase().replaceAll('_', ' ')}.
                </Notice>
              ))}
              {Boolean(result.candle_gaps?.length) && (
                <Notice>The selected range has candle gaps. Only verified individual trades are shown.</Notice>
              )}
              {result.ambiguous_excluded > 0 && result.expectancy_bounds_r && (
                <Notice>
                  Expectancy is indeterminate from OHLC. Bounds: {result.expectancy_bounds_r.worst} to{' '}
                  {result.expectancy_bounds_r.best} R per signal. Tick replay is required.
                </Notice>
              )}
            </>
          ) : (
            <Empty
              icon={<FlaskConical />}
              title="No simulation results"
              body="Choose a dataset and run the mechanical baseline to inspect its limitations."
            />
          )}
        </Card>
      </div>
      {error && <Notice tone="red">{error}</Notice>}
      <Card>
        <SectionTitle title="Saved simulation runs" />
        {archiveError && <Notice tone="red">{archiveError}</Notice>}
        {runs.length > 0 ? (
          <div className="research-controls">
            <label>
              Open saved run
              <SelectControl value={savedRun?.id ?? ''} disabled={loading} onChange={event => void openRun(event.target.value)}>
                <option value="">Choose a run</option>
                {runs.map(item => (
                  <option key={item.id} value={item.id}>
                    {item.symbol} · {item.timeframe} · {item.model} · {formatDate(item.created_at)}
                  </option>
                ))}
              </SelectControl>
            </label>
            {currentRun && (
              <label>
                Compare with
                <SelectControl value={compareRun === currentRun.id ? '' : compareRun} onChange={event => setCompareRun(event.target.value)}>
                  <option value="">Choose another run</option>
                  {runs
                    .filter(item => item.id !== currentRun.id)
                    .map(item => (
                      <option key={item.id} value={item.id}>
                        {item.symbol} · {item.model} · {formatDate(item.created_at)}
                      </option>
                    ))}
                </SelectControl>
              </label>
            )}
          </div>
        ) : (
          !archiveError && <p className="muted">No saved simulations yet.</p>
        )}
        {currentRun && comparisonRun && currentRun.id !== comparisonRun.id && (
          <div className="evidence-pairs">
            {[currentRun, comparisonRun].map(item => (
              <section key={item.id}>
                <h3>
                  {item.symbol} · {item.timeframe} · {item.model}
                </h3>
                <p>
                  {item.source} · {item.count} recorded trades
                </p>
                <p>Expectancy {item.expectancy_r === null ? 'Unavailable' : `${item.expectancy_r} R`}</p>
              </section>
            ))}
          </div>
        )}
      </Card>
      {result && <SimulationEvidence key={savedRun?.id} result={result} run={savedRun} />}
      {result && (
        <Card>
          <SectionTitle eyebrow="SIMULATION DETAILS" title="Recorded sample trades" />
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>ENTRY TIME</th>
                  <th>DIRECTION</th>
                  <th>ENTRY</th>
                  <th>STOP</th>
                  <th>TARGET</th>
                  <th>RESULT</th>
                </tr>
              </thead>
              <tbody>
                {result.trades.map((t, i) => (
                  <tr key={i}>
                    <td>{formatDate(t.entry_time * 1000)}</td>
                    <td>{t.side}</td>
                    <td>{t.entry.toFixed(5)}</td>
                    <td>{t.stop.toFixed(5)}</td>
                    <td>{t.target.toFixed(5)}</td>
                    <td className={t.result_r >= 0 ? 'positive' : 'negative'}>
                      {t.result_r > 0 ? '+' : ''}
                      {t.result_r} R
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!result.trades.length && <p className="muted">No eligible unambiguous simulated trades.</p>}
          </div>
        </Card>
      )}
    </>
  );
}

export default function StrategyLabPage({ openChart }: { openChart: (location: Omit<ChartLocation, 'sequence'>) => void }) {
  return (
    <div className="strategy-builder">
      <PageHeading
        title="Strategy laboratory"
        action={
          <div className="page-links">
            <a href="#lab-daily">Daily backtest</a>
            <a href="#lab-history">Historical replay</a>
            <a href="#lab-simulation">Simulation</a>
          </div>
        }
      />
      <ThreeCandleCrt />
      <div id="lab-daily" tabIndex={-1}>
        <YahooDaily venue="FX" lab />
      </div>
      <div id="lab-history" className="workspace-stack" tabIndex={-1}>
        <MonthReplay />
        <HistoricalResearch openChart={openChart} />
      </div>
      <div id="lab-simulation" tabIndex={-1}>
        <StrategyLab />
      </div>
    </div>
  );
}
