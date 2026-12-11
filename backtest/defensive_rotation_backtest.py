"""Proxy-extended backtest of the defensive rotation (tax-advantaged account).

While the trend strategy is out of TQQQ, the 401k/IRA sleeve holds the defensive
asset picked by the shared rule `select_defensive` in `backtest/strat_backtest.py`
(the same function `get_current_defensive_rotation` uses live): the best 126-day
total return (adjusted prices) of KMLM / TLT / GLD / SHY, optionally gated by an
absolute floor (the winner must beat cash = SGOV over the same 126 days), a monthly
rebalance and a switching band (hysteresis).

The real ETFs are short-lived (KMLM from 2020), so each is spliced onto a longer
mutual-fund / futures proxy, validated by daily-return correlation against the real
ETF. Cash ("hold SGOV", also the absolute floor) is SGOV (2020-05) spliced onto BIL
(1-3 mo T-bills, 2007-05) and, before that, a ^IRX 13-week T-bill accrual.

All prices are dividend-adjusted ("Adj Close"). The earlier version of this script
used price-only "Close", which dropped every coupon / T-bill distribution: the
"hold SGOV" benchmark earned ~0% and TLT/SHY lost their interest. That setup is
kept here only as the "old (price-only)" row so the correction is visible.

Rows are computed on the production allocation (config D: dual-signal + 8%/60d
trailing stop, reconstructed TQQQ). A D + A2 row (staged exit: keep 1/3 TQQQ for up
to 20 days after an exit, the sleeve gets 1 - f) is the live 401k allocation.

Honest limits: managed futures (KMLM) has no proxy before 2007 and RYMTX tracks
KMLM only loosely, so the 4-asset result is evidence-limited. No trading costs.
See `docs/strategies/defensive-rotation.md`. Requires network.

    python -m backtest.defensive_rotation_backtest            # prints markdown
    python -m backtest.defensive_rotation_backtest --write    # also writes
        backtest/defensive_rotation_backtest_output.md
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backtest.strat_backtest import (CASH_TICKER, partial_exit,  # noqa: E402
                                     select_defensive)

# real ETF -> longer-history proxy
PROXY = {"TLT": "VUSTX", "GLD": "GC=F", "SHY": "VFISX", "KMLM": "RYMTX"}
FLAT_CASH = 0.045            # the old Sharpe hurdle / flat-cash assumption
IRX_EXPENSE = 0.0009         # T-bill ETF expense ratio applied to the ^IRX accrual
OUTPUT = Path(__file__).with_name("defensive_rotation_backtest_output.md")

# name -> select_defensive kwargs (abs floor uses the spliced cash series)
VARIANTS = {
    "daily, no floor (old rule)": dict(abs_threshold=False),
    "+ abs floor, daily": dict(abs_threshold=True),
    "+ abs floor, monthly": dict(abs_threshold=True, rebalance="monthly"),
    "+ abs floor, hysteresis 2pp": dict(abs_threshold=True, hysteresis=0.02),
    "+ abs floor, monthly + hyst 2pp": dict(abs_threshold=True, rebalance="monthly",
                                            hysteresis=0.02),
}
RECOMMENDED = "+ abs floor, monthly"

_CACHE: dict[str, pd.DataFrame] = {}


def _raw(ticker: str) -> pd.DataFrame:
    if ticker not in _CACHE:
        from options._net import download
        d = download(ticker, start="1985-01-01", end=None)
        if isinstance(d.columns, pd.MultiIndex):
            d.columns = d.columns.get_level_values(0)
        _CACHE[ticker] = d
    return _CACHE[ticker]


def _price(ticker: str, index, adjusted: bool = True) -> pd.Series:
    """Adj Close (total return) or, for the legacy row only, price-only Close."""
    d = _raw(ticker)
    col = "Adj Close" if adjusted and "Adj Close" in d.columns else "Close"
    return d[col].reindex(index)


def _splice(primary: pd.Series, *fallbacks: pd.Series) -> pd.Series:
    """Daily returns of the first series where available, else the next ones;
    returned as a price index starting where any data starts."""
    r = primary.pct_change()
    for fb in fallbacks:
        r = r.where(r.notna(), fb.pct_change() if fb is not None else np.nan)
    return (1 + r.fillna(0)).cumprod().where(r.notna().cummax())


def spliced_prices(assets, index, adjusted: bool = True) -> tuple[pd.DataFrame, dict]:
    """(spliced price per asset, {asset: proxy-vs-real daily-return corr})."""
    out, val = {}, {}
    for a in assets:
        real, prox = _price(a, index, adjusted), _price(PROXY[a], index, adjusted)
        rr, pr = real.pct_change(), prox.pct_change()
        ov = rr.notna() & pr.notna()
        val[a] = float(np.corrcoef(rr[ov], pr[ov])[0, 1]) if ov.sum() > 2 else float("nan")
        out[a] = _splice(real, prox)
    return pd.DataFrame(out), val


def irx_cash(index) -> pd.Series:
    """T-bill price index accrued from ^IRX (13-week yield), less an ETF fee."""
    y = _raw("^IRX")["Close"].reindex(index).ffill() / 100.0
    r = (y - IRX_EXPENSE) / 252
    return (1 + r.shift(1).fillna(0)).cumprod().where(y.notna().cummax())


def cash_prices(index, adjusted: bool = True, legacy: bool = False) -> pd.Series:
    """'Hold SGOV' price index. Corrected: SGOV <- BIL <- ^IRX accrual (adjusted).
    legacy=True reproduces the old SGOV <- VFISX splice (price-only when
    adjusted=False)."""
    sg = _price("SGOV", index, adjusted)
    if legacy:
        return _splice(sg, _price("VFISX", index, adjusted))
    return _splice(sg, _price("BIL", index, adjusted), irx_cash(index))


def sleeve_returns(px: pd.DataFrame, cash: pd.Series, holding: pd.Series) -> pd.Series:
    """Daily return of the holding decided at the previous close."""
    rets = pd.concat([px, cash.rename(CASH_TICKER)], axis=1).pct_change()
    held = holding.shift(1).fillna(CASH_TICKER)
    out = pd.Series(0.0, index=px.index)
    for a in rets.columns:
        m = held == a
        out[m] = rets[a][m]
    return out.fillna(0.0)


def switches(holding: pd.Series, out_frac: pd.Series) -> dict:
    """(i) changes of the rotation winner on any day; (ii) trades the account makes:
    changes of the held asset on consecutive days the sleeve is held (out_frac > 0)."""
    held = holding.shift(1)
    chg = (held != held.shift(1)) & held.shift(1).notna()
    out = out_frac > 0
    trade = chg & out & out.shift(1, fill_value=False)
    yrs = (holding.index[-1] - holding.index[0]).days / 365.25
    per_year = chg.groupby(holding.index.year).sum()
    return {"winner_py": chg.sum() / yrs, "winner_max_year": int(per_year.max()),
            "trade_py": trade.sum() / yrs,
            "trade_max_year": int(trade.groupby(holding.index.year).sum().max())}


def metrics(ret: pd.Series, rf: pd.Series) -> dict:
    """CAGR %, MaxDD %, Sharpe vs flat 4.5% (old convention), Sharpe vs the realized
    cash series (excess over T-bills; the primary one) and rf=0 Sharpe."""
    nav = (1 + ret).cumprod()
    yrs = (ret.index[-1] - ret.index[0]).days / 365.25
    ann = np.sqrt(252)
    return {"cagr": (nav.iloc[-1] ** (1 / yrs) - 1) * 100,
            "mdd": (nav / nav.cummax() - 1).min() * 100,
            "sh_flat": (ret.mean() - FLAT_CASH / 252) / ret.std() * ann,
            "sh_cash": (ret - rf).mean() / (ret - rf).std() * ann,
            "sh_0": ret.mean() / ret.std() * ann}


def _ann(r: pd.Series) -> float:
    return ((1 + r).prod() ** (252 / max(len(r), 1)) - 1) * 100


def run_window(assets, start, in_market, tqqq_ret) -> dict:
    idx = in_market.index
    f_d = in_market.astype(float)                       # config D: 0/1
    f_a2 = pd.Series(partial_exit(in_market.values), index=idx)   # D + A2

    def combine(f, sleeve):
        return f * tqqq_ret + (1 - f) * sleeve

    px_adj, val = spliced_prices(assets, idx, adjusted=True)
    px_old, _ = spliced_prices(assets, idx, adjusted=False)
    cash = cash_prices(idx)
    cash_old = cash_prices(idx, adjusted=False, legacy=True)
    cash_vf_adj = cash_prices(idx, adjusted=True, legacy=True)
    mask = (idx >= pd.Timestamp(start)) & px_adj.notna().all(axis=1) & cash.notna()
    rf = cash.pct_change().fillna(0)[mask]               # realized T-bill return
    out_d = (1 - f_d)[mask]

    res = {"validation": val, "window": (idx[mask][0], idx[mask][-1]),
           "out_share": float(out_d.mean()), "rows": [], "a2_rows": []}

    def add(rows, label, f, px, csh, kwargs, ret_rf):
        hold = select_defensive(px, csh, **kwargs)
        sleeve = sleeve_returns(px, csh, hold)
        bench = combine(f, csh.pct_change().fillna(0))[mask]
        rot = combine(f, sleeve)[mask]
        rows.append({"label": label, "sgov": metrics(bench, ret_rf), "rot": metrics(rot, ret_rf),
                     "sw": switches(hold[mask], (1 - f)[mask])})

    # old buggy setup, as originally documented: price-only, SGOV<-VFISX, no floor
    add(res["rows"], "old: price-only Close, daily, no floor", f_d, px_old, cash_old,
        VARIANTS["daily, no floor (old rule)"], rf)
    for name, kw in VARIANTS.items():
        add(res["rows"], name, f_d, px_adj, cash, kw, rf)
    for name in ("daily, no floor (old rule)", RECOMMENDED):
        add(res["a2_rows"], name, f_a2, px_adj, cash, VARIANTS[name], rf)

    # cash sanity checks: realized annual return while out of TQQQ
    out_days = (f_d[mask] == 0)
    flat = combine(f_d, pd.Series(FLAT_CASH / 252, index=idx))[mask]
    zero = combine(f_d, pd.Series(0.0, index=idx))[mask]
    res["cash_check"] = {
        "corrected SGOV<-BIL<-^IRX (Adj Close)": _ann(rf[out_days]),
        "old SGOV<-VFISX, price-only Close": _ann(cash_old.pct_change().fillna(0)[mask][out_days]),
        "SGOV<-VFISX, Adj Close": _ann(cash_vf_adj.pct_change().fillna(0)[mask][out_days]),
    }
    res["d_flat"], res["d_zero"] = metrics(flat, rf), metrics(zero, rf)
    return res


def _row(r) -> str:
    s, o = r["sgov"], r["rot"]
    sw = r["sw"]
    return (f"| {r['label']} | {s['cagr']:.1f} / {s['mdd']:.1f} / {s['sh_cash']:.2f} "
            f"| {o['cagr']:.1f} / {o['mdd']:.1f} / {o['sh_cash']:.2f} "
            f"| **{o['cagr'] - s['cagr']:+.1f}** | {o['mdd'] - s['mdd']:+.1f} "
            f"| {o['sh_cash'] - s['sh_cash']:+.2f} | {o['sh_flat'] - s['sh_flat']:+.2f} "
            f"| {o['sh_0'] - s['sh_0']:+.2f} "
            f"| {sw['winner_py']:.1f} (max {sw['winner_max_year']}) "
            f"| {sw['trade_py']:.1f} (max {sw['trade_max_year']}) |")


def report(results) -> str:
    end = max(r["window"][1] for _, r in results)
    L = [f"# Defensive rotation backtest (data through {end.date()})", "",
         "Generated by `python -m backtest.defensive_rotation_backtest --write`.",
         "Allocation: config D (dual-signal + 8%/60d trailing stop) on reconstructed "
         "TQQQ; the sleeve is held only while out of TQQQ. Holding decided at close t "
         "earns day t+1. Cash = SGOV <- BIL (2007-05) <- ^IRX accrual "
         f"(less {IRX_EXPENSE*100:.2f}%/yr). Adjusted prices except the `old` row. "
         "No trading costs.", "",
         "Cells: CAGR % / MaxDD % / Sharpe (excess over the realized cash series). "
         "Δ = rotation − hold SGOV. ΔSh(4.5%) = old convention (excess over a flat "
         "4.5%), ΔSh(rf0) = no risk-free. Switches/yr: (i) winner changes on any day, "
         "(ii) trades the account makes (held-asset changes while out of TQQQ); "
         "max = worst calendar year (partial first/last years included).", ""]
    hdr = ("| Variant | out = hold SGOV | out = rotation | ΔCAGR | ΔMaxDD | ΔSharpe "
           "| ΔSh(4.5%) | ΔSh(rf0) | (i) winner sw/yr | (ii) trades/yr |\n"
           "| :-- | :-- | :-- | --: | --: | --: | --: | --: | --: | --: |")
    for label, r in results:
        a, b = r["window"]
        L += [f"## {label} ({a.date()} .. {b.date()}, out of TQQQ {r['out_share']*100:.0f}% "
              "of days)", "",
              "Proxy corr vs real ETF: " + ", ".join(
                  f"{k} {v:.2f}" for k, v in r["validation"].items()), "",
              "### Config D (primary)", "", hdr] + [_row(x) for x in r["rows"]]
        L += ["", "### D + A2 (live 401k allocation; sleeve weight = 1 − f)", "", hdr]
        L += [_row(x) for x in r["a2_rows"]]
        L += ["", "### Cash sanity check", "",
              "Annualized return of the cash series on D's out-of-market days:", ""]
        L += [f"- {k}: {v:.2f}%/yr" for k, v in r["cash_check"].items()]
        df, dz = r["d_flat"], r["d_zero"]
        L += [f"- D with flat {FLAT_CASH*100:.1f}% cash: CAGR {df['cagr']:.1f}% / MaxDD "
              f"{df['mdd']:.1f}%; with 0% cash: CAGR {dz['cagr']:.1f}% / MaxDD {dz['mdd']:.1f}%",
              ""]
    return "\n".join(L)


def main(write: bool = False):  # pragma: no cover - network + long-running
    from options.production_sleeve import production_weight
    from options.reconstruct_tqqq import prepare_extended_data

    data = prepare_extended_data(start="1990-01-01", end=None)
    in_market = production_weight(data.index) > 0
    tqqq_ret = data["Close"].pct_change().fillna(0)

    results = []
    for assets, start, label in [
        (["TLT", "GLD", "SHY"], "2000-09-01", "3-asset (TLT/GLD/SHY), proxy to 2000"),
        (["KMLM", "TLT", "GLD", "SHY"], "2007-04-01", "4-asset (KMLM/TLT/GLD/SHY), proxy to 2007"),
    ]:
        results.append((label, run_window(assets, start, in_market, tqqq_ret)))
    md = report(results)
    print(md)
    if write:
        OUTPUT.write_text(md + "\n")
    return results


if __name__ == "__main__":  # pragma: no cover
    main(write="--write" in sys.argv)
