"""The rules from the video. No network, no clock: used by both the live bot and the backtest."""
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import NamedTuple, Optional

RANGE_MINUTES = 15
CANDLE_MINUTES = 5
AVG_RANGE_DAYS = 10
ATR_PERIOD = 14
LONG, SHORT = 1, -1


class Bar(NamedTuple):
    t: datetime  # start of the bar, New York time
    o: float
    h: float
    l: float
    c: float
    v: float


@dataclass(frozen=True)
class Spec:
    name: str
    directions: tuple
    volume_rule: bool      # breakout candle has the most volume since the range ended
    prior_day_rule: bool   # close beyond yesterday's high (long) / low (short)
    range_size: str        # "small", "big" or "any", against the 10-day average
    target: str            # "1R", "2ATR" or "close"


SPECS = {
    "A": Spec("A", (LONG,), False, True, "any", "1R"),
    "B": Spec("B", (LONG, SHORT), True, True, "small", "2ATR"),
    # The video never says how C takes profit, so it holds to the stop or the close.
    "C": Spec("C", (LONG, SHORT), True, False, "big", "close"),
    # "The survivor": the long side of B.
    "BL": Spec("BL", (LONG,), True, True, "small", "2ATR"),
}


@dataclass(frozen=True)
class Day:
    range_high: float
    range_low: float
    prior_high: float
    prior_low: float
    avg_range: Optional[float]  # mean opening range of the previous 10 sessions


def resample(bars, minutes):
    """Groups bars into clock-aligned buckets of `minutes`."""
    out = []
    for b in bars:
        start = b.t.replace(minute=b.t.minute - b.t.minute % minutes, second=0, microsecond=0)
        if out and out[-1].t == start:
            p = out[-1]
            out[-1] = Bar(start, p.o, max(p.h, b.h), min(p.l, b.l), b.c, p.v + b.v)
        else:
            out.append(Bar(start, *b[1:]))
    return out


def atr(bars, period=ATR_PERIOD):
    """Wilder's ATR of completed bars, or None if there are too few."""
    if len(bars) < period + 1:
        return None
    trs = [max(b.h - b.l, abs(b.h - a.c), abs(b.l - a.c)) for a, b in zip(bars, bars[1:])]
    value = sum(trs[:period]) / period
    for tr in trs[period:]:
        value = (value * (period - 1) + tr) / period
    return value


def find_signals(spec, day, candles):
    """First qualifying breakout per direction, as [(direction, candle_end_time)].

    `candles` are completed 5-minute candles that start when the range ends.
    """
    size = day.range_high - day.range_low
    if size <= 0:
        return []
    if spec.range_size != "any":
        if day.avg_range is None:
            return []
        if spec.range_size == "small" and not size < day.avg_range:
            return []
        if spec.range_size == "big" and not size > day.avg_range:
            return []
    found, peak = {}, -1.0
    for k in candles:
        volume_ok = not spec.volume_rule or k.v > peak
        peak = max(peak, k.v)
        if not volume_ok:
            continue
        if k.c > day.range_high and (not spec.prior_day_rule or k.c > day.prior_high):
            direction = LONG
        elif k.c < day.range_low and (not spec.prior_day_rule or k.c < day.prior_low):
            direction = SHORT
        else:
            continue
        if direction in spec.directions and direction not in found:
            found[direction] = k.t + timedelta(minutes=CANDLE_MINUTES)
    return list(found.items())


def stop_price(day, direction):
    return day.range_low if direction == LONG else day.range_high


def target_price(spec, direction, entry, stop, atr_value):
    """"2R" is twice the stop distance, "2ATR" twice the ATR, "close" is no target."""
    if spec.target == "close":
        return None
    if spec.target.endswith("ATR"):
        return entry + direction * float(spec.target[:-3]) * atr_value
    return entry + direction * float(spec.target[:-1]) * abs(entry - stop)


def position_size(capital, risk_pct, max_leverage, entry, stop):
    """Whole shares: the risk budget over the stop distance, limited by leverage."""
    distance = abs(entry - stop)
    if distance <= 0 or capital <= 0:
        return 0
    return math.floor(min(capital * risk_pct / 100 / distance, capital * max_leverage / entry))
