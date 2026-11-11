"""Indicators use only observed bars. Missing warm-up values remain null."""


def sma(values: list[float], period: int) -> list[float | None]:
    result = []
    total = 0.0
    for i, value in enumerate(values):
        total += value
        if i >= period:
            total -= values[i - period]
        result.append(total / period if i >= period - 1 else None)
    return result


def ema(values: list[float], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    if len(values) < period:
        return result
    current = sum(values[:period]) / period
    result[period - 1] = current
    alpha = 2 / (period + 1)
    for i in range(period, len(values)):
        current = values[i] * alpha + current * (1 - alpha)
        result[i] = current
    return result


def rsi(values: list[float], period: int = 14) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    if len(values) <= period:
        return result
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    gain = sum(max(c, 0) for c in changes[:period]) / period
    loss = sum(max(-c, 0) for c in changes[:period]) / period

    def value():
        return 50.0 if gain == loss == 0 else (100.0 if loss == 0 else 100 - 100 / (1 + gain / loss))

    result[period] = value()
    for i in range(period + 1, len(values)):
        change = changes[i - 1]
        gain = (gain * (period - 1) + max(change, 0)) / period
        loss = (loss * (period - 1) + max(-change, 0)) / period
        result[i] = value()
    return result


def with_indicators(bars: list[dict]) -> list[dict]:
    close = [bar["close"] for bar in bars]
    fast, slow = ema(close, 12), ema(close, 26)
    macd = [a - b if a is not None and b is not None else None for a, b in zip(fast, slow)]
    valid_macd = [v for v in macd if v is not None]
    signal: list[float | None] = [None] * (len(macd) - len(valid_macd)) + ema(valid_macd, 9)
    sma20, sma50, ema20, strength = sma(close, 20), sma(close, 50), ema(close, 20), rsi(close)
    return [
        dict(bar, sma20=sma20[i], sma50=sma50[i], ema20=ema20[i], rsi=strength[i],
             macd=macd[i], signal=signal[i],
             histogram=macd[i] - signal[i] if macd[i] is not None and signal[i] is not None else None)
        for i, bar in enumerate(bars)
    ]
