"""Live report for the A2 staged exit (StagedExitDualSignal): the next-open
target exposure, the A2 day counter and the report text. Network-free:
^NDX/^GSPC/^VIX are injected into the strategy module's caches and the
report's shared download is stubbed with the same synthetic prices."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bot
import backtest.strat_backtest as sb
from backtest.strat_backtest import StagedExitDualSignal

K = 1 / 3
UPTREND = list(100 + np.arange(300) * 0.1)   # ends ~129.9, SMA ~119.9: bullish
CRASH = 80.0                                 # far below the lower band: bearish
REPORT_TICKERS = ("QQQ", "TQQQ", "SPY", "^VIX", "KMLM", "TLT", "GLD", "SHY")


def _bars(closes, idx):
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame({"Open": c, "High": c + 0.5, "Low": c - 0.5, "Close": c,
                         "Adj Close": c, "Volume": 1.0}, index=idx)


def _install(monkeypatch, closes):
    """Same closes for ^NDX and ^GSPC (both signals agree); flat VIX. Returns
    the MultiIndex frame a yfinance multi-ticker download would give."""
    idx = pd.bdate_range("2025-01-01", periods=len(closes), name="Date")
    vix = _bars([15.0] * len(closes), idx)
    monkeypatch.setattr(sb, "DATA_CACHE", {"^NDX": _bars(closes, idx),
                                           "^GSPC": _bars(closes, idx), "^VIX": vix})
    monkeypatch.setattr(sb, "SIGNAL_CACHE", {})
    frames = {t: (vix if t == "^VIX" else _bars(closes, idx)) for t in REPORT_TICKERS}
    df = pd.concat(frames, axis=1).swaplevel(axis=1)
    df.columns.names = ["Price", "Ticker"]
    return df


def _strat(stop=False):
    kw = dict(trailing_stop_pct=0.08, trailing_stop_cooldown_days=60) if stop else {}
    return StagedExitDualSignal(sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                                leverage=3.0, keep=K, hold=20, **kw)


def _stats(monkeypatch, closes, stop=False):
    data = _install(monkeypatch, closes)
    return _strat(stop).get_live_stats("SPY", "TQQQ", data=data)


def _report(monkeypatch, closes):
    data = _install(monkeypatch, closes)
    monkeypatch.setattr(bot, "_download_with_retry", lambda *a, **k: data)
    return bot.generate_market_report(bot.SMATrendFollowing(sma_window=200, t2_confirmation=True),
                                      _strat(stop=True), _strat(stop=False))


# --- strategy live stats ------------------------------------------------------

def test_steady_uptrend_is_full_with_no_trade(monkeypatch):
    st = _stats(monkeypatch, UPTREND)
    assert st["a2_state"] == "full"
    assert (st["a2_fraction_today"], st["a2_fraction_next"]) == (1.0, 1.0)
    assert st["a2_day_next"] == -1 and not st["signal_changed"]
    assert (st["action"], st["base_action"], st["target_leverage_next"]) == ("BUY/HOLD", "BUY/HOLD", 3.0)


def test_exit_signal_at_todays_close_sells_two_thirds(monkeypatch):
    st = _stats(monkeypatch, UPTREND + [CRASH])
    assert st["a2_state"] == "exit" and st["signal_changed"]
    assert st["a2_fraction_today"] == 1.0 and st["a2_fraction_next"] == pytest.approx(K)
    assert st["a2_day_next"] == 0
    assert (st["action"], st["position"]) == ("PARTIAL", "invested")
    assert st["base_action"] == "SELL/CASH" and st["base_signal_changed"]
    assert st["target_leverage_next"] == pytest.approx(1.0)


def test_mid_window_holds_one_third_without_trade(monkeypatch):
    # Crash close is day T; the exit open (day 0) is T+1; 5 more closes at the
    # crash level put the next open on A2 day 5. The sell signal persists but
    # must not clear the remaining 1/3 early.
    st = _stats(monkeypatch, UPTREND + [CRASH] * 6)
    assert st["a2_state"] == "window" and not st["signal_changed"]
    assert (st["a2_day_today"], st["a2_day_next"]) == (4, 5)
    assert st["a2_fraction_today"] == pytest.approx(K) == st["a2_fraction_next"]
    assert (st["action"], st["position"], st["base_action"]) == ("PARTIAL", "partial", "SELL/CASH")


def test_reentry_inside_window_buys_back_to_full(monkeypatch):
    st = _stats(monkeypatch, UPTREND + [CRASH] * 4 + [170.0])
    assert st["a2_state"] == "rebuy" and st["signal_changed"]
    assert st["a2_fraction_today"] == pytest.approx(K) and st["a2_fraction_next"] == 1.0
    assert st["base_action"] == "BUY/HOLD" and st["action"] == "BUY/HOLD"


def test_day_20_sells_the_remaining_third(monkeypatch):
    st = _stats(monkeypatch, UPTREND + [CRASH] * 21)
    assert st["a2_state"] == "final" and st["signal_changed"]
    assert (st["a2_day_today"], st["a2_day_next"]) == (19, 20)
    assert st["a2_fraction_today"] == pytest.approx(K) and st["a2_fraction_next"] == 0.0
    assert st["action"] == "SELL/CASH"


def test_after_a2_window_is_in_cash(monkeypatch):
    st = _stats(monkeypatch, UPTREND + [CRASH] * 25)
    assert st["a2_state"] == "cash" and not st["signal_changed"]
    assert (st["action"], st["position"], st["a2_day_next"]) == ("SELL/CASH", "in cash", -1)


def test_trailing_stop_exit_starts_a2(monkeypatch):
    # 9% below the peak but above the lower band: only D's stop fires, and
    # A2 applies to that exit too.
    closes = UPTREND + [UPTREND[-1] * 0.91]
    st = _stats(monkeypatch, closes, stop=True)
    assert st["trailing_stop"]["state"] == "triggered"
    assert st["a2_state"] == "exit" and st["a2_fraction_next"] == pytest.approx(K)
    # Without the stop (config C) the same day is a plain hold.
    assert _stats(monkeypatch, closes)["a2_state"] == "full"


def test_next_open_view_agrees_with_backtest_history(monkeypatch):
    s = _strat(stop=True)
    s.get_live_stats("SPY", "TQQQ", data=_install(monkeypatch, UPTREND + [CRASH] * 8))
    for col in ("a2_fraction", "a2_day", "base_in_market"):
        assert s.df_next[col].iloc[:-1].equals(s.df[col])


# --- bot formatting helpers -----------------------------------------------------

def _st(state, f_today, f_next, k_next=-1, base="SELL/CASH"):
    return {"a2_state": state, "a2_fraction_today": f_today, "a2_fraction_next": f_next,
            "a2_day_next": k_next, "a2_keep": K, "a2_hold": 20, "base_action": base,
            "signal_changed": state in ("exit", "rebuy", "final", "entry"),
            "base_position": "invested" if state in ("full", "exit") else "in cash",
            "days_in_current_state": 7, "state_since": "2026-11-20"}


@pytest.mark.parametrize("st, text", [
    (_st("full", 1, 1, base="BUY/HOLD"), "Hold 100% TQQQ"),
    (_st("exit", 1, K, 0), "Exit signal — SELL 2/3 at next open, keep 1/3 (A2 day 0/20)"),
    (_st("window", K, K, 7), "A2 day 7/20 — holding 1/3; buy back to full if the signal re-enters"),
    (_st("rebuy", K, 1, base="BUY/HOLD"), "Signal re-entered — BUY back to full at next open (A2 ends)"),
    (_st("final", K, 0, 20), "A2 day 20/20 — SELL the remaining 1/3 at next open"),
    (_st("cash", 0, 0), "In cash"),
    (_st("entry", 0, 1, base="BUY/HOLD"), "Entry signal — BUY 100% TQQQ at next open"),
])
def test_a2_action_text(st, text):
    assert bot.a2_action_text(st) == text


def test_window_text_during_stop_cooldown_says_no_reentry():
    st = _st("window", K, K, 10)
    st["trailing_stop"] = {"state": "cooldown", "cooldown_left": 50}
    assert bot.a2_action_text(st) == (
        "A2 day 10/20 — holding 1/3; stop cooldown blocks re-entry, remaining 1/3 sold on day 20")
    # A cooldown that ends before the window does still allows a buy-back.
    st["trailing_stop"] = {"state": "cooldown", "cooldown_left": 3}
    assert bot.a2_action_text(st).endswith("buy back to full if the signal re-enters")


def test_report_mid_window_after_stop_exit(monkeypatch):
    # Stop exit, then flat closes: D sits in cooldown while holding 1/3.
    hit = UPTREND[-1] * 0.91
    msg = _report(monkeypatch, UPTREND + [hit] * 6)
    tax_adv, taxable = msg.split("RECOMMENDED ACTION")[1].split("• Taxable account")
    assert "**A2 day 5/20 — holding 1/3; stop cooldown blocks re-entry, remaining 1/3 sold on day 20**" in tax_adv
    assert "**Hold 100% TQQQ**" in taxable


def test_format_account_action_lines():
    line = bot.format_account_action("Taxable", _st("exit", 1, K, 0), "TQQQ", "GLD")
    assert line == ("• Taxable: **Exit signal — SELL 2/3 at next open, keep 1/3 (A2 day 0/20)**"
                    " 🔄 (trade at next open)\n"
                    "  Target at next open: 1/3 TQQQ, rest in GLD (today: 100%) | Base signal: SELL/CASH\n"
                    "  Signal: IN — since 2026-11-20 (7 trading days)")
    full = bot.format_account_action("Taxable", _st("full", 1, 1, base="BUY/HOLD"), "TQQQ", "GLD")
    assert "🔄" not in full and "Target at next open: 100% TQQQ (today: 100%)" in full
    cash = bot.format_account_action("Taxable", _st("cash", 0, 0), "TQQQ", "GLD")
    assert "**In cash**" in cash and "0% (cash), all in GLD (today: 0%)" in cash


# --- full report ------------------------------------------------------------------

@pytest.mark.parametrize("closes, expected, changed", [
    (UPTREND, "Hold 100% TQQQ", False),
    (UPTREND + [CRASH], "Exit signal — SELL 2/3 at next open, keep 1/3 (A2 day 0/20)", True),
    (UPTREND + [CRASH] * 6, "A2 day 5/20 — holding 1/3; buy back to full if the signal re-enters", False),
    (UPTREND + [CRASH] * 4 + [170.0], "Signal re-entered — BUY back to full at next open (A2 ends)", True),
    (UPTREND + [CRASH] * 21, "A2 day 20/20 — SELL the remaining 1/3 at next open", True),
    (UPTREND + [CRASH] * 25, "In cash", False),
])
def test_report_recommended_action(monkeypatch, closes, expected, changed):
    msg = _report(monkeypatch, closes)
    section = msg.split("RECOMMENDED ACTION")[1]
    # A band break moves both accounts identically (the stop doesn't fire first).
    assert section.count(f"**{expected}**") == 2
    assert ("Signal Change Detected" in msg) == changed
    if changed:
        assert "tax-advantaged and taxable account" in msg
    assert "A2 staged exit" in section and "TRAILING STOP" in msg


def test_report_stop_exit_alerts_only_tax_advantaged(monkeypatch):
    msg = _report(monkeypatch, UPTREND + [UPTREND[-1] * 0.91])
    assert "Trade at next open: tax-advantaged account" in msg
    tax_adv, taxable = msg.split("RECOMMENDED ACTION")[1].split("• Taxable account")
    assert "SELL 2/3 at next open" in tax_adv and "**Hold 100% TQQQ**" in taxable


# --- signal duration -------------------------------------------------------------

def test_account_duration_counts_from_the_exit_not_the_old_holding(monkeypatch):
    # 6 closes far below the band: the exit executes at the 2nd bar's open,
    # so on the last bar the signal has been out for 5 trading days.
    closes = UPTREND + [CRASH] * 6
    st = _stats(monkeypatch, closes)
    idx = pd.bdate_range("2025-01-01", periods=len(closes))
    assert (st["base_position"], st["days_in_current_state"]) == ("in cash", 5)
    assert st["state_since"] == idx[-5].strftime("%Y-%m-%d")
    assert bot.signal_duration_text(st) == f"Signal: OUT — exited {idx[-5]:%Y-%m-%d} (5 trading days)"


def test_report_shows_account_durations_and_no_stale_index_duration(monkeypatch):
    msg = _report(monkeypatch, UPTREND + [CRASH] * 6)
    assert "Duration:" not in msg          # old single-index T+2 streak is gone
    assert msg.split("RECOMMENDED ACTION")[1].count("Signal: OUT — exited") == 2
    assert "close below lower band" in msg
    assert "PRIMARY SIGNAL" not in msg and "SECONDARY SIGNAL" not in msg
    # Report header date uses latest market bar date, not wall-clock UTC
    expected_date = pd.bdate_range("2025-01-01", periods=len(UPTREND) + 6)[-1].strftime("%Y-%m-%d")
    assert f"({expected_date} close)" in msg


def test_trailing_stop_triggered_day_reports_cooldown_left(monkeypatch):
    st = _stats(monkeypatch, UPTREND + [UPTREND[-1] * 0.91], stop=True)
    assert st["trailing_stop"]["state"] == "triggered"
    assert st["trailing_stop"]["cooldown_left"] == 60


def test_discord_chunking_and_http_error(monkeypatch):
    long_msg = "\n".join(f"line {i:03d} " + "x" * 90 for i in range(30))
    chunks = bot._split_discord_chunks(long_msg, limit=2000)
    assert len(chunks) >= 2 and all(len(c) <= 2000 for c in chunks)

    posted = []

    class _Resp:
        def __init__(self, fail=False):
            self.fail = fail

        def raise_for_status(self):
            if self.fail:
                raise RuntimeError("HTTP 400")

    monkeypatch.setattr(bot.requests, "post", lambda url, json, timeout: (posted.append((url, json["content"], timeout)), _Resp())[1])
    bot.send_discord_message("https://example.invalid/hook", long_msg, timeout=15)
    assert len(posted) == len(chunks) and all(t == 15 for _, _, t in posted)

    monkeypatch.setattr(bot.requests, "post", lambda url, json, timeout: _Resp(fail=True))
    with pytest.raises(RuntimeError, match="HTTP 400"):
        bot.send_discord_message("https://example.invalid/hook", "hi")
