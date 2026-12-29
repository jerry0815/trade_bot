"""Unit tests for backtest/risk_metrics.py."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backtest.risk_metrics import (
    cagr_pct,
    compute_risk_dashboard,
    drawdown_pct_series,
    era_cash_rate_series,
    extract_local_drawdown_events,
    extract_underwater_episodes,
    rolling_window_risk,
    short_term_tail_risk,
    ulcer_index_pct,
    ulcer_performance_index,
    whipsaw_years,
)


def _bdate_series(values, start="2020-01-01"):
    idx = pd.bdate_range(start=start, periods=len(values))
    return pd.Series(values, index=idx, dtype=float)


def test_monotonic_equity_has_zero_drawdown_and_zero_ulcer():
    eq = _bdate_series(np.linspace(100.0, 200.0, 253))
    dd = drawdown_pct_series(eq)
    assert (dd == 0.0).all()
    assert ulcer_index_pct(eq) == pytest.approx(0.0)
    assert np.isnan(ulcer_performance_index(eq))
    assert extract_underwater_episodes(eq) == []
    assert cagr_pct(eq) == pytest.approx(100.0, rel=1e-6)


def test_ulcer_index_and_upi_exact_math():
    # Values: 100, 80 (-20%), 90 (-10%), 100 (0%), 110 (0%)
    # Drawdowns (%): [0, -20, -10, 0, 0] -> RMS = sqrt((400 + 100) / 5) = 10.0
    eq = _bdate_series([100.0, 80.0, 90.0, 100.0, 110.0])
    assert ulcer_index_pct(eq) == pytest.approx(10.0, rel=1e-9)

    cagr = cagr_pct(eq)
    assert ulcer_performance_index(eq, rf_annual_pct=0.0) == pytest.approx(cagr / 10.0)
    assert ulcer_performance_index(eq, rf_annual_pct=4.0) == pytest.approx((cagr - 4.0) / 10.0)


def test_underwater_episodes_sorted_and_unrecovered_flagged():
    # Episode 1: 100 -> 80 (-20%) -> recovers at idx 3 (100)
    # Episode 2: 120 -> 60 (-50%) -> ends at 90 (unrecovered)
    vals = [100.0, 80.0, 90.0, 100.0, 120.0, 60.0, 90.0]
    eq = _bdate_series(vals)
    eps = extract_underwater_episodes(eq)
    assert len(eps) == 2

    # Deepest first (-50% unrecovered)
    assert eps[0]["depth_pct"] == pytest.approx(-50.0)
    assert eps[0]["recovered"] is False
    assert eps[0]["recovery_date"] is None
    assert eps[0]["peak_to_trough_days"] == 1
    assert eps[0]["total_underwater_days"] == 2

    # Second episode (-20% recovered)
    assert eps[1]["depth_pct"] == pytest.approx(-20.0)
    assert eps[1]["recovered"] is True
    assert eps[1]["recovery_date"] == eq.index[3]
    assert eps[1]["peak_to_trough_days"] == 1
    assert eps[1]["total_underwater_days"] == 3


def test_local_drawdown_events_capture_crash_inside_long_underwater():
    # Simulate a 2000 crash (-80%) that stays below ATH through 2008,
    # with a secondary 50% crash in 2008 (from local peak 50 -> trough 25).
    idx = pd.bdate_range("2000-01-03", "2009-12-31")
    vals = np.full(len(idx), 50.0)
    vals[0] = 100.0
    # 2000 crash to 20
    vals[(idx >= "2000-03-01") & (idx <= "2002-10-01")] = 20.0
    # Partial recovery to 50 by 2007 (still below 100 ATH!)
    vals[(idx > "2002-10-01") & (idx < "2008-06-01")] = 50.0
    # 2008 crash from 50 -> 25 (-50% local, still inside the single ATH episode)
    vals[(idx >= "2008-06-01") & (idx <= "2009-03-01")] = 25.0
    eq = pd.Series(vals, index=idx)

    ath_eps = extract_underwater_episodes(eq)
    assert len(ath_eps) == 1  # 2008 is swallowed in strict ATH mode

    local_eps = extract_local_drawdown_events(
        eq,
        windows=[
            ("Dot-com", "2000-01-01", "2003-01-01"),
            ("GFC", "2007-09-01", "2009-06-01"),
        ],
    )
    by_name = {e["event"]: e for e in local_eps}
    assert by_name["Dot-com"]["depth_pct"] == pytest.approx(-80.0)
    assert by_name["GFC"]["depth_pct"] == pytest.approx(-50.0)


def test_rolling_21d_catches_mid_month_crash_split_across_calendar_months():
    # Crash of ~36% split across Feb 19 -> Mar 20 (~21 trading days):
    # -20% in late Feb, -20% in early Mar -> calendar months see -20% each,
    # while rolling 21-trading-day sees the combined -36% shock!
    idx = pd.bdate_range("2019-01-02", "2020-06-30")
    vals = np.full(len(idx), 100.0)
    feb_crash = idx >= "2020-02-20"
    mar_crash = idx >= "2020-03-10"
    rebound = idx >= "2020-03-25"
    vals[feb_crash] = 80.0
    vals[mar_crash] = 64.0
    vals[rebound] = 85.0
    eq = pd.Series(vals, index=idx)

    tail = short_term_tail_risk(eq, alpha=0.05)
    assert tail["month_worst_pct"] == pytest.approx(-20.0, abs=1e-6)
    assert tail["roll21_worst_pct"] == pytest.approx(-36.0, abs=1e-6)
    assert tail["roll21_worst_pct"] < tail["month_worst_pct"]


def test_whipsaw_years_counts_negative_strategy_during_positive_benchmark():
    idx = pd.bdate_range("2018-01-02", "2022-12-30")
    # Year-end levels:
    # 2018: strat 100, bench 100 (base year)
    # 2019: strat 120 (+20%), bench 120 (+20%) -> both up
    # 2020: strat 108 (-10%), bench 132 (+10%) -> WHIPSAW #1
    # 2021: strat  97.2 (-10%), bench 118.8 (-10%) -> both down (not whipsaw)
    # 2022: strat  87.48 (-10%), bench 130.68 (+10%) -> WHIPSAW #2
    strat = pd.Series(100.0, index=idx)
    bench = pd.Series(100.0, index=idx)
    for yr, s_val, b_val in [
        (2019, 120.0, 120.0),
        (2020, 108.0, 132.0),
        (2021, 97.2, 118.8),
        (2022, 87.48, 130.68),
    ]:
        strat.loc[idx.year == yr] = s_val
        bench.loc[idx.year == yr] = b_val

    ws = whipsaw_years(strat, bench)
    assert ws["total_years"] == 4
    assert ws["negative_years"] == 3
    assert ws["whipsaw_count"] == 2
    assert ws["whipsaw_rate_pct"] == pytest.approx(50.0)
    assert [r["year"] for r in ws["whipsaw_records"]] == [2020, 2022]


def test_rolling_window_risk_and_dashboard_integration():
    # 7 years of smooth +10%/yr with one brief -25% dip in year 3
    idx = pd.bdate_range("2015-01-02", "2022-12-30")
    t = np.arange(len(idx)) / 252.0
    vals = 100.0 * (1.10 ** t)
    dip = (idx >= "2018-06-01") & (idx <= "2018-07-01")
    vals[dip] *= 0.75
    eq = pd.Series(vals, index=idx)

    r5 = rolling_window_risk(eq, window_years=5)
    assert r5 is not None
    assert r5["n_windows"] > 20
    assert r5["mdd_median_pct"] < -20.0
    assert r5["prob_loss_pct"] == 0.0
    assert rolling_window_risk(eq, window_years=10) is None

    rf = era_cash_rate_series(eq.index)
    dash = compute_risk_dashboard(eq, rf_series=rf, benchmark_equity=eq, rolling_years=(1, 5, 10))
    assert dash["cagr_pct"] == pytest.approx(10.0, abs=0.6)
    assert dash["max_dd_pct"] < -24.0
    assert dash["ulcer_index_pct"] > 0.0
    assert dash["upi_excess"] < dash["upi_rf0"]
    assert dash["rolling"][5] is not None
    assert dash["rolling"][10] is None
    assert dash["whipsaw"]["whipsaw_count"] == 0
    assert not np.isnan(dash["cer_5y_g2"])
    assert dash["cer_5y_g3"] <= dash["cer_5y_g2"] + 1e-9
    assert dash["omega_4pct"] > 1.0


def test_crra_cer_penalizes_volatility_and_increases_penalty_with_gamma():
    from backtest.risk_metrics import crra_cer_annual_pct, omega_ratio, blend_equity_curves

    # Smooth 10%/yr -> CER equals ~10% regardless of gamma
    idx = pd.bdate_range("2015-01-02", "2023-12-29")
    t = np.arange(len(idx)) / 252.0
    smooth = pd.Series(100.0 * (1.10 ** t), index=idx)
    c1 = crra_cer_annual_pct(smooth, gamma=1.0, horizon_years=5)
    c3 = crra_cer_annual_pct(smooth, gamma=3.0, horizon_years=5)
    assert c1 == pytest.approx(c3, abs=0.15)
    assert omega_ratio(smooth, threshold_annual_pct=4.0) == float("inf")

    # Volatile path with same rough drift -> higher gamma gives strictly lower CER
    rng = np.random.default_rng(42)
    rets = rng.normal(0.0005, 0.02, len(idx))
    noisy = pd.Series(100.0 * np.cumprod(1.0 + rets), index=idx)
    nc1 = crra_cer_annual_pct(noisy, gamma=1.0, horizon_years=5)
    nc2 = crra_cer_annual_pct(noisy, gamma=2.0, horizon_years=5)
    nc4 = crra_cer_annual_pct(noisy, gamma=4.0, horizon_years=5)
    assert nc1 > nc2 > nc4
    assert omega_ratio(noisy, threshold_annual_pct=4.0) > 0.0

    # 50/50 blend of identical curves reproduces the curve exactly
    blended = blend_equity_curves(smooth, smooth, weight_a=0.5, initial_fund=100.0)
    assert blended.iloc[-1] == pytest.approx(smooth.iloc[-1], rel=1e-6)

