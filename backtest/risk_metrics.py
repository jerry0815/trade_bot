"""
Reusable multi-dimensional risk metrics module for trade_bot backtests.

Implements the revised 4-dimension risk dashboard designed to evaluate
leveraged trend-following strategies beyond single-point MDD / Calmar:

1. Typical lived risk:
   - Rolling 5-year (and 1y/3y/10y) MDD distribution (median, P10, worst)
   - Rolling 5-year Max DD vs Initial Capital (principal loss perspective)
   - Top-N independent ATH-to-ATH underwater episodes AND local-regime crash
     drawdowns (so multi-year underwater stretches like 2000-2013 don't hide
     subsequent crashes like 2008 GFC)
2. Pain-duration efficiency:
   - Ulcer Index (RMS of daily percentage drawdowns)
   - UPI (raw CAGR / UI) and Martin Ratio ((CAGR - Rf) / UI)
   - Time spent below -20%, -30%, -50% drawdown thresholds
3. Endurance / holding limit:
   - Longest recovery time (max underwater duration) + Top-N durations
   - Rolling 5-year loss probability and P5 annualized CAGR
   - Whipsaw years (calendar years with strategy < 0 while benchmark > 0)
4. Short-term extreme shock:
   - Rolling 21-trading-day CVaR 5% & worst 21d (avoids calendar-month
     boundary splits like Feb 19 - Mar 20, 2020)
   - Calendar-month CVaR 5% & worst month (for reference)
   - Daily tail shock: daily CVaR 1%, worst day, count of days < -10% / -15%

All metrics accept a daily equity curve (pd.Series with DatetimeIndex) produced
by Backtester._run_portfolio_math() or any external strategy backtest.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252

# Named historical episodes combining classic crashes AND sideways/whipsaw
# regimes where leveraged trend rules suffer silent decay or V-turn whipsaws.
DEFAULT_REGIME_WINDOWS: list[tuple[str, str, str]] = [
    ("1987 Black Monday",   "1987-08-01", "1988-06-01"),
    ("1990 Gulf Recession", "1990-06-01", "1991-01-01"),
    ("1998 LTCM",           "1998-06-01", "1998-12-01"),
    ("2000-02 Dot-com",     "2000-01-01", "2003-03-01"),
    ("2004-06 Sideways",    "2004-01-01", "2006-10-01"),
    ("2007-09 GFC",         "2007-09-01", "2009-06-01"),
    ("2011 Euro Debt",      "2011-04-01", "2011-12-01"),
    ("2015-16 Chop",        "2015-07-01", "2016-06-01"),
    ("2018 Q4",             "2018-08-01", "2019-03-01"),
    ("2020 COVID",          "2020-02-01", "2020-06-01"),
    ("2022 Rate Shock",     "2021-11-01", "2023-04-01"),
    ("2024-25 Tariff/Chop", "2024-07-01", "2025-07-01"),
    ("2026 Chop",           "2025-12-31", "2026-12-31"),
]


def era_cash_rate_series(index: pd.DatetimeIndex) -> pd.Series:
    """Annualized money-market cash yield matching Backtester (BR * 0.8)."""
    years = index.year
    conditions = [
        years < 1990,
        years < 2000,
        years < 2008,
        years < 2016,
        years < 2022,
        years >= 2022,
    ]
    choices = [0.09, 0.055, 0.04, 0.005, 0.015, 0.05]
    return pd.Series(np.select(conditions, choices, default=0.05) * 0.8, index=index)


def drawdown_pct_series(equity: pd.Series) -> pd.Series:
    """Running peak-to-trough percentage drawdown series (<= 0, in percent)."""
    eq = equity.dropna()
    if eq.empty:
        return pd.Series(dtype=float)
    peak = eq.cummax()
    return (eq / peak - 1.0) * 100.0


def cagr_pct(equity: pd.Series) -> float:
    """Annualized compound growth rate (in percent) using 252 trading days/yr."""
    eq = equity.dropna()
    if len(eq) < 2 or eq.iloc[0] <= 0 or eq.iloc[-1] <= 0:
        return float("nan")
    n_days = len(eq) - 1
    years = n_days / TRADING_DAYS_PER_YEAR
    return float(((eq.iloc[-1] / eq.iloc[0]) ** (1.0 / years) - 1.0) * 100.0)


def ulcer_index_pct(equity: pd.Series) -> float:
    """Ulcer Index in percentage points: RMS of daily percentage drawdowns."""
    dd = drawdown_pct_series(equity)
    if dd.empty:
        return float("nan")
    return float(np.sqrt(np.mean(dd.to_numpy(dtype=float) ** 2)))


def ulcer_performance_index(
    equity: pd.Series,
    rf_annual_pct: float = 0.0,
) -> float:
    """Ulcer Performance Index / Martin Ratio: (CAGR% - Rf%) / Ulcer Index%."""
    ui = ulcer_index_pct(equity)
    if np.isnan(ui) or ui <= 0:
        return float("nan")
    return float((cagr_pct(equity) - rf_annual_pct) / ui)


def extract_underwater_episodes(equity: pd.Series) -> list[dict]:
    """Extract non-overlapping ATH-to-ATH underwater episodes, sorted deepest first.

    Caveat: if a strategy stays below its prior all-time high across multiple
    separate market crashes (e.g. 2000-2013), strict ATH episodes merge them
    into one entry. Pair with extract_local_drawdown_events() to avoid blind spots.
    """
    eq = equity.dropna()
    if len(eq) < 2:
        return []
    dd_vals = drawdown_pct_series(eq).to_numpy(dtype=float)
    dates = eq.index
    n = len(eq)

    episodes: list[dict] = []
    i = 0
    while i < n:
        if dd_vals[i] < 0.0:
            peak_idx = max(0, i - 1)
            j = i
            while j < n and dd_vals[j] < 0.0:
                j += 1
            seg = dd_vals[peak_idx:j]
            rel_trough = int(np.argmin(seg))
            trough_idx = peak_idx + rel_trough
            recovered = j < n
            rec_idx = j if recovered else n - 1
            episodes.append({
                "peak_date": dates[peak_idx],
                "trough_date": dates[trough_idx],
                "recovery_date": dates[rec_idx] if recovered else None,
                "depth_pct": float(seg[rel_trough]),
                "peak_to_trough_days": int(trough_idx - peak_idx),
                "total_underwater_days": int(rec_idx - peak_idx),
                "total_underwater_years": float((dates[rec_idx] - dates[peak_idx]).days / 365.25),
                "recovered": recovered,
            })
            i = j
        else:
            i += 1

    episodes.sort(key=lambda ep: ep["depth_pct"])
    return episodes


def extract_local_drawdown_events(
    equity: pd.Series,
    windows: list[tuple[str, str, str]] = DEFAULT_REGIME_WINDOWS,
) -> list[dict]:
    """Local peak-to-trough decline within each named market window.

    Measures each historical crash or sideways grind independently of whether
    the strategy had recovered from an earlier all-time high.
    """
    eq = equity.dropna()
    out: list[dict] = []
    for name, start, end in windows:
        sub = eq.loc[start:end]
        if len(sub) < 5:
            continue
        dd = drawdown_pct_series(sub)
        trough_dt = dd.idxmin()
        depth = float(dd.loc[trough_dt])
        peak_dt = sub.loc[:trough_dt].idxmax()
        out.append({
            "event": name,
            "peak_date": peak_dt,
            "trough_date": trough_dt,
            "depth_pct": depth,
        })
    return out


def rolling_window_risk(
    equity: pd.Series,
    window_years: int = 5,
    step_months: int = 1,
) -> dict | None:
    """Monthly-stepped rolling horizon risk & return distribution.

    Note: monthly-stepped windows overlap heavily and are not independent
    statistical draws; use medians and tail quantiles as descriptive lived
    experience rather than independent sample counts.
    """
    eq = equity.dropna()
    if len(eq) < 2:
        return None
    end_limit = eq.index[-1] - pd.DateOffset(years=window_years)
    if end_limit < eq.index[0]:
        return None

    starts = pd.date_range(start=eq.index[0], end=end_limit, freq=pd.DateOffset(months=step_months))
    min_bars = int(window_years * 240)

    mdds: list[float] = []
    dd_inits: list[float] = []
    cagrs: list[float] = []

    for sd in starts:
        ed = sd + pd.DateOffset(years=window_years)
        sub = eq.loc[sd:ed]
        if len(sub) < min_bars:
            continue
        vals = sub.to_numpy(dtype=float)
        if vals[0] <= 0 or vals[-1] <= 0:
            continue
        peaks = np.maximum.accumulate(vals)
        dd = (vals / peaks - 1.0) * 100.0
        mdds.append(float(dd.min()))
        dd_inits.append(float((vals.min() / vals[0] - 1.0) * 100.0))
        sub_yrs = (len(vals) - 1) / TRADING_DAYS_PER_YEAR
        cagrs.append(float(((vals[-1] / vals[0]) ** (1.0 / sub_yrs) - 1.0) * 100.0))

    if not mdds:
        return None

    mdds_arr = np.asarray(mdds, dtype=float)
    ddi_arr = np.asarray(dd_inits, dtype=float)
    cagr_arr = np.asarray(cagrs, dtype=float)

    return {
        "window_years": window_years,
        "n_windows": int(len(mdds_arr)),
        "mdd_median_pct": float(np.median(mdds_arr)),
        "mdd_mean_pct": float(np.mean(mdds_arr)),
        "mdd_p10_pct": float(np.percentile(mdds_arr, 10)),
        "mdd_p05_pct": float(np.percentile(mdds_arr, 5)),
        "mdd_worst_pct": float(np.min(mdds_arr)),
        "dd_vs_init_median_pct": float(np.median(ddi_arr)),
        "dd_vs_init_p05_pct": float(np.percentile(ddi_arr, 5)),
        "dd_vs_init_worst_pct": float(np.min(ddi_arr)),
        "prob_loss_pct": float(np.mean(cagr_arr < 0.0) * 100.0),
        "cagr_p05_pct": float(np.percentile(cagr_arr, 5)),
        "cagr_p10_pct": float(np.percentile(cagr_arr, 10)),
        "cagr_median_pct": float(np.median(cagr_arr)),
        "cagr_worst_pct": float(np.min(cagr_arr)),
    }


def _cvar_left(series: pd.Series, alpha: float) -> tuple[float, float]:
    """Return (VaR_pct, CVaR_pct) on the left alpha tail of a percentage return series."""
    vals = series.dropna().to_numpy(dtype=float)
    if vals.size == 0:
        return float("nan"), float("nan")
    var = float(np.percentile(vals, alpha * 100.0))
    tail = vals[vals <= var]
    cvar = float(tail.mean()) if tail.size > 0 else var
    return var, cvar


def short_term_tail_risk(equity: pd.Series, alpha: float = 0.05) -> dict:
    """Short-term tail risk: rolling 21-trading-day, calendar-month, and daily shocks."""
    eq = equity.dropna()
    daily_pct = eq.pct_change().dropna() * 100.0

    # Calendar month returns
    monthly_eq = eq.resample("ME").last().dropna()
    month_pct = monthly_eq.pct_change().dropna() * 100.0
    m_var, m_cvar = _cvar_left(month_pct, alpha)
    m_worst = float(month_pct.min()) if not month_pct.empty else float("nan")
    m_worst_date = month_pct.idxmin().strftime("%Y-%m") if not month_pct.empty else "n/a"

    # Rolling 21-trading-day (~1 month) returns — immune to calendar-month split bias
    roll21_pct = (eq / eq.shift(21) - 1.0).dropna() * 100.0
    r21_var, r21_cvar = _cvar_left(roll21_pct, alpha)
    r21_worst = float(roll21_pct.min()) if not roll21_pct.empty else float("nan")
    r21_worst_date = roll21_pct.idxmin().strftime("%Y-%m-%d") if not roll21_pct.empty else "n/a"

    # Daily tail (1% CVaR + extreme down-day counts)
    d_var1, d_cvar1 = _cvar_left(daily_pct, 0.01)
    d_worst = float(daily_pct.min()) if not daily_pct.empty else float("nan")
    d_worst_date = daily_pct.idxmin().strftime("%Y-%m-%d") if not daily_pct.empty else "n/a"

    return {
        "alpha": alpha,
        "month_var_pct": m_var,
        "month_cvar_pct": m_cvar,
        "month_worst_pct": m_worst,
        "month_worst_date": m_worst_date,
        "roll21_var_pct": r21_var,
        "roll21_cvar_pct": r21_cvar,
        "roll21_worst_pct": r21_worst,
        "roll21_worst_date": r21_worst_date,
        "daily_var1_pct": d_var1,
        "daily_cvar1_pct": d_cvar1,
        "daily_worst_pct": d_worst,
        "daily_worst_date": d_worst_date,
        "days_below_minus10": int((daily_pct < -10.0).sum()),
        "days_below_minus15": int((daily_pct < -15.0).sum()),
        "daily_skew": float(daily_pct.skew()) if len(daily_pct) >= 3 else float("nan"),
        "daily_excess_kurtosis": float(daily_pct.kurt()) if len(daily_pct) >= 4 else float("nan"),
    }


def whipsaw_years(equity: pd.Series, benchmark_equity: pd.Series) -> dict:
    """Calendar-year relative pain: years strategy lost money while benchmark rose."""
    s_ann = equity.dropna().resample("YE").last().pct_change().dropna() * 100.0
    b_ann = benchmark_equity.dropna().resample("YE").last().pct_change().dropna() * 100.0
    df = pd.DataFrame({"strategy": s_ann, "benchmark": b_ann}).dropna()
    if df.empty:
        return {
            "total_years": 0,
            "negative_years": 0,
            "whipsaw_count": 0,
            "whipsaw_rate_pct": 0.0,
            "whipsaw_records": [],
        }
    ws = df[(df["strategy"] < 0.0) & (df["benchmark"] > 0.0)]
    records = [
        {
            "year": int(dt.year),
            "strategy_pct": float(row["strategy"]),
            "benchmark_pct": float(row["benchmark"]),
        }
        for dt, row in ws.iterrows()
    ]
    return {
        "total_years": int(len(df)),
        "negative_years": int((df["strategy"] < 0.0).sum()),
        "whipsaw_count": int(len(ws)),
        "whipsaw_rate_pct": float(len(ws) / len(df) * 100.0),
        "whipsaw_records": records,
    }


def crra_cer_annual_pct(
    equity: pd.Series,
    gamma: float = 2.0,
    horizon_years: int = 5,
    step_months: int = 1,
) -> float:
    """Empirical CRRA Certainty Equivalent annualized return (%) on rolling wealth multiples.

    Translates a volatile, fat-tailed return distribution into the risk-free
    annualized return a CRRA investor with risk aversion ``gamma`` values equally:
      - gamma = 1: log-wealth / Kelly maximizer (pure geometric growth)
      - gamma = 2: aggressive growth investor who wants compensated risk
      - gamma = 3: typical rational long-term investor
      - gamma = 4+: conservative / drawdown-sensitive investor
    """
    eq = equity.dropna()
    if len(eq) < 2:
        return float("nan")
    end_limit = eq.index[-1] - pd.DateOffset(years=horizon_years)
    if end_limit < eq.index[0]:
        return float("nan")

    starts = pd.date_range(start=eq.index[0], end=end_limit, freq=pd.DateOffset(months=step_months))
    min_bars = int(horizon_years * 240)
    mults: list[float] = []
    for sd in starts:
        sub = eq.loc[sd: sd + pd.DateOffset(years=horizon_years)]
        if len(sub) >= min_bars and sub.iloc[0] > 0 and sub.iloc[-1] > 0:
            mults.append(float(sub.iloc[-1] / sub.iloc[0]))
    if not mults:
        return float("nan")

    w = np.asarray(mults, dtype=float)
    if abs(gamma - 1.0) < 1e-9:
        ce_mult = float(np.exp(np.mean(np.log(w))))
    else:
        ce_mult = float(np.mean(w ** (1.0 - gamma)) ** (1.0 / (1.0 - gamma)))
    return float((ce_mult ** (1.0 / horizon_years) - 1.0) * 100.0)


def omega_ratio(equity: pd.Series, threshold_annual_pct: float = 4.0) -> float:
    """Monthly Omega ratio relative to an annualized return threshold (%)."""
    eq = equity.dropna()
    if len(eq) < 2:
        return float("nan")
    m_ret = eq.resample("ME").last().dropna().pct_change().dropna().to_numpy(dtype=float)
    if m_ret.size == 0:
        return float("nan")
    thr_m = (1.0 + threshold_annual_pct / 100.0) ** (1.0 / 12.0) - 1.0
    diff = m_ret - thr_m
    gains = float(np.maximum(diff, 0.0).sum())
    losses = float(np.maximum(-diff, 0.0).sum())
    if losses == 0.0:
        return float("inf") if gains > 0.0 else float("nan")
    return float(gains / losses)


def blend_equity_curves(
    eq_a: pd.Series,
    eq_b: pd.Series,
    weight_a: float = 0.5,
    initial_fund: float = 10000.0,
) -> pd.Series:
    """Combine two daily equity curves with monthly rebalancing (no lookahead)."""
    aligned = pd.DataFrame({"a": eq_a, "b": eq_b}).dropna()
    if aligned.empty:
        return pd.Series(dtype=float)
    r_a = aligned["a"].pct_change().fillna(0.0).to_numpy(dtype=float)
    r_b = aligned["b"].pct_change().fillna(0.0).to_numpy(dtype=float)
    dates = aligned.index
    months = dates.month

    w_a = initial_fund * weight_a
    w_b = initial_fund * (1.0 - weight_a)
    out = np.empty(len(dates), dtype=float)
    prev_m = months[0]
    for i in range(len(dates)):
        if months[i] != prev_m:
            total = w_a + w_b
            w_a = total * weight_a
            w_b = total * (1.0 - weight_a)
            prev_m = months[i]
        w_a *= (1.0 + r_a[i])
        w_b *= (1.0 + r_b[i])
        out[i] = w_a + w_b
    return pd.Series(out, index=dates)


def compute_risk_dashboard(
    equity: pd.Series,
    rf_series: pd.Series | None = None,
    benchmark_equity: pd.Series | None = None,
    rolling_years: tuple[int, ...] = (1, 3, 5, 10),
    regime_windows: list[tuple[str, str, str]] = DEFAULT_REGIME_WINDOWS,
) -> dict:
    """Compute the complete revised 4-dimension risk dashboard for an equity curve."""
    eq = equity.dropna()
    daily_ret = eq.pct_change().dropna()
    cagr = cagr_pct(eq)
    ann_vol = float(daily_ret.std() * np.sqrt(TRADING_DAYS_PER_YEAR) * 100.0) if len(daily_ret) > 1 else float("nan")
    sharpe_rf0 = (
        float((daily_ret.mean() / daily_ret.std()) * np.sqrt(TRADING_DAYS_PER_YEAR))
        if len(daily_ret) > 1 and daily_ret.std() > 0
        else float("nan")
    )
    semi_dev = float(np.sqrt(np.mean(np.minimum(daily_ret.to_numpy(dtype=float), 0.0) ** 2)) * np.sqrt(TRADING_DAYS_PER_YEAR))
    sortino_rf0 = float((daily_ret.mean() * TRADING_DAYS_PER_YEAR) / semi_dev) if semi_dev > 0 else float("nan")

    dd = drawdown_pct_series(eq)
    max_dd = float(dd.min()) if not dd.empty else float("nan")
    calmar = float(cagr / abs(max_dd)) if max_dd < 0 else float("nan")

    ui = ulcer_index_pct(eq)
    upi_rf0 = ulcer_performance_index(eq, rf_annual_pct=0.0)

    if rf_series is not None and not daily_ret.empty:
        rf_aligned = rf_series.reindex(daily_ret.index).ffill().bfill()
        avg_rf_pct = float(rf_aligned.mean() * 100.0)
        excess_daily = daily_ret - rf_aligned / TRADING_DAYS_PER_YEAR
        sharpe_excess = (
            float((excess_daily.mean() / excess_daily.std()) * np.sqrt(TRADING_DAYS_PER_YEAR))
            if excess_daily.std() > 0
            else float("nan")
        )
        upi_excess = ulcer_performance_index(eq, rf_annual_pct=avg_rf_pct)
    else:
        avg_rf_pct = 0.0
        sharpe_excess = sharpe_rf0
        upi_excess = upi_rf0

    episodes = extract_underwater_episodes(eq)
    max_uw_years = max((ep["total_underwater_years"] for ep in episodes), default=0.0)
    max_uw_days = max((ep["total_underwater_days"] for ep in episodes), default=0)

    rolling = {
        w: rolling_window_risk(eq, window_years=w)
        for w in rolling_years
    }

    return {
        "start_date": eq.index[0].strftime("%Y-%m-%d") if not eq.empty else "n/a",
        "end_date": eq.index[-1].strftime("%Y-%m-%d") if not eq.empty else "n/a",
        "n_days": int(len(daily_ret)),
        "cagr_pct": cagr,
        "ann_vol_pct": ann_vol,
        "sharpe_rf0": sharpe_rf0,
        "sharpe_excess": sharpe_excess,
        "sortino_rf0": sortino_rf0,
        "avg_rf_pct": avg_rf_pct,
        "max_dd_pct": max_dd,
        "calmar": calmar,
        "ulcer_index_pct": ui,
        "upi_rf0": upi_rf0,
        "upi_excess": upi_excess,
        "cer_5y_g2": crra_cer_annual_pct(eq, gamma=2.0, horizon_years=5),
        "cer_5y_g3": crra_cer_annual_pct(eq, gamma=3.0, horizon_years=5),
        "omega_4pct": omega_ratio(eq, threshold_annual_pct=4.0),
        "max_underwater_years": max_uw_years,
        "max_underwater_days": max_uw_days,
        "pct_time_underwater": float((dd < 0.0).mean() * 100.0) if not dd.empty else 0.0,
        "pct_time_dd_ge20": float((dd <= -20.0).mean() * 100.0) if not dd.empty else 0.0,
        "pct_time_dd_ge30": float((dd <= -30.0).mean() * 100.0) if not dd.empty else 0.0,
        "pct_time_dd_ge50": float((dd <= -50.0).mean() * 100.0) if not dd.empty else 0.0,
        "underwater_episodes": episodes,
        "local_events": extract_local_drawdown_events(eq, windows=regime_windows),
        "rolling": rolling,
        "tail_risk": short_term_tail_risk(eq, alpha=0.05),
        "whipsaw": whipsaw_years(eq, benchmark_equity) if benchmark_equity is not None else None,
    }
