import { useCallback, useEffect, useState } from 'react';
import { ArrowDownToLine, Database, Upload } from 'lucide-react';
import { api } from '../api';
import { ArchiveSmtWatch } from '../ArchiveSmtWatch';
import { ArrivalPanel } from '../ArrivalPanel';
import { Badge, Card, Empty, Notice, SectionTitle, Select, Spinner, Success } from '../components';
import { DataTrust } from '../DataTrust';
import { DukascopyImport } from '../DukascopyImport';
import { ForexCoverage } from '../ForexCoverage';
import { Input, SelectControl } from '../FormControls';
import { YahooDaily } from '../markets/YahooDaily';
import { mt5Disabled, offlineMessage } from '../providerMode';
import { QuoteRecorder } from '../QuoteRecorder';
import StatementReconciliation from '../StatementReconciliation';
import { useTimestampFormat } from '../timezone';
import type { CandleRange, CandleResponse, Dataset, SymbolName, Timeframe } from '../types';
import { PageHeading } from './shared';

export function DataLibrary({
  refresh,
  initialDataset,
  openReplay,
  onRecording,
}: {
  onRecording: (key: string) => void;
  refresh: () => void;
  initialDataset?: Dataset;
  openReplay: (range: CandleRange) => void;
}) {
  const formatDate = useTimestampFormat();
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [symbol, setSymbol] = useState<SymbolName>('EURUSD');
  const [timeframe, setTimeframe] = useState<Timeframe>('M5');
  const [day, setDay] = useState('2026-11-12');
  const [hour, setHour] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [msg, setMsg] = useState('');
  const [inspected, setInspected] = useState<Dataset | undefined>(initialDataset);
  useEffect(() => {
    if (initialDataset) setInspected(initialDataset);
  }, [initialDataset]);
  const [reviewedFile, setReviewedFile] = useState<File | null>(null);
  async function registerReviewed() {
    if (!reviewedFile) return;
    setBusy(true);
    setMsg('');
    setError('');
    try {
      const receipt = await api.importReviewed(reviewedFile);
      setMsg('Verified ' + receipt.partitions.length + ' partitions. Source SHA-256 ' + receipt.source_sha256);
      await load();
      refresh();
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const [trust, setTrust] = useState<CandleResponse>();
  const [trustError, setTrustError] = useState('');
  useEffect(() => {
    if (!inspected) return;
    let active = true;
    setTrust(undefined);
    setTrustError('');
    api
      .get<CandleResponse>('/datasets/' + encodeURIComponent(inspected.id) + '/coverage')
      .then(value => {
        if (active) setTrust(value);
      })
      .catch(reason => {
        if (active) setTrustError(reason.message);
      });
    return () => {
      active = false;
    };
  }, [inspected]);
  const [datasetsLoading, setDatasetsLoading] = useState(true);
  const load = useCallback(
    () => api.datasets().then(setDatasets).catch(e => setError(e.message)).finally(() => setDatasetsLoading(false)),
    [],
  );
  useEffect(() => {
    void load();
  }, [load]);
  async function importMT5() {
    setBusy(true);
    setError('');
    try {
      const d = (await api.importMt5(symbol, timeframe, 500)) as { rows: number };
      setMsg(`Imported ${d.rows} verified MT5 bars`);
      await load();
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function importBi5() {
    if (!file) return;
    setBusy(true);
    setMsg('');
    setError('');
    try {
      const d = await api.importBi5(symbol, day, file, hour);
      setMsg(`Imported ${d.tick_dataset.rows} source ticks, ${d.candle_rows} M5 bars`);
      await load();
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageHeading
        title="Market data library"
        action={
          <>
            <div className="page-links">
              <a href="#data-archive">Archives</a>
              <a href="#data-recorder">Recording</a>
              <a href="#data-imports">Imports</a>
              <a href="#data-catalog">Datasets</a>
            </div>
            <a className="btn btn-secondary" href="/catalog.html">
              Open fixed-point catalog
            </a>
          </>
        }
      />
      <div className="workspace-stack data-library">
        <YahooDaily venue="FX" />
        {error && <Notice tone="red">{error}</Notice>}
        {msg && <Success>{msg}</Success>}
        <div className="archive-tools" id="data-archive" tabIndex={-1}>
          <ForexCoverage
            openReplay={openReplay}
            imported={() => {
              void load();
              refresh();
            }}
          />
          <Card>
            <SectionTitle title="Register a reviewed local archive" />
            <p>
              Choose an EURUSD BI5 hour from 13 November 2025 (13:00 or 14:00 UTC), or the EURUSD or GBPUSD M5 BID Parquet
              partition from 13 November 2026. Each file is identified by checksum. To resume an interrupted import, choose the
              same file again.
            </p>
            <label className="field">
              Reviewed archive file
              <Input type="file" accept=".bi5,.parquet" onChange={e => setReviewedFile(e.target.files?.[0] ?? null)} />
            </label>
            <button className="btn btn-secondary" disabled={busy || !reviewedFile} onClick={() => void registerReviewed()}>
              Register or resume file
            </button>
          </Card>
        </div>
        {mt5Disabled && <Notice>{offlineMessage} Saved recordings and imports from local files are available.</Notice>}
        <DukascopyImport
          reload={async () => {
            await load();
            refresh();
          }}
        />
        <div id="data-recorder" className="workspace-stack" tabIndex={-1}>
          <QuoteRecorder onRecording={onRecording} />
          <ArchiveSmtWatch datasets={datasets} />
          <ArrivalPanel datasets={datasets} />
        </div>
        <Card>
          <SectionTitle eyebrow="PROVENANCE INSPECTION" title="Inspect archived candle coverage" />
          <label className="field">
            <span>Candle partition</span>
            <div className="select-wrap">
              <SelectControl
                value={inspected?.id ?? ''}
                onChange={event =>
                  setInspected(
                    datasets.find(item => item.id === event.target.value) ??
                      (initialDataset?.id === event.target.value ? initialDataset : undefined),
                  )
                }
              >
                <option value="">Choose a candle partition</option>
                {[...new Map([...(initialDataset ? [initialDataset] : []), ...datasets].map(item => [item.id, item])).values()]
                  .filter(item => item.kind === 'candles')
                  .map(item => (
                    <option key={item.id} value={item.id}>
                      {item.symbol} · {item.timeframe} · {item.id.slice(0, 12)}
                    </option>
                  ))}
              </SelectControl>
            </div>
          </label>
          {inspected?.timeframe && (
            <DataTrust data={trust} symbol={inspected.symbol} timeframe={inspected.timeframe as Timeframe} error={trustError} />
          )}
        </Card>
        <div id="data-imports" tabIndex={-1} className="two-column">
          <Card>
            <SectionTitle eyebrow="PRIMARY SOURCE" title="Import from MetaTrader 5" />
            <p className="muted">Read-only import of completed broker bars through the local Windows MT5 terminal.</p>
            <label className="field">
              <span>Instrument</span>
              <Select value={symbol} onChange={v => setSymbol(v as SymbolName)} options={['EURUSD', 'GBPUSD', 'USDJPY', 'XAUUSD']} />
            </label>
            <label className="field">
              <span>Timeframe</span>
              <Select value={timeframe} onChange={v => setTimeframe(v as Timeframe)} options={['M1', 'M3', 'M5', 'M15', 'M30', 'H1', 'H4', 'D1']} />
            </label>
            <button className="btn btn-primary full" disabled={busy || mt5Disabled} onClick={() => void importMT5()}>
              <ArrowDownToLine size={17} /> Import last 500 completed bars
            </button>
            <small className="muted">
              Requires MT5 terminal, connected broker account, MetaTrader5 package and pyarrow on Windows.
            </small>
          </Card>
          <Card>
            <SectionTitle eyebrow="SECONDARY SOURCE" title="Import Dukascopy .bi5" />
            <p className="muted">
              Import an existing daily or legacy hourly Dukascopy tick file. No paid bucket access is initiated.
            </p>
            <label className="field">
              <span>Source date (UTC)</span>
              <Input type="date" value={day} onChange={e => setDay(e.target.value)} />
            </label>
            <label className="field">
              <span>Legacy hourly file? Hour 0–23 (leave blank for daily)</span>
              <Input type="number" min="0" max="23" value={hour} onChange={e => setHour(e.target.value)} />
            </label>
            <label className="field">
              <span>Compressed .bi5 file</span>
              <Input type="file" accept=".bi5" onChange={e => setFile(e.target.files?.[0] || null)} />
            </label>
            <button className="btn btn-secondary full" disabled={!file || busy} onClick={() => void importBi5()}>
              <Upload size={17} /> Validate & import file
            </button>
            <small className="muted">
              Current Dukascopy documented bulk S3 access may incur requester-pays fees. Browser import is free after you obtain a
              file.
            </small>
          </Card>
        </div>
        <div id="data-catalog" tabIndex={-1}>
          <Card>
            <SectionTitle
              eyebrow="LOCAL ARCHIVE"
              title="Verified dataset catalog"
              action={<Badge tone="blue">{datasets.length} partitions</Badge>}
            />
            {datasetsLoading ? (
              <div className="loading-zone" role="status">
                <Spinner />
                <span>Loading dataset catalog…</span>
              </div>
            ) : (
              <div className="table-scroll" role="region" aria-label="Dataset partitions" tabIndex={0}>
                <table>
                  <thead>
                    <tr>
                      <th>SOURCE</th>
                      <th>INSTRUMENT</th>
                      <th>TYPE</th>
                      <th>TIMEFRAME</th>
                      <th>RECORDS</th>
                      <th>IMPORTED</th>
                    </tr>
                  </thead>
                  <tbody>
                    {datasets.map(d => (
                      <tr key={d.id}>
                        <td>
                          <Badge tone="blue">{d.provider}</Badge>
                        </td>
                        <td>
                          <strong>{d.symbol}</strong>
                        </td>
                        <td>{d.kind}</td>
                        <td>{d.timeframe || 'tick'}</td>
                        <td>{d.rows_count.toLocaleString()}</td>
                        <td>{formatDate(d.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {!datasets.length && (
                  <Empty
                    icon={<Database />}
                    title="No real datasets imported"
                    body="Add MT5 candles or a Dukascopy .bi5 file to begin persistent historical research."
                  />
                )}
              </div>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}

export default function DataLibraryPage(props: {
  onRecording: (key: string) => void;
  refresh: () => void;
  initialDataset?: Dataset;
  openReplay: (range: CandleRange) => void;
}) {
  return (
    <>
      <DataLibrary {...props} />
      <StatementReconciliation />
    </>
  );
}
