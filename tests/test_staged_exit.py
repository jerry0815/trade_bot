"""A2 staged exit: exposure fraction rules (network-free)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backtest.strat_backtest import partial_exit, partial_exit_days

K = 1 / 3


def test_full_while_in_market_and_zero_from_start_in_cash():
    assert partial_exit([True] * 3).tolist() == [1, 1, 1]
    assert partial_exit([False] * 3).tolist() == [0, 0, 0]


def test_exit_keeps_one_third_for_days_0_to_19_then_sells():
    f, k = partial_exit_days([True] + [False] * 25)
    assert f[0] == 1
    assert np.allclose(f[1:21], K)          # day 0..19
    assert f[21] == 0 and k[21] == 20       # day 20: remainder sold
    assert (f[22:] == 0).all() and (k[22:] == -1).all()
    assert k[1:21].tolist() == list(range(20))


def test_reentry_inside_window_restores_full_exposure():
    f = partial_exit([True] + [False] * 5 + [True, True])
    assert np.allclose(f[1:6], K) and f[6] == 1 and f[7] == 1


def test_reentry_after_window_is_a_fresh_full_entry():
    f = partial_exit([True] + [False] * 22 + [True])
    assert f[21] == 0 and f[22] == 0 and f[23] == 1


def test_new_exit_after_rebuy_starts_a_new_window():
    f, k = partial_exit_days([True, False, True, False, False])
    assert f.tolist()[:3] == [1, K, 1] and k[3] == 0 and k[4] == 1
