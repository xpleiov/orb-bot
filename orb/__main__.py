import argparse
import os
from datetime import date

from . import config as c
from .alpaca import Alpaca
from .strategy import SPECS

p = argparse.ArgumentParser(prog="python -m orb")
sub = p.add_subparsers(dest="cmd", required=True)
live = sub.add_parser("live", help="trade today on the paper account")
live.add_argument("--until", help="hand over at HH:MM New York time")
sub.add_parser("check", help="test the keys and the data access without trading")
bt = sub.add_parser("backtest", help="replay the rules on past data")
bt.add_argument("--start", type=date.fromisoformat, default=date(2021, 1, 1))
bt.add_argument("--end", type=date.fromisoformat, default=date.today())
bt.add_argument("--capital", type=float, default=c.CAPITAL)
bt.add_argument("--strategies", default="A,B,C,BL")
sc = sub.add_parser("scan", help="test every strategy and switch combination on many symbols")
sc.add_argument("--symbols", default="QQQ,SPY,IWM,DIA,SMH,XLK,XLF,XLE,GLD,TLT,AAPL,MSFT,NVDA,AMZN,META,GOOGL,TSLA,AMD,JPM,XOM")
sc.add_argument("--start", type=date.fromisoformat, default=date(2021, 1, 1))
sc.add_argument("--end", type=date.fromisoformat, default=date.today())
sc.add_argument("--slippage-bps", type=float, default=1.0, help="for single stocks, each way")
sc.add_argument("--holdout", type=float, default=0.5, help="share of the days kept for the second part")
sc.add_argument("--print-trades", default="", help="also print the trades of one strategy, such as A")
args = p.parse_args()

names = args.strategies.upper().split(",") if args.cmd == "backtest" else c.STRATEGIES
if unknown := set(names) - set(SPECS):
    raise SystemExit(f"Unknown strategies {sorted(unknown)}; choose from {sorted(SPECS)}")
api = Alpaca()
if args.cmd == "live":
    from .live import Live
    Live(api).run(args.until)
elif args.cmd == "check":
    a = api.account()
    print(f"Paper account {a['status']}: equity ${float(a['equity']):,.2f}, buying power ${float(a['buying_power']):,.2f}, "
          f"shorting {'on' if a.get('shorting_enabled') else 'OFF'}")
    for x in c.SYMBOLS:
        print(f"{x} last price {api.last_price(x)}, position {api.position_qty(x)}")
    from .live import Live
    Live(api).rehearse()
    print("Everything works.")
elif args.cmd == "scan":
    from .scan import main as scan
    text = scan(api, [x.strip().upper() for x in args.symbols.split(",")], args.start, args.end, args.slippage_bps, args.holdout, args.print_trades)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(text)
else:
    from .backtest import main
    main(api, args.start, args.end, args.capital, names)
