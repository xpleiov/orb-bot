"""All settings. Each can be overridden by an environment variable of the same name."""
import os
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


def _env(name, default, cast=str):
    raw = (os.environ.get(name) or "").strip()  # GitHub passes unset variables as ""
    return cast(raw) if raw else default


def _list(name, default):
    return [s.strip().upper() for s in _env(name, default).split(",") if s.strip()]


SYMBOL = _env("SYMBOL", "QQQ")           # for the single-market backtest
SYMBOLS = _list("SYMBOLS", "SPY,QQQ")    # for live paper trading
STRATEGIES = _list("STRATEGIES", "A")
CAPITAL = _env("CAPITAL", 10_000.0, float)       # the most the bot trades with, even if the account holds more
RISK_PCT = _env("RISK_PCT", 2.0, float)          # % of each share of the capital; one share per strategy and symbol
MAX_LEVERAGE = _env("MAX_LEVERAGE", 3.8, float)  # Alpaca's intraday maximum is 4x
DATA_FEED = _env("DATA_FEED", "iex")             # "sip" needs the paid Alpaca data plan

# Costs. Alpaca paper trading charges none of these, so the bot works them out itself.
SLIPPAGE_PER_SHARE = _env("SLIPPAGE_PER_SHARE", 0.01, float)  # dollars, each way (1 tick)
COMMISSION_PER_SHARE = _env("COMMISSION_PER_SHARE", 0.0, float)
SEC_FEE_RATE = _env("SEC_FEE_RATE", 20.60 / 1_000_000, float)  # of sale value, sells only
TAF_PER_SHARE = _env("TAF_PER_SHARE", 0.000195, float)         # sells only
TAF_MAX = _env("TAF_MAX", 9.79, float)
CAT_PER_SHARE = _env("CAT_PER_SHARE", 0.000001, float)         # both sides

FLATTEN_MINUTES_BEFORE_CLOSE = 2
MAX_SIGNAL_AGE_SECONDS = 150   # older signals are skipped, never chased
