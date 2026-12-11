import requests
import os
from fractions import Fraction
import pandas as pd
import sys
# Ensure Windows terminal doesn't crash when printing emojis
if sys.stdout.encoding.lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

from backtest.strat_backtest import (CASH_TICKER, DEFENSIVE_ASSETS, MOMENTUM_LOOKBACK,
                                     SMATrendFollowing, StagedExitDualSignal, _download_with_retry,
                                     get_current_defensive_rotation, get_cached_data)

# Live defensive-rotation turnover policy (tax-advantaged account only),
# passed as **ROTATION_POLICY to the shared rule (select_defensive /
# get_current_defensive_rotation). Single source of truth for the bot and
# show_recent_signals.py.
ROTATION_POLICY = dict(abs_threshold=True, rebalance="monthly", hysteresis=0.0)

# The taxable account parks whatever is out of TQQQ in T-bills and never
# rotates: rotating realizes short-term gains, and GLD is taxed at the
# collectibles rate.
TAXABLE_DEFENSIVE = CASH_TICKER
TAXABLE_DEFENSIVE_NOTE = (f"{TAXABLE_DEFENSIVE} always — no rotation in a taxable account "
                          f"(switching realizes short-term gains; GLD is taxed as a collectible)")

# DualSignalAgreement reads ^NDX/^GSPC (and ^VIX) through get_cached_data, which
# prefers the committed data/*.csv snapshot. That snapshot is frozen at the date
# it was saved, so a live report must re-download these every run or the
# recommended action and trailing stop are computed on stale prices.
LIVE_INDEX_TICKERS = ("^NDX", "^GSPC", "^VIX")


def refresh_live_index_data():
    for ticker in LIVE_INDEX_TICKERS:
        get_cached_data(ticker, refresh=True, persist=False)

def _frac_label(x):
    """1/3 -> "1/3", 1.0 -> "100%"; keeps the report readable for any keep."""
    if x >= 1.0 - 1e-9:
        return "100%"
    return str(Fraction(x).limit_denominator(12))


def a2_action_text(stats, leveraged_ticker="TQQQ"):
    """Headline for one account under the A2 staged exit: the trade (if any)
    at the next open and the A2 day counter as of that open."""
    keep, hold = stats["a2_keep"], stats["a2_hold"]
    k = stats["a2_day_next"]
    kept, sold = _frac_label(keep), _frac_label(1 - keep)
    # After a trailing-stop exit, the stop's cooldown (60d) outlasts the A2
    # window, so a re-entry inside it is impossible and the last 1/3 is
    # always sold on day 20 — say that instead of "buy back if re-enters".
    ts = stats.get("trailing_stop") or {}
    cd = ts.get("cooldown_left")
    stop_blocks = (ts.get("state") in ("triggered", "cooldown") and cd is not None
                   and cd >= hold - 1 - max(k, 0))
    window_tail = (f"stop cooldown blocks re-entry, remaining {kept} sold on day {hold}"
                   if stop_blocks else "buy back to full if the signal re-enters")
    return {
        "full":    f"Hold 100% {leveraged_ticker}",
        "entry":   f"Entry signal — BUY 100% {leveraged_ticker} at next open",
        "exit":    f"Exit signal — SELL {sold} at next open, keep {kept} (A2 day 0/{hold})",
        "window":  f"A2 day {k}/{hold} — holding {kept}; {window_tail}",
        "rebuy":   "Signal re-entered — BUY back to full at next open (A2 ends)",
        "final":   f"A2 day {hold}/{hold} — SELL the remaining {kept} at next open",
        "cash":    "In cash",
        # Only reachable with keep == 0 / a partial entry: not used by A2's
        # defaults, but keep the report from crashing if the config changes.
        "sell_all":      "Exit signal — SELL ALL at next open",
        "partial_entry": f"BUY to {_frac_label(stats['a2_fraction_next'])} at next open",
    }[stats["a2_state"]]


def format_account_action(label, stats, leveraged_ticker="TQQQ", defensive=CASH_TICKER,
                          defensive_note=None):
    """One RECOMMENDED ACTION entry: the A2 headline, the target exposure for
    the next open, and the pre-A2 base signal it is derived from. Whatever is
    not in the leveraged ticker (the sold part) goes to this account's
    defensive holding; defensive_note (why that holding) is printed whenever
    part of the account is out of the leveraged ticker."""
    tag = " 🔄 (trade at next open)" if stats["signal_changed"] else ""
    f_next, f_today = stats["a2_fraction_next"], stats["a2_fraction_today"]
    target = f"{_frac_label(f_next)} {leveraged_ticker}" if f_next > 1e-9 else "0% (cash)"
    if f_next < 1.0 - 1e-9:
        rest = "rest" if f_next > 1e-9 else "all"
        target += f", {rest} in {defensive}"
    today = _frac_label(f_today) if f_today > 1e-9 else "0%"
    note = (f"\n  Defensive holding: {defensive_note}"
            if defensive_note and f_next < 1.0 - 1e-9 else "")
    return (
        f"• {label}: **{a2_action_text(stats, leveraged_ticker)}**{tag}\n"
        f"  Target at next open: {target} (today: {today}) | "
        f"Base signal: {stats['base_action']}{note}\n"
        f"  {signal_duration_text(stats)}"
    )


def _pct(x):
    return "n/a (no data)" if x is None else f"{x*100:+.2f}%"


def rotation_policy_text(policy=None):
    """Short description of the turnover policy, e.g. "monthly rebalance"."""
    policy = ROTATION_POLICY if policy is None else policy
    parts = [{"daily": "daily re-pick", "monthly": "monthly rebalance"}[policy.get("rebalance", "daily")]]
    if policy.get("hysteresis", 0.0) > 0:
        parts.append(f"switch only on a {policy['hysteresis']*100:g}pp lead")
    if not policy.get("abs_threshold", True):
        parts.append("no cash floor")
    return ", ".join(parts)


def rotation_holding_note(rot, cash_ticker=CASH_TICKER):
    """Tax-advantaged account's defensive holding and why, from the
    get_current_defensive_rotation result."""
    moms, cash_mom, winner = rot["momentums"], rot["cash_momentum"], rot["winner"]
    top = max(moms, key=moms.get) if moms else None
    if winner == cash_ticker:
        if top is None:
            return f"{cash_ticker} — no defensive asset data"
        if cash_mom is not None and moms[top] <= cash_mom:
            return f"{cash_ticker} — nothing beat cash"
        return (f"{cash_ticker} — kept until the switching rule is met "
                f"({rotation_policy_text()}; top today: {top})")
    if top is not None and winner != top:
        return (f"{winner} — rotation holding, kept until the switching rule is met "
                f"({rotation_policy_text()}; top today: {top})")
    return f"{winner} — rotation winner (best {MOMENTUM_LOOKBACK}d total return, beats {cash_ticker})"


def format_defensive_section(rot, assets=DEFENSIVE_ASSETS, cash_ticker=CASH_TICKER):
    """ASSET ALLOCATION lines for the defensive side: the rotation's
    momentums (adjusted total return), the cash floor, the 401k winner and
    the taxable account's fixed holding."""
    moms = rot["momentums"]
    lines = [f"• Defensive rotation (tax-advantaged account only) — "
             f"{MOMENTUM_LOOKBACK}-day total return, adjusted, {rotation_policy_text()}:"]
    width = max(len(t) for t in (*assets, cash_ticker)) + 1
    for t in assets:
        lines.append(f"  - {t + ':':<{width}} {_pct(moms.get(t))}")
    floor = "cash floor" if rot["cash_momentum"] is not None else "cash floor not applied"
    lines.append(f"  - {cash_ticker + ':':<{width}} {_pct(rot['cash_momentum'])} ({floor})")
    lines.append(f"  → Tax-advantaged holds: **{rotation_holding_note(rot, cash_ticker)}**")
    lines.append(f"• Taxable account holds: **{TAXABLE_DEFENSIVE_NOTE}**")
    return "\n".join(lines)


def signal_duration_text(stats):
    """How long this account's own signal (pre-A2 dual-signal, after the stop
    for D) has been in or out. Counted on execution days: an exit's first day
    is the open it sold at."""
    side = "IN" if stats["base_position"] == "invested" else "OUT"
    since = "since" if side == "IN" else "exited"
    return (f"Signal: {side} — {since} {stats['state_since']} "
            f"({stats['days_in_current_state']} trading days)")


def generate_market_report(strategy, strategy_d, strategy_d_notax, monitor_ticker="QQQ", leveraged_ticker="TQQQ", sp500_ticker="SPY"):
    """
    Fetches strategy stats and formats them into your report template.
    Downloads all required tickers in a single yf.download call to avoid
    hitting Yahoo Finance rate limits from back-to-back requests.
    """

    # Single download covering all tickers needed by both strategy calls.
    # The defensive assets and SGOV (the rotation's cash floor) only feed the
    # rotation, which reads their Adj Close; every other price field uses Close.
    all_tickers = " ".join([monitor_ticker, leveraged_ticker, sp500_ticker, "^VIX",
                            *DEFENSIVE_ASSETS, CASH_TICKER])
    shared_data = _download_with_retry(all_tickers)

    # Get the stats dictionary from the strategy for both indices
    stats_ndx   = strategy.get_live_stats(monitor_ticker, leveraged_ticker, data=shared_data)
    stats_sp500 = strategy.get_live_stats(sp500_ticker, sp500_ticker,       data=shared_data)
    
    # Get defensive rotation status
    def_rot = get_current_defensive_rotation(shared_data, **ROTATION_POLICY)

    # D's combined verdict (dual-signal agreement + ^GSPC trailing stop).
    # Signals computed on ^NDX/^GSPC internally; monitor ticker only supplies
    # the base price fields, which we don't use here.
    stats_d = strategy_d.get_live_stats(sp500_ticker, leveraged_ticker, data=shared_data)
    ts = stats_d["trailing_stop"]

    # Taxable-account verdict: the SAME dual-signal agreement WITHOUT the
    # trailing stop. Table 8 (docs/taxable-account-2026-08-06.md) found the
    # stop's extra trades realize short-term gains and, after tax, it turns
    # into a net-negative return trade (dual-signal 23.61% after-tax with the
    # stop OFF vs 19.82% with it ON) — so a taxable account should skip it.
    stats_d_notax = strategy_d_notax.get_live_stats(sp500_ticker, leveraged_ticker, data=shared_data)

    # A change is an account's target exposure for the next open differing
    # from what it held today: a fresh entry, an A2 exit (sell 2/3, including
    # a stop-triggered one), a buy-back inside the window, or the day-20 sale
    # of the last 1/3 — so the alert fires the evening any trade is due.
    changed = [name for name, st in (("tax-advantaged", stats_d), ("taxable", stats_d_notax))
               if st["signal_changed"]]
    if changed:
        change_alert = f"🔄 **Signal Change Detected!** Trade at next open: {' and '.join(changed)} account"
    else:
        change_alert = "✅ Status: No change in signal."

    date_str = pd.Timestamp.now().strftime("%Y-%m-%d")

    def format_signal_section(title, ticker, stats):
        # Band reading only. This section used to print the streak of a
        # separate single-index T+2 strategy, which no account follows: it
        # kept saying "invested" after both accounts had exited. Each
        # account's own signal duration is printed under RECOMMENDED ACTION.
        trend = stats.get('trend', 'N/A')
        emoji = "🟩" if trend == "BULLISH" else "🟥" if trend == "BEARISH" else "🟨"
        band = {"BULLISH": " — close above upper band",
                "BEARISH": " — close below lower band"}.get(trend, " — inside the band")
        
        upper = stats.get('upper_bound', 0.0)
        lower = stats.get('lower_bound', 0.0)
        
        return (
            f"📈 **{title} ({ticker})**\n"
            f"• Price: {stats['qqq_price']:.2f} | SMA(200): {stats.get('current_sma', 0.0):.2f}\n"
            f"• ATR Channel: {lower:.2f} - {upper:.2f}\n"
            f"• Status: **{trend}** {emoji}{band}"
        )

    def format_trailing_stop(ts):
        header = "🛑 **TRAILING STOP (S&P 500, 8% / 60d)**"
        if ts["state"] in ("holding", "triggered"):
            price_lines = (
                f"• Peak since entry: {ts['peak']:.2f} | Current: {ts['current']:.2f}\n"
                f"• Drop from peak: {ts['drop_pct']:.2f}% "
                f"(trigger at -8.00%, {ts['distance_pct']:.2f}% to go)\n"
            )
        else:
            price_lines = "• Peak since entry: n/a | Current: n/a\n"
        status = {
            "holding":   "Holding",
            "triggered": "SELL — S&P fell 8% from peak",
            "cooldown":  f"In cash — stop cooldown, {ts['cooldown_left']} trading days until re-entry allowed",
            "inactive":  "In cash — no position",
        }[ts["state"]]
        return f"{header}\n{price_lines}• Status: {status}"

    winner = def_rot['winner']
    def_msg = format_defensive_section(def_rot)

    message = (
        f"📅 **Market Monitor Report ({date_str})**\n"
        f"ⓘ Recommended actions are for the next market open.\n"
        f"{change_alert}\n"
        f"--------------------------\n"
        f"{format_signal_section('PRIMARY SIGNAL - S&P 500', sp500_ticker, stats_sp500)}\n\n"
        f"{format_signal_section('SECONDARY SIGNAL - NASDAQ', monitor_ticker, stats_ndx)}\n"
        f"--------------------------\n"
        f"💰 **ASSET ALLOCATION**\n"
        f"• Offensive ({leveraged_ticker}): {stats_ndx['leveraged_price']:.2f} (Adjust based on primary signal)\n"
        f"{def_msg}\n"
        f"--------------------------\n"
        f"{format_trailing_stop(ts)}\n"
        f"--------------------------\n"
        f"🚩 **RECOMMENDED ACTION**\n"
        f"{format_account_action('Tax-advantaged account (IRA/401k/Roth) — dual-signal + trailing stop + A2', stats_d, leveraged_ticker, winner, rotation_holding_note(def_rot))}\n"
        f"{format_account_action('Taxable account — dual-signal + A2, no trailing stop', stats_d_notax, leveraged_ticker, TAXABLE_DEFENSIVE, TAXABLE_DEFENSIVE_NOTE)}\n"
        f"  ⓘ A2 staged exit: on an exit sell 2/3 and keep 1/3 for up to 20 trading days; "
        f"buy back to full if the signal re-enters, else sell the last 1/3 on day 20.\n"
        f"  ⓘ Taxable drops the stop: after tax its extra trades realize short-term gains and hurt returns (Table 8)."
    )
    
    return message

# Account strategies. Tax-advantaged = D + A2 (dual-signal + 8%/60d trailing
# stop + staged exit), taxable = C + A2 (same without the stop, see the
# RECOMMENDED ACTION note in generate_market_report).
A2_PARAMS = dict(leverage=3.0, keep=1/3, hold=20)
SIGNAL_PARAMS = dict(sma_window=200, atr_multiplier=2.5, t2_confirmation=False)
TRAILING_STOP_PARAMS = dict(trailing_stop_pct=0.08, trailing_stop_cooldown_days=60)


def make_account_strategy(trailing_stop):
    """D + A2 (trailing_stop=True, tax-advantaged) or C + A2 (taxable)."""
    stop = TRAILING_STOP_PARAMS if trailing_stop else {}
    return StagedExitDualSignal(**SIGNAL_PARAMS, **stop, **A2_PARAMS)


def run_bot():
    webhook_url = os.environ.get("DISCORD_WEBHOOK")
    refresh_live_index_data()

    strat = SMATrendFollowing(sma_window=200, t2_confirmation=True)
    strat_d = make_account_strategy(trailing_stop=True)
    strat_d_notax = make_account_strategy(trailing_stop=False)
    message = generate_market_report(strat, strat_d, strat_d_notax)
    
    # Send to Discord
    if webhook_url:
        requests.post(webhook_url, json={"content": message})
    else:
        print(message)
    
    # Exit successfully
    sys.exit(0)

if __name__ == "__main__":
    run_bot()