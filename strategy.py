"""Steady Compass FX: pure strategy and schedule logic.

Signal design (see research/backtest.py): daily major-pair moves mean-revert
more often than they trend in the two-year Kraken sample, so the basket fades
a blend of three short-horizon stretch measures instead of chasing breakouts.
Everything here is deterministic and side-effect free so it can be unit
tested offline; bot.py owns all network and order placement.
"""

import math
import statistics
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")

# predicted.gg symbol -> Kraken public pair used for prices.
PAIRS = {
    "EUR-USD.MASSIVE_FX": "EURUSD",
    "GBP-USD.MASSIVE_FX": "GBPUSD",
    "AUD-USD.MASSIVE_FX": "AUDUSD",
    "USD-CAD.MASSIVE_FX": "USDCAD",
    "USD-CHF.MASSIVE_FX": "USDCHF",
    "USD-JPY.MASSIVE_FX": "USDJPY",
}

PER_PAIR_CAP = 0.14        # max |weight| per pair, fraction of equity
GROSS_CAP = 0.72           # max sum of |weights|
DEADBAND = 0.02            # ignore weights smaller than this
PROFIT_LOCK = 0.0020       # flatten + halt session at +0.20% on the day
DRAWDOWN_GUARD = -0.0025   # flatten + halt session at -0.25% on the day
STOP_MOVE = 0.0055         # resting stop 0.55% adverse from entry reference
ENTRY_CUTOFF = time(12, 0)     # no fresh entries after noon New York
FLATTEN_AT = time(16, 30)      # daily flatten, before the 17:00 split
FINAL_FLATTEN_AT = time(16, 0) # earlier on the last day, Jan 4

# The five scoring splits, by their 17:00 New York end date.
SESSION_ENDS = ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", "2027-01-04"]


def ema_series(values, span):
    alpha = 2.0 / (span + 1)
    out, cur = [], values[0]
    for v in values:
        cur = alpha * v + (1 - alpha) * cur
        out.append(cur)
    return out


def blend_signal(closes):
    """Positive = stretched down, fade long. Negative = stretched up, fade short."""
    if len(closes) < 30:
        return 0.0
    fast = ema_series(closes, 3)[-1]
    slow = ema_series(closes, 10)[-1]
    ema_stretch = -(fast / slow - 1.0) * 40.0
    window = closes[-11:-1]
    mean, sd = statistics.mean(window), statistics.pstdev(window)
    z_stretch = -((closes[-1] - mean) / sd) * 0.7 if sd > 0 else 0.0
    ret3 = closes[-1] / closes[-4] - 1.0
    ret_stretch = -ret3 * 80.0
    return (ema_stretch + z_stretch + ret_stretch) / 3.0


def target_weights(signals):
    weights = {}
    for symbol, signal in signals.items():
        w = PER_PAIR_CAP * math.tanh(signal)
        weights[symbol] = 0.0 if abs(w) < DEADBAND else w
    gross = sum(abs(w) for w in weights.values())
    if gross > GROSS_CAP:
        weights = {s: w * GROSS_CAP / gross for s, w in weights.items()}
    return weights


def usd_per_unit(symbol, price):
    """USD value of one unit of base currency at the pair's own price."""
    base, quote = symbol.split(".")[0].split("-")
    if quote == "USD":
        return price
    if base == "USD":
        return 1.0
    raise ValueError(f"unsupported pair {symbol}")


def qty_for_notional(symbol, price, notional_usd):
    qty = abs(notional_usd) / usd_per_unit(symbol, price)
    return math.floor(qty)  # MASSIVE_FX qty_increment is 1


def session_window(end_date):
    """(start, flatten, end) aware datetimes in New York for one split."""
    end_day = datetime.strptime(end_date, "%Y-%m-%d").date()
    start = datetime.combine(end_day - timedelta(days=1), time(17, 15), NEW_YORK)
    flatten_time = FINAL_FLATTEN_AT if end_date == SESSION_ENDS[-1] else FLATTEN_AT
    flatten = datetime.combine(end_day, flatten_time, NEW_YORK)
    end = datetime.combine(end_day, time(17, 0), NEW_YORK)
    return start, flatten, end


def phase_at(now):
    """Return (session_end_date, phase) for an aware datetime.

    Phases: 'closed' (outside every session, incl. the New Year closure),
    'enter' (entries allowed), 'manage' (hold/stops/lock/guard only),
    'flatten' (close everything, no entries).
    """
    ny = now.astimezone(NEW_YORK)
    for end_date in SESSION_ENDS:
        start, flatten, end = session_window(end_date)
        if start <= ny < end:
            if ny >= flatten:
                return end_date, "flatten"
            if ny.time() >= ENTRY_CUTOFF and ny.date() == end.date():
                return end_date, "manage"
            return end_date, "enter"
    return None, "closed"
