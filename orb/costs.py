"""Slippage and fees for one round trip."""
import math
from . import config as c


def _fees(qty, buy_price, sell_price):
    sec = sell_price * qty * c.SEC_FEE_RATE
    taf = min(qty * c.TAF_PER_SHARE, c.TAF_MAX)
    cat = 2 * qty * c.CAT_PER_SHARE
    commission = 2 * qty * c.COMMISSION_PER_SHARE
    return math.ceil((sec + taf + cat + commission) * 100 - 1e-9) / 100


def round_trip(direction, qty, entry, exit_):
    """Returns (slippage, fees) in dollars. Prices are before slippage."""
    buy, sell = (entry, exit_) if direction == 1 else (exit_, entry)
    return 2 * qty * c.SLIPPAGE_PER_SHARE, _fees(qty, buy, sell)
