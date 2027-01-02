import requests
import os
from fractions import Fraction
import pandas as pd
import sys
# Ensure Windows terminal doesn't crash when printing emojis
if (sys.stdout.encoding or '').lower() != 'utf-8':
    sys.stdout.reconfigure(encoding='utf-8')

from backtest.strat_backtest import (SMATrendFollowing, SMA50ThreeStateVol,
                                     StagedExitDualSignal, _download_with_retry,
                                     get_current_defensive_rotation, get_cached_data)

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


def _format_defensive_line(def_rot):
    """Compact single-line defensive rotation summary sorted by 126d momentum."""
    winner = def_rot["winner"]
    moms = def_rot["momentums"]
    def _lbl(t):
        return "SHY/SGOV" if t == "SHY" else t
    ordered = sorted(("KMLM", "TLT", "GLD", "SHY"), key=lambda t: moms.get(t, -1e9), reverse=True)
    others = " · ".join(f"{_lbl(t)} {moms.get(t, 0.0)*100:+.1f}%" for t in ordered if t != winner)
    return f"🛡️ **Defensive**: **{_lbl(winner)}** ({moms.get(winner, 0.0)*100:+.1f}%) | {others}"


def _format_stop_tag(ts):
    """Compact inline trailing-stop summary for tax-advantaged D+A2."""
    if not ts:
        return ""
    st = ts.get("state")
    if st == "holding":
        return f"Stop {ts['drop_pct']:.1f}%/-8%"
    if st == "triggered":
        return f"🛑 Stop hit ({ts['drop_pct']:.1f}%)"
    if st == "cooldown":
        return f"Stop cooldown {ts['cooldown_left']}d"
    return "Stop inactive"


def format_account_action(label, stats, leveraged_ticker="TQQQ", defensive="SHY / SGOV", stop_tag=""):
    """Compact 2-line RECOMMENDED ACTION entry for one account."""
    tag = " 🔄" if stats["signal_changed"] else ""
    f_next = stats["a2_fraction_next"]
    if f_next >= 1.0 - 1e-9:
        target = f"100% {leveraged_ticker}"
    elif f_next <= 1e-9:
        target = f"100% {defensive}"
    else:
        target = f"{_frac_label(f_next)} {leveraged_ticker} + {_frac_label(1.0 - f_next)} {defensive}"

    side = "IN" if stats["base_position"] == "invested" else "OUT"
    meta = [f"{side} {stats['days_in_current_state']}d (since {stats['state_since']})"]
    if stop_tag:
        meta.append(stop_tag)
    vol_gate = stats.get("exit_vol_gate")
    if vol_gate is not None:
        v_now = stats.get("exit_vol_now", float("nan")) * 100.0
        v_win = stats.get("exit_vol_window", 20)
        g_pct = vol_gate * 100.0
        if stats.get("vol_gate_held_next"):
            meta.append(f"🛡️ VolGate hold (Vol{v_win} {v_now:.1f}% ≤{g_pct:.0f}%)")
        else:
            meta.append(f"Vol{v_win} {v_now:.1f}% (>{g_pct:.0f}% gate)")

    return (
        f"• **{label}**: **{a2_action_text(stats, leveraged_ticker)}**{tag} → `{target}`\n"
        f"  {' | '.join(meta)}"
    )


def signal_duration_text(stats):
    """How long this account's own signal (pre-A2 dual-signal, after the stop
    for D) has been in or out. Counted on execution days: an exit's first day
    is the open it sold at."""
    side = "IN" if stats["base_position"] == "invested" else "OUT"
    since = "since" if side == "IN" else "exited"
    return (f"Signal: {side} — {since} {stats['state_since']} "
            f"({stats['days_in_current_state']} trading days)")


def generate_market_report(strategy, strategy_d, strategy_d_notax, monitor_ticker="QQQ", leveraged_ticker="TQQQ", sp500_ticker="SPY", shared_data=None):
    """
    Fetches strategy stats and formats a concise daily Discord monitor report.
    Downloads all required tickers in a single yf.download call to avoid
    hitting Yahoo Finance rate limits from back-to-back requests.
    """
    if shared_data is None:
        all_tickers = f"{monitor_ticker} {leveraged_ticker} {sp500_ticker} ^VIX KMLM TLT GLD SHY"
        shared_data = _download_with_retry(all_tickers)

    stats_ndx = strategy.get_live_stats(monitor_ticker, leveraged_ticker, data=shared_data)
    stats_sp500 = strategy.get_live_stats(sp500_ticker, sp500_ticker, data=shared_data)
    def_rot = get_current_defensive_rotation(shared_data)
    stats_d = strategy_d.get_live_stats(sp500_ticker, leveraged_ticker, data=shared_data)
    stats_d_notax = strategy_d_notax.get_live_stats(sp500_ticker, leveraged_ticker, data=shared_data)

    changed = [name for name, st in (("taxable", stats_d_notax), ("tax-advantaged", stats_d))
               if st["signal_changed"]]
    header_status = f"🔄 **TRADE NEXT OPEN: {' & '.join(changed)}**" if changed else "✅ No change"

    latest_bar = shared_data.index[-1] if len(shared_data.index) > 0 else pd.Timestamp.now()
    date_str = pd.Timestamp(latest_bar).strftime("%Y-%m-%d")

    def _fmt_idx(ticker, st):
        trend = st.get("trend", "N/A")
        emoji = "🟩" if trend == "BULLISH" else "🟥" if trend == "BEARISH" else "🟨"
        return (f"{ticker} {st['qqq_price']:.1f} {emoji} "
                f"(200d {st.get('current_sma', 0.0):.1f}, {st.get('lower_bound', 0.0):.0f}–{st.get('upper_bound', 0.0):.0f})")

    winner = def_rot["winner"]
    display_winner = "SHY/SGOV" if winner == "SHY" else winner

    if stats_d_notax.get("exit_vol_gate") is not None:
        taxable_ticker = "QLD" if getattr(strategy_d_notax, "leverage", 3.0) == 2.0 else leveraged_ticker
        taxable_label = f"Taxable ({taxable_ticker} · VolGated C+A2)"
    else:
        taxable_ticker = leveraged_ticker
        taxable_label = f"Taxable ({taxable_ticker} · C+A2)"

    stop_tag = _format_stop_tag(stats_d.get("trailing_stop"))
    taxable_block = format_account_action(taxable_label, stats_d_notax, taxable_ticker, display_winner)
    tax_adv_block = format_account_action(f"Tax-Adv ({leveraged_ticker} · D+A2)", stats_d, leveraged_ticker, display_winner, stop_tag=stop_tag)

    return (
        f"📅 **Market Monitor ({date_str})** — {header_status}\n"
        f"{taxable_block}\n"
        f"{tax_adv_block}\n"
        f"📊 **Signals**: {_fmt_idx(sp500_ticker, stats_sp500)} | {_fmt_idx(monitor_ticker, stats_ndx)}\n"
        f"{_format_defensive_line(def_rot)}"
    )


def s50_target_label(state: str, leveraged_ticker="TQQQ", monitor_ticker="QQQ", defensive="SHY/SGOV") -> str:
    """Human-readable target allocation for one of the 3 SMA50_3st_vol states."""
    return {
        "BULL_3X":   f"100% {leveraged_ticker} (3x)",
        "WEAK_1X":   f"100% {monitor_ticker} (1x)",
        "DEFENSIVE": f"100% {defensive} (0x)",
    }[state]


def s50_action_text(stats, leveraged_ticker="TQQQ", monitor_ticker="QQQ", defensive="SHY/SGOV") -> str:
    """Headline action for the next market open under SMA50_3st_vol."""
    st_today = stats["s50_state_today"]
    st_next = stats["s50_state_next"]
    if st_next == st_today:
        return f"Hold {s50_target_label(st_next, leveraged_ticker, monitor_ticker, defensive)}"
    if st_next == "DEFENSIVE":
        from_tkr = leveraged_ticker if st_today == "BULL_3X" else monitor_ticker
        return f"Panic Exit — SELL {from_tkr}, BUY 100% {defensive} (0x) at next open"
    if st_today == "DEFENSIVE":
        to_lbl = s50_target_label(st_next, leveraged_ticker, monitor_ticker, defensive)
        return f"Re-entry — SELL Defensive, BUY {to_lbl} at next open"
    if st_today == "BULL_3X" and st_next == "WEAK_1X":
        return f"Downgrade — SELL {leveraged_ticker}, BUY 100% {monitor_ticker} (1x) at next open"
    return f"Upgrade — SELL {monitor_ticker}, BUY 100% {leveraged_ticker} (3x) at next open"


def generate_s50_report(strategy_s50, monitor_ticker="QQQ", leveraged_ticker="TQQQ", shared_data=None):
    """Generates a concise 5-line SMA50 3-State Vol (PureEcho) Discord report
    for the dedicated S50 channel, reusing the original KMLM/TLT/GLD/SHY rotation."""
    if shared_data is None:
        all_tickers = f"{monitor_ticker} {leveraged_ticker} ^VIX KMLM TLT GLD SHY"
        shared_data = _download_with_retry(all_tickers)

    stats = strategy_s50.get_live_stats(monitor_ticker, leveraged_ticker, data=shared_data)
    def_rot = get_current_defensive_rotation(shared_data)

    winner = def_rot["winner"]
    display_winner = "SHY/SGOV" if winner == "SHY" else winner

    latest_bar = shared_data.index[-1] if len(shared_data.index) > 0 else pd.Timestamp.now()
    date_str = pd.Timestamp(latest_bar).strftime("%Y-%m-%d")

    today_lbl = s50_target_label(stats["s50_state_today"], leveraged_ticker, monitor_ticker, display_winner)
    next_lbl = s50_target_label(stats["s50_state_next"], leveraged_ticker, monitor_ticker, display_winner)
    if stats["signal_changed"]:
        header_status = f"🔄 **TRADE: {today_lbl} → {next_lbl}**"
    else:
        header_status = "✅ No change"

    band_emoji = {"ABOVE_UPPER": "🟩", "BELOW_LOWER": "🟥", "INSIDE_BAND": "🟨"}[stats["band_position"]]
    trend_label = "BULL" if stats["trend_bull_next"] else "WEAK"

    rvol_pct = stats["realized_vol"] * 100.0
    exit_pct = stats["vol_exit"] * 100.0
    reenter_pct = stats["vol_reenter"] * 100.0
    short_clear = stats.get("short_vol_clear")
    short_enter = stats.get("short_vol_enter")
    short_w = stats.get("short_vol_window", 10)
    use_echo = (short_clear is not None and short_enter is not None)
    vol_regime = stats.get("vol_regime_next", "PANIC" if stats["vol_panic_next"] else "CALM")
    regime_emoji = {"CALM": "🟢", "PANIC": "🔴", "ECHO_CLEARED": "🟡"}.get(vol_regime, "⚪")

    if use_echo:
        svol_pct = stats["short_realized_vol"] * 100.0
        vol_detail = (f"Vol{strategy_s50.vol_window} **{rvol_pct:.1f}%** ({exit_pct:.0f}/{reenter_pct:.0f}) · "
                      f"Vol{short_w} **{svol_pct:.1f}%** ({short_enter*100:.0f}/{short_clear*100:.0f})")
        title = "S50 PureEcho"
    else:
        vol_detail = f"Vol{strategy_s50.vol_window} **{rvol_pct:.1f}%** ({exit_pct:.0f}/{reenter_pct:.0f})"
        title = "S50 3-State Vol"

    tag = " 🔄" if stats["signal_changed"] else ""
    headline = s50_action_text(stats, leveraged_ticker, monitor_ticker, display_winner)

    return (
        f"📅 **{title} ({date_str})** — {header_status}\n"
        f"🚩 **{headline}**{tag} *({stats['s50_state_today']} · {stats['days_in_current_state']}d since {stats['state_since']})*\n"
        f"📈 **Trend**: {monitor_ticker} {stats['qqq_price']:.1f} {band_emoji} "
        f"(SMA{strategy_s50.sma_window} {stats['current_sma']:.1f}, {stats['lower_bound']:.1f}–{stats['upper_bound']:.1f} → **{trend_label}**)\n"
        f"🌊 **Vol**: **{vol_regime}** {regime_emoji} | {vol_detail}\n"
        f"{_format_defensive_line(def_rot)}"
    )


DISCORD_MAX_LEN = 2000


def _split_discord_chunks(message: str, limit: int = DISCORD_MAX_LEN) -> list[str]:
    """Split a long message on newline boundaries so every chunk fits Discord's limit."""
    if len(message) <= limit:
        return [message]
    chunks, buf = [], ""
    for line in message.splitlines(keepends=True):
        if len(line) > limit:
            if buf:
                chunks.append(buf.rstrip("\n"))
                buf = ""
            for i in range(0, len(line), limit):
                chunks.append(line[i:i + limit])
        elif len(buf) + len(line) > limit:
            chunks.append(buf.rstrip("\n"))
            buf = line
        else:
            buf += line
    if buf:
        chunks.append(buf.rstrip("\n"))
    return chunks


def send_discord_message(webhook_url: str, message: str, timeout: int = 30) -> None:
    """Send message to Discord webhook, splitting if needed and raising on HTTP errors."""
    for chunk in _split_discord_chunks(message):
        resp = requests.post(webhook_url, json={"content": chunk}, timeout=timeout)
        resp.raise_for_status()


def run_bot():
    webhook_url = os.environ.get("DISCORD_WEBHOOK")
    s50_webhook_url = os.environ.get("DISCORD_WEBHOOK_S50")
    refresh_live_index_data()

    # Single shared download covering both the primary report and the S50 report.
    all_tickers = "QQQ TQQQ SPY ^VIX KMLM TLT GLD SHY"
    shared_data = _download_with_retry(all_tickers)

    strat = SMATrendFollowing(sma_window=200, t2_confirmation=True)
    # Primary channel: tax-advantaged reference = D + A2 (dual-signal + 8%/60d
    # trailing stop + staged exit), taxable left-wing = VolGated C + A2 (2x QLD,
    # gates exits at ^NDX Vol20 > 28% to skip low-vol taxable breakdowns).
    strat_d = StagedExitDualSignal(sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                                   trailing_stop_pct=0.08, trailing_stop_cooldown_days=60,
                                   leverage=3.0, keep=1/3, hold=20)
    strat_d_notax = StagedExitDualSignal(sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                                         leverage=2.0, keep=1/3, hold=20,
                                         exit_vol_gate=0.28, exit_vol_window=20)
    message = generate_market_report(strat, strat_d, strat_d_notax, shared_data=shared_data)

    # Tax-free right-wing channel: SMA50 3-State Vol with PureEcho V10(24/22).
    strat_s50 = SMA50ThreeStateVol(sma_window=50, atr_multiplier=1.0, vol_window=20,
                                   vol_exit=0.31, vol_reenter=0.29,
                                   short_vol_window=10, short_vol_enter=0.24, short_vol_clear=0.22)
    s50_message = generate_s50_report(strat_s50, shared_data=shared_data)

    # Send to Discord (each channel is independent; unset webhooks are skipped
    # unless neither is set, in which case both reports print for local preview).
    if webhook_url:
        send_discord_message(webhook_url, message)
    if s50_webhook_url:
        send_discord_message(s50_webhook_url, s50_message)
    if not webhook_url and not s50_webhook_url:
        print(message)
        print("\n" + "=" * 60 + "\n")
        print(s50_message)

    # Exit successfully
    sys.exit(0)

if __name__ == "__main__":
    run_bot()