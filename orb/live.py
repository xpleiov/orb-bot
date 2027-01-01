"""Runs one trading day on the Alpaca paper account, for every symbol in SYMBOLS.

Nothing is kept in memory that matters: orders carry ids such as orb-2027-01-04-A-L-SPY, so the bot
can stop and restart at any time without trading twice. Stops and targets sit at Alpaca, so an
open position stays protected even if this program dies.
"""
import time
from datetime import datetime, timedelta

from . import config as c
from . import strategy as s
from .report import write_report

DONE = {"filled", "canceled", "expired", "rejected", "replaced", "done_for_day"}


class Clock:
    def now(self):
        return datetime.now(c.ET)

    def sleep(self, seconds):
        time.sleep(seconds)


class Live:
    def __init__(self, api, clock=None, log=None):
        self.api, self.clock = api, clock or Clock()
        self._log = log or print

    def log(self, msg):
        self._log(f"{self.clock.now():%H:%M:%S} {msg}", flush=True)

    def wait_until(self, t):
        while (left := (t - self.clock.now()).total_seconds()) > 0:
            self.clock.sleep(min(left, 60))

    # ------------------------------------------------------------------ the day
    def run(self, until=None):
        """`until` ("HH:MM", New York) hands over to the next job without closing positions."""
        today = self.clock.now().date()
        sessions = self.api.calendar(today - timedelta(days=30), today)
        if not sessions or sessions[-1][0] != today:
            self.log("Market closed today.")
            return
        _, self.open, self.close = sessions[-1]
        self.today, self.past = today, sessions[:-1]
        stop_at = None
        if until:
            h, m = map(int, until.split(":"))
            stop_at = self.open.replace(hour=h, minute=m)
            if self.clock.now() >= stop_at:
                self.log("Started after the handover time; leaving it to the next job.")
                return
        if self.clock.now() >= self.close:
            self.log("The session is over.")
            write_report(self.api)
            return

        self.log(f"Trading {','.join(c.SYMBOLS)}, strategies {','.join(c.STRATEGIES)}, {self.open:%H:%M}-{self.close:%H:%M} ET")
        self.history = {}
        for symbol in c.SYMBOLS:
            self.close_leftovers(symbol)
            self.load_history(symbol)
        range_end = self.open + timedelta(minutes=s.RANGE_MINUTES)
        flatten_at = self.close - timedelta(minutes=c.FLATTEN_MINUTES_BEFORE_CLOSE)
        end = range_end + timedelta(minutes=s.CANDLE_MINUTES)
        while end <= self.close - timedelta(minutes=s.CANDLE_MINUTES):
            if stop_at and end > stop_at:
                self.log("Handing over to the next job.")
                return
            age = (self.clock.now() - end).total_seconds()
            if age <= c.MAX_SIGNAL_AGE_SECONDS:
                self.wait_until(end + timedelta(seconds=3))
                for symbol in c.SYMBOLS:
                    try:
                        self.check_candle(symbol, end, range_end)
                    except Exception as e:  # one bad request must not end the day
                        self.log(f"ERROR {symbol} at {end:%H:%M}: {e}")
                if self.finished():
                    self.log("Every possible trade of today is done.")
                    write_report(self.api)
                    return
            end += timedelta(minutes=s.CANDLE_MINUTES)
        if stop_at and stop_at < flatten_at:
            return
        self.wait_until(flatten_at)
        failed = [symbol for symbol in c.SYMBOLS if not self.flatten(symbol, today)]
        write_report(self.api)
        if failed:
            raise SystemExit(f"COULD NOT CLOSE {', '.join(failed)}. Close it in the Alpaca dashboard.")

    def finished(self):
        """True once every strategy has used its one trade per direction and nothing is open."""
        try:
            possible = len(c.SYMBOLS) * sum(len(s.SPECS[n].directions) for n in c.STRATEGIES)
            orders = self.api.orders(",".join(c.SYMBOLS), after=self.open)
            used = sum(is_entry(o) and order_date(o) == str(self.today) for o in orders)
            return used >= possible and not any(self.api.position_qty(x) for x in c.SYMBOLS)
        except Exception:
            return False

    def rehearse(self):
        """Replays the signals of the last finished session from live-feed data. Places no orders."""
        today = self.clock.now().date()
        sessions = [x for x in self.api.calendar(today - timedelta(days=30), today) if x[0] < today]
        (day, self.open, self.close), self.past, self.history = sessions[-1], sessions[:-1], {}
        range_end = self.open + timedelta(minutes=s.RANGE_MINUTES)
        last = self.close - timedelta(minutes=s.CANDLE_MINUTES)
        for symbol in c.SYMBOLS:
            self.load_history(symbol)
            minutes = self.todays_minutes(symbol, last)
            opening = [b for b in minutes if b.t < range_end]
            candles = s.resample([b for b in minutes if b.t >= range_end], s.CANDLE_MINUTES)
            d = s.Day(max(b.h for b in opening), min(b.l for b in opening), *self.history[symbol])
            self.log(f"{symbol} on {day}: {len(opening)}/15 range minutes, {len(candles)} candles, "
                     f"range {d.range_low:.2f}-{d.range_high:.2f}")
            for name in c.STRATEGIES:
                found = [f"{'long' if x == s.LONG else 'short'} at {when:%H:%M}"
                         for x, when in s.find_signals(s.SPECS[name], d, candles)]
                self.log(f"{symbol} strategy {name} would have traded: {', '.join(found) or 'nothing'}")

    def close_leftovers(self, symbol):
        """Closes a position from an earlier day, in case that day's job was killed."""
        if not self.api.position_qty(symbol):
            return
        entries = [o for o in self.api.orders(symbol, after=self.open - timedelta(days=10))
                   if is_entry(o) and float(o["filled_qty"] or 0) > 0]
        if any(order_date(o) == str(self.today) for o in entries):
            self.log(f"Resuming with today's open {symbol} position.")
            return
        if not entries:
            raise SystemExit(f"{symbol} is held in this account but was not bought by this bot. "
                             "Use a paper account that only the bot trades in.")
        self.log(f"Closing a {symbol} position left over from an earlier day.")
        self.wait_until(self.open + timedelta(seconds=5))
        if not self.flatten(symbol, order_date(entries[0])):
            raise SystemExit(f"COULD NOT CLOSE {symbol}. Close it in the Alpaca dashboard.")

    # ------------------------------------------------------------------ data
    def load_history(self, symbol):
        start = self.past[-(s.AVG_RANGE_DAYS + 1)][1].replace(hour=4, minute=0)
        full = self.api.bars(symbol, "15Min", start, self.past[-1][2], "sip")
        _, o, cl = self.past[-1]
        prior = [b for b in full if o <= b.t < cl]
        high, low = max(b.h for b in prior), min(b.l for b in prior)
        # Opening ranges come from the same feed as today's, so that they compare like with like.
        same = full if c.DATA_FEED == "sip" else self.api.bars(
            symbol, "15Min", start, self.past[-1][2], c.DATA_FEED)
        opens = {o for _, o, _ in self.past[-s.AVG_RANGE_DAYS:]}
        ranges = [b.h - b.l for b in same if b.t in opens]
        average = sum(ranges) / len(ranges) if len(ranges) == s.AVG_RANGE_DAYS else None
        self.history[symbol] = high, low, average
        avg = f"{average:.2f}" if average else "unavailable (B and C will not trade)"
        self.log(f"{symbol}: yesterday {low:.2f}-{high:.2f}, 10-day average range {avg}")

    def todays_minutes(self, symbol, end):
        """Today's 1-minute bars up to `end`, giving the last one a moment to arrive."""
        for _ in range(8):
            bars = self.api.bars(symbol, "1Min", self.open, end, c.DATA_FEED)
            if bars and bars[-1].t >= end - timedelta(minutes=1):
                break
            self.clock.sleep(2)
        return bars

    def current_atr(self, symbol, end, minutes):
        """ATR(14) on 15-minute bars, all hours. Free accounts cannot see the last 15 minutes
        of full-market data, so the newest bars are built from the live feed."""
        cutoff = self.clock.now() - timedelta(minutes=16)
        bars = self.api.bars(symbol, "15Min", self.past[-3][1].replace(hour=4, minute=0), cutoff, "sip")
        done = [b for b in bars if b.t + timedelta(minutes=15) <= cutoff]
        last = done[-1].t if done else self.open - timedelta(minutes=15)
        done += [b for b in s.resample(minutes, 15) if b.t > last and b.t + timedelta(minutes=15) <= end]
        return s.atr(done)

    # ------------------------------------------------------------------ trading
    def check_candle(self, symbol, end, range_end):
        minutes = self.todays_minutes(symbol, end)
        opening = [b for b in minutes if b.t < range_end]
        candles = s.resample([b for b in minutes if b.t >= range_end], s.CANDLE_MINUTES)
        if len(opening) < 10 or not candles or candles[-1].t != end - timedelta(minutes=s.CANDLE_MINUTES):
            self.log(f"{symbol} {end:%H:%M} candle: not enough data, skipped")
            return
        day = s.Day(max(b.h for b in opening), min(b.l for b in opening), *self.history[symbol])
        k = candles[-1]
        self.log(f"{symbol} {end:%H:%M} close {k.c:.2f} vol {k.v:,.0f} | range {day.range_low:.2f}-{day.range_high:.2f}")
        for name in c.STRATEGIES:
            for direction, when in s.find_signals(s.SPECS[name], day, candles):
                if when == end:
                    try:
                        self.enter(symbol, s.SPECS[name], direction, day, end, minutes)
                    except Exception as e:  # a rejected order must not block the other strategies
                        self.log(f"ERROR entering {name} on {symbol}: {e}")

    def enter(self, symbol, spec, direction, day, end, minutes):
        side = "L" if direction == s.LONG else "S"
        client_id = f"orb-{self.today}-{spec.name}-{side}-{symbol}"
        if (self.clock.now() - end).total_seconds() > c.MAX_SIGNAL_AGE_SECONDS:
            self.log(f"{client_id}: signal too old, skipped")
            return
        if self.api.order_by_client_id(client_id):
            return
        price, stop = self.api.last_price(symbol), s.stop_price(day, direction)
        if (price - stop) * direction < 0.02:
            self.log(f"{client_id}: price is already at the stop, skipped")
            return
        atr = self.current_atr(symbol, end, minutes) if spec.target == "2ATR" else None
        if spec.target == "2ATR" and not atr:
            self.log(f"{client_id}: no ATR, skipped")
            return
        target = s.target_price(spec, direction, price, stop, atr)
        account = self.api.account()
        capital = min(float(account["equity"]), c.CAPITAL) / (len(c.STRATEGIES) * len(c.SYMBOLS))
        qty = s.position_size(capital, c.RISK_PCT, c.MAX_LEVERAGE, price, stop)
        # Alpaca values short orders a few percent above the market, hence the margin.
        qty = min(qty, int(float(account["buying_power"]) * 0.95 / price))
        if qty < 1:
            self.log(f"{client_id}: not enough buying power, skipped")
            return
        body = {"symbol": symbol, "qty": str(qty), "side": "buy" if direction == s.LONG else "sell",
                "type": "market", "time_in_force": "gtc", "client_order_id": client_id,
                "order_class": "bracket" if target else "oto",
                "stop_loss": {"stop_price": f"{stop:.2f}"}}
        if target:
            body["take_profit"] = {"limit_price": f"{target:.2f}"}
        self.api.submit(body)
        self.log(f"ENTER {client_id}: {body['side']} {qty} near {price:.2f}, stop {stop:.2f}, "
                 f"target {f'{target:.2f}' if target else 'close'}")

    def working_orders(self, symbol):
        orders = self.api.orders(symbol, status="open")
        return [x["id"] for o in orders for x in [o, *(o.get("legs") or [])] if x["status"] not in DONE]

    def flatten(self, symbol, trade_date):
        """Cancels the remaining stops and targets, then closes whatever is left. True if flat."""
        for attempt in range(1, 6):
            try:
                for order_id in self.working_orders(symbol):
                    self.api.cancel(order_id)
                for _ in range(10):
                    if not self.working_orders(symbol):
                        break
                    self.clock.sleep(1)
                qty = self.api.position_qty(symbol)
                if not qty:
                    self.log(f"{symbol}: flat.")
                    return True
                stamp = f"{self.clock.now():%H%M%S}"
                self.api.submit({"symbol": symbol, "qty": str(abs(qty)), "side": "sell" if qty > 0 else "buy",
                                 "type": "market", "time_in_force": "day",
                                 "client_order_id": f"orb-{trade_date}-FLAT-{symbol}-{stamp}"})
                self.log(f"Closing {qty} {symbol}")
                for _ in range(10):
                    self.clock.sleep(1)
                    if not self.api.position_qty(symbol):
                        self.log(f"{symbol}: flat.")
                        return True
            except Exception as e:
                self.log(f"ERROR closing {symbol} (attempt {attempt}): {e}")
                self.clock.sleep(2)
        return False


def order_date(order):
    return order["client_order_id"][4:14]


def is_entry(order):
    cid = order.get("client_order_id") or ""
    return cid.startswith("orb-") and "-FLAT-" not in cid
