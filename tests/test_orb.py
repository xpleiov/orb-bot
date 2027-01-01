import csv
from datetime import date, datetime, timedelta

import pytest

from orb import backtest, config as c, costs, report, strategy as s
from orb.live import Live

D = date(2027, 1, 5)


def at(h, m, d=D, sec=0):
    return datetime(d.year, d.month, d.day, h, m, sec, tzinfo=c.ET)


def candle(i, close, vol):
    return s.Bar(at(9, 45) + timedelta(minutes=5 * i), close, close, close, close, vol)


DAY = s.Day(102, 100, 103, 99, 3.0)


# ---------------------------------------------------------------- rules
def test_a_needs_close_above_yesterdays_high():
    ks = [candle(0, 102.5, 10), candle(1, 103.5, 1)]
    assert s.find_signals(s.SPECS["A"], DAY, ks) == [(1, at(9, 55))]


def test_b_needs_record_volume_and_small_range():
    assert s.find_signals(s.SPECS["B"], DAY, [candle(0, 101, 10), candle(1, 103.5, 10)]) == []
    ks = [candle(0, 101, 10), candle(1, 103.5, 11), candle(2, 104, 12), candle(3, 98, 13)]
    assert s.find_signals(s.SPECS["B"], DAY, ks) == [(1, at(9, 55)), (-1, at(10, 5))]
    assert s.find_signals(s.SPECS["BL"], DAY, ks) == [(1, at(9, 55))]
    big = s.Day(102, 100, 103, 99, 1.0)
    assert s.find_signals(s.SPECS["B"], big, ks) == []
    assert s.find_signals(s.SPECS["C"], big, ks) == [(1, at(9, 55)), (-1, at(10, 5))]


def test_targets_size_and_atr():
    assert s.target_price(s.SPECS["A"], 1, 104, 100, None) == 108
    assert s.target_price(s.SPECS["B"], -1, 98, 102, 1.5) == 95
    assert s.target_price(s.SPECS["C"], 1, 104, 100, None) is None
    assert s.position_size(100_000, 2, 3.8, 600, 590) == 200
    assert s.position_size(100_000, 2, 3.8, 600, 599) == 633  # limited by leverage
    bars = [s.Bar(at(4, 0) + timedelta(minutes=15 * i), 10, 11, 9, 10, 1) for i in range(20)]
    assert s.atr(bars) == pytest.approx(2)
    assert s.atr(bars[:14]) is None


def test_costs():
    slip, fees = costs.round_trip(1, 200, 600, 610)
    assert slip == pytest.approx(4.0)
    assert fees == pytest.approx(2.56)  # 2.5132 SEC + 0.039 TAF + CAT, rounded up


# ---------------------------------------------------------------- a whole day, minute by minute
def day_bars(d, prices, vol=100):
    """1-minute bars from 9:30; price follows `prices`, a list of (minute, price) corners."""
    out = []
    for m in range(390):
        for (m0, p0), (m1, p1) in zip(prices, prices[1:]):
            if m0 <= m <= m1:
                p = p0 + (p1 - p0) * (m - m0) / (m1 - m0)
                break
        v = vol * (1 + (m // 5 == 7) * 5)  # the 10:05-10:10 candle has a volume spike
        out.append(s.Bar(at(9, 30, d) + timedelta(minutes=m), p, p + .1, p - .1, p, v))
    return out


def market(today_prices):
    days, d = [], D
    while len(days) < 15:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    bars = {x: day_bars(x, [(0, 598), (14, 604), (200, 600), (390, 600)]) for x in sorted(days)}
    bars[D] = day_bars(D, today_prices)
    return bars


UP = [(0, 600), (14, 603), (34, 602), (39, 606), (390, 607)]        # drifts to the close
WIN = [(0, 600), (14, 603), (34, 602), (39, 606), (100, 640), (390, 640)]
LOSS = [(0, 600), (14, 603), (34, 602), (39, 606), (100, 595), (390, 595)]


DOWN = [(0, 603), (14, 600), (34, 601), (39, 596), (390, 595)]       # B sells short
BIG_DOWN = [(0, 610), (14, 600), (34, 602), (39, 596), (390, 595)]   # big range: C sells short


class FakeClock:
    def __init__(self, t): self.t = t
    def now(self): return self.t
    def sleep(self, x): self.t += timedelta(seconds=max(x, .01))


class FakeAlpaca:
    """Fills market orders at the current minute's price and works the stop and target legs."""
    def __init__(self, bars, clock):
        self.data, self.clock, self.book, self.pos, self.n, self.seen = bars, clock, [], 0, 0, None

    def calendar(self, a, b): return [(d, at(9, 30, d), at(16, 0, d)) for d in sorted(self.data)]
    def account(self): return {"equity": "100000", "buying_power": "400000"}

    def bars(self, sym, tf, start, end, feed):
        now = self.clock.now()
        if feed == "sip":
            assert end <= now - timedelta(minutes=15), "free plan cannot see recent SIP data"
        size = int(tf[:-3])
        raw = [b for d in sorted(self.data) for b in self.data[d]
               if start <= b.t < end and b.t + timedelta(minutes=1) <= now]
        return s.resample(raw, size)

    def last_price(self, sym):
        t = self.clock.now().replace(second=0, microsecond=0)
        return next(b.o for b in self.data[t.date()] if b.t == t)

    def _work(self):
        now = self.clock.now()
        for o in self.book:
            for leg in o["legs"]:
                if leg["status"] != "new" or o["status"] != "filled":
                    continue
                for b in self.data.get(now.date(), []):
                    if not (o["at"] < b.t and b.t + timedelta(minutes=1) <= now):
                        continue
                    sell, p = o["side"] == "buy", leg["price"]
                    hit = (b.l <= p if sell else b.h >= p) if leg["type"] == "stop" else (b.h >= p if sell else b.l <= p)
                    if hit:
                        leg.update(status="filled", filled_qty=o["qty"], filled_avg_price=p)
                        for other in o["legs"]:
                            if other is not leg: other["status"] = "canceled"
                        self.pos -= int(o["qty"]) * (1 if sell else -1)
                        break

    def position_qty(self, sym): self._work(); return self.pos

    def orders(self, sym, status="all", after=None):
        self._work()
        rows = self.book[::-1]
        if status == "open":
            rows = [o for o in rows if any(x["status"] == "new" for x in [o, *o["legs"]])]
        return rows

    def order_by_client_id(self, cid): return next((o for o in self.book if o["client_order_id"] == cid), None)

    def submit(self, b):
        assert not self.order_by_client_id(b["client_order_id"])
        sign = 1 if b["side"] == "buy" else -1
        if "stop_loss" not in b:
            assert not self.orders(sym=None, status="open"), "shares are still held by the exit orders"
        self.n += 10
        legs = [dict(id=self.n + 1, type="stop", status="new", price=float(b["stop_loss"]["stop_price"]))] if "stop_loss" in b else []
        if "take_profit" in b:
            legs.append(dict(id=self.n + 2, type="limit", status="new", price=float(b["take_profit"]["limit_price"])))
        o = dict(b, id=self.n, legs=legs, status="filled", filled_qty=b["qty"], at=self.clock.now(),
                 filled_avg_price=self.last_price(None))
        self.book.append(o)
        self.pos += sign * int(b["qty"])
        return o

    def cancel(self, i):
        for o in self.book:
            for leg in o["legs"]:
                if leg["id"] == i and leg["status"] == "new": leg["status"] = "canceled"


@pytest.fixture(autouse=True)
def tmp(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(c, "CAPITAL", 100_000)
    monkeypatch.setattr(c, "STRATEGIES", ["A", "B", "C"])
    monkeypatch.setattr(c, "SYMBOLS", ["QQQ"])


def test_capital_caps_the_position(monkeypatch):
    monkeypatch.setattr(c, "CAPITAL", 10_000)
    api, trades, _ = play(UP)  # the account itself holds 100,000
    assert trades and all(t["qty"] * t["entry"] <= 10_000 / 3 * 3.8 for t in trades.values())


def play(prices, start=(8, 20), until=None):
    clock = FakeClock(at(*start))
    api = FakeAlpaca(market(prices), clock)
    lines = []
    bot = lambda: Live(api, clock, lambda m, **k: lines.append(m))
    if until:
        bot().run(until)
        clock.sleep(60)
    bot().run()
    return api, {t["strategy"]: t for t in report.build_trades(api.orders(None))}, "\n".join(lines)


@pytest.mark.parametrize("prices,reasons", [
    (WIN, {"A": "target", "B": "target"}), (LOSS, {"A": "stop", "B": "stop"}), (UP, {"A": "close", "B": "close"})])
def test_live_day(prices, reasons):
    api, trades, log = play(prices)
    assert "ERROR" not in log
    assert {k: t["exit_reason"] for k, t in trades.items()} == reasons
    assert api.pos == 0
    for t in trades.values():
        assert t["net"] == pytest.approx(t["gross"] - t["slippage"] - t["fees"], abs=.011)


@pytest.mark.parametrize("prices,name", [(DOWN, "B"), (BIG_DOWN, "C")])
def test_short_side(prices, name):
    api, trades, log = play(prices)
    assert "ERROR" not in log and api.pos == 0
    assert list(trades) == [name]
    t = trades[name]
    assert t["side"] == "short" and t["gross"] == pytest.approx((t["entry"] - t["exit"]) * t["qty"], abs=.1)


def test_rest_client_pages_and_converts_to_new_york_time(monkeypatch):
    from orb import alpaca
    monkeypatch.setenv("ALPACA_API_KEY", "x"); monkeypatch.setenv("ALPACA_SECRET_KEY", "y")
    api, calls = alpaca.Alpaca(), []
    def fake(method, url, **kw):
        calls.append(dict(kw["params"]))
        first = len(calls) == 1
        return {"bars": [{"t": f"2027-01-05T14:{30 + len(calls) - 1}:00Z", "o": 1, "h": 2, "l": 0, "c": 1, "v": 5}],
                "next_page_token": "p2" if first else None}
    monkeypatch.setattr(api, "_call", fake)
    bars = api.bars("QQQ", "1Min", at(9, 30), at(9, 45), "iex")
    assert [b.t for b in bars] == [at(9, 30), at(9, 31)]
    assert calls[0]["start"] == "2027-01-05T14:30:00Z" and calls[1]["page_token"] == "p2"


def test_handover_between_jobs_changes_nothing():
    assert play(UP)[1] == play(UP, until="12:46")[1]


def test_late_start_does_not_chase():
    api, trades, _ = play(UP, start=(11, 0))
    assert trades == {} and api.book == []


def test_leftover_position_is_closed_next_morning():
    clock = FakeClock(at(8, 20))
    api = FakeAlpaca(market([(0, 600), (14, 603), (390, 601)]), clock)
    clock.t = at(15, 0, date(2027, 1, 4))
    api.submit(dict(client_order_id="orb-2027-01-04-C-L-QQQ", symbol="QQQ", side="buy", qty="10", stop_loss={"stop_price": "500"}))
    clock.t = at(8, 20)
    Live(api, clock, lambda *a, **k: None).run()
    assert api.pos == 0
    assert [t["id"] for t in report.build_trades(api.orders(None))] == ["orb-2027-01-04-C-L-QQQ"]


def test_refuses_an_account_with_foreign_shares():
    clock = FakeClock(at(8, 20))
    api = FakeAlpaca(market(UP), clock)
    api.pos = 5
    with pytest.raises(SystemExit):
        Live(api, clock, lambda *a, **k: None).run()


@pytest.mark.parametrize("prices", [WIN, LOSS, UP, DOWN, BIG_DOWN])
def test_backtest_agrees_with_live(prices):
    bars = market(prices)
    sessions = {d: (at(9, 30, d), at(16, 0, d)) for d in bars}
    specs = [s.SPECS[n] for n in c.STRATEGIES]
    bt = {t["strategy"]: t for t in backtest.run(sorted(bars.items()), sessions, specs, c.CAPITAL / 3) if t["date"] == str(D)}
    live = play(prices)[1]
    assert bt.keys() == live.keys()
    for k in bt:
        assert bt[k]["exit_reason"] == live[k]["exit_reason"]
        assert bt[k]["qty"] == pytest.approx(live[k]["qty"], abs=2)
        assert bt[k]["net"] == pytest.approx(live[k]["net"], rel=.1)


def test_backtest_has_no_lookahead():
    """Deleting everything after the entry must not change which trade is taken."""
    bars = market(WIN)
    sessions = {d: (at(9, 30, d), at(16, 0, d)) for d in bars}
    entries = lambda b: [(t["strategy"], t["time"], t["entry"]) for t in
                         backtest.run(sorted(b.items()), sessions, [s.SPECS["A"], s.SPECS["B"]], 1e5) if t["date"] == str(D)]
    full = entries(bars)
    bars[D] = [b for b in bars[D] if b.t <= at(10, 10)]
    assert full and entries(bars) == full


def test_report_file_keeps_one_row_per_trade():
    api, _, _ = play(WIN)
    report.write_report(api)
    rows = list(csv.DictReader(open("results/trades.csv")))
    assert len(rows) == 2
    assert "| **All** | 2 |" in open("results/summary.md").read()


# ---------------------------------------------------------------- the scanner
def test_scan_takes_the_same_trades_as_the_backtest():
    from orb import scan
    for prices in (WIN, LOSS, UP, DOWN, BIG_DOWN):
        bars = market(prices)
        sessions = {d: (at(9, 30, d), at(16, 0, d)) for d in bars}
        found = scan.trades_for("QQQ", sorted(bars.items()), sessions)
        for name, combo in scan.NAMED.items():
            bt = [t for t in backtest.run(sorted(bars.items()), sessions, [s.SPECS[name]], 1e7) if t["date"] == str(D)]
            sc = [t for t in scan.select(found, combo) if t["date"] == str(D)]
            assert [(t["entry"], t["exit"]) for t in bt] == [(round(t["entry"], 4), round(t["exit"], 4)) for t in sc]
            assert [t["net_r"] for t in bt] == pytest.approx([t["net_r"] for t in sc], abs=.001)
    assert len(scan.GRID) == 216


def test_scan_command(monkeypatch):
    from orb import scan
    bars = market(WIN)
    api = FakeAlpaca(bars, None)
    def days(_, symbol, a, b):
        if symbol == "NOPE":
            raise ValueError("unknown symbol")
        return sorted(bars.items())
    monkeypatch.setattr(backtest, "days", days)
    text = scan.main(api, ["QQQ", "NOPE", "AAPL"], None, None, 1.0, 0.5)
    assert "| QQQ |" in text and "| AAPL |" in text
    rows = list(csv.DictReader(open("results/backtest_scan_trades.csv")))
    assert {r["strategy"] for r in rows} >= {"A", "B"}


def test_yearly_table_and_benchmark():
    from orb import scan
    bars = market(DOWN)
    sessions = {d: (at(9, 30, d), at(16, 0, d)) for d in bars}
    trades = [t for x in ("SPY", "QQQ") for t in scan.trades_for(x, sorted(bars.items()), sessions)]
    b = scan.select(trades, scan.NAMED["B"])
    years, _ = scan.account(b, 2)
    assert years["2027"] == pytest.approx(sum(t["net_r"] * t["risk"] * s.position_size(50_000, 2, 3.8, t["entry"], t["stop"]) for t in b) / 1000)
    class Api:
        def bars(self, symbol, tf, start, end, feed, adjustment):
            assert adjustment == "all" and end <= datetime.now(c.ET) - timedelta(minutes=15)
            return [s.Bar(datetime(y, m, 1, tzinfo=c.ET), 100, 0, 0, p, 1) for y, m, p in
                    ((2025, 1, 100), (2025, 12, 110), (2026, 12, 99))]
    assert scan.holding(Api(), "VOO", date(2025, 1, 1), date.today()) == pytest.approx({"2025": 10, "2026": -10})
    assert "| B short |" in scan.yearly(trades, {"2027": 1.0})


# ---------------------------------------------------------------- two markets at once
class TwoMarkets:
    """One FakeAlpaca per symbol behind a single account."""
    def __init__(self, parts):
        self.parts = parts
        for i, p in enumerate(parts.values()):
            p.n = i * 1_000_000
    def calendar(self, a, b): return next(iter(self.parts.values())).calendar(a, b)
    def account(self): return {"equity": "25000", "buying_power": "100000"}
    def bars(self, sym, *a): return self.parts[sym].bars(sym, *a)
    def last_price(self, sym): return self.parts[sym].last_price(sym)
    def position_qty(self, sym): return self.parts[sym].position_qty(sym)
    def orders(self, syms, **k): return [o for x in syms.split(",") for o in self.parts[x].orders(x, **k)]
    def submit(self, b): return self.parts[b["symbol"]].submit(b)
    def cancel(self, i): [p.cancel(i) for p in self.parts.values()]
    def order_by_client_id(self, cid):
        return next((o for p in self.parts.values() if (o := p.order_by_client_id(cid))), None)


def test_two_markets_share_the_capital(monkeypatch):
    monkeypatch.setattr(c, "STRATEGIES", ["A"])
    monkeypatch.setattr(c, "SYMBOLS", ["SPY", "QQQ"])
    monkeypatch.setattr(c, "CAPITAL", 10_000)
    clock, lines = FakeClock(at(8, 20)), []
    api = TwoMarkets({"SPY": FakeAlpaca(market(UP), clock), "QQQ": FakeAlpaca(market(LOSS), clock)})
    bot = lambda: Live(api, clock, lambda m, **k: lines.append(m))
    bot().run("12:46")
    clock.sleep(60)
    bot().run()
    trades = {t["symbol"]: t for t in report.build_trades(api.orders("SPY,QQQ"))}
    assert "ERROR" not in "\n".join(lines)
    assert {k: t["exit_reason"] for k, t in trades.items()} == {"SPY": "close", "QQQ": "stop"}
    assert all(t["qty"] * t["entry"] <= 5_000 * 3.8 for t in trades.values())
    assert trades["QQQ"]["net"] == pytest.approx(-100, abs=15)  # 2% of 5,000
    assert not any(api.position_qty(x) for x in c.SYMBOLS)


def test_stops_early_when_all_trades_are_done(monkeypatch):
    monkeypatch.setattr(c, "STRATEGIES", ["A"])
    api, trades, log = play(LOSS)
    assert "Every possible trade" in log and api.clock.now() < at(13, 0)
    assert trades["A"]["exit_reason"] == "stop"


def test_rehearsal_reads_the_last_session_and_places_no_orders(monkeypatch):
    monkeypatch.setattr(c, "STRATEGIES", ["A"])
    clock, lines = FakeClock(at(8, 20, D + timedelta(days=1))), []
    api = FakeAlpaca(market(UP), clock)
    Live(api, clock, lambda m, **k: lines.append(m)).rehearse()
    assert any("would have traded: long at 10:10" in x for x in lines) and api.book == []
