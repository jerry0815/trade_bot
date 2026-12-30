#!/usr/bin/env python3
"""Export this repo's research numbers for the personal website.

    python scripts/export_site_data.py --out <dir>

Writes three envelope files into <dir> (schema v1, see the website repo's
DATA_CONTRACT.md):

* ``tradebot.json``       -> ``src/data/tradebot.json`` on the site
* ``lowrisk.json``        -> ``src/data/lowrisk.json`` on the site
* ``risk_dashboard.json`` -> ``src/data/risk_dashboard.json`` on the site

The numbers are read from committed, generated outputs and the docs tables
they are copied into (``backtest/*_output.md``, ``README.md``,
``docs/**/*.md``). Nothing is re-run and nothing is fetched. Tables are found
by a nearby heading or by their header row, and rows are matched by their
label, so reordering or adding rows does not break the export.

Labels on the site are Traditional Chinese; the label maps below hold the
exact site strings. Short prose fields (notes, verdicts, the negative-results
list) have no structured source and are constants here.

Uses only the Python standard library. Exits non-zero if a dataset cannot be
produced.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_SLUG = "jerry0815/trade_bot"
SOURCE_URL = "https://github.com/jerry0815/trade_bot"
SCHEMA_VERSION = 1


class ExportError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Markdown helpers
# ---------------------------------------------------------------------------

def read(rel: str) -> str:
    path = REPO_ROOT / rel
    if not path.is_file():
        raise ExportError(f"missing source file: {rel}")
    return path.read_text(encoding="utf-8")


def clean_cell(cell: str) -> str:
    """Strip markdown emphasis and surrounding whitespace from a table cell."""
    s = cell.strip()
    s = s.replace("**", "").replace("`", "")
    s = re.sub(r"(?<!\w)\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"\1", s)  # *italic*
    return s.strip()


def norm_label(s: str) -> str:
    return re.sub(r"\s+", " ", clean_cell(s)).strip().lower()


def _split_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _is_sep(cells: list[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in cells)


class Table:
    def __init__(self, header: list[str], rows: list[list[str]]):
        self.header = [clean_cell(h) for h in header]
        self.rows = rows  # raw cells (cleaned)

    def col(self, name: str) -> int:
        want = norm_label(name)
        for i, h in enumerate(self.header):
            if norm_label(h) == want:
                return i
        raise ExportError(f"column {name!r} not in table header {self.header}")

    def records(self) -> list[dict[str, str]]:
        return [dict(zip(self.header, r)) for r in self.rows]

    def find(self, **match: str) -> dict[str, str]:
        """Return the single row whose cells equal ``match`` (column -> label).

        Keys use the header text; pass them via a dict because headers have
        spaces: ``t.find(**{"Strategy": "VT buy & hold"})``.
        """
        hits = []
        for rec in self.records():
            if all(norm_label(rec.get(k, "")) == norm_label(v) for k, v in match.items()):
                hits.append(rec)
        if len(hits) != 1:
            raise ExportError(f"expected 1 row matching {match}, found {len(hits)}")
        return hits[0]

    def row(self, label: str, col: str | None = None) -> dict[str, str]:
        return self.find(**{col or self.header[0]: label})


def tables_in(text: str) -> list[tuple[int, Table]]:
    """All pipe tables in ``text`` as (start line index, Table)."""
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines) - 1:
        if lines[i].lstrip().startswith("|") and lines[i + 1].lstrip().startswith("|"):
            header = _split_row(lines[i])
            sep = _split_row(lines[i + 1])
            if _is_sep(sep) and len(sep) == len(header):
                rows = []
                j = i + 2
                while j < len(lines) and lines[j].lstrip().startswith("|"):
                    cells = _split_row(lines[j])[: len(header)]
                    cells = [clean_cell(c) for c in cells]
                    if any(cells):  # skip blank spacer rows like "| | | |"
                        cells += [""] * (len(header) - len(cells))
                        rows.append(cells)
                    j += 1
                out.append((i, Table(header, rows)))
                i = j
                continue
        i += 1
    return out


def find_table(text: str, *, after: str | None = None, header_has: list[str] | None = None,
               source: str = "?") -> Table:
    """First table after the line containing ``after`` whose header has all of
    ``header_has`` (case-insensitive substring match on header cells)."""
    lines = text.splitlines()
    start = 0
    if after is not None:
        idx = [k for k, ln in enumerate(lines) if after.lower() in ln.lower()]
        if not idx:
            raise ExportError(f"{source}: anchor {after!r} not found")
        start = idx[0]
    for pos, t in tables_in(text):
        if pos < start:
            continue
        if header_has:
            hdr = [norm_label(h) for h in t.header]
            if not all(any(norm_label(w) == h for h in hdr) for w in header_has):
                continue
        return t
    raise ExportError(f"{source}: no table after {after!r} with header {header_has}")


# ---------------------------------------------------------------------------
# Number helpers
# ---------------------------------------------------------------------------

def num(cell: str) -> Decimal:
    """Parse '24.59%', '−64.78%', '**0.72**', '+5%', '1,234' into a Decimal."""
    s = clean_cell(cell)
    s = s.replace("\u2212", "-").replace("\u2013", "-").replace(",", "")
    s = s.replace("%", "").replace("~", "").replace("≈", "").strip()
    m = re.fullmatch(r"[+-]?\d+(?:\.\d+)?", s)
    if not m:
        raise ExportError(f"not a number: {cell!r}")
    return Decimal(s)


def rnd(value, places: int):
    """Round half-up; places=0 gives an int, otherwise a float."""
    d = value if isinstance(value, Decimal) else num(str(value))
    if places == 0:
        return int(d.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return float(d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def f2(cell: str) -> float:
    return float(num(cell))


def i0(cell: str) -> int:
    return rnd(num(cell), 0)


def wan(cell: str) -> int:
    """Chinese money: '5,365萬' -> 53650000, '1.35億' -> 135000000, '0' -> 0."""
    s = clean_cell(cell).replace(",", "")
    if s.endswith("億"):
        return int(Decimal(s[:-1]) * 100_000_000)
    if s.endswith("萬"):
        return int(Decimal(s[:-1]) * 10_000)
    return int(Decimal(s))


# ---------------------------------------------------------------------------
# tradebot.json
# ---------------------------------------------------------------------------

# Prose-only fields: no structured source, kept as constants (site strings).
TB_NOTES = {
    "table1_3x": "^NDX，3× 槓桿，26 年滾動視窗（172 個），1986-04-29 ~ 2000-07-28 起始",
    "smaVsEma": "^NDX 自身訊號，各槓桿層級（Table 1）",
    "signalSource": "3× ^NDX，SMA 200 (ATR×2.5)，26 年滾動視窗（172 個）",
    "tenYear": "365 個逐月重疊的 10 年視窗（1986–2016 起始），隔日開盤成交，稅前",
}

TB_NEGATIVE = [
    {"idea": "選擇權疊加（Covered call / Collar / 保護性賣權）",
     "result": "Calmar：純趨勢 0.35–0.47 vs 所有疊加 ≤ 0.18；Collar 為負", "verdict": "放棄"},
    {"idea": "EMA 50/200 取代 SMA 200",
     "result": "報酬幾乎相同，但回撤在各槓桿層級都較深", "verdict": "中性 → 保留 SMA"},
    {"idea": "波動率目標部位調整",
     "result": "Sharpe 0.66–0.68 vs 0.67，與趨勢規則重複", "verdict": "中性"},
    {"idea": "動態三檔槓桿（中間檔 1–2×）",
     "result": "Calmar 0.22–0.23 vs 0.31，回撤更深（-89% ~ -93%）", "verdict": "負面"},
    {"idea": "波動率放大槓桿至 4×/5×",
     "result": "上限越高 Calmar / Sharpe 單調變差", "verdict": "否定"},
    {"idea": "Velocity stop（固定視窗停損）",
     "result": "崩盤保護相當或更好，但報酬成本高 3–6 倍且交易更多", "verdict": "不採用"},
    {"idea": "14 種替代停損（提前解鎖／ATR 停損／冷卻降檔）",
     "result": "提前解鎖在 2000 死貓跳全破防（−85%～−90%）；ATR 與降檔不穩", "verdict": "不採用"},
    {"idea": "高頻均線波動輪動（V2.0：EMA 5/15/30 + 波動濾網）",
     "result": "與現行策略各半混搭且嚴格隔日開盤表現佳，但單獨年換手 ~14 次、晚 1 天換倉即掉 3.2 個百分點", "verdict": "不作低頻預設"},
    {"idea": "8 大類 30+ 種替代降槓桿指標（SMA50 / VIX / 利差等）",
     "result": "40 年長週期皆無法同時打敗 D+A2 3× 或靜態 2×（信用利差補入 1987 崩至最大回撤 −78%～−87%）", "verdict": "不採用"},
]

# README "Backtest Results — Final Decision" table: source label -> site label
TB_HEADLINE = [
    ("Dual-signal agreement + Trailing Stop 8%/60d", "雙訊號 + 移動停損（免稅帳戶，推薦）"),
    ("Dual-signal agreement (no stop)", "雙訊號，無停損（應稅帳戶）"),
    ("Buy & Hold (baseline)", "3× 買進持有（基準）"),
]

# docs/strategies/core-trend-signal.md Table 1 strategy -> site label
TB_TABLE1 = [
    ("Buy & Hold", "買進持有"),
    ("SMA 200 (ATR x2.5, T+2)", "SMA 200 (ATR×2.5, T+2)"),
    ("EMA 50/200", "EMA 50/200"),
    ("VIX < 25", "VIX < 25"),
    ("RSI 30/70", "RSI 30/70"),
]
TB_TIERS = [("1x", "1×"), ("2x", "2×"), ("3x", "3×")]

# docs/strategies/dual-signal-agreement.md Table 4 setup -> (site label, best)
TB_SIGNAL = [
    ("NDX own signal", "NDX 自身訊號", False),
    ("NDX own signal [T+2]", "NDX 自身訊號 [T+2]", False),
    ("S&P 500 signal", "S&P 500 訊號", False),
    ("S&P 500 signal [T+2]", "S&P 500 訊號 [T+2]", False),
    ("Dual-signal agreement", "雙訊號一致", True),
    ("Dual-signal agreement [T+2]", "雙訊號一致 [T+2]", False),
    ("Dual-signal agreement + Trailing Stop 8%/60d", "雙訊號 + 移動停損 8%/60d", True),
]

# docs/strategies/trailing-stop.md Table 5
TB_CRASH_EVENTS = [
    ("Black Monday 1987", "1987 黑色星期一"),
    ("Dot-com crash", "網路泡沫"),
    ("2008 GFC", "2008 金融海嘯"),
    ("COVID crash", "COVID 崩盤"),
    ("2022 rate-shock bear", "2022 升息熊市"),
]
TB_CRASH_SERIES = [
    ("Buy & Hold (3x)", "3× 買進持有"),
    ("C: Dual-signal agreement", "雙訊號（無停損）"),
    ("D: Dual-signal agreement + Trailing Stop 8%/60d", "雙訊號 + 移動停損"),
]

# README 10-year table: Cfg -> (site strategy label, best)
TB_TENYEAR = [
    ("A", "SMA + T+2（舊版基準）", False),
    ("B", "A + S&P 停損 8%/60d", False),
    ("C", "雙訊號（無 T+2）", False),
    ("D", "雙訊號 + S&P 停損 8%/60d（推薦）", True),
    ("BH", "NDX 1× 買進持有", False),
]


def _oos_variant_label(family: str, atr: str, signal: str, t2: str) -> str:
    atr = atr.strip()
    atr_s = "無 ATR" if atr.lower() == "none" else "ATR×" + atr.lstrip("x×")
    sig_s = "S&P 訊號" if "S&P" in signal else "NDX 自身訊號"
    t2_s = "T+2 開" if t2.strip().lower() == "on" else "T+2 關"
    return f"{family}, {atr_s}, {sig_s}, {t2_s}"


def build_oos() -> dict:
    src = "docs/out-of-sample-validation-2026-07-28.md"
    text = read(src)
    m = re.search(r"IN-SAMPLE WINNER:\s*(\w+)\s*\|\s*ATR=(\S+)\s*\|\s*Signal=([^|]+?)\s*\|\s*T\+2=(\w+)", text)
    if not m:
        raise ExportError(f"{src}: IN-SAMPLE WINNER line not found")
    fam, atr, sig, t2 = m.groups()
    m2 = re.search(r"Selection-phase[^\n]*?Avg TWR\s*([\d.]+)%", text)
    if not m2:
        raise ExportError(f"{src}: selection-phase Avg TWR not found")
    in_twr = float(m2.group(1))

    variants = []  # (family, atr, signal, t2, twr)
    for family in ("SMA", "EMA"):
        t = find_table(text, after=f"### {family} — Out-of-Sample Evaluation",
                       header_has=["ATR", "Signal", "T+2", "TWR"], source=src)
        for r in t.records():
            variants.append((family, r["ATR"], r["Signal"], r["T+2"], num(r["TWR"])))
    if not variants:
        raise ExportError(f"{src}: no out-of-sample variants")

    def same(v, f, a, s, t):
        return (v[0] == f and v[1].strip() == a.strip() and norm_label(v[2]) == norm_label(s)
                and v[3].strip().lower() == t.strip().lower())

    winners = [v for v in variants if same(v, fam, atr, sig, t2)]
    if len(winners) != 1:
        raise ExportError(f"{src}: in-sample winner row not found in appendix tables")
    win = winners[0]
    ranked = sorted(variants, key=lambda v: v[4], reverse=True)
    rank = 1 + sum(1 for v in variants if v[4] > win[4])
    best = ranked[0]
    twrs = sorted(v[4] for v in variants)
    n = len(twrs)
    median = twrs[n // 2] if n % 2 else (twrs[n // 2 - 1] + twrs[n // 2]) / 2
    return {
        "inSampleWinner": _oos_variant_label(*win[:4]),
        "inSampleTwr": in_twr,
        "oosTwr": float(win[4]),
        "oosRank": rank,
        "variants": n,
        "oosBest": _oos_variant_label(*best[:4]),
        "oosBestTwr": float(best[4]),
        "median": rnd(median, 2),
        "min": float(twrs[0]),
    }


def build_tradebot() -> dict:
    readme = read("README.md")

    # headline
    t = find_table(readme, after="## Backtest Results — Final Decision",
                   header_has=["Configuration", "Avg TWR", "Worst DD"], source="README.md")
    headline_rows = []
    for src_label, site_label in TB_HEADLINE:
        r = t.row(src_label, "Configuration")
        headline_rows.append({"config": site_label, "avg": f2(r["Avg TWR"]),
                              "dd": f2(r["Worst DD"]), "trades": i0(r["Avg Trades"])})
    m = re.search(r"returns\s*\**≈\s*([\d.]+)%/yr\**\s*at\s*\**≈\s*([−-]?[\d.]+)%\s*max drawdown\**"
                  r".*?Sharpe\s*≈\s*([\d.]+)\**.*?Calmar\s*≈\s*([\d.]+)", readme, re.S)
    if not m:
        raise ExportError("README.md: single-path summary (≈CAGR / maxDD / Sharpe / Calmar) not found")
    single = {"cagr": rnd(num(m.group(1)), 0), "maxdd": rnd(num(m.group(2)), 0),
              "sharpe": f2(m.group(3)), "calmar": f2(m.group(4))}

    # Table 1 (core trend signal)
    src = "docs/strategies/core-trend-signal.md"
    core = read(src)
    t1 = find_table(core, after="### Table 1:", header_has=["Leverage", "Strategy", "Avg TWR"], source=src)
    rows3 = []
    for src_label, site_label in TB_TABLE1:
        r = t1.find(**{"Leverage": "3x", "Strategy": src_label})
        rows3.append({"strategy": site_label, "avg": f2(r["Avg TWR"]), "med": f2(r["Med TWR"]),
                      "worst": f2(r["Worst TWR"]), "dd": f2(r["Worst DD"]),
                      "trades": i0(r["Avg Trades"])})
    sma_ema = {"note": TB_NOTES["smaVsEma"], "tiers": [s for _, s in TB_TIERS]}
    for key, label in (("sma", "SMA 200 (ATR x2.5, T+2)"), ("ema", "EMA 50/200")):
        avg, dd = [], []
        for tier, _ in TB_TIERS:
            r = t1.find(**{"Leverage": tier, "Strategy": label})
            avg.append(f2(r["Avg TWR"]))
            dd.append(f2(r["Worst DD"]))
        sma_ema[key] = {"avg": avg, "dd": dd}

    # Table 4 (signal source)
    src = "docs/strategies/dual-signal-agreement.md"
    t4 = find_table(read(src), after="### Table 4:", header_has=["Setup", "Avg TWR"], source=src)
    sig_rows = []
    for src_label, site_label, best in TB_SIGNAL:
        r = t4.row(src_label, "Setup")
        row = {"setup": site_label, "avg": f2(r["Avg TWR"]), "med": f2(r["Med TWR"]),
               "worst": f2(r["Worst TWR"]), "dd": f2(r["Worst DD"]), "trades": i0(r["Avg Trades"])}
        if best:
            row["best"] = True
        sig_rows.append(row)

    # Table 5 (crash events)
    src = "docs/strategies/trailing-stop.md"
    t5 = find_table(read(src), after="### Table 5:", header_has=["Setup"], source=src)
    series = []
    for src_label, site_label in TB_CRASH_SERIES:
        r = t5.row(src_label, "Setup")
        series.append({"name": site_label, "values": [f2(r[col]) for col, _ in TB_CRASH_EVENTS]})

    # README 10-year table
    t10 = find_table(readme, after="10-year rolling windows",
                     header_has=["Cfg", "Avg CAGR", "Avg Sharpe", "Worst DD"], source="README.md")
    ten_rows = []
    for cfg, site_label, best in TB_TENYEAR:
        r = t10.row(cfg, "Cfg")
        row = {"cfg": cfg, "strategy": site_label, "avg": f2(r["Avg CAGR"]),
               "worst": f2(r["Worst-window CAGR"]), "neg": f2(r["% windows <0"]),
               "sharpe": f2(r["Avg Sharpe"]), "dd": f2(r["Worst DD"])}
        if best:
            row["best"] = True
        ten_rows.append(row)

    # Table 7 (QQQ 1x)
    src_q = "docs/strategies/qqq-1x.md"
    t7 = find_table(read(src_q), after="### Table 7:", header_has=["Setup", "Avg TWR"], source=src_q)

    def _qrow(label: str) -> dict:
        r = t7.row(label, "Setup")
        return {"avg": f2(r["Avg TWR"]), "med": f2(r["Med TWR"]),
                "worst": f2(r["Worst TWR"]), "dd": f2(r["Worst DD"]),
                "trades": i0(r["Avg Trades"])}

    qqq1x = {
        "dual": _qrow("Dual-signal agreement"),
        "dualStop": _qrow("Dual-signal agreement + Trailing Stop 8%/60d"),
        "bh": _qrow("Buy & Hold"),
    }

    # Staged exit (A2) comparison (C, C+A2, D, D+A2)
    src_a2 = "docs/staged-exit-analysis-2026-12.md"
    ta2 = find_table(read(src_a2), after="## 全部變體比較",
                     header_has=["變體", "10 年平均 稅前", "10 年平均 稅後", "Sharpe 1990–"], source=src_a2)
    staged_rows = []
    for key, label, best in (
        ("C", "C：雙訊號（無停損）", False),
        ("C+A2", "C + A2：雙訊號 + 分批出場（應稅帳戶）", True),
        ("D", "D：雙訊號 + 移動停損", False),
        ("D+A2", "D + A2：雙訊號 + 移動停損 + 分批出場（免稅帳戶）", True),
    ):
        r = ta2.row(key, "變體")
        row = {
            "cfg": key, "label": label,
            "cagr10Pre": f2(r["10 年平均 稅前"]),
            "cagr10Tax": f2(r["10 年平均 稅後"]),
            "worst10": f2(r["10 年最差（主要指標）"]),
            "worstDd10": f2(r["10 年最差回撤"]),
            "sharpe": f2(r["Sharpe 1990–"]),
            "cagrFull": f2(r["CAGR 1990–"]),
            "maxddFull": f2(r["最大回撤 1990–"]),
            "tradesPerYr": f2(r["交易/年"]),
        }
        if best:
            row["best"] = True
        staged_rows.append(row)
    staged_exit = {
        "rule": "出場時先賣 2/3、保留 1/3 最多 20 個交易日；若期間重新出現進場訊號則買回滿倉，否則第 20 天賣出剩餘 1/3",
        "rows": staged_rows,
    }

    return {
        "source": SOURCE_URL,
        "headline": {"rows": headline_rows, "singlePath": single},
        "table1_3x": {"note": TB_NOTES["table1_3x"], "rows": rows3},
        "smaVsEma": sma_ema,
        "signalSource": {"note": TB_NOTES["signalSource"], "rows": sig_rows},
        "crash": {"events": [s for _, s in TB_CRASH_EVENTS], "series": series},
        "tenYear": {"note": TB_NOTES["tenYear"], "rows": ten_rows},
        "qqq1x": qqq1x,
        "stagedExit": staged_exit,
        "negative": [dict(x) for x in TB_NEGATIVE],
        "oos": build_oos(),
    }


# ---------------------------------------------------------------------------
# lowrisk.json
# ---------------------------------------------------------------------------

LR_SCREEN = "backtest/low_risk_screen_output.md"
LR_SHARPE = "backtest/sharpe_improvement_screen_output.md"
LR_FIRE = "docs/fire-handoff/FIRE_research_handoff.md"

# (section heading in low_risk_screen_output.md, source label, site label, best)
LR_GLOBAL = [
    ("VT buy & hold", "VT 買進持有", False),
    ("60/40 VT / total bond", "60/40 VT / 總體債", False),
    ("G1 VT own band (SMA200 ±2.5 ATR) → cash", "G1 VT 自身帶 → 現金", False),
    ("G2 VT own band → bonds (gated)", "G2 VT 自身帶 → 美債（動能閘）", True),
    ("G3 VT 10-month SMA (monthly) → cash", "G3 VT 10 個月均線 → 現金", False),
    ("G4 D signal → VT, out → bonds (gated)", "G4 D 訊號 → VT，出場 → 美債", False),
    ("G5 GEM dual momentum (US / intl / bonds)", "G5 GEM 雙動能（月）", False),
    ("G6 50% G2 + 50% GEM", "G6 50% G2 + 50% GEM", False),
]
LR_US = [
    ("S&P 500 buy & hold", "S&P 500 買進持有", False, "US-focused"),
    ("60/40 S&P / total bond", "60/40 S&P / 總體債", False, "US-focused"),
    ("U1 D signal → S&P 1x, out → cash", "U1 D 訊號 → S&P 1×，出場 → 現金", False, "US-focused"),
    ("U2 D signal → S&P 1x, out → bonds (gated)", "U2 D 訊號 → S&P 1×，出場 → 美債（動能閘）", True, "US-focused"),
    ("U3 S&P own band (single signal, no stop) → cash", "U3 S&P 自身帶（不停損）→ 現金", False, "US-focused"),
    ("U4 D signal → S&P vol-target 12% → cash", "U4 D 訊號 → S&P 波動率目標 12%", False, "US-focused"),
    ("U5 D signal → NDX 1x, out → cash", "U5 D 訊號 → NDX 1×，出場 → 現金", False, "US-focused"),
    ("U6 ⅓ D (3x prod.) + ⅔ bonds (gated)", "U6 ⅓ D（3×）+ ⅔ 美債（動能閘）", False, "US-focused"),
    ("D signal → S&P 2x, out → cash", "D 訊號 → S&P 2×（不採用）", False, "Rejected variants"),
]
# picks: key, site name, rule (static), section, source label, best, bench
LR_PICKS = [
    ("U2", "U2 美股版", "D 訊號 → S&P 500 1×；出場 → 動能閘中期美債",
     "US-focused", "U2 D signal → S&P 1x, out → bonds (gated)", True, False),
    ("G2", "G2 全球版", "VT 自身 SMA200 ±2.5·ATR 帶，不停損；出場 → 動能閘中期美債",
     "Global", "G2 VT own band → bonds (gated)", True, False),
    ("X1", "X1 混合", "50% U1（D 訊號 → S&P，出場放現金）+ 50% G2",
     "Cross", "X1 50% U1 (US) + 50% G2 (global)", False, False),
    ("VT", "VT 買進持有", "對照組", "Global", "VT buy & hold", False, True),
    ("6040", "60/40（VT / 總體債）", "對照組", "Global", "60/40 VT / total bond", False, True),
    ("SPX", "S&P 500 買進持有", "對照組", "US-focused", "S&P 500 buy & hold", False, True),
]
# rejected VT variants: source label, site label, verdict (static prose)
LR_REJECTED = [
    ("VT own band + 8% VT stop → bonds (gated)", "VT 帶 + 8% VT 移動停損 → 美債",
     "2008 年前最好（Sharpe 1.29），之後最差"),
    ("VT own band + 6% VT stop → cash", "VT 帶 + 6% VT 停損 → 現金", "一般的回檔就被洗出場"),
    ("Dual VT & S&P band → cash", "VT 與 S&P 雙訊號帶", "比較慢，沒有比較好"),
]
# FIRE table rows: (source strategy, source spend cell, site label, annualSpend)
LR_FIRE_ROWS = [
    ("VT", "50萬", "VT 買進持有", 500000),
    ("60/40", "50萬", "60/40", 500000),
    ("A1", "50萬", "U1（D 訊號 → S&P）", 500000),
    ("VTATR_bond", "50萬", "G2（VT 帶 → 美債）", 500000),
    ("VT", "100萬", "VT 買進持有", 1000000),
    ("A1", "100萬", "U1", 1000000),
    ("VTATR_bond", "100萬", "G2", 1000000),
]
# signal tweaks: site label, [source rows], verdict (static prose)
LR_TWEAKS = [
    ("VIX > 30 / > 35 時出場", ["D + exit while VIX > 30", "D + exit while VIX > 35"], "list",
     "較差 / 持平：VIX 飆高時，趨勢規則或停損通常已經出場"),
    ("VIX > 30 時降到 1.5×", ["D, gear down to 1.5x while VIX > 30"], "list", "較差"),
    ("多週期均線組合（SMA 150/200/250 等）",
     ["Lookback ensemble SMA(150, 200, 250) + stop", "Lookback ensemble SMA(100, 150, 200, 250) + stop"],
     "range", "較差：底部震盪時部分進場反覆虧損"),
    ("信用利差濾網（Baa−10y 63 日擴大 50bp）", ["D + exit while Baa spread +50bp/63d"], "list",
     "持平：最差 10 年視窗略改善，但不值得多一個資料來源"),
]
# bond sleeve rows (section 2): source label, site label, best
LR_SLEEVE = [
    ("D — production", "D：生產版（出場放現金）", False),
    ("D, out-of-market → long Treasuries", "D，出場 → 長天期美債", False),
    ("D, out-of-market → Treasuries if 126d mom > 0", "D，出場 → 美債（126 日動能 > 0 才持有）", False),
    ("80% [D, out→T mom] + 20% Treasuries 2x mom (candidate)",
     "80% [D，出場 → 美債動能閘] + 20% 2× 美債（動能閘）", True),
    ("70% [D, out→T mom] + 30% Treasuries 2x mom", "70% [同上] + 30% 2× 美債（動能閘）", False),
]


def _screen_table(text: str, section: str) -> Table:
    return find_table(text, after=f"## {section}", header_has=["Strategy", "CAGR %", "Sharpe"],
                      source=LR_SCREEN)


def _screen_row(rec: dict, label: str, best: bool) -> dict:
    row = {
        "strategy": label,
        "cagr": rnd(num(rec["CAGR %"]), 1),
        "sharpe": f2(rec["Sharpe"]),
        "maxdd": rnd(num(rec["MaxDD %"]), 0),
        "y2008": rnd(num(rec["2008 %"]), 0),
        "y2022": rnd(num(rec["2022 %"]), 0),
        "worst10y": rnd(num(rec["Worst 10y CAGR %"]), 1),
        "oos": {
            "cagr": rnd(num(rec["2008+ CAGR %"]), 1),
            "sharpe": f2(rec["2008+ Sharpe"]),
            "maxdd": float(rnd(num(rec["2008+ MaxDD %"]), 0)),
        },
    }
    if best:
        row["best"] = True
    return row


def _fmt_pct(d: Decimal, places: int = 1) -> str:
    return f"{rnd(d, places):.{places}f}%"


def build_lowrisk() -> dict:
    text = read(LR_SCREEN)
    sections = {s: _screen_table(text, s)
                for s in ("Global", "US-focused", "Cross", "Rejected variants")}

    picks = []
    for key, name, rule, sec, label, best, bench in LR_PICKS:
        r = sections[sec].row(label, "Strategy")
        picks.append({
            "key": key, "name": name, "rule": rule,
            "full": {"cagr": rnd(num(r["CAGR %"]), 1), "sharpe": f2(r["Sharpe"]),
                     "maxdd": rnd(num(r["MaxDD %"]), 0)},
            "oos": {"cagr": rnd(num(r["2008+ CAGR %"]), 1), "sharpe": f2(r["2008+ Sharpe"]),
                    "maxdd": rnd(num(r["2008+ MaxDD %"]), 0)},
            "best": best, "bench": bench,
        })

    glob = [_screen_row(sections["Global"].row(src, "Strategy"), site, best)
            for src, site, best in LR_GLOBAL]
    us = [_screen_row(sections[sec].row(src, "Strategy"), site, best)
          for src, site, best, sec in LR_US]

    rejected = []
    for src, site, verdict in LR_REJECTED:
        r = sections["Rejected variants"].row(src, "Strategy")
        rejected.append({
            "variant": site, "sharpe": f2(r["Sharpe"]),
            "oos": f"{_fmt_pct(num(r['2008+ CAGR %']))} / {num(r['2008+ Sharpe']):.2f}",
            "verdict": verdict,
        })

    ft = find_table(read(LR_FIRE), header_has=["策略", "年開銷", "曾跌破 2000 萬（實質）", "累計稅中位"],
                    source=LR_FIRE)
    fire = []
    for src, spend, site, annual in LR_FIRE_ROWS:
        r = ft.find(**{"策略": src, "年開銷": spend})
        fire.append({
            "strategy": site, "annualSpend": annual,
            "pBelow20m": rnd(num(r["曾跌破 2000 萬（實質）"]) / 100, 2),
            "worstDd": rnd(num(r["最大回撤最差"]), 0),
            "median20yReal": wan(r["20 年後實質中位"]),
            "taxMedian": wan(r["累計稅中位"]),
        })

    stext = read(LR_SHARPE)
    tw = find_table(stext, after="## 1. Signal tweaks", header_has=["Strategy", "CAGR", "Sharpe"],
                    source=LR_SHARPE)
    tweaks = []
    for site, srcs, mode, verdict in LR_TWEAKS:
        recs = [tw.row(s, "Strategy") for s in srcs]
        sh = sorted(num(r["Sharpe"]) for r in recs) if mode == "range" else [num(r["Sharpe"]) for r in recs]
        cg = sorted(num(r["CAGR"]) for r in recs) if mode == "range" else [num(r["CAGR"]) for r in recs]
        if mode == "range" and len(recs) > 1:
            sharpe_s = f"{sh[0]:.2f}–{sh[-1]:.2f}"
            cagr_s = f"{rnd(cg[0], 1):.1f}–{_fmt_pct(cg[-1])}"
        else:
            sharpe_s = " / ".join(f"{x:.2f}" for x in sh)
            cagr_s = " / ".join(_fmt_pct(x) for x in cg)
        tweaks.append({"tweak": site, "sharpe": sharpe_s, "cagr": cagr_s, "verdict": verdict})

    sl = find_table(stext, after="## 2. Bonds", header_has=["Strategy", "CAGR", "Sharpe", "10y avg Sharpe"],
                    source=LR_SHARPE)
    sleeve = []
    for src, site, best in LR_SLEEVE:
        r = sl.row(src, "Strategy")
        row = {"variant": site, "cagr": rnd(num(r["CAGR"]), 1), "sharpe": f2(r["Sharpe"]),
               "maxdd": rnd(num(r["MaxDD"]), 0), "rolling10ySharpe": f2(r["10y avg Sharpe"]),
               "y2022": rnd(num(r["2022"]), 0)}
        if best:
            row["best"] = True
        sleeve.append(row)

    return {
        "source": SOURCE_URL,
        "picks": picks,
        "global": glob,
        "us": us,
        "rejectedVt": rejected,
        "fire": fire,
        "tweaks": tweaks,
        "sleeve": sleeve,
    }


# ---------------------------------------------------------------------------
# risk_dashboard.json
# ---------------------------------------------------------------------------

RD_OUTPUT = "backtest/risk_dashboard_output.md"
RD_BOOT = "backtest/bootstrap_tail_risk_output.md"
RD_STOP = "backtest/stop_alternatives_screen_output.md"

RD_SUMMARY_ROWS = [
    ("D+A2 3x (tax-adv flagship)", "D+A2 3×（免稅主力）", True, False),
    ("D 3x (pre-A2)", "D 3×（不含分批出場）", False, False),
    ("C+A2 3x (taxable, pre-tax)", "C+A2 3×（應稅・稅前）", False, False),
    ("C+A2 3x (taxable, after-tax)", "C+A2 3×（應稅・稅後）", False, False),
    ("D+A2 2.5x (50%TQQQ+50%QLD)", "D+A2 2.5×（半 TQQQ + 半 QLD）", True, False),
    ("D+A2 2x (QLD tier)", "D+A2 2×（QLD）", True, False),
    ("D+A2 1x (^NDX)", "D+A2 1×（NDX）", False, False),
    ("D 1x (^GSPC low-risk, cash)", "D 1×（S&P 500 低風險）", False, False),
    ("BH 1x (^NDX)", "買進持有 1×（NDX）", False, True),
    ("BH 1x (^GSPC)", "買進持有 1×（S&P 500）", False, True),
    ("BH 3x (TQQQ)", "買進持有 3×（TQQQ）", False, True),
]

RD_EPISODE_NOTES = {
    "1987-10-05": "1987 股災 + 1990 波灣衰退",
    "2000-07-17": "2000 網路泡沫（停損救回大半）",
    "2004-01-16": "無股災高波動橫盤慢熬 + 2008",
    "1992-01-15": "1992 科技股修正",
    "2024-07-10": "2024–2026 震盪／關稅／雙巴（進行中）",
    "2020-02-19": "COVID 閃崩（21 日內 −49.1%）",
    "2021-11-19": "2022 升息熊市",
}

RD_ERAS = [
    ("1986-2009", "1986–2009（含 87/00/08 股災）"),
    ("2003-2026", "2003–2026（網路泡沫後）"),
    ("2010-2026", "2010–2026（TQQQ 上市後）"),
    ("2020-2026", "2020–2026（高利率與 V 轉震盪）"),
]

RD_ERA_STRATS = [
    ("D+A2 3x (tax-adv flagship)", "d3x"),
    ("C+A2 3x (taxable, pre-tax)", "c3x"),
    ("D+A2 2x (QLD tier)", "d2x"),
    ("BH 1x (^NDX)", "bhNdx"),
]

RD_BOOT_ROWS = [
    ("D+A2 3x (tax-adv flagship)", "D+A2 3×（免稅主力）", False),
    ("C+A2 3x (taxable, pre-tax)", "C+A2 3×（應稅・稅前）", False),
    ("C+A2 3x (taxable, after-tax)", "C+A2 3×（應稅・稅後）", False),
    ("D+A2 2x (QLD tier)", "D+A2 2×（QLD）", True),
]

RD_FRAGILITY_ROWS = [
    ("Stop 6% / 60d", "6% / 60 日", False),
    ("Stop 7% / 60d", "7% / 60 日", False),
    ("Stop 8% / 60d (prod)", "8% / 60 日（現行）", True),
    ("Stop 9% / 60d", "9% / 60 日", False),
    ("Stop 10% / 60d", "10% / 60 日", False),
    ("Stop 8% / 20d", "8% / 20 日", False),
    ("Stop 8% / 40d", "8% / 40 日", False),
    ("Stop 8% / 90d", "8% / 90 日", False),
]

RD_BLEND_ROWS = [
    ("50/50 D+A2 & C+A2 (3.0x, pre-tax)", "50/50 D+A2 & C+A2（3×，稅前）", True),
    ("50/50 D(tax-adv) + C(taxable after-tax) (3.0x)", "50/50 免稅 D + 應稅 C 稅後（3×）", False),
    ("50/50 D(tax-adv) + C(taxable after-tax) (2.5x)", "50/50 免稅 D + 應稅 C 稅後（2.5×）", True),
    ("50/50 D(tax-adv) + C(taxable after-tax) (2.0x)", "50/50 免稅 D + 應稅 C 稅後（2×）", False),
    ("50/50 D+A2 & C+A2 (2.0x, pre-tax)", "50/50 D+A2 & C+A2（2×，稅前）", True),
]

RD_STOP_ALT_ROWS = [
    ("Baseline D+A2 (8%/60d)", "基準：D+A2（8% / 60 日）", "基準（回撤控制高原）", True),
    ("Baseline C+A2 (No Stop)", "基準：C+A2（無停損）", "抗 V 轉，但回撤極深", False),
    ("H1a: 8%/60d + Reclaim Peak (min10)", "提前解鎖：站回前高", "2000 死貓跳破防", False),
    ("H1c: 8%/60d + Reclaim SMA50 (min10)", "提前解鎖：站回 50 日均線", "2000 死貓跳破防", False),
    ("H2a: Chandelier 5xATR / 60d", "波動停損：Chandelier 5×ATR", "過度交易、報酬下滑", False),
    ("H2b: Chandelier 6xATR / 60d", "波動停損：Chandelier 6×ATR", "漏掉 2000 崩盤", False),
    ("H3a: 8%/60d Gear->1x (1/3) in CD", "冷卻期降檔至 1×", "鄰域不穩、水下 11.9 年", False),
]


def _slash_nums(cell: str, count: int) -> list[float]:
    parts = [p.strip() for p in clean_cell(cell).split("/")]
    if len(parts) != count:
        raise ExportError(f"expected {count} slash-separated numbers in {cell!r}")
    out = []
    for p in parts:
        p = p.rstrip("yY")
        out.append(f2(p))
    return out


def _yrs(cell: str) -> float:
    m = re.search(r"([+-]?\d+(?:\.\d+)?)y", clean_cell(cell))
    if not m:
        raise ExportError(f"years value not found in {cell!r}")
    return float(m.group(1))


def _cvar_pair(cell: str) -> tuple[float, float]:
    m = re.search(r"([−-]?[\d.]+)%\s*\(([−-]?[\d.]+)%\)", clean_cell(cell))
    if not m:
        raise ExportError(f"CVaR pair not found in {cell!r}")
    return f2(m.group(1)), f2(m.group(2))


def build_risk_dashboard() -> dict:
    rd = read(RD_OUTPUT)
    boot = read(RD_BOOT)
    stop = read(RD_STOP)

    # Meta range
    m_rng = re.search(r"(\d{4}-\d{2}-\d{2})\s*->\s*(\d{4}-\d{2}-\d{2})", rd)
    if not m_rng:
        raise ExportError(f"{RD_OUTPUT}: date range not found in header")
    start_date, end_date = m_rng.groups()

    m_boot = re.search(r"([\d,]+)\s+synthetic\s+(\d+)-year\s+paths", boot)
    m_blk = re.search(r"expected block length\*\*:\s*(\d+)\s+trading days", boot)
    if not (m_boot and m_blk):
        raise ExportError(f"{RD_BOOT}: bootstrap metadata not found")

    # Section 1: Full-history 4-dimension summary
    t1 = find_table(rd, after="## 1. Full-History", header_has=["Strategy", "CAGR", "UI"], source=RD_OUTPUT)
    summary = []
    for src_label, site_label, best, bench in RD_SUMMARY_ROWS:
        r = t1.row(src_label, "Strategy")
        sh_rf0, sh_ex = _slash_nums(r["Sharpe (rf=0 / ex)"], 2)
        upi_rf0, upi_ex = _slash_nums(r["UPI (rf=0 / ex)"], 2)
        cer_g2, cer_g3 = _slash_nums(r["CER g=2 / g=3"], 2)
        dd30, dd50 = _slash_nums(r["DD>=30% / >=50%"], 2)
        loss5y, p5_5y = _slash_nums(r["5y Loss% / P5"], 2)
        cvar21, worst21 = _cvar_pair(r["21d CVaR5% (Worst)"])
        row = {
            "label": site_label,
            "cagr": f2(r["CAGR"]),
            "vol": f2(r["Vol"]),
            "sharpeRf0": sh_rf0,
            "sharpeEx": sh_ex,
            "maxdd": f2(r["MaxDD"]),
            "calmar": f2(r["Calmar"]),
            "ui": f2(r["UI"]),
            "upiRf0": upi_rf0,
            "upiEx": upi_ex,
            "cerG2": cer_g2,
            "cerG3": cer_g3,
            "maxUw": _yrs(r["MaxUW"]),
            "dd30": dd30,
            "dd50": dd50,
            "mdd5yMed": f2(r["5y MDD Med"]),
            "loss5y": loss5y,
            "p5Cagr5y": p5_5y,
            "cvar21d": cvar21,
            "worst21d": worst21,
            "daysLt10": i0(r["Days<-10%"]),
        }
        if best:
            row["best"] = True
        if bench:
            row["bench"] = True
        summary.append(row)

    # Section 2A: D+A2 3x Top-7 underwater episodes
    t_ep = find_table(rd, after="### D+A2 3x (tax-adv flagship)",
                      header_has=["Depth", "Peak", "Trough", "Recovery", "Underwater"], source=RD_OUTPUT)
    episodes = []
    for r in t_ep.records():
        peak = r["Peak"]
        recov = r["Recovery"]
        episodes.append({
            "rank": r["#"],
            "depth": f2(r["Depth"]),
            "peak": peak,
            "trough": r["Trough"],
            "recovery": "尚未創高" if recov.upper() == "UNRECOVERED" else recov,
            "years": _yrs(r["Underwater"]),
            "unrecovered": recov.upper() == "UNRECOVERED",
            "note": RD_EPISODE_NOTES.get(peak, ""),
        })

    # Section 4: Era decomposition
    eras = []
    for anchor, label in RD_ERAS:
        te = find_table(rd, after=f"### {anchor}", header_has=["Strategy", "CAGR", "UI"], source=RD_OUTPUT)
        entry = {"era": label}
        for src_label, key in RD_ERA_STRATS:
            r = te.row(src_label, "Strategy")
            _, upi_ex = _slash_nums(r["UPI (rf=0 / ex)"], 2)
            entry[key] = {
                "cagr": f2(r["CAGR"]),
                "maxdd": f2(r["MaxDD"]),
                "ui": f2(r["UI"]),
                "upiEx": upi_ex,
                "mdd5yMed": f2(r["5y MDD Med"]),
            }
        eras.append(entry)

    # Section 5: Trailing-stop parameter fragility
    t_fr = find_table(rd, after="## 5. Trailing-Stop Parameter Fragility",
                      header_has=["Variant", "CAGR", "MaxDD", "UI"], source=RD_OUTPUT)
    stop_fragility = []
    for src_label, site_label, best in RD_FRAGILITY_ROWS:
        r = t_fr.row(src_label, "Variant")
        _, upi_ex = _slash_nums(r["UPI (rf=0 / ex)"], 2)
        row = {
            "variant": site_label,
            "cagr": f2(r["CAGR"]),
            "maxdd": f2(r["MaxDD"]),
            "ui": f2(r["UI"]),
            "upiEx": upi_ex,
            "maxUw": _yrs(r["MaxUW"]),
        }
        if best:
            row["best"] = True
        stop_fragility.append(row)

    # Section 6: Whipsaw stats + Recent calendar years (2018-2026)
    m_wd = re.search(r"\*\*D\+A2 3x\*\*:.*?(\d+)/(\d+)\s*\(([\d.]+)%\)\s*whipsaw years", rd)
    m_wc = re.search(r"\*\*C\+A2 3x.*?\*\*:.*?(\d+)/(\d+)\s*\(([\d.]+)%\)\s*whipsaw years", rd)
    if not (m_wd and m_wc):
        raise ExportError(f"{RD_OUTPUT}: whipsaw year counts not found")
    whipsaw = {
        "d3xYears": int(m_wd.group(1)), "totalYears": int(m_wd.group(2)), "d3xPct": float(m_wd.group(3)),
        "c3xYears": int(m_wc.group(1)), "c3xPct": float(m_wc.group(3)),
    }
    t_yr = find_table(rd, after="### Recent Calendar Years",
                      header_has=["Year", "D+A2 3x", "BH ^NDX 1x"], source=RD_OUTPUT)
    recent_years = [
        {
            "year": int(r["Year"]),
            "d3x": f2(r["D+A2 3x"]),
            "c3x": f2(r["C+A2 3x (pre-tax)"]),
            "d2x": f2(r["D+A2 2x"]),
            "bhNdx": f2(r["BH ^NDX 1x"]),
            "bhGspc": f2(r["BH ^GSPC 1x"]),
        }
        for r in t_yr.records()
    ]

    # Section 7A: Kelly / CRRA leverage frontier
    t_kel = find_table(rd, after="### 7A. Empirical Kelly",
                       header_has=["Leverage", "Hist CAGR", "CER g=2", "5% BR CAGR"], source=RD_OUTPUT)
    kelly = [
        {
            "lev": float(clean_cell(r["Leverage"]).rstrip("xX")),
            "cagr": f2(r["Hist CAGR"]),
            "maxdd": f2(r["MaxDD"]),
            "ui": f2(r["UI"]),
            "upiEx": f2(r["UPI (ex)"]),
            "cerG2": f2(r["CER g=2"]),
            "cerG3": f2(r["CER g=3"]),
            "cagr5br": f2(r["5% BR CAGR"]),
            "upi5br": f2(r["5% BR UPI (ex)"]),
        }
        for r in t_kel.records()
    ]

    # Section 7B: 50/50 D/C blends
    t_bl = find_table(rd, after="### 7B. Model-Diversified",
                      header_has=["Portfolio Blend", "CAGR", "MaxDD", "2020-26 CAGR"], source=RD_OUTPUT)
    blends = []
    for src_label, site_label, best in RD_BLEND_ROWS:
        r = t_bl.row(src_label, "Portfolio Blend")
        cer_g2, cer_g3 = _slash_nums(r["CER g=2 / g=3"], 2)
        row = {
            "label": site_label,
            "cagr": f2(r["CAGR"]),
            "sharpeEx": f2(r["Sharpe (ex)"]),
            "maxdd": f2(r["MaxDD"]),
            "ui": f2(r["UI"]),
            "upiEx": f2(r["UPI (ex)"]),
            "maxUw": _yrs(r["MaxUW"]),
            "p5Cagr5y": f2(r["5y P5"]),
            "cerG2": cer_g2,
            "cerG3": cer_g3,
            "cagr2026": f2(r["2020-26 CAGR"]),
        }
        if best:
            row["best"] = True
        blends.append(row)

    # Bootstrap tail risk
    t_bt = find_table(boot, after="## Summary Distribution",
                      header_has=["Strategy", "Actual MDD", "Sim UI P50 / P95"], source=RD_BOOT)
    bootstrap = []
    for src_label, site_label, best in RD_BOOT_ROWS:
        r = t_bt.row(src_label, "Strategy")
        mdd_p50, mdd_p10, mdd_p5, mdd_worst = _slash_nums(r["Sim MDD P50 / P10 / P5 / Worst"], 4)
        p70, p80 = _slash_nums(r["P(MDD < -70%) / P(< -80%)"], 2)
        ui_p50, ui_p95 = _slash_nums(r["Sim UI P50 / P95"], 2)
        uw_p50, uw_p95 = _slash_nums(r["Sim MaxUW P50 / P95"], 2)
        twr_p5, twr_p50, twr_p95 = _slash_nums(r["Sim TWR P5 / P50 / P95"], 3)
        row = {
            "label": site_label,
            "actualMdd": f2(r["Actual MDD"]),
            "simMddP50": mdd_p50,
            "simMddP10": mdd_p10,
            "simMddP5": mdd_p5,
            "simMddWorst": mdd_worst,
            "pBelow70": p70,
            "pBelow80": p80,
            "simUiP50": ui_p50,
            "simUiP95": ui_p95,
            "simUwP50": uw_p50,
            "simUwP95": uw_p95,
            "simTwrP5": twr_p5,
            "simTwrP50": twr_p50,
            "simTwrP95": twr_p95,
        }
        if best:
            row["best"] = True
        bootstrap.append(row)

    # Stop alternatives screen
    t_st = find_table(stop, after="## 1. Single-Rule Stop Alternatives",
                      header_has=["Candidate", "CAGR", "MaxDD", "86-09 / 10-26 / 20-26"], source=RD_STOP)
    stop_screen = []
    for src_label, site_label, verdict, best in RD_STOP_ALT_ROWS:
        r = t_st.row(src_label, "Candidate")
        _, _, c2026 = _slash_nums(r["86-09 / 10-26 / 20-26"], 3)
        row = {
            "label": site_label,
            "cagr": f2(r["CAGR"]),
            "maxdd": f2(r["MaxDD"]),
            "ui": f2(r["UI"]),
            "maxUw": _yrs(r["MaxUW"]),
            "cagr2026": c2026,
            "verdict": verdict,
        }
        if best:
            row["best"] = True
        stop_screen.append(row)

    return {
        "source": SOURCE_URL,
        "meta": {
            "startDate": start_date,
            "endDate": end_date,
            "bootstrapPaths": int(m_boot.group(1).replace(",", "")),
            "bootstrapHorizon": int(m_boot.group(2)),
            "blockDays": int(m_blk.group(1)),
        },
        "summary": summary,
        "episodes": episodes,
        "eras": eras,
        "whipsaw": whipsaw,
        "recentYears": recent_years,
        "stopFragility": stop_fragility,
        "bootstrap": bootstrap,
        "kelly": kelly,
        "blends": blends,
        "stopScreen": stop_screen,
        "v2Research": build_v2_research(),
    }


RD_V2_DOC = "docs/v2-ema-vol-and-c-a2-research-2026-12.md"

RD_V2_COMPARE = [
    ("V2.0 Vol<30%（0 bp）", "V2.0（0 滑價理想值）", False, False),
    ("V2.0 Vol<30%（10 bp 滑價）", "V2.0（扣 0.1% 滑價）", False, False),
    ("50% D+A2 3× + 50% V2.0（10 bp）", "50/50 D+A2 + V2.0（扣 0.1% 滑價）", True, False),
    ("對照 D+A2 3×（現行免稅主力）", "對照：D+A2 3×（免稅主力）", False, True),
    ("對照 C+A2 3×（稅前無停損）", "對照：C+A2 3×（稅前無停損）", False, True),
]

RD_V2_DELAY = [
    ("嚴格隔日開盤（T+1，零拖延）", "嚴格隔日開盤（零拖延）", True),
    ("晚 1 天換倉（T+2）", "晚 1 天換倉", False),
    ("只看週末（週五算、週一開盤動）", "只看週末（週一開盤換倉）", False),
]

RD_CA2_20Y = [
    ("C+A2 3.0× (TQQQ)", "C+A2 3×（全 TQQQ）", False),
    ("C+A2 2.5× (50T/50Q)", "C+A2 2.5×（半 TQQQ + 半 QLD）", True),
    ("C+A2 2.0× (QLD)", "C+A2 2×（全 QLD）", False),
]

RD_CA2_40Y = [
    ("免稅 C+A2 3.0×", "免稅", "3×", False),
    ("免稅 C+A2 2.5×", "免稅", "2.5×", True),
    ("免稅 C+A2 2.0×", "免稅", "2×", False),
    ("應稅 C+A2 3.0×", "美國應稅（稅後）", "3×", False),
    ("應稅 C+A2 2.5×", "美國應稅（稅後）", "2.5×", True),
    ("應稅 C+A2 2.0×", "美國應稅（稅後）", "2×", False),
]


def _days_int(cell: str) -> int:
    m = re.search(r"(\d+)", clean_cell(cell))
    if not m:
        raise ExportError(f"integer days not found in {cell!r}")
    return int(m.group(1))


def build_v2_research() -> dict:
    doc = read(RD_V2_DOC)

    # 1.1 V2.0 full-history & real ETF comparison
    t_v2 = find_table(doc, after="### 1.1", header_has=["40 年 CAGR", "UPI (ex)", "換手/年"], source=RD_V2_DOC)
    col0 = t_v2.header[0]
    v2_compare = []
    for src_label, site_label, best, bench in RD_V2_COMPARE:
        r = t_v2.row(src_label, col0)
        etf_cagr, etf_mdd = _cvar_pair(r["2010–26 真實 ETF (MDD)"])
        row = {
            "label": site_label,
            "cagr": f2(r["40 年 CAGR"]),
            "sharpeEx": f2(r["Sharpe (ex)"]),
            "maxdd": f2(r["全域 MDD"]),
            "ui": f2(r["UI"]),
            "upiEx": f2(r["UPI (ex)"]),
            "maxUw": _yrs(r["最長水下"]),
            "cagr2026": f2(r["2020–26 CAGR"]),
            "etf2010Cagr": etf_cagr,
            "etf2010Mdd": etf_mdd,
            "pBelow70": f2(r["自助法 P(MDD<−70%)"]),
            "turnover": clean_cell(r["換手/年"]),
        }
        if best:
            row["best"] = True
        if bench:
            row["bench"] = True
        v2_compare.append(row)

    # 1.2 Execution delay sensitivity
    t_del = find_table(doc, after="### 1.2",
                       header_has=["單獨 V2.0（CAGR / MDD / UPI）", "50/50 混搭（CAGR / MDD / UPI）"], source=RD_V2_DOC)
    dcol0 = t_del.header[0]
    v2_delay = []
    for src_label, site_label, best in RD_V2_DELAY:
        r = t_del.row(src_label, dcol0)
        s_cagr, s_mdd, s_upi = _slash_nums(r["單獨 V2.0（CAGR / MDD / UPI）"], 3)
        b_cagr, b_mdd, b_upi = _slash_nums(r["50/50 混搭（CAGR / MDD / UPI）"], 3)
        row = {
            "scenario": site_label,
            "soloCagr": s_cagr, "soloMdd": s_mdd, "soloUpi": s_upi,
            "blendCagr": b_cagr, "blendMdd": b_mdd, "blendUpi": b_upi,
        }
        if best:
            row["best"] = True
        v2_delay.append(row)

    # 2.2 8-family alternative de-leveraging indicators
    t_dl = find_table(doc, after="### 2.2",
                      header_has=["指標家族", "代表規則", "失敗主因"], source=RD_V2_DOC)
    deleveraging = []
    for r in t_dl.records():
        fam = clean_cell(r["指標家族"])
        rule = (
            clean_cell(r["代表規則"])
            .replace("<br>", "；")
            .replace(" *(註)*", "")
            .replace(" (註)", "")
            .replace("8%/60d", "8%/60 日")
            .replace(" (≤22回)", "（≤22 加回）")
            .replace(" (≤1.1回)", "（≤1.1 加回）")
            .replace("Vol20/Vol120", "20/120 日波動比")
            .replace("GSPC 63d<0", "S&P 500 63 日動能 < 0")
            .replace("C+Vol20/30<30%", "C + 20/30 日波動 < 30%")
        )
        reason = clean_cell(r["失敗主因"]).replace(" MDD ", "最大回撤 ").replace("MDD ", "最大回撤 ")
        row = {
            "family": fam,
            "rule": rule,
            "cagr": clean_cell(r["CAGR"]),
            "maxdd": clean_cell(r["全域 MDD"]),
            "ui": clean_cell(r["UI"]),
            "upiEx": clean_cell(r["UPI (ex)"]),
            "maxUw": clean_cell(r["最長水下"]).replace("y", " 年"),
            "turnover": clean_cell(r["換手/年"]),
            "reason": reason,
        }
        if "C+A2 2.0×" in rule:
            row["best"] = True
        if fam == "基準":
            row["bench"] = True
        deleveraging.append(row)

    # 3.1 C+A2 recent 20-year lived pain (2007-2026)
    t_20 = find_table(doc, after="### 3.1",
                      header_has=["檔位", "近 20 年 CAGR", "2022 熊市"], source=RD_V2_DOC)
    ca2_20y = []
    for src_label, site_label, best in RD_CA2_20Y:
        r = t_20.row(src_label, "檔位")
        etf_cagr, etf_mdd = _cvar_pair(r["真實 ETF (2010–26)"])
        mdd20, covid22 = _cvar_pair(r["近 20 年 MDD (COVID 22d)"])
        dd26, yr26 = _cvar_pair(r["2026 實跌 (全年)"])
        row = {
            "label": site_label,
            "cagr20y": f2(r["近 20 年 CAGR"]),
            "cagr15y": f2(r["近 15 年 CAGR"]),
            "etf2010Cagr": etf_cagr,
            "etf2010Mdd": etf_mdd,
            "mdd20y": mdd20,
            "covid22d": covid22,
            "y2022": f2(r["2022 熊市"]),
            "y2026PeakDd": dd26,
            "y2026Full": yr26,
            "daysLt10": _days_int(r["單日 <−10% 天數"]),
            "dd40Pct": f2(r["水下 ≥40% 天數"]),
        }
        if best:
            row["best"] = True
        ca2_20y.append(row)

    # 3.2 Tax-exempt vs taxable 40y C+A2 comparison (1986-2026)
    t_40 = find_table(doc, after="### 3.2",
                      header_has=["帳戶與檔位", "40 年 CAGR", "相對 3× 差"], source=RD_V2_DOC)
    cer_col = next(h for h in t_40.header if h.startswith("CER"))
    ca2_40y = []
    for src_label, acct, tier, best in RD_CA2_40Y:
        r = t_40.row(src_label, "帳戶與檔位")
        diff_raw = clean_cell(r["相對 3× 差"]).replace("pp", "")
        diff_val = None if diff_raw in ("—", "-", "") else f2(diff_raw)
        cer_g2, cer_g3 = _slash_nums(r[cer_col], 2)
        row = {
            "account": acct,
            "tier": tier,
            "label": f"{acct} {tier}",
            "cagr": f2(r["40 年 CAGR"]),
            "diffVs3x": diff_val,
            "maxdd": f2(r["全域 MDD"]),
            "ui": f2(r["UI"]),
            "upiEx": f2(r["UPI (ex)"]),
            "cerG2": cer_g2,
            "cerG3": cer_g3,
            "maxUw": _yrs(r["最長水下"]),
        }
        if best:
            row["best"] = True
        ca2_40y.append(row)

    return {
        "v2Compare": v2_compare,
        "v2Delay": v2_delay,
        "deleveraging": deleveraging,
        "cA2Recent20y": ca2_20y,
        "cA2Tax40y": ca2_40y,
    }


# ---------------------------------------------------------------------------
# Envelope / CLI
# ---------------------------------------------------------------------------

DATASETS = {
    "tradebot": build_tradebot,
    "lowrisk": build_lowrisk,
    "risk_dashboard": build_risk_dashboard,
}


def git_commit() -> str:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True,
                             text=True, timeout=10)
        sha = out.stdout.strip()
        if out.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}", sha):
            return sha
    except (OSError, subprocess.SubprocessError):
        pass
    return os.environ.get("GITHUB_SHA") or "unknown"


def envelope(name: str, data: dict, commit: str, generated_at: str) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "name": name,
        "source": {"repo": REPO_SLUG, "commit": commit, "generated_at": generated_at},
        "data": data,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", required=True, type=Path, help="output directory")
    args = ap.parse_args(argv)

    commit = git_commit()
    generated_at = datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")

    built = {}
    failed = []
    for name, fn in DATASETS.items():
        try:
            built[name] = fn()
        except ExportError as e:
            failed.append(name)
            print(f"error: {name}: {e}", file=sys.stderr)

    args.out.mkdir(parents=True, exist_ok=True)
    for name, data in built.items():
        path = args.out / f"{name}.json"
        path.write_text(json.dumps(envelope(name, data, commit, generated_at), ensure_ascii=False,
                                   indent=2) + "\n", encoding="utf-8")
        print(f"wrote {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
