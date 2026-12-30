"""Tests for scripts/export_site_data.py (website data exporter).

Network-free: the exporter only reads committed markdown outputs/docs.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "export_site_data.py"
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import export_site_data as esd  # noqa: E402


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    out = tmp_path_factory.mktemp("site_data")
    res = subprocess.run([sys.executable, str(SCRIPT), "--out", str(out)], cwd=REPO_ROOT,
                         capture_output=True, text=True, timeout=120)
    assert res.returncode == 0, res.stderr
    return out


def _load(out, name):
    return json.loads((out / f"{name}.json").read_text(encoding="utf-8"))


def test_writes_exactly_the_envelopes(exported):
    assert sorted(p.name for p in exported.iterdir()) == ["lowrisk.json", "risk_dashboard.json", "tradebot.json"]
    for name in ("tradebot", "lowrisk", "risk_dashboard"):
        env = _load(exported, name)
        assert env["schema_version"] == 1
        assert env["name"] == name
        assert env["source"]["repo"] == "jerry0815/trade_bot"
        assert env["source"]["commit"]
        assert env["source"]["generated_at"].endswith("Z")
        assert isinstance(env["data"], dict)


def test_tradebot_key_values(exported):
    d = _load(exported, "tradebot")["data"]
    assert set(d) >= {"source", "headline", "table1_3x", "smaVsEma", "signalSource",
                      "crash", "tenYear", "qqq1x", "stagedExit", "negative", "oos"}
    head = {r["config"]: r for r in d["headline"]["rows"]}
    rec = head["雙訊號 + 移動停損（免稅帳戶，推薦）"]
    assert (rec["avg"], rec["dd"], rec["trades"]) == (24.59, -64.78, 18)
    assert d["headline"]["singlePath"] == {"cagr": 22, "maxdd": -65, "sharpe": 0.64, "calmar": 0.33}
    assert d["smaVsEma"]["sma"]["avg"] == [13.89, 20.57, 23.33]
    best = [r["setup"] for r in d["signalSource"]["rows"] if r.get("best")]
    assert best == ["雙訊號一致", "雙訊號 + 移動停損 8%/60d"]
    assert d["crash"]["series"][0]["values"][1] == -99.95
    ten_d = next(r for r in d["tenYear"]["rows"] if r["cfg"] == "D")
    assert (ten_d["avg"], ten_d["sharpe"], ten_d["dd"]) == (26.5, 0.72, -64.8)
    assert d["qqq1x"]["dual"]["avg"] == 14.69 and d["qqq1x"]["bh"]["dd"] == -82.99
    a2_d = next(r for r in d["stagedExit"]["rows"] if r["cfg"] == "D+A2")
    assert (a2_d["cagr10Pre"], a2_d["sharpe"], a2_d["best"]) == (28.62, 0.67, True)
    assert d["oos"]["oosRank"] == 30 and d["oos"]["variants"] == 44
    assert d["oos"]["median"] == 30.0 and d["oos"]["min"] == 15.70
    neg_ideas = [n["idea"] for n in d["negative"]]
    assert any("V2.0" in s for s in neg_ideas) and any("替代降槓桿" in s for s in neg_ideas)


def test_lowrisk_key_values(exported):
    d = _load(exported, "lowrisk")["data"]
    picks = {p["key"]: p for p in d["picks"]}
    assert picks["U2"]["full"] == {"cagr": 9.4, "sharpe": 0.88, "maxdd": -14}
    assert picks["G2"]["oos"] == {"cagr": 6.8, "sharpe": 0.62, "maxdd": -17}
    assert picks["VT"]["bench"] is True and picks["U2"]["best"] is True
    g2 = next(r for r in d["global"] if r["strategy"].startswith("G2"))
    assert (g2["y2008"], g2["worst10y"], g2["best"]) == (3, 4.0, True)
    assert d["rejectedVt"][0]["oos"] == "4.4% / 0.45"
    fire = d["fire"][0]
    assert (fire["pBelow20m"], fire["median20yReal"]) == (0.54, 53650000)
    assert d["tweaks"][2]["cagr"] == "18.0–19.2%"
    cand = next(r for r in d["sleeve"] if r.get("best"))
    assert (cand["maxdd"], cand["rolling10ySharpe"]) == (-55, 0.8)


def test_risk_dashboard_key_values(exported):
    d = _load(exported, "risk_dashboard")["data"]
    assert d["meta"]["startDate"] == "1986-04-29"
    assert d["meta"]["endDate"] == "2026-12-28"
    assert d["meta"]["bootstrapPaths"] == 2000
    d3 = d["summary"][0]
    assert (d3["cagr"], d3["maxdd"], d3["ui"], d3["upiEx"], d3["dd50"]) == (22.5, -64.5, 31.9, 0.61, 10.4)
    d2 = next(r for r in d["summary"] if "2×（QLD）" in r["label"])
    assert (d2["cagr"], d2["maxdd"], d2["dd50"], d2["upiEx"]) == (18.9, -46.2, 0.0, 0.76)
    assert len(d["episodes"]) == 7 and d["episodes"][4]["unrecovered"] is True
    assert len(d["eras"]) == 4 and d["eras"][-1]["d3x"]["cagr"] == 8.7
    assert d["eras"][2]["d3x"]["mdd5yMed"] == -50.5
    assert d["whipsaw"]["d3xYears"] == 8 and d["whipsaw"]["totalYears"] == 40
    assert len(d["kelly"]) == 9 and d["kelly"][4]["lev"] == 2.5 and d["kelly"][4]["cerG2"] == 17.8
    assert len(d["blends"]) == 5 and d["blends"][0]["cagr"] == 23.7
    assert len(d["bootstrap"]) == 4 and d["bootstrap"][0]["pBelow70"] == 20.3
    assert len(d["stopScreen"]) == 7 and len(d["stopFragility"]) == 8
    v2 = d["v2Research"]
    assert len(v2["v2Compare"]) == 5 and v2["v2Compare"][2]["cagr"] == 23.9
    assert len(v2["v2Delay"]) == 3 and v2["v2Delay"][1]["soloCagr"] == 18.8
    assert len(v2["deleveraging"]) == 10
    assert all("<br>" not in r["rule"] and "(註)" not in r["rule"] and "GSPC" not in r["rule"] for r in v2["deleveraging"])
    assert all("MDD " not in r["reason"] and "y" not in r["maxUw"] for r in v2["deleveraging"])
    assert len(v2["cA2Recent20y"]) == 3 and v2["cA2Recent20y"][1]["cagr20y"] == 23.6
    assert len(v2["cA2Tax40y"]) == 6 and v2["cA2Tax40y"][1]["diffVs3x"] == -0.61 and v2["cA2Tax40y"][4]["cagr"] == 20.3


def test_table_lookup_is_by_label_not_position():
    md = "\n".join([
        "## Section",
        "",
        "| Strategy | CAGR % |",
        "| :--- | ---: |",
        "| **B row** | **2.50** |",
        "| | |",
        "| A row | −1.25 |",
        "",
    ])
    t = esd.find_table(md, after="## Section", header_has=["Strategy"])
    assert esd.f2(t.row("A row")["CAGR %"]) == -1.25
    assert esd.f2(t.row("B row")["CAGR %"]) == 2.5
    assert esd.rnd(esd.num("-1.25"), 1) == -1.3  # half-up, away from zero
    with pytest.raises(esd.ExportError):
        t.row("missing")


def test_money_parser():
    assert esd.wan("5,365萬") == 53_650_000
    assert esd.wan("1.35億") == 135_000_000
    assert esd.wan("0") == 0
