"""Turns Alpaca's fills into a trade log with slippage and fees taken off."""
import csv
import os
from datetime import datetime, timedelta
from pathlib import Path

from . import config as c
from .costs import round_trip

RESULTS = Path("results")
FIELDS = ["id", "date", "symbol", "strategy", "side", "qty", "entry", "exit", "exit_reason",
          "gross", "slippage", "fees", "net"]


def _filled(o):
    return float(o.get("filled_qty") or 0), float(o.get("filled_avg_price") or 0)


def build_trades(orders):
    ours = [o for o in orders if (o.get("client_order_id") or "").startswith("orb-")]
    flat = {}
    for o in ours:
        cid = o["client_order_id"]
        if "-FLAT-" in cid and _filled(o)[0]:
            flat.setdefault((cid[4:14], o["symbol"]), []).append(_filled(o))
    trades = []
    for o in ours:
        cid = o["client_order_id"]
        qty, entry = _filled(o)
        if "-FLAT-" in cid or not qty:
            continue
        date, (name, side) = cid[4:14], cid[15:].split("-")[:2]
        direction = 1 if side == "L" else -1
        value, left, reason = 0.0, qty, ""
        for leg in o.get("legs") or []:
            q, p = _filled(leg)
            if q:
                value, left = value + q * p, left - q
                reason = "target" if leg["type"] == "limit" else "stop"
        if left > 0:
            fills = flat.get((date, o["symbol"]))
            if not fills:
                continue  # still open
            value += left * sum(q * p for q, p in fills) / sum(q for q, _ in fills)
            reason = "close"
        exit_ = value / qty
        gross = direction * (exit_ - entry) * qty
        slippage, fees = round_trip(direction, qty, entry, exit_)
        trades.append(dict(id=cid, date=date, symbol=o["symbol"], strategy=name, side="long" if direction == 1 else "short",
                           qty=int(qty), entry=round(entry, 4), exit=round(exit_, 4), exit_reason=reason,
                           gross=round(gross, 2), slippage=round(slippage, 2), fees=fees,
                           net=round(gross - slippage - fees, 2)))
    return trades


def write_report(api):
    since = datetime.now(c.ET) - timedelta(days=10)
    trades = build_trades(api.orders(",".join(c.SYMBOLS), after=since))
    RESULTS.mkdir(exist_ok=True)
    path, rows = RESULTS / "trades.csv", {}
    if path.exists():
        with path.open() as f:
            rows = {r["id"]: r for r in csv.DictReader(f)}
    rows.update({t["id"]: t for t in trades})
    ordered = sorted(rows.values(), key=lambda r: r["id"])
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(ordered)

    total = lambda k: sum(float(r[k]) for r in ordered)
    lines = ["# Paper trading results", "",
             f"Alpaca equity (no costs): **${float(api.account()['equity']):,.2f}**", "",
             "| Strategy and market | Trades | Wins after costs | Gross | Slippage | Fees | Net |", "|---|---|---|---|---|---|---|"]
    for name in sorted({(r["strategy"], r["symbol"]) for r in ordered}):
        rs = [r for r in ordered if (r["strategy"], r["symbol"]) == name]
        g, sl, fe, n = (sum(float(r[k]) for r in rs) for k in ("gross", "slippage", "fees", "net"))
        wins = sum(float(r["net"]) > 0 for r in rs)
        lines.append(f"| {' '.join(name)} | {len(rs)} | {wins / len(rs):.0%} | {g:,.2f} | {sl:,.2f} | {fe:,.2f} | {n:,.2f} |")
    lines.append(f"| **All** | {len(ordered)} | | {total('gross'):,.2f} | {total('slippage'):,.2f} "
                 f"| {total('fees'):,.2f} | **{total('net'):,.2f}** |")
    lines += ["", "Latest trades:", "", "| Date | Market | Strategy | Side | Qty | Entry | Exit | Why | Net |",
              "|---|---|---|---|---|---|---|---|---|"]
    lines += [f"| {r['date']} | {r['symbol']} | {r['strategy']} | {r['side']} | {r['qty']} | {float(r['entry']):.2f} "
              f"| {float(r['exit']):.2f} | {r['exit_reason']} | {float(r['net']):,.2f} |" for r in ordered[-10:][::-1]]
    text = "\n".join(lines) + "\n"
    (RESULTS / "summary.md").write_text(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(text)
