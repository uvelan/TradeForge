"""Historical models only. One regular day at a time, all prices in paise."""
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

FEATURES = (
    "log_ret_1",
    "log_ret_5",
    "log_ret_15",
    "intrabar_range",
    "rel_vol_20",
    "range_pos_15",
)


def examples(bars: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if not isinstance(bars, np.ndarray):
        raise TypeError("bars must be a numpy.ndarray")
    if bars.dtype != np.int64:
        raise TypeError("bars must have dtype int64")
    if bars.shape != (360, 6):
        raise ValueError("bars must have shape (360, 6)")

    open_p = bars[:, 1].astype(np.float64)
    high_p = bars[:, 2].astype(np.float64)
    low_p = bars[:, 3].astype(np.float64)
    close_p = bars[:, 4].astype(np.float64)
    vol_i = bars[:, 5]
    vol = vol_i.astype(np.float64)

    idx = np.arange(30, 345, 5, dtype=np.int64)
    # Use historical observations only for eligibility. A future gap cannot
    # change the input population. Resolve missing labels separately.
    vol_span = sliding_window_view(vol_i, 21)[idx - 20]
    idx = idx[np.all(vol_span > 0, axis=1)]

    c_i = close_p[idx]
    log_ret_1 = np.log(c_i / close_p[idx - 1])
    log_ret_5 = np.log(c_i / close_p[idx - 5])
    log_ret_15 = np.log(c_i / close_p[idx - 15])
    intrabar_range = (high_p[idx] - low_p[idx]) / c_i

    prev_vol_mean = sliding_window_view(vol, 20)[idx - 20].mean(axis=1)
    rel_vol_20 = vol[idx] / prev_vol_mean

    hi_15 = sliding_window_view(high_p, 15)[idx - 14].max(axis=1)
    lo_15 = sliding_window_view(low_p, 15)[idx - 14].min(axis=1)
    span_15 = hi_15 - lo_15
    safe_span = np.where(span_15 > 0.0, span_15, 1.0)
    range_pos_15 = np.where(span_15 > 0.0, (c_i - lo_15) / safe_span, 0.5)

    X = np.column_stack(
        (log_ret_1, log_ret_5, log_ret_15, intrabar_range, rel_vol_20, range_pos_15)
    ).astype(np.float64, copy=False)

    entry = open_p[idx + 1]
    exit_p = close_p[idx + 15]
    observed = (vol_i[idx + 1] > 0) & (vol_i[idx + 15] > 0)
    gross_bps = np.full(idx.size, np.nan)
    gross_bps[observed] = 10_000.0 * (exit_p[observed] - entry[observed]) / entry[observed]

    return X, gross_bps, idx


def split_days(day):
    unique_days, inverse = np.unique(day, return_inverse=True)
    n_days = unique_days.size
    if n_days < 60:
        raise ValueError(f"Expected at least 60 distinct days, got {n_days}")
    cut1 = (n_days * 70) // 100
    cut2 = (n_days * 85) // 100
    train_mask = inverse < cut1
    val_mask = (inverse >= cut1) & (inverse < cut2)
    test_mask = inverse >= cut2
    return train_mask, val_mask, test_mask


def selections(prob, days, symbols, minute, threshold):
    """Select before reading outcomes, one position per symbol at a time."""
    if not np.all(np.isfinite(prob)) or not 0 <= threshold <= 1:
        raise ValueError("Invalid probabilities")
    eligible = np.flatnonzero(prob >= threshold)
    order = np.lexsort((minute[eligible], symbols[eligible], days[eligible]))
    chosen = np.zeros(len(prob), dtype=bool)
    prior, next_minute = None, 0
    for i in eligible[order]:
        key = (days[i], symbols[i])
        if key != prior or minute[i] >= next_minute:
            chosen[i] = True
            prior, next_minute = key, minute[i] + 15
    return chosen
