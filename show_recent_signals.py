"""Print historical holding blocks for the production StagedExitDualSignal
strategy (D + A2 for tax-advantaged, C + A2 for taxable) alongside the
126-day defensive rotation winner.

Network-free for core index signals (uses committed data/ snapshots); defensive
ETFs are downloaded in memory only (persist=False) so data/ stays clean.
"""
import argparse

import numpy as np
import pandas as pd

from backtest.strat_backtest import (
    StagedExitDualSignal,
    get_cached_data,
    prep_base_indicators,
)


def _return_splice(primary: pd.Series, proxy: pd.Series) -> pd.Series:
    """Splice primary ETF price series backward using proxy daily returns."""
    first_valid = primary.first_valid_index()
    if first_valid is None:
        return proxy.copy()
    out = primary.copy()
    proxy_rets = proxy.pct_change().fillna(0.0)
    pre_idx = out.index[out.index < first_valid]
    if len(pre_idx) > 0:
        # Walk backward from first_valid using proxy returns so there is no
        # artificial price jump at the ETF's inception date.
        anchor = float(out.loc[first_valid])
        rel = (1.0 + proxy_rets.loc[pre_idx.union(pd.Index([first_valid]))]).cumprod()
        out.loc[pre_idx] = anchor * (rel.loc[pre_idx] / float(rel.loc[first_valid]))
    return out


def _defensive_winners(index: pd.DatetimeIndex) -> pd.Series:
    """Compute lagged 126-day momentum winner across KMLM / TLT / GLD / SHY."""
    tickers = ("KMLM", "RYMTX", "TLT", "VUSTX", "GLD", "SHY")
    prices = pd.DataFrame(index=index)
    for t in tickers:
        df = get_cached_data(t, persist=False)
        if not df.empty:
            col = "Adj Close" if "Adj Close" in df.columns else "Close"
            prices[t] = df[col].reindex(index).ffill()
        else:
            prices[t] = np.nan

    series = {
        "KMLM": _return_splice(prices["KMLM"], prices["RYMTX"]),
        "TLT": _return_splice(prices["TLT"], prices["VUSTX"]),
        "GLD": prices["GLD"],
        "SHY": prices["SHY"],
    }
    mom_df = pd.DataFrame({k: s.pct_change(126) for k, s in series.items()})
    return mom_df.idxmax(axis=1).shift(1).fillna("SHY")


def show_recent_holdings(account: str = "tax-advantaged", start: str = "1999-01-01"):
    base_df = prep_base_indicators(get_cached_data("^NDX"), get_cached_data("^VIX")["Close"])
    kwargs = dict(sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                  leverage=3.0, keep=1 / 3, hold=20)
    if account == "tax-advantaged":
        kwargs.update(trailing_stop_pct=0.08, trailing_stop_cooldown_days=60)
        label = "D + A2 (tax-advantaged)"
    else:
        label = "C + A2 (taxable)"

    strat = StagedExitDualSignal(**kwargs)
    sig_df = strat.generate_signals(base_df)[0]

    best_asset = _defensive_winners(sig_df.index)
    results = pd.DataFrame({
        "a2_fraction": sig_df["a2_fraction"],
        "Defensive_Winner": best_asset,
    }, index=sig_df.index)
    if start:
        results = results.loc[results.index >= start]

    first_dt = results.index[0].strftime("%Y-%m-%d")
    last_dt = results.index[-1].strftime("%Y-%m-%d")
    print(f"=== Portfolio Holdings — {label} ({first_dt} to {last_dt}) ===")

    current_holding = None
    block_start = None
    prev_date = None

    for date, row in results.iterrows():
        frac = float(row["a2_fraction"])
        if frac >= 1.0 - 1e-9:
            holding = "TQQQ 100% (Long Equities)"
        elif frac > 1e-9:
            holding = f"TQQQ 1/3 + DEFENSIVE 2/3 -> {row['Defensive_Winner']} (A2 window)"
        else:
            holding = f"DEFENSIVE 100% -> {row['Defensive_Winner']}"

        if holding != current_holding:
            if current_holding is not None:
                print(f"{block_start.strftime('%Y-%m-%d')} to {prev_date.strftime('%Y-%m-%d')} : Held {current_holding}")
            current_holding = holding
            block_start = date
        prev_date = date

    if current_holding is not None:
        print(f"{block_start.strftime('%Y-%m-%d')} to {last_dt} : Held {current_holding}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Show historical holdings blocks for production strategy.")
    ap.add_argument("--account", choices=("tax-advantaged", "taxable"), default="tax-advantaged")
    ap.add_argument("--start", default="1999-01-01", help="Start date YYYY-MM-DD (empty for full history)")
    args = ap.parse_args()
    show_recent_holdings(account=args.account, start=args.start)
