"""Availability-safe sector, market regime and bar VWAP features for cash research."""
import numpy as np

CONTEXT = (
    "vwap_gap",
    "vwap_slope_5m",
    "sector_ret_15m",
    "stock_vs_sector_15m",
    "sector_vs_broad_15m",
    "broad_ret_30m",
    "broad_rvol_15m",
    "market_regime",
)


def _safe_log(x):
    out = np.full(x.shape, np.nan, dtype=np.float64)
    np.log(x, out=out, where=np.isfinite(x) & (x > 0.0))
    return out


def _safe_div(num, den):
    out = np.full(num.shape, np.nan, dtype=np.float64)
    np.divide(num, den, out=out, where=np.isfinite(num) & np.isfinite(den) & (den != 0.0))
    return out


def context_features(bars, idx, sector, broad):
    idx = np.asarray(idx, dtype=np.int64)
    if (bars.shape != (360, 6) or np.shape(sector) != (360,) or np.shape(broad) != (360,)
            or idx.ndim != 1 or np.any((idx < 30) | (idx >= 360))):
        raise ValueError("Invalid session or feature index")
    high = bars[:, 2].astype(np.float64)
    low = bars[:, 3].astype(np.float64)
    close = bars[:, 4].astype(np.float64)
    vol = bars[:, 5].astype(np.float64)

    tp = (high + low + close) / 3.0
    valid = (vol > 0.0) & (close > 0.0) & (tp > 0.0)
    close_v = np.where(valid, close, np.nan)

    cum_pv = np.cumsum(np.where(valid, tp * vol, 0.0))
    cum_v = np.cumsum(np.where(valid, vol, 0.0))
    vwap = _safe_div(cum_pv, cum_v)

    vwap_gap = _safe_div(close_v[idx] - vwap[idx], vwap[idx])
    vwap_slope_5m = _safe_div(vwap[idx] - vwap[idx - 5], 5.0 * vwap[idx - 5])

    log_cls = _safe_log(close_v)
    log_sec = _safe_log(np.asarray(sector, dtype=np.float64))
    log_brd = _safe_log(np.asarray(broad, dtype=np.float64))

    stock_ret_15m = log_cls[idx] - log_cls[idx - 15]
    sector_ret_15m = log_sec[idx] - log_sec[idx - 15]
    broad_ret_15m = log_brd[idx] - log_brd[idx - 15]
    stock_vs_sector_15m = stock_ret_15m - sector_ret_15m
    sector_vs_broad_15m = sector_ret_15m - broad_ret_15m
    broad_ret_30m = log_brd[idx] - log_brd[idx - 30]

    r1 = np.empty(log_brd.shape[0], dtype=np.float64)
    r1[0] = np.nan
    r1[1:] = np.diff(log_brd)
    win = np.lib.stride_tricks.sliding_window_view(r1, 15)[idx - 14]
    broad_rvol_15m = np.sqrt(np.sum(win * win, axis=1))

    market_regime = _safe_div(broad_ret_30m, broad_rvol_15m * np.sqrt(2.0))

    return np.column_stack((
        vwap_gap,
        vwap_slope_5m,
        sector_ret_15m,
        stock_vs_sector_15m,
        sector_vs_broad_15m,
        broad_ret_30m,
        broad_rvol_15m,
        market_regime,
    )).astype(np.float64, copy=False)
