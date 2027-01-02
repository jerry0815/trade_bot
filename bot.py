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


def format_account_action(label, stats, leveraged_ticker="TQQQ", defensive="SHY / SGOV"):
    """One RECOMMENDED ACTION entry: the A2 headline, the target exposure for
    the next open, and the pre-A2 base signal it is derived from. Whatever is
    not in the leveraged ticker (the sold part) goes to the defensive pick."""
    tag = " 🔄 (trade at next open)" if stats["signal_changed"] else ""
    f_next, f_today = stats["a2_fraction_next"], stats["a2_fraction_today"]
    target = f"{_frac_label(f_next)} {leveraged_ticker}" if f_next > 1e-9 else "0% (cash)"
    if f_next < 1.0 - 1e-9:
        rest = "rest" if f_next > 1e-9 else "all"
        target += f", {rest} in {defensive}"
    today = _frac_label(f_today) if f_today > 1e-9 else "0%"
    vol_gate = stats.get("exit_vol_gate")
    vol_line = ""
    if vol_gate is not None:
        v_now = stats.get("exit_vol_now", float("nan")) * 100.0
        v_win = stats.get("exit_vol_window", 20)
        g_pct = vol_gate * 100.0
        if stats.get("vol_gate_held_next"):
            vol_line = (f"\n  🛡️ VolGate active: ^NDX Vol{v_win} = {v_now:.2f}% ≤ {g_pct:.0f}% "
                        f"— holding through low-vol breakdown")
        else:
            vol_line = (f"\n  🌊 VolGate: ^NDX Vol{v_win} = {v_now:.2f}% "
                        f"(exits gated at > {g_pct:.0f}%)")
    return (
        f"• {label}: **{a2_action_text(stats, leveraged_ticker)}**{tag}\n"
        f"  Target at next open: {target} (today: {today}) | "
        f"Base signal: {stats['base_action']}\n"
        f"  {signal_duration_text(stats)}{vol_line}"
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
    Fetches strategy stats and formats them into your report template.
    Downloads all required tickers in a single yf.download call to avoid
    hitting Yahoo Finance rate limits from back-to-back requests.
    """

    # Single download covering all tickers needed by both strategy calls.
    if shared_data is None:
        all_tickers = f"{monitor_ticker} {leveraged_ticker} {sp500_ticker} ^VIX KMLM TLT GLD SHY"
        shared_data = _download_with_retry(all_tickers)

    # Get the stats dictionary from the strategy for both indices
    stats_ndx   = strategy.get_live_stats(monitor_ticker, leveraged_ticker, data=shared_data)
    stats_sp500 = strategy.get_live_stats(sp500_ticker, sp500_ticker,       data=shared_data)
    
    # Get defensive rotation status
    def_rot = get_current_defensive_rotation(shared_data)

    # D's combined verdict (dual-signal agreement + ^GSPC trailing stop).
    # Signals computed on ^NDX/^GSPC internally; monitor ticker only supplies
    # the base price fields, which we don't use here.
    stats_d = strategy_d.get_live_stats(sp500_ticker, leveraged_ticker, data=shared_data)
    ts = stats_d["trailing_stop"]

    # Taxable-account verdict: dual-signal agreement WITHOUT the trailing stop
    # (and optionally with exit_vol_gate=0.28 for VolGated C+A2 2x QLD).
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

    latest_bar = shared_data.index[-1] if len(shared_data.index) > 0 else pd.Timestamp.now()
    date_str = pd.Timestamp(latest_bar).strftime("%Y-%m-%d")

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
    display_winner = "SHY / SGOV" if winner == "SHY" else winner
    moms = def_rot['momentums']
    
    def_msg = (
        f"• Defensive (Dynamic Rotation): Hold **{display_winner}** during Sell signals\n"
        f"  - KMLM: {moms.get('KMLM', 0.0)*100:+.2f}%\n"
        f"  - TLT:  {moms.get('TLT', 0.0)*100:+.2f}%\n"
        f"  - GLD:  {moms.get('GLD', 0.0)*100:+.2f}%\n"
        f"  - SHY / SGOV:  {moms.get('SHY', 0.0)*100:+.2f}%"
    )

    if stats_d_notax.get("exit_vol_gate") is not None:
        taxable_ticker = "QLD" if getattr(strategy_d_notax, "leverage", 3.0) == 2.0 else leveraged_ticker
        taxable_label = (f"Taxable account ({taxable_ticker}) — VolGated C+A2 "
                         f"(Vol{stats_d_notax['exit_vol_window']} > {stats_d_notax['exit_vol_gate']*100:.0f}%), no stop")
        taxable_note = (f"  ⓘ Taxable drops the stop and gates A2 exits at ^NDX Vol{stats_d_notax['exit_vol_window']} > "
                        f"{stats_d_notax['exit_vol_gate']*100:.0f}%: skips low-vol breakdowns to avoid unnecessary tax events.")
    else:
        taxable_ticker = leveraged_ticker
        taxable_label = "Taxable account — dual-signal + A2, no trailing stop"
        taxable_note = "  ⓘ Taxable drops the stop: after tax its extra trades realize short-term gains and hurt returns (Table 8)."

    message = (
        f"📅 **Market Monitor Report ({date_str} close)**\n"
        f"ⓘ Recommended actions are for the next market open.\n"
        f"{change_alert}\n"
        f"--------------------------\n"
        f"{format_signal_section('S&P 500 SIGNAL', sp500_ticker, stats_sp500)}\n\n"
        f"{format_signal_section('NASDAQ SIGNAL', monitor_ticker, stats_ndx)}\n"
        f"--------------------------\n"
        f"💰 **ASSET ALLOCATION**\n"
        f"• Offensive ({leveraged_ticker}): {stats_ndx['leveraged_price']:.2f} (dual-signal agreement)\n"
        f"{def_msg}\n"
        f"--------------------------\n"
        f"{format_trailing_stop(ts)}\n"
        f"--------------------------\n"
        f"🚩 **RECOMMENDED ACTION**\n"
        f"{format_account_action('Tax-advantaged account (IRA/401k/Roth) — dual-signal + trailing stop + A2', stats_d, leveraged_ticker, display_winner)}\n"
        f"{format_account_action(taxable_label, stats_d_notax, taxable_ticker, display_winner)}\n"
        f"  ⓘ A2 staged exit: on an exit sell 2/3 and keep 1/3 for up to 20 trading days; "
        f"buy back to full if the signal re-enters, else sell the last 1/3 on day 20.\n"
        f"{taxable_note}"
    )
    
    return message


def s50_target_label(state: str, leveraged_ticker="TQQQ", monitor_ticker="QQQ", defensive="SHY / SGOV") -> str:
    """Human-readable target allocation for one of the 3 SMA50_3st_vol states."""
    return {
        "BULL_3X":   f"100% {leveraged_ticker} (3x)",
        "WEAK_1X":   f"100% {monitor_ticker} (1x)",
        "DEFENSIVE": f"100% {defensive} (0x Defensive)",
    }[state]


def s50_action_text(stats, leveraged_ticker="TQQQ", monitor_ticker="QQQ", defensive="SHY / SGOV") -> str:
    """Headline action for the next market open under SMA50_3st_vol."""
    st_today = stats["s50_state_today"]
    st_next = stats["s50_state_next"]
    if st_next == st_today:
        return f"Hold {s50_target_label(st_next, leveraged_ticker, monitor_ticker, defensive)}"
    if st_next == "DEFENSIVE":
        from_tkr = leveraged_ticker if st_today == "BULL_3X" else monitor_ticker
        return f"Panic Exit — SELL {from_tkr}, BUY 100% {defensive} (0x Defensive) at next open"
    if st_today == "DEFENSIVE":
        to_lbl = s50_target_label(st_next, leveraged_ticker, monitor_ticker, defensive)
        return f"Re-entry — SELL Defensive, BUY {to_lbl} at next open"
    if st_today == "BULL_3X" and st_next == "WEAK_1X":
        return f"Downgrade — SELL {leveraged_ticker}, BUY 100% {monitor_ticker} (1x) at next open"
    return f"Upgrade — SELL {monitor_ticker}, BUY 100% {leveraged_ticker} (3x) at next open"


def generate_s50_report(strategy_s50, monitor_ticker="QQQ", leveraged_ticker="TQQQ", shared_data=None):
    """Generates the standalone SMA50_3st_vol (31%/29%) Discord report for the
    dedicated S50 channel, reusing the original KMLM / TLT / GLD / SHY
    126-day momentum defensive rotation."""
    if shared_data is None:
        all_tickers = f"{monitor_ticker} {leveraged_ticker} ^VIX KMLM TLT GLD SHY"
        shared_data = _download_with_retry(all_tickers)

    stats = strategy_s50.get_live_stats(monitor_ticker, leveraged_ticker, data=shared_data)
    def_rot = get_current_defensive_rotation(shared_data)

    winner = def_rot["winner"]
    display_winner = "SHY / SGOV" if winner == "SHY" else winner
    moms = def_rot["momentums"]

    latest_bar = shared_data.index[-1] if len(shared_data.index) > 0 else pd.Timestamp.now()
    date_str = pd.Timestamp(latest_bar).strftime("%Y-%m-%d")

    today_lbl = s50_target_label(stats["s50_state_today"], leveraged_ticker, monitor_ticker, display_winner)
    next_lbl = s50_target_label(stats["s50_state_next"], leveraged_ticker, monitor_ticker, display_winner)
    if stats["signal_changed"]:
        change_alert = f"🔄 **Signal Change Detected!** Trade at next open: {today_lbl} → {next_lbl}"
    else:
        change_alert = "✅ Status: No change in signal."

    band_pos = stats["band_position"]
    band_label, band_emoji = {
        "ABOVE_UPPER": ("ABOVE UPPER", "🟩"),
        "BELOW_LOWER": ("BELOW LOWER", "🟥"),
        "INSIDE_BAND": ("INSIDE BAND", "🟨"),
    }[band_pos]
    trend_label = "BULLISH" if stats["trend_bull_next"] else "WEAK"

    rvol_pct = stats["realized_vol"] * 100.0
    prev_rvol_pct = stats["prev_realized_vol"] * 100.0
    exit_pct = stats["vol_exit"] * 100.0
    reenter_pct = stats["vol_reenter"] * 100.0
    short_clear = stats.get("short_vol_clear")
    short_enter = stats.get("short_vol_enter")
    short_w = stats.get("short_vol_window", 10)
    use_echo = (short_clear is not None and short_enter is not None)
    vol_regime = stats.get("vol_regime_next", "PANIC" if stats["vol_panic_next"] else "CALM")

    if use_echo:
        svol_pct = stats["short_realized_vol"] * 100.0
        prev_svol_pct = stats["prev_short_realized_vol"] * 100.0
        sc_pct = short_clear * 100.0
        se_pct = short_enter * 100.0
        if vol_regime == "PANIC":
            gate_text = f"**PANIC** 🔴 (defensive 0x — clears at Vol{strategy_s50.vol_window} ≤ {reenter_pct:.0f}% or Vol{short_w} ≤ {sc_pct:.0f}%)"
        elif vol_regime == "ECHO_CLEARED":
            gate_text = f"**ECHO_CLEARED** 🟡 (early recovery — Vol{short_w} cooled; re-arms panic > {se_pct:.0f}%)"
        else:
            gate_text = f"**CALM** 🟢 (risk-on allowed — panic Vol{strategy_s50.vol_window} > {exit_pct:.0f}%)"
        vol_header = (f"🌊 **VOLATILITY GATE — PureEcho ({monitor_ticker} Vol{strategy_s50.vol_window} "
                      f"{exit_pct:.0f}/{reenter_pct:.0f}% | Vol{short_w} {se_pct:.0f}/{sc_pct:.0f}%)**")
        vol_lines = (f"• {strategy_s50.vol_window}d Realized Vol: **{rvol_pct:.2f}%** (prev: {prev_rvol_pct:.2f}%)\n"
                     f"• {short_w}d Realized Vol: **{svol_pct:.2f}%** (prev: {prev_svol_pct:.2f}%)\n")
        rules_line = (f"  ⓘ Rules: Vol{strategy_s50.vol_window} > {exit_pct:.0f}% → 0x Panic "
                      f"(clears at Vol{strategy_s50.vol_window} ≤ {reenter_pct:.0f}% or Vol{short_w} ≤ {sc_pct:.0f}%, "
                      f"re-arms > {se_pct:.0f}%); Calm/Echo-Cleared + Bull → 3x {leveraged_ticker}; Weak → 1x {monitor_ticker}.")
    else:
        if stats["vol_panic_next"]:
            gate_text = f"**PANIC** 🔴 (defensive 0x — clears at ≤ {reenter_pct:.0f}%)"
        else:
            gate_text = f"**CALM** 🟢 (risk-on allowed — panic > {exit_pct:.0f}%)"
        vol_header = f"🌊 **VOLATILITY GATE ({monitor_ticker} {strategy_s50.vol_window}d Realized Vol — {exit_pct:.0f}% / {reenter_pct:.0f}%)**"
        vol_lines = f"• {strategy_s50.vol_window}d Realized Vol: **{rvol_pct:.2f}%** (prev: {prev_rvol_pct:.2f}%)\n"
        rules_line = (f"  ⓘ Rules: Vol{strategy_s50.vol_window} > {exit_pct:.0f}% → 0x Defensive (re-enter ≤ {reenter_pct:.0f}%); "
                      f"Calm + Bullish → 3x {leveraged_ticker}; Calm + Weak → 1x {monitor_ticker}.")

    def_msg = (
        f"• Defensive (Original 126d Rotation): Hold **{display_winner}** during 0x Panic\n"
        f"  - KMLM: {moms.get('KMLM', 0.0)*100:+.2f}%\n"
        f"  - TLT:  {moms.get('TLT', 0.0)*100:+.2f}%\n"
        f"  - GLD:  {moms.get('GLD', 0.0)*100:+.2f}%\n"
        f"  - SHY / SGOV:  {moms.get('SHY', 0.0)*100:+.2f}%"
    )

    tag = " 🔄 (trade at next open)" if stats["signal_changed"] else ""
    headline = s50_action_text(stats, leveraged_ticker, monitor_ticker, display_winner)

    message = (
        f"📅 **SMA50 3-State Vol Monitor Report ({date_str} close)**\n"
        f"ⓘ Recommended action is for the next market open (tax-advantaged / 0% capital-gains accounts).\n"
        f"{change_alert}\n"
        f"--------------------------\n"
        f"📈 **NASDAQ-100 TREND ({monitor_ticker} — SMA{strategy_s50.sma_window} ± {strategy_s50.atr_multiplier:.1f}×ATR14)**\n"
        f"• Price: {stats['qqq_price']:.2f} | SMA({strategy_s50.sma_window}): {stats['current_sma']:.2f} | ATR(14): {stats['current_atr']:.2f}\n"
        f"• ATR Channel: {stats['lower_bound']:.2f} - {stats['upper_bound']:.2f}\n"
        f"• Band: **{band_label}** {band_emoji} | Trend State: **{trend_label}**\n\n"
        f"{vol_header}\n"
        f"{vol_lines}"
        f"• Gate Status: {gate_text}\n"
        f"--------------------------\n"
        f"💰 **ASSET ALLOCATION**\n"
        f"• 3x Bull ({leveraged_ticker}): {stats['leveraged_price']:.2f} | 1x Weak ({monitor_ticker}): {stats['qqq_price']:.2f}\n"
        f"{def_msg}\n"
        f"--------------------------\n"
        f"🚩 **RECOMMENDED ACTION (SMA50 3-State Vol)**\n"
        f"• **{headline}**{tag}\n"
        f"  Target at next open: {next_lbl} (today: {today_lbl})\n"
        f"  State: {stats['s50_state_today']} — since {stats['state_since']} ({stats['days_in_current_state']} trading days)\n"
        f"{rules_line}"
    )
    return message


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