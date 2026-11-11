import math

import pytest

from backend.app.indicators import ema, rsi, sma, with_indicators


def test_wilder_rsi_reference():
    # Wilder's published sample: first RSI is approximately 70.464 after 14 deltas.
    prices = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42,
              45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28]
    assert rsi(prices)[14] == pytest.approx(70.464135, abs=0.00001)
    assert rsi(prices)[:14] == [None] * 14


def test_flat_and_one_direction_series():
    assert rsi([5.] * 30)[-1] == 50
    assert rsi(list(range(30)))[-1] == 100
    assert rsi(list(range(30, 0, -1)))[-1] == 0
    assert sma([1, 2, 3, 4], 3) == [None, None, 2, 3]
    assert ema([1, 2, 3, 4], 3) == [None, None, 2, 3]


def test_warmup_macd_alignment_and_no_nan():
    bars = [{"time": i, "close": 100 + math.sin(i / 3)} for i in range(80)]
    result = with_indicators(bars)
    assert all(b["macd"] is None for b in result[:25])
    assert result[25]["macd"] is not None
    assert all(b["signal"] is None for b in result[:33])
    assert result[33]["signal"] is not None
    assert result[-1]["histogram"] == result[-1]["macd"] - result[-1]["signal"]
    assert result[48]["sma50"] is None
    assert result[49]["sma50"] is not None
    assert with_indicators([]) == []
