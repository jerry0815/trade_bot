"""Unit tests for SMA50ThreeStateVol (31%/29% vol hysteresis) and the dedicated
S50 Discord channel integration in bot.py. Fully network-free."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bot
import backtest.strat_backtest as sb
from backtest.strat_backtest import SMA50ThreeStateVol

REPORT_TICKERS = ("QQQ", "TQQQ", "SPY", "^VIX", "KMLM", "TLT", "GLD", "SHY")


def _bars(closes, idx, spread=0.5):
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame(
        {"Open": c, "High": c + spread, "Low": c - spread, "Close": c,
         "Adj Close": c, "Volume": 1.0},
        index=idx,
    )


def _mock_market_data(qqq_closes, gld_boost=False, spread=0.5):
    idx = pd.bdate_range("2025-01-01", periods=len(qqq_closes), name="Date")
    vix = _bars([15.0] * len(qqq_closes), idx, spread=0.1)
    flat = _bars([100.0] * len(qqq_closes), idx, spread=0.1)
    frames = {}
    for t in REPORT_TICKERS:
        if t == "^VIX":
            frames[t] = vix
        elif t in ("QQQ", "TQQQ", "SPY"):
            frames[t] = _bars(qqq_closes, idx, spread=spread)
        elif t == "GLD" and gld_boost:
            frames[t] = _bars(100.0 + np.arange(len(qqq_closes)) * 0.5, idx, spread=0.1)
        else:
            frames[t] = flat
    df = pd.concat(frames, axis=1).swaplevel(axis=1)
    df.columns.names = ["Price", "Ticker"]
    return df


def _s50(pure_echo=True):
    if pure_echo:
        return SMA50ThreeStateVol(
            sma_window=50, atr_multiplier=1.0, vol_window=20,
            vol_exit=0.31, vol_reenter=0.29,
            short_vol_window=10, short_vol_enter=0.24, short_vol_clear=0.22,
        )
    return SMA50ThreeStateVol(
        sma_window=50, atr_multiplier=1.0, vol_window=20,
        vol_exit=0.31, vol_reenter=0.29, short_vol_clear=None,
    )


def test_calm_uptrend_holds_bull_3x():
    closes = list(100.0 + np.arange(160) * 0.25)
    data = _mock_market_data(closes)
    st = _s50().get_live_stats("QQQ", "TQQQ", data=data)

    assert st["s50_state_today"] == "BULL_3X"
    assert st["s50_state_next"] == "BULL_3X"
    assert not st["signal_changed"]
    assert st["target_leverage_next"] == pytest.approx(3.0)
    assert not st["vol_panic_next"]
    assert st["vol_regime_next"] == "CALM"
    assert st["band_position"] == "ABOVE_UPPER"


def test_calm_pullback_below_lower_band_downgrades_to_weak_1x():
    # Smooth uptrend followed by a gentle steady drift below SMA50 - 1*ATR14
    # while keeping 20d realized vol well under 31%.
    up = list(100.0 + np.arange(120) * 0.25)  # reaches 129.75
    # Gentle decline: -0.35/day for 25 days -> ~-0.28%/day -> vol ~5% << 31%
    down = [up[-1] - 0.35 * (k + 1) for k in range(25)]
    data = _mock_market_data(up + down, spread=0.2)

    strat = _s50()
    # Find the exact day where s50_state first switches BULL_3X -> WEAK_1X
    strat.get_live_stats("QQQ", "TQQQ", data=data)
    states = strat.df["s50_state"]
    flip_pos = int(np.where((states.shift(1) == "BULL_3X") & (states == "WEAK_1X"))[0][0])

    # Truncate so that flip_pos - 1 is "today" (signal fires at today's close for tomorrow's open)
    sub_data = data.iloc[:flip_pos]
    st = _s50().get_live_stats("QQQ", "TQQQ", data=sub_data)
    assert st["s50_state_today"] == "BULL_3X"
    assert st["s50_state_next"] == "WEAK_1X"
    assert st["signal_changed"]
    assert st["target_leverage_next"] == pytest.approx(1.0)

    msg = bot.generate_s50_report(_s50(), shared_data=sub_data)
    assert "Signal Change Detected" in msg
    assert "Downgrade — SELL TQQQ, BUY 100% QQQ (1x) at next open" in msg
    assert "PureEcho" in msg
    assert "10d Realized Vol" in msg
    assert len(msg) < bot.DISCORD_MAX_LEN


def test_classic_vol_panic_hysteresis_when_echo_disabled():
    calm = list(100.0 + np.arange(140) * 0.2)
    cur = calm[-1]
    panic_leg = []
    for i in range(25):
        cur *= 1.024 if i % 2 == 0 else 0.976
        panic_leg.append(cur)

    extended = list(calm + panic_leg)
    for _ in range(30):
        extended.append(extended[-1] * 1.001)
    data_ext = _mock_market_data(extended, gld_boost=True)
    strat = _s50(pure_echo=False)
    strat.get_live_stats("QQQ", "TQQQ", data=data_ext)

    df = strat.df
    mid_band = df[(df["Realized_Vol"] > 0.29) & (df["Realized_Vol"] <= 0.31)]
    for dt in mid_band.index:
        pos = df.index.get_loc(dt)
        if pos > 0 and pos + 1 < len(df) and df["vol_panic"].iloc[pos]:
            assert bool(df["vol_panic"].iloc[pos + 1]) is True

    assert bool(strat.df_next["vol_panic"].iloc[-1]) is False
    assert strat.df_next["s50_state"].iloc[-1] in ("BULL_3X", "WEAK_1X")


def test_pure_echo_early_clear_rearm_and_zero_lookahead():
    # 1) Calm uptrend -> 2) High-vol shock (Vol20 > 31%, enters PANIC) ->
    # 3) 10 calm days (Vol10 <= 22% while Vol20 still > 29% -> ECHO_CLEARED!) ->
    # 4) Second shock burst (Vol10 > 24% while Vol20 still > 29% -> re-arms PANIC!) ->
    # 5) 25 calm days (Vol20 <= 29% -> CALM).
    calm = list(100.0 + np.arange(140) * 0.2)
    cur = calm[-1]
    shock1 = []
    for i in range(10):
        cur *= 1.032 if i % 2 == 0 else 0.968
        shock1.append(cur)

    # Verify PANIC triggers right after shock1
    data_panic = _mock_market_data(calm + shock1, gld_boost=True)
    st_panic = _s50().get_live_stats("QQQ", "TQQQ", data=data_panic)
    assert st_panic["realized_vol"] > 0.31
    assert st_panic["vol_regime_next"] == "PANIC"
    assert st_panic["s50_state_next"] == "DEFENSIVE"
    msg_panic = bot.generate_s50_report(_s50(), shared_data=data_panic)
    assert "PANIC" in msg_panic
    assert "Hold **GLD** during 0x Panic" in msg_panic
    assert len(msg_panic) < bot.DISCORD_MAX_LEN

    # 10 calm days: Vol10 drops to ~0% <= 22%, while old shock1 keeps Vol20 > 29%
    cool1 = []
    for _ in range(10):
        cur *= 1.001
        cool1.append(cur)
    data_echo = _mock_market_data(calm + shock1 + cool1, gld_boost=True)
    st_echo = _s50().get_live_stats("QQQ", "TQQQ", data=data_echo)
    assert st_echo["realized_vol"] > 0.29
    assert st_echo["short_realized_vol"] <= 0.22
    assert st_echo["vol_regime_next"] == "ECHO_CLEARED"
    assert st_echo["vol_panic_next"] is False
    assert st_echo["s50_state_next"] in ("BULL_3X", "WEAK_1X")
    msg_echo = bot.generate_s50_report(_s50(), shared_data=data_echo)
    assert "ECHO_CLEARED" in msg_echo
    assert len(msg_echo) < bot.DISCORD_MAX_LEN

    # Second shock: Vol10 spikes > 24% while Vol20 still > 29% -> re-arms PANIC
    shock2 = []
    for i in range(4):
        cur *= 0.965 if i % 2 == 0 else 1.030
        shock2.append(cur)
    data_rearm = _mock_market_data(calm + shock1 + cool1 + shock2, gld_boost=True)
    st_rearm = _s50().get_live_stats("QQQ", "TQQQ", data=data_rearm)
    assert st_rearm["short_realized_vol"] > 0.24
    assert st_rearm["vol_regime_next"] == "PANIC"
    assert st_rearm["s50_state_next"] == "DEFENSIVE"

    # Full recovery: 25 calm days -> Vol20 <= 29% -> CALM
    cool2 = []
    for _ in range(25):
        cur *= 1.001
        cool2.append(cur)
    data_full = _mock_market_data(calm + shock1 + cool1 + shock2 + cool2, gld_boost=True)
    strat = _s50()
    st_full = strat.get_live_stats("QQQ", "TQQQ", data=data_full)
    assert st_full["vol_regime_next"] == "CALM"
    # Zero lookahead: df_next[:-1] must match df exactly
    for col in ("s50_state", "vol_panic", "vol_regime", "target_leverage"):
        assert strat.df_next[col].iloc[:-1].equals(strat.df[col])


def test_volgated_ca2_skips_low_vol_breakdown_and_exits_high_vol(monkeypatch):
    # Gentle low-vol uptrend then slow steady grind below SMA200 - 2.5*ATR
    # with Vol20 staying well under 28% -> VolGated-C+A2 must stay 100% invested!
    up = list(100.0 + np.arange(240) * 0.12)
    cur = up[-1]
    slow_dip = []
    for _ in range(55):
        cur *= 0.996  # -0.4%/day -> annualized vol ~6% << 28%
        slow_dip.append(cur)
    closes_low = up + slow_dip
    idx_low = pd.bdate_range("2025-01-01", periods=len(closes_low), name="Date")
    vix_low = _bars([15.0] * len(closes_low), idx_low, spread=0.1)
    monkeypatch.setattr(sb, "DATA_CACHE", {
        "^NDX": _bars(closes_low, idx_low, spread=0.2),
        "^GSPC": _bars(closes_low, idx_low, spread=0.2),
        "^VIX": vix_low,
    })
    monkeypatch.setattr(sb, "SIGNAL_CACHE", {})
    data_low = _mock_market_data(closes_low, spread=0.2)

    plain = sb.StagedExitDualSignal(sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                                    leverage=2.0, keep=1/3, hold=20)
    gated = sb.StagedExitDualSignal(sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                                    leverage=2.0, keep=1/3, hold=20,
                                    exit_vol_gate=0.28, exit_vol_window=20)
    st_plain = plain.get_live_stats("SPY", "TQQQ", data=data_low)
    st_gated = gated.get_live_stats("SPY", "TQQQ", data=data_low)

    assert st_plain["a2_state"] in ("exit", "window", "final", "cash")
    assert st_gated["a2_state"] == "full"
    assert st_gated["a2_fraction_next"] == pytest.approx(1.0)
    assert st_gated["vol_gate_held_next"] is True
    assert st_gated["exit_vol_now"] <= 0.28
    for col in ("a2_fraction", "a2_day", "base_in_market", "vol_gate_held"):
        assert gated.df_next[col].iloc[:-1].equals(gated.df[col])

    # Primary report surfaces the VolGate hold cleanly and stays under 2000 chars
    strat_d = sb.StagedExitDualSignal(sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                                      trailing_stop_pct=0.08, trailing_stop_cooldown_days=60,
                                      leverage=3.0, keep=1/3, hold=20)
    msg = bot.generate_market_report(sb.SMATrendFollowing(sma_window=200, t2_confirmation=True),
                                     strat_d, gated, shared_data=data_low)
    assert "VolGated C+A2" in msg
    assert "Hold 100% QLD" in msg
    assert "VolGate active" in msg
    assert len(msg) < bot.DISCORD_MAX_LEN

    # Now a sharp high-vol crash (Vol20 > 28%) below lower band -> triggers A2 exit day 0!
    crash_closes = list(up) + [up[-1] * 0.65]
    idx_c = pd.bdate_range("2025-01-01", periods=len(crash_closes), name="Date")
    vix_c = _bars([35.0] * len(crash_closes), idx_c, spread=0.1)
    monkeypatch.setattr(sb, "DATA_CACHE", {
        "^NDX": _bars(crash_closes, idx_c, spread=0.5),
        "^GSPC": _bars(crash_closes, idx_c, spread=0.5),
        "^VIX": vix_c,
    })
    monkeypatch.setattr(sb, "SIGNAL_CACHE", {})
    data_c = _mock_market_data(crash_closes, spread=0.5)
    st_crash = sb.StagedExitDualSignal(sma_window=200, atr_multiplier=2.5, t2_confirmation=False,
                                       leverage=2.0, keep=1/3, hold=20,
                                       exit_vol_gate=0.28, exit_vol_window=20).get_live_stats("SPY", "TQQQ", data=data_c)
    assert st_crash["exit_vol_now"] > 0.28
    assert st_crash["a2_state"] == "exit"
    assert st_crash["a2_fraction_next"] == pytest.approx(1 / 3)
    assert st_crash["vol_gate_held_next"] is False


def test_run_bot_routes_to_both_webhooks_with_single_download(monkeypatch):
    closes = list(100.0 + np.arange(300) * 0.15)
    data = _mock_market_data(closes, gld_boost=True)
    idx = data.index
    vix = _bars([15.0] * len(closes), idx, spread=0.1)
    monkeypatch.setattr(sb, "DATA_CACHE", {
        "^NDX": _bars(closes, idx),
        "^GSPC": _bars(closes, idx),
        "^VIX": vix,
    })
    monkeypatch.setattr(sb, "SIGNAL_CACHE", {})
    monkeypatch.setattr(bot, "refresh_live_index_data", lambda: None)

    downloads = []
    def fake_download(tickers, *a, **k):
        downloads.append(tickers)
        return data

    sent = []
    def fake_send(url, msg, timeout=30):
        sent.append((url, msg))

    monkeypatch.setattr(bot, "_download_with_retry", fake_download)
    monkeypatch.setattr(bot, "send_discord_message", fake_send)
    monkeypatch.setenv("DISCORD_WEBHOOK", "https://example.invalid/primary")
    monkeypatch.setenv("DISCORD_WEBHOOK_S50", "https://example.invalid/s50")

    with pytest.raises(SystemExit) as exc:
        bot.run_bot()
    assert exc.value.code == 0

    assert len(downloads) == 1
    assert len(sent) == 2
    assert sent[0][0] == "https://example.invalid/primary"
    assert "Market Monitor Report" in sent[0][1]
    assert "VolGated C+A2" in sent[0][1]
    assert "QLD" in sent[0][1]
    assert len(sent[0][1]) < bot.DISCORD_MAX_LEN
    assert sent[1][0] == "https://example.invalid/s50"
    assert "SMA50 3-State Vol Monitor Report" in sent[1][1]
    assert "PureEcho" in sent[1][1]
    assert len(sent[1][1]) < bot.DISCORD_MAX_LEN


def test_run_bot_skips_s50_webhook_when_unset(monkeypatch):
    closes = list(100.0 + np.arange(300) * 0.15)
    data = _mock_market_data(closes)
    idx = data.index
    vix = _bars([15.0] * len(closes), idx, spread=0.1)
    monkeypatch.setattr(sb, "DATA_CACHE", {
        "^NDX": _bars(closes, idx),
        "^GSPC": _bars(closes, idx),
        "^VIX": vix,
    })
    monkeypatch.setattr(sb, "SIGNAL_CACHE", {})
    monkeypatch.setattr(bot, "refresh_live_index_data", lambda: None)
    monkeypatch.setattr(bot, "_download_with_retry", lambda *a, **k: data)

    sent = []
    monkeypatch.setattr(bot, "send_discord_message", lambda url, msg, timeout=30: sent.append((url, msg)))
    monkeypatch.setenv("DISCORD_WEBHOOK", "https://example.invalid/primary")
    monkeypatch.delenv("DISCORD_WEBHOOK_S50", raising=False)

    with pytest.raises(SystemExit) as exc:
        bot.run_bot()
    assert exc.value.code == 0
    assert len(sent) == 1
    assert sent[0][0] == "https://example.invalid/primary"
