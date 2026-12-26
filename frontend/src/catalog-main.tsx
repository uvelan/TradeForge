import {PriceView} from './PriceView';
import {chartTheme} from './chartTheme';
import {Input, SelectControl} from './FormControls';
import {SearchableDropdowns} from './SearchableDropdowns';
import {ContextHelp} from './ContextHelp';
import {ErrorBoundary} from './ErrorBoundary';
import './local-fonts.css';
import './scrollbars.css';
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Alert, Box, Button, Chip, CssBaseline, Paper, Stack, ThemeProvider, Typography, createTheme } from "@mui/material";
import { ArrowLeft } from "lucide-react";
import { CandlestickSeries, createChart } from "lightweight-charts";
import { chartPoints, timeframes, type Dataset, type Series, type Timeframe } from "./series";
import { chartTimeOptions, TimezoneProvider, useTimezone } from "./timezone";
import { CandleColorsProvider, useCandleColors } from "./candleColors";

const theme = createTheme({
  palette: {
    mode: "dark",
    background: { default: "#080f18", paper: "#111c2b" },
    primary: { main: "#36d6ad", contrastText: "#042920" },
    secondary: { main: "#60a5fa" },
    text: { primary: "#eef5fc", secondary: "#b2c5d8" },
    divider: "#1c2c3d",
  },
  typography: {
    fontFamily: '"DM Sans", system-ui, -apple-system, sans-serif',
    h4: { fontFamily: '"Space Grotesk", system-ui, sans-serif', letterSpacing: "-0.03em" },
    h6: { fontFamily: '"Space Grotesk", system-ui, sans-serif', letterSpacing: "-0.02em" },
  },
  shape: { borderRadius: 8 },
  components: {
    MuiPaper: {
      styleOverrides: {
        outlined: {
          backgroundColor: "#111c2b",
          borderColor: "#1c2c3d",
          borderRadius: 12,
        },
      },
    },
    MuiButton: {
      styleOverrides: {
        root: { minHeight: 44, textTransform: "none", fontWeight: 700 },
      },
    },
  },
});
async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) {
    const failure = await response.json().catch(() => null);
    throw new Error(typeof failure?.detail === "string" ? failure.detail : `Request failed (HTTP ${response.status})`);
  }
  return response.json() as Promise<T>;
}

function Chart({ series }: { series: Series }) {
  const container = useRef<HTMLDivElement>(null);
  const { zone } = useTimezone();
  const { up, down } = useCandleColors();
  useEffect(() => {
    if (!container.current) return;
    const format = chartTimeOptions(zone);
    const chart = createChart(container.current, {
      autoSize: true,
      ...chartTheme(container.current),
      rightPriceScale: { borderColor: "#1c2c3d" },
      timeScale: { borderColor: "#1c2c3d", timeVisible: true, tickMarkFormatter: format.tick },
      localization: { timeFormatter: format.crosshair },
    });
    const scale = series.dataset.price_scale;
    chart.addSeries(CandlestickSeries, {
      upColor: up, downColor: down, wickUpColor: up, wickDownColor: down, borderVisible: false,
      priceFormat: { type: "price", precision: Math.round(Math.log10(scale)), minMove: 1 / scale },
    }).setData(chartPoints(series));
    chart.timeScale().fitContent();
    return () => chart.remove();
  }, [series, zone, up, down]);
  return <Box ref={container} role="img" aria-label={`${series.dataset.symbol} ${series.dataset.timeframe} candlestick chart`} sx={{ height: "clamp(320px, 60vh, 640px)", borderRadius: 1, overflow: "hidden", border: "1px solid #1c2c3d" }} />;
}

function Terminal() {
  const { zone } = useTimezone();
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [series, setSeries] = useState<Series>();
  const [timeframe, setTimeframe] = useState<Timeframe>("M15");
  const [status, setStatus] = useState("CHECKING");
  const [symbol, setSymbol] = useState("EURUSD");
  const [start, setStart] = useState(new Date(Date.now() - 7 * 86400000).toISOString().slice(0, 10));
  const [end, setEnd] = useState(new Date().toISOString().slice(0, 10));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);

  async function open(id: string) {
    setSeries(await request<Series>(`/api/datasets/${id}`));
  }

  useEffect(() => {
    request<{ status: string }>("/api/mt5").then(data => setStatus(data.status)).catch(() => setStatus("UNAVAILABLE"));
    request<Dataset[]>("/api/datasets").then(async data => {
      setDatasets(data);
      if (data[0]) await open(data[0].id);
    }).catch(failure => setError(failure.message)).finally(() => setBusy(false));
  }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); }
    catch (failure) { setError(failure instanceof Error ? failure.message : "Request failed"); }
    finally { setBusy(false); }
  }

  async function createDataset(provider: "simulation" | "mt5", body: object) {
    const { id } = await request<{ id: string }>(`/api/datasets/${provider}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    setDatasets(await request<Dataset[]>("/api/datasets"));
    await open(id);
  }

  return <Box component="main" sx={{ maxWidth: 1440, mx: "auto", p: { xs: 2, md: 4 } }}>
    <Stack direction={{ xs: "column", sm: "row" }} sx={{ mb: 3, pb: 2, borderBottom: "1px solid #1c2c3d", justifyContent: "space-between", alignItems: { xs: "flex-start", sm: "center" }, gap: 2 }}>
      <Stack direction="row" sx={{ alignItems: "center", gap: 2, flexWrap: "wrap" }}>
        <Typography sx={{ fontFamily: '"Space Grotesk", sans-serif', fontWeight: 700, fontSize: 18, letterSpacing: "-0.02em" }}>
          Trade<Box component="span" sx={{ color: "#36d6ad" }}>Forge</Box>
        </Typography>
        <Typography sx={{ fontFamily: '"JetBrains Mono", monospace', fontSize: 12, color: "var(--tf-text-muted)" }}>FIXED-POINT CATALOG</Typography>
        <Button href="/" size="small" variant="text" startIcon={<ArrowLeft size={16} aria-hidden="true" />} sx={{ minHeight: 44, color: "#36d6ad" }}>Return to workspace</Button>
      </Stack>
      <Chip label={`MT5 ${status}`} color={status === "CONNECTED" ? "success" : "default"} variant="outlined" sx={{ fontFamily: '"JetBrains Mono", monospace', fontSize: 11 }} />
    </Stack>
    <Typography variant="h4" component="h1" sx={{ fontSize: "var(--tf-text-2xl)", mb: 1, fontWeight: 700 }}>Market terminal</Typography>
    <Typography color="text.secondary" sx={{ mb: 3, fontSize: 14 }}>Generate persisted synthetic EURUSD fixtures or import bounded MT5 history into fixed-point datasets.</Typography>
    {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}
    <Paper variant="outlined" sx={{ p: { xs: 2, md: 3 } }}>
      <Stack direction={{ xs: "column", sm: "row" }} className="catalog-fields" sx={{ mb: 3, gap: 2 }}>
        <label className="tf-field"><span id="timeframe">Timeframe</span>
          <SelectControl aria-labelledby="timeframe" value={timeframe} onChange={event => setTimeframe(event.target.value as Timeframe)}>
            {timeframes.map(value => <option key={value} value={value}>{value}</option>)}
          </SelectControl>
        </label>
        <Button disabled={busy} variant="contained" onClick={() => void run(() => createDataset("simulation", { timeframe }))}>Generate EURUSD simulation</Button>
        {datasets.length > 0 && <label className="tf-field"><span id="dataset">Saved dataset</span>
          <SelectControl disabled={busy} aria-labelledby="dataset" value={series?.dataset.id ?? ""} onChange={event => void run(() => open(event.target.value))}>
            {datasets.map(data => <option key={data.id} value={data.id}>{data.symbol} · {data.timeframe} · {data.provider} · {data.id.slice(0, 8)}</option>)}
          </SelectControl>
        </label>}
      </Stack>
      <Stack component="form" direction={{ xs: "column", md: "row" }} className="catalog-fields" sx={{ gap: 2, mb: 3 }}
        onSubmit={event => {
          event.preventDefault();
          void run(() => createDataset("mt5", {
            symbol: symbol.trim(), timeframe, start: Date.parse(start) / 1000, end: Date.parse(end) / 1000,
          }));
        }}>
        <label className="tf-field"><span>MT5 symbol</span><Input required value={symbol} onChange={event => setSymbol(event.target.value)}/></label>
        <label className="tf-field"><span>From (UTC)</span><Input required type="date" value={start} onChange={event => setStart(event.target.value)}/></label>
        <label className="tf-field"><span>Until (UTC, exclusive)</span><Input required type="date" value={end} onChange={event => setEnd(event.target.value)}/></label>
        <Button type="submit" disabled={busy || timeframes.indexOf(timeframe) > timeframes.indexOf("M30")} variant="outlined">Import MT5 candles</Button>
      </Stack>
      {series ? <>
        <Typography variant="h6" component="h2">{series.dataset.symbol} · {series.dataset.timeframe}</Typography>
        <Typography color="text.secondary" sx={{ mb: 2, fontFamily: '"JetBrains Mono", monospace', fontSize: 12 }}>{series.dataset.provider} / {series.dataset.feed} · {series.dataset.row_count} candles · {zone}</Typography>
        {series.dataset.validation_status === "VERIFIED_WITH_GAPS" && <Alert severity="info" sx={{ mb: 2 }}>
          Some requested intervals have no broker candles. The dataset may include market closures or missing history.
        </Alert>}
        <PriceView scope={"catalog."+series.dataset.symbol} label={series.dataset.symbol} digits={Math.round(Math.log10(series.dataset.price_scale))} bars={chartPoints(series).map(b=>({...b,time:Number(b.time)*1000}))}>
          <ErrorBoundary label="catalog chart" resetKey={series.dataset.id}><Chart series={series} /></ErrorBoundary>
        </PriceView>
      </> : <Typography color="text.secondary" sx={{ py: 10, textAlign: "center" }}>
        {busy ? "Loading datasets…" : "Generate simulated EURUSD candles to open the interactive chart."}
      </Typography>}
    </Paper>
  </Box>;
}

import './tokens.css';
import './formControls.css';

createRoot(document.getElementById("root")!).render(<ThemeProvider theme={theme}><CssBaseline /><TimezoneProvider><CandleColorsProvider>
  <ContextHelp/><SearchableDropdowns/><ErrorBoundary label="market catalog" fullPage><Terminal /></ErrorBoundary>
</CandleColorsProvider></TimezoneProvider></ThemeProvider>);
