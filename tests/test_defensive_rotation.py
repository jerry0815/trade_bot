"""Defensive-rotation selection (network-free)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backtest.strat_backtest import (MOMENTUM_LOOKBACK, defensive_momentum,
                                     get_current_defensive_rotation, select_defensive)

IDX = pd.bdate_range("2020-01-01", periods=300)


def _lin(a, b):
    return pd.Series(np.linspace(a, b, len(IDX)), index=IDX)


CASH = _lin(100, 102)


def test_momentum_is_a_full_lookback_return_and_nan_before():
    px = pd.DataFrame({"A": _lin(100, 400)})
    mom = defensive_momentum(px)["A"]
    assert mom.iloc[:MOMENTUM_LOOKBACK].isna().all()
    i = MOMENTUM_LOOKBACK + 10
    assert np.isclose(mom.iloc[i], px["A"].iloc[i] / px["A"].iloc[i - MOMENTUM_LOOKBACK] - 1)


def test_best_asset_wins_when_it_beats_cash():
    px = pd.DataFrame({"A": _lin(100, 130), "B": _lin(100, 90)})
    h = select_defensive(px, CASH)
    assert h.iloc[MOMENTUM_LOOKBACK - 1] == "SGOV" and h.iloc[-1] == "A"


def test_absolute_threshold_holds_cash_when_nothing_beats_it():
    px = pd.DataFrame({"A": _lin(100, 101), "B": _lin(100, 90)})
    assert select_defensive(px, CASH).iloc[-1] == "SGOV"
    assert select_defensive(px, CASH, abs_threshold=False).iloc[-1] == "A"


def test_missing_asset_is_excluded_not_zero():
    # All available assets are negative; a missing one must not win at "0%".
    px = pd.DataFrame({"A": _lin(100, 90), "B": np.nan}, index=IDX)
    assert select_defensive(px, None, abs_threshold=False).iloc[-1] == "A"


def _alternating(n_days, period):
    """Two assets trading the lead every `period` days by a small margin."""
    t = np.arange(n_days)
    wave = 0.0004 * np.sign(np.sin(2 * np.pi * t / (2 * period)))
    idx = pd.bdate_range("2020-01-01", periods=n_days)
    a = pd.Series(100 * np.cumprod(1 + 0.0003 + wave), index=idx)
    b = pd.Series(100 * np.cumprod(1 + 0.0003 - wave), index=idx)
    return pd.DataFrame({"A": a, "B": b})


def _switches(h):
    return int((h != h.shift()).iloc[1:].sum())


def test_monthly_and_hysteresis_reduce_switching():
    px = _alternating(800, 15)
    daily = _switches(select_defensive(px, None, abs_threshold=False))
    monthly = _switches(select_defensive(px, None, abs_threshold=False, rebalance="monthly"))
    sticky = _switches(select_defensive(px, None, abs_threshold=False, hysteresis=0.02))
    assert monthly < daily and sticky < daily


def test_monthly_only_changes_on_month_end():
    px = _alternating(800, 15)
    h = select_defensive(px, None, abs_threshold=False, rebalance="monthly")
    changed = h.index[(h != h.shift()).to_numpy() & (np.arange(len(h)) > 0)]
    month_end = h.index.to_series().groupby(h.index.to_period("M")).max()
    assert set(changed) <= set(month_end)


def test_live_wrapper_uses_adj_close_and_excludes_missing():
    flat = _lin(100, 100)
    frames = {
        "TLT": pd.DataFrame({"Close": flat, "Adj Close": _lin(100, 110)}),   # pays income
        "GLD": pd.DataFrame({"Close": _lin(100, 95), "Adj Close": _lin(100, 95)}),
        "SGOV": pd.DataFrame({"Close": flat, "Adj Close": CASH}),
    }
    data = pd.concat(frames, axis=1).swaplevel(axis=1)
    out = get_current_defensive_rotation(data)
    assert out["winner"] == "TLT"
    assert out["momentums"]["TLT"] > 0 and out["cash_momentum"] > 0
    assert set(out["excluded"]) == {"KMLM", "SHY"}


def test_monthly_live_last_row_is_not_a_decision_mid_month():
    # The first 126 rows warm up; a later mid-month leader change must not be
    # picked up on the last row unless that row is the month's last trading day.
    idx = pd.bdate_range("2021-01-04", "2021-09-15")
    n = len(idx)
    a = pd.Series(np.linspace(100, 140, n), index=idx)
    b = a.copy()
    b.iloc[-3:] = b.iloc[-3:] * 1.5                     # B jumps ahead on Sep 13-15
    h = select_defensive(pd.DataFrame({"A": a, "B": b}), None,
                         abs_threshold=False, rebalance="monthly")
    assert h.iloc[-1] == "A"                            # Sep 15 is not month-end
    h2 = select_defensive(pd.DataFrame({"A": a, "B": b}).loc[:"2021-08-31"], None,
                          abs_threshold=False, rebalance="monthly")
    assert h2.index[-1] == pd.Timestamp("2021-08-31")


def test_monthly_last_row_on_month_end_decides():
    idx = pd.bdate_range("2021-01-04", "2021-09-30")
    a = pd.Series(np.linspace(100, 140, len(idx)), index=idx)
    b = a.copy()
    b.iloc[-3:] = b.iloc[-3:] * 1.5
    h = select_defensive(pd.DataFrame({"A": a, "B": b}), None,
                         abs_threshold=False, rebalance="monthly")
    assert h.iloc[-1] == "B"                            # Sep 30 is the last trading day
