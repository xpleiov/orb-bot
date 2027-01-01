"""Replays the same rules on Alpaca's 1-minute history, after slippage and fees.

Like the video: entry at the next 1-minute open, stop counted first when stop and target fall in
the same minute, slippage charged on every fill, and the same dollar risk on every trade.
"""
import csv
import gzip
import os
from collections import defaultdict, deque
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config as c
from . import strategy as s
from .costs import round_trip

CACHE = Path("data")


def load_month(api, symbol, year, month):
    """One month of 1-minute bars, all hours. Finished months are cached."""
    start = datetime(year, month, 1, tzinfo=c.ET)
    end = (start + timedelta(days=32)).replace(day=1)
    limit = datetime.now(c.ET) - timedelta(minutes=16)
    if start >= limit:
        return []
    path = CACHE / f"{symbol}-{year}-{month:02}.csv.gz"
    if path.exists():
        with gzip.open(path, "rt") as f:
            return [s.Bar(datetime.fromtimestamp(int(r[0]), c.ET), *map(float, r[1:])) for r in csv.reader(f)]
    bars = api.bars(symbol, "1Min", start, min(end, limit), "sip")
    if end < limit:
        CACHE.mkdir(exist_ok=True)
        with gzip.open(path, "wt", newline="") as f:
            csv.writer(f).writerows([int(b.t.timestamp()), *b[1:]] for b in bars)
    return bars


def days(api, symbol, start, end):
    """Yields (date, all-hours 1-minute bars) in order."""
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        print(f"Loading {symbol} {y}-{m:02}", flush=True)
        by_day = defaultdict(list)
        for b in load_month(api, symbol, y, m):
            if start <= b.t.date() <= end:
                by_day[b.t.date()].append(b)
        yield from sorted(by_day.items())
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def simulate(spec, day, minutes, bars15, close, capital):
    """All trades of one strategy on one day. `minutes` covers the regular session."""
    range_end = minutes[0].t.replace(hour=9, minute=30) + timedelta(minutes=s.RANGE_MINUTES)
    last_entry = close - timedelta(minutes=s.CANDLE_MINUTES)
    flatten_at = close - timedelta(minutes=c.FLATTEN_MINUTES_BEFORE_CLOSE)
    candles = [k for k in s.resample([b for b in minutes if b.t >= range_end], s.CANDLE_MINUTES)
               if k.t + timedelta(minutes=s.CANDLE_MINUTES) <= last_entry]
    trades = []
    for direction, when in s.find_signals(spec, day, candles):
        path = [b for b in minutes if b.t >= when]
        if not path:
            continue
        entry, stop = path[0].o, s.stop_price(day, direction)
        if (entry - stop) * direction < 0.02:
            continue
        atr = None
        if spec.target == "2ATR":
            atr = s.atr([b for b in bars15 if b.t + timedelta(minutes=15) <= when])
            if not atr:
                continue
        target = s.target_price(spec, direction, entry, stop, atr)
        qty = s.position_size(capital, c.RISK_PCT, c.MAX_LEVERAGE, entry, stop)
        if qty < 1:
            continue
        exit_, reason = path[-1].c, "close"
        for b in path:
            if b.t >= flatten_at:
                exit_ = b.o
                break
            if (b.l <= stop) if direction == 1 else (b.h >= stop):
                exit_ = min(b.o, stop) if direction == 1 else max(b.o, stop)  # gaps fill worse
                reason = "stop"
                break
            if target and ((b.h >= target) if direction == 1 else (b.l <= target)):
                exit_, reason = target, "target"
                break
        gross = direction * (exit_ - entry) * qty
        slippage, fees = round_trip(direction, qty, entry, exit_)
        trades.append(dict(date=str(when.date()), time=f"{when:%H:%M}", strategy=spec.name,
                           side="long" if direction == 1 else "short", qty=qty, entry=round(entry, 4),
                           stop=round(stop, 4), target=round(target, 4) if target else "", exit=round(exit_, 4),
                           exit_reason=reason, gross=round(gross, 2), slippage=round(slippage, 2), fees=fees,
                           net=round(gross - slippage - fees, 2),
                           net_r=round((gross - slippage - fees) / (abs(entry - stop) * qty), 4)))
    return trades


def run(day_bars, sessions, specs, capital):
    """`day_bars` yields (date, all-hours 1-minute bars) in order; `sessions` maps date -> (open, close)."""
    trades, ranges, bars15, prior = [], deque(maxlen=s.AVG_RANGE_DAYS), deque(maxlen=200), None
    for d, bars in day_bars:
        bars15.extend(s.resample(bars, 15))
        if d not in sessions:
            continue
        open_, close = sessions[d]
        minutes = [b for b in bars if open_ <= b.t < close]
        opening = [b for b in minutes if b.t < open_ + timedelta(minutes=s.RANGE_MINUTES)]
        if len(opening) < 10:
            continue
        hi, lo = max(b.h for b in opening), min(b.l for b in opening)
        if prior:
            avg = sum(ranges) / len(ranges) if len(ranges) == s.AVG_RANGE_DAYS else None
            day = s.Day(hi, lo, *prior, avg)
            for spec in specs:
                trades += simulate(spec, day, minutes, list(bars15), close, capital)
        ranges.append(hi - lo)
        prior = (max(b.h for b in minutes), min(b.l for b in minutes))
    return trades


def stats(trades):
    if not trades:
        return dict(n=0, win=0, net=0, r=0, dd=0, gross=0, costs=0)
    equity = peak = dd = 0.0
    for t in sorted(trades, key=lambda t: (t["date"], t["time"])):
        equity += t["net"]
        peak = max(peak, equity)
        dd = max(dd, peak - equity)
    n = len(trades)
    return dict(n=n, win=sum(t["net"] > 0 for t in trades) / n, net=equity,
                r=sum(t["net_r"] for t in trades) / n, dd=dd,
                gross=sum(t["gross"] for t in trades), costs=sum(t["slippage"] + t["fees"] for t in trades))


def summarize(trades, capital, start, end):
    row = lambda label, ts: (lambda x: f"| {label} | {x['n']} | {x['win']:.0%} | {x['gross']:,.0f} | {x['costs']:,.0f} "
                             f"| {x['net']:,.0f} | {x['r']:+.3f} | {x['dd']:,.0f} |")(stats(ts))
    head = ["| | Trades | Wins | Gross $ | Costs $ | Net $ | Net per $1 risked | Max drawdown $ |", "|---|---|---|---|---|---|---|---|"]
    lines = [f"# {c.SYMBOL} backtest, {start} to {end}", "",
             f"Each strategy on its own ${capital:,.0f}, up to {c.RISK_PCT}% risk per trade, leverage up to {c.MAX_LEVERAGE}x, no compounding.", "", *head]
    groups = defaultdict(list)
    for t in trades:
        groups[t["strategy"]].append(t)
    for name, ts in sorted(groups.items()):
        lines.append(row(f"**{name}**", ts))
        for side in ("long", "short"):
            part = [t for t in ts if t["side"] == side]
            if part and len(part) < len(ts):
                lines.append(row(f"{name} {side}", part))
    for name, ts in sorted(groups.items()):
        lines += ["", f"## {name} by year", "", *head]
        for year in sorted({t["date"][:4] for t in ts}):
            lines.append(row(year, [t for t in ts if t["date"].startswith(year)]))
    return "\n".join(lines) + "\n"


def main(api, start, end, capital, names):
    sessions = {d: (o, cl) for d, o, cl in api.calendar(start, end)}

    trades = run(days(api, c.SYMBOL, start, end), sessions, [s.SPECS[n] for n in names], capital)
    text = summarize(trades, capital, start, end)
    Path("results").mkdir(exist_ok=True)
    Path("results/backtest.md").write_text(text)
    if trades:
        with open("results/backtest_trades.csv", "w", newline="") as f:
            w = csv.DictWriter(f, trades[0].keys())
            w.writeheader()
            w.writerows(trades)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(text)
