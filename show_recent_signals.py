"""Print the holdings history of one account under the live rules.

Tax-advantaged (default) = D + A2 with the defensive rotation; taxable =
C + A2 parking the sold part in SGOV. Same strategy parameters, asset list,
cash floor and turnover policy as bot.py (imported from there), so this
script cannot drift from the live report.

Needs network: downloads fresh index and defensive-asset history (in memory
only, nothing is written to data/).

    python show_recent_signals.py [--account 401k|taxable] [--start 1999-01-01]
"""
import argparse

import pandas as pd

from backtest.strat_backtest import (CASH_TICKER, DEFENSIVE_ASSETS, get_cached_data,
                                     get_cached_signals, select_defensive)
from bot import (ROTATION_POLICY, TAXABLE_DEFENSIVE, _frac_label, make_account_strategy,
                 refresh_live_index_data, rotation_policy_text)

# Older funds with the same exposure, used only before the ETF existed.
PROXIES = {"KMLM": "RYMTX", "TLT": "VUSTX", CASH_TICKER: "BIL"}


def _adj_close(ticker):
    df = get_cached_data(ticker, refresh=True, persist=False)
    if df.empty:
        return pd.Series(dtype=float, name=ticker)
    col = "Adj Close" if "Adj Close" in df.columns else "Close"
    return df[col].dropna().rename(ticker)


def spliced_adj_close(ticker):
    """Adjusted price of ticker, extended back with its proxy's daily returns
    (chained, so there is no level jump at the splice)."""
    s = _adj_close(ticker)
    proxy = PROXIES.get(ticker)
    if proxy is None or s.empty:
        return s
    p = _adj_close(proxy)
    p = p[p.index < s.index[0]]
    if p.empty:
        return s
    # Rescale the proxy so its last day matches the ETF's first price: the
    # splice day reads as a 0% return instead of a level jump.
    scaled = p / p.iloc[-1] * s.iloc[0]
    return pd.concat([scaled, s]).rename(ticker)


def defensive_history():
    """Defensive holding per execution day (decided on the prior close)."""
    px = pd.DataFrame({t: spliced_adj_close(t) for t in DEFENSIVE_ASSETS})
    cash = spliced_adj_close(CASH_TICKER)
    px = px.dropna(how="all")
    decided = select_defensive(px, cash.reindex(px.index), **ROTATION_POLICY)
    return decided.shift(1).fillna(CASH_TICKER)


def holding_label(frac, defensive, leveraged="TQQQ"):
    if frac >= 1.0 - 1e-9:
        return f"100% {leveraged}"
    if frac <= 1e-9:
        return f"100% {defensive}"
    return f"{_frac_label(frac)} {leveraged} + {_frac_label(1 - frac)} {defensive}"


def show_recent_holdings(account="401k", start="1999-01-01"):
    refresh_live_index_data()
    strat = make_account_strategy(trailing_stop=(account == "401k"))
    df, _ = strat.generate_signals(get_cached_signals("^NDX", strat.sma_window))
    frac = df["a2_fraction"]

    if account == "401k":
        defensive = defensive_history().reindex(frac.index).ffill().fillna(CASH_TICKER)
        title = (f"Tax-advantaged account: D + A2, defensive rotation over "
                 f"{'/'.join(DEFENSIVE_ASSETS)} vs {CASH_TICKER} ({rotation_policy_text()})")
    else:
        defensive = pd.Series(TAXABLE_DEFENSIVE, index=frac.index)
        title = f"Taxable account: C + A2, out of TQQQ held in {TAXABLE_DEFENSIVE}"

    held = pd.Series([holding_label(f, d) for f, d in zip(frac, defensive)], index=frac.index)
    held = held[held.index >= pd.Timestamp(start)]
    if held.empty:
        print("No data in range.")
        return

    print(f"=== {title} ===")
    print(f"=== Holdings by execution day, {held.index[0]:%Y-%m-%d} to {held.index[-1]:%Y-%m-%d} "
          f"(proxies before inception: {', '.join(f'{k}<-{v}' for k, v in PROXIES.items())}) ===")
    blocks = (held != held.shift()).cumsum()
    groups = list(held.groupby(blocks))
    for n, (_, g) in enumerate(groups):
        end = "PRESENT   " if n == len(groups) - 1 else f"{g.index[-1]:%Y-%m-%d}"
        print(f"{g.index[0]:%Y-%m-%d} to {end} ({len(g):>4}d): {g.iloc[0]}")
    print("Tonight's action for the next open: run `python bot.py`.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--account", choices=("401k", "taxable"), default="401k")
    ap.add_argument("--start", default="1999-01-01")
    args = ap.parse_args()
    show_recent_holdings(args.account, args.start)
