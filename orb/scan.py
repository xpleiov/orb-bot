"""Tests the video's strategies, and all 216 combinations of their switches, on many symbols.

Results are in R: profit after costs per $1 risked. The last part of the period is held back, so
that a combination chosen on the first part can be judged on days it has never seen.
"""
import csv
import math
from collections import defaultdict, deque
from datetime import timedelta
from itertools import product
from pathlib import Path

from . import config as c
from . import strategy as s

ETFS = {"SPY", "QQQ", "IWM", "DIA", "TQQQ", "SQQQ", "SMH", "XLK", "XLF", "XLE", "GLD", "SLV", "TLT"}
EXITS = ("close", "1R", "2R", "1ATR", "2ATR", "3ATR")
SIZES = ("any", "small", "big")
SIDES = {"long": (1,), "short": (-1,), "both": (1, -1)}
# name -> (side, volume rule, yesterday's high/low rule, range size, exit)
NAMED = {"A": ("long", False, True, "any", "1R"), "B": ("both", True, True, "small", "2ATR"),
         "C": ("both", True, False, "big", "close"), "BL": ("long", True, True, "small", "2ATR")}
GRID = list(product(SIDES, (False, True), (False, True), SIZES, EXITS))


def slippage(symbol, price, bps):
    """Dollars per share, each way: 1 cent for big ETFs, a share of the price for single stocks."""
    return 0.01 if symbol in ETFS else price * bps / 10_000


def exit_price(minutes, i, direction, stop, target, flatten_at):
    """Walks forward from bar i. A stop counts before a target inside the same minute."""
    for b in minutes[i:]:
        if b.t >= flatten_at:
            return b.o
        if direction == 1:
            if b.l <= stop:
                return min(b.o, stop)
            if target and b.h >= target:
                return target
        else:
            if b.h >= stop:
                return max(b.o, stop)
            if target and b.l <= target:
                return target
    return minutes[-1].c


def trades_for(symbol, days, sessions, bps=1.0):
    """Every trade of every combination on one symbol, one dict per (filters, direction, exit).

    `days` yields (date, 1-minute bars from 04:00 to 20:00) in order.
    """
    ranges, bars15, prior, out = deque(maxlen=s.AVG_RANGE_DAYS), deque(maxlen=200), None, []
    for d, bars in days:
        bars15.extend(s.resample(bars, 15))
        if d not in sessions:
            continue
        open_, close = sessions[d]
        range_end = open_ + timedelta(minutes=s.RANGE_MINUTES)
        flatten_at = close - timedelta(minutes=c.FLATTEN_MINUTES_BEFORE_CLOSE)
        minutes = [b for b in bars if open_ <= b.t < close]
        opening = [b for b in minutes if b.t < range_end]
        if len(opening) < 10:
            continue
        hi, lo = max(b.h for b in opening), min(b.l for b in opening)
        if prior and len(ranges) == s.AVG_RANGE_DAYS:
            day = s.Day(hi, lo, *prior, sum(ranges) / len(ranges))
            candles = [k for k in s.resample([b for b in minutes if b.t >= range_end], s.CANDLE_MINUTES)
                       if k.t + timedelta(minutes=2 * s.CANDLE_MINUTES) <= close]
            index, cache = {b.t: i for i, b in enumerate(minutes)}, {}
            for volume, beyond, size in product((False, True), (False, True), SIZES):
                spec = s.Spec("", (1, -1), volume, beyond, size, "close")
                for direction, when in s.find_signals(spec, day, candles):
                    if (direction, when) not in cache:
                        cache[direction, when] = _exits(symbol, minutes, index, bars15, day, direction, when, flatten_at, bps)
                    for name, t in cache[direction, when].items():
                        out.append(dict(t, symbol=symbol, date=str(d), direction=direction, time=f"{when:%H:%M}",
                                        volume=volume, beyond=beyond, size=size, exit_rule=name))
        ranges.append(hi - lo)
        prior = (max(b.h for b in minutes), min(b.l for b in minutes))
    return out


def _exits(symbol, minutes, index, bars15, day, direction, when, flatten_at, bps):
    i = next((index[t] for t in (when + timedelta(minutes=m) for m in range(3)) if t in index), None)
    if i is None:
        return {}
    entry, stop = minutes[i].o, s.stop_price(day, direction)
    risk = (entry - stop) * direction
    if risk < 0.02:
        return {}
    atr = s.atr([b for b in bars15 if b.t + timedelta(minutes=15) <= when])
    out = {}
    for rule in EXITS:
        if rule.endswith("ATR") and not atr:
            continue
        target = s.target_price(s.Spec("", (), False, False, "any", rule), direction, entry, stop, atr)
        ex = exit_price(minutes, i, direction, stop, target, flatten_at)
        # The flip test: same entry and distances, opposite side.
        flip = exit_price(minutes, i, -direction, 2 * entry - stop, 2 * entry - target if target else None, flatten_at)
        slip = 2 * slippage(symbol, entry, bps)
        fees = entry * c.SEC_FEE_RATE + c.TAF_PER_SHARE + 2 * c.CAT_PER_SHARE
        out[rule] = dict(entry=entry, stop=stop, risk=risk, exit=ex, gross_r=(ex - entry) * direction / risk,
                         cost_r=(slip + fees) / risk, net_r=((ex - entry) * direction - slip - fees) / risk,
                         flip_r=(-(flip - entry) * direction - slip - fees) / risk)
    return out


def select(trades, combo):
    side, volume, beyond, size, rule = combo
    return [t for t in trades if t["direction"] in SIDES[side] and t["volume"] == volume
            and t["beyond"] == beyond and t["size"] == size and t["exit_rule"] == rule]


def stats(trades, key="net_r"):
    n = len(trades)
    if not n:
        return dict(n=0, mean=0, total=0, win=0, t=0)
    xs = [t[key] for t in trades]
    mean = sum(xs) / n
    # Trades on the same day move together, so the error is measured by day, not by trade.
    by_day = defaultdict(float)
    for t in trades:
        by_day[t["date"]] += t[key] - mean
    se = math.sqrt(sum(v * v for v in by_day.values())) / n
    return dict(n=n, mean=mean, total=sum(xs), win=sum(x > 0 for x in xs) / n, t=mean / se if se else 0)


def label(combo):
    side, volume, beyond, size, rule = combo
    bits = [side] + ["record volume"] * volume + ["beyond yesterday"] * beyond
    return ", ".join(bits + ([f"{size} range"] if size != "any" else []) + [f"exit {rule}"])


def report(trades, holdout=0.5, min_trades=30):
    dates = sorted({t["date"] for t in trades})
    symbols = sorted({t["symbol"] for t in trades})
    cut = dates[int(len(dates) * (1 - holdout))]
    early = lambda ts: [t for t in ts if t["date"] < cut]
    late = lambda ts: [t for t in ts if t["date"] >= cut]
    pct = lambda x: f"{x['mean']:+.3f} ({x['n']})"
    lines = ["# Strategy scan", "", f"{len(symbols)} symbols, {dates[0]} to {dates[-1]}. First part: before {cut}. "
             "Second part: from then on. Numbers are profit per $1 risked after slippage and fees, with the number of trades.",
             "", "| Strategy | All symbols | t | First part | Second part | Before costs | Flip test |", "|---|---|---|---|---|---|---|"]
    chosen = {n: select(trades, combo) for n, combo in NAMED.items()}
    for n, ts in chosen.items():
        x = stats(ts)
        lines.append(f"| {n} | {pct(x)} | {x['t']:+.1f} | {pct(stats(early(ts)))} | {pct(stats(late(ts)))} "
                     f"| {stats(ts, 'gross_r')['mean']:+.3f} | {stats(ts, 'flip_r')['mean']:+.3f} |")
    lines += ["", "## By symbol", "", "| Symbol | " + " | ".join(NAMED) + " |", "|---|" + "---|" * len(NAMED)]
    for sym in symbols:
        lines.append(f"| {sym} | " + " | ".join(pct(stats([t for t in ts if t["symbol"] == sym])) for ts in chosen.values()) + " |")

    rows = []
    for sym in symbols:
        mine = [t for t in trades if t["symbol"] == sym]
        for combo in GRID:
            ts = select(mine, combo)
            a, b = stats(early(ts)), stats(late(ts))
            if a["n"] >= min_trades:
                rows.append((a["t"], sym, combo, a, b))
    rows.sort(key=lambda r: -r[0])
    top = rows[:20]
    if top:
        mean = lambda rs: sum(r[4]["mean"] for r in rs) / len(rs)
        lines += ["", "## Best combinations of the first part, and what they did next", "",
                  f"{len(rows)} symbol and rule combinations had at least {min_trades} trades in the first part. The best 20 then "
                  f"averaged **{mean(top):+.3f}** in the second part, against {mean(rows):+.3f} for all of them.", "",
                  "| Symbol | Rules | First part | Second part |", "|---|---|---|---|"]
        lines += [f"| {r[1]} | {label(r[2])} | {pct(r[3])} | {pct(r[4])} |" for r in top]
    return "\n".join(lines) + "\n"


def account(trades, parts, capital=None):
    """Yearly profit in % of the account, which is split equally between `parts` symbols.

    Up to RISK_PCT at risk per trade, leverage capped, no compounding. Also returns the worst
    drop from a peak, in % of the starting account.
    """
    capital = capital or c.CAPITAL
    years, equity, peak, drop = defaultdict(float), 0.0, 0.0, 0.0
    for t in sorted(trades, key=lambda t: (t["date"], t["time"])):
        qty = s.position_size(capital / parts, c.RISK_PCT, c.MAX_LEVERAGE, t["entry"], t["stop"])
        gain = t["net_r"] * t["risk"] * qty / capital * 100
        years[t["date"][:4]] += gain
        equity += gain
        peak = max(peak, equity)
        drop = max(drop, peak - equity)
    return dict(years), drop


def holding(api, symbol, start, end):
    """Yearly return of simply holding, in %, with dividends. {year: %}"""
    from datetime import datetime, time
    a, b = (datetime.combine(x, time(), c.ET) for x in (start, end + timedelta(days=1)))
    b = min(b, datetime.now(c.ET) - timedelta(minutes=16))  # the free plan refuses newer data
    bars = api.bars(symbol, "1Day", a, b, "sip", adjustment="all")
    out, base = {}, bars[0].o
    for year in sorted({x.t.year for x in bars}):
        last = [x for x in bars if x.t.year == year][-1].c
        out[str(year)] = (last / base - 1) * 100
        base = last
    return out


def yearly(trades, benchmark, symbols=("SPY", "QQQ")):
    """The candidate found in the first scan, year by year, next to simply holding VOO."""
    mine = [t for t in trades if t["symbol"] in symbols]
    b = select(mine, NAMED["B"])
    sides = {"B": b, "B short": [t for t in b if t["direction"] == -1], "B long": [t for t in b if t["direction"] == 1],
             "A": select(mine, NAMED["A"]), "C": select(mine, NAMED["C"])}
    done = {n: account(ts, len(symbols)) for n, ts in sides.items()}
    names = list(sides)
    lines = ["", f"## {' and '.join(symbols)}: account return by year, in %", "",
             f"A ${c.CAPITAL:,.0f} account{", half on each" if len(symbols) == 2 else ""}, up to {c.RISK_PCT:g}% risk per trade, leverage up to {c.MAX_LEVERAGE}x, no compounding, after costs.", "",
             "| Year | " + " | ".join(names) + " | Holding VOO |", "|---|" + "---|" * (len(names) + 1)]
    for year in sorted({t["date"][:4] for t in mine}):
        cells = [f"{done[n][0].get(year, 0):+.1f} ({sum(t['date'][:4] == year for t in sides[n])})" for n in names]
        lines.append(f"| {year} | " + " | ".join(cells) + f" | {benchmark.get(year, float('nan')):+.1f} |")
    lines.append("| Worst drop | " + " | ".join(f"{done[n][1]:.1f}" for n in names) + " | |")
    lines += ["", "| | Profit per $1 risked | t | Before costs | Costs doubled | Flip test |", "|---|---|---|---|---|---|"]
    for n in names:
        x = stats(sides[n])
        g, cost = stats(sides[n], "gross_r")["mean"], stats(sides[n], "cost_r")["mean"]
        lines.append(f"| {n} | {x['mean']:+.3f} ({x['n']}) | {x['t']:+.1f} | {g:+.3f} | {g - 2 * cost:+.3f} | {stats(sides[n], 'flip_r')['mean']:+.3f} |")
    return "\n".join(lines) + "\n"


def main(api, symbols, start, end, bps, holdout, print_trades=""):
    from . import backtest
    sessions = {d: (o, cl) for d, o, cl in api.calendar(start, end)}
    trades = []
    for symbol in symbols:
        print(f"{symbol} ...", flush=True)
        try:
            found = trades_for(symbol, backtest.days(api, symbol, start, end), sessions, bps)
        except Exception as e:  # an unknown symbol must not stop the rest
            print(f"{symbol} skipped: {e}", flush=True)
            continue
        trades += found
    if not trades:
        raise SystemExit("No trades found.")
    Path("results").mkdir(exist_ok=True)
    text = report(trades, holdout)
    if {"SPY", "QQQ"} <= {t["symbol"] for t in trades}:
        try:
            benchmark = holding(api, "VOO", start, end)
        except Exception as e:  # never lose the results over the comparison
            print(f"No benchmark: {e}", flush=True)
            benchmark = {}
        for group in (("SPY",), ("QQQ",), ("SPY", "QQQ")):
            text += yearly(trades, benchmark, group)
    Path("results/backtest_scan.md").write_text(text)
    for t in select(trades, NAMED[print_trades]) if print_trades else ():
        print("TRADE", *(f"{v:.5f}" if isinstance(v, float) else v for v in
                         (t[k] for k in ("symbol", "date", "time", "direction", "entry", "stop", "exit", "risk", "gross_r", "cost_r", "net_r"))), sep=",")
    with open("results/backtest_scan_trades.csv", "w", newline="") as f:
        w = csv.DictWriter(f, ["strategy", *trades[0].keys()])
        w.writeheader()
        for name, combo in NAMED.items():
            w.writerows(dict({k: round(v, 5) if isinstance(v, float) else v for k, v in t.items()}, strategy=name)
                        for t in select(trades, combo))
    return text
