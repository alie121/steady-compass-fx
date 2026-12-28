"""Honest offline backtest of the Steady Compass FX signal.

Data: Kraken public daily OHLC for the six pairs (about two years of
calendar-day candles; weekend candles carry near-zero moves, so a
weekday-only line is reported too). The position for day t is set from
closes through t-1, held one day, then flattened, matching the live
bot's daily rhythm. Costs are charged on traded notional (entry plus
exit) at an assumed all-in spread/fee per side; predicted.gg does not
publish an fx fee schedule, so sensitivity to the assumption is shown.

This is a proxy, not a promise: Kraken's UTC day boundary differs from
the 17:00 New York split, intraday profit-lock/guard/stop behaviour is
not simulated, and the second half of the sample is far stronger than
the first, which is exactly the regime risk a five-day race carries.
"""

import json
import math
import os
import statistics
import subprocess
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import strategy as st


def fetch(pair):
    raw = subprocess.check_output(
        ["curl", "-sS", f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=1440"])
    result = json.loads(raw)["result"]
    rows = [v for k, v in result.items() if k != "last"][0]
    return rows


def daily_returns(closes_by_symbol, cost_bp):
    symbols = list(closes_by_symbol)
    n = min(len(v) for v in closes_by_symbol.values())
    closes = {s: v[-n:] for s, v in closes_by_symbol.items()}
    out, prev = [], {s: 0.0 for s in symbols}
    for i in range(40, n - 1):
        signals = {s: st.blend_signal(closes[s][:i + 1]) for s in symbols}
        w = st.target_weights(signals)
        turn = sum(abs(w[s] - prev[s]) for s in symbols) + sum(abs(v) for v in w.values())
        r = sum(w[s] * (closes[s][i + 1] / closes[s][i] - 1) for s in symbols)
        out.append(r - turn * cost_bp / 10000)
        prev = w
    return out


def report(name, daily):
    mu, sd = statistics.mean(daily), statistics.pstdev(daily)
    eq, peak, mdd = 1.0, 1.0, 0.0
    for r in daily:
        eq *= 1 + r
        peak = max(peak, eq)
        mdd = max(mdd, 1 - eq / peak)
    mppm = 260 / -9 * math.log(statistics.mean([(1 + r) ** -9 for r in daily]))
    print(f"{name}: days {len(daily)} total {(eq-1)*100:.2f}% mu {mu*10000:.2f}bp/day "
          f"sd {sd*10000:.1f}bp sharpe {mu/sd*math.sqrt(260):.2f} maxdd {mdd*100:.2f}% "
          f"mppm10 {mppm:.3f} win {sum(1 for r in daily if r > 0)/len(daily):.2f}")


def main():
    closes, stamps = {}, None
    for symbol, pair in st.PAIRS.items():
        rows = fetch(pair)
        closes[symbol] = [float(r[4]) for r in rows]
        stamps = [r[0] for r in rows]
    n = min(len(v) for v in closes.values())
    stamps = stamps[-n:]
    for cost in (0.5, 1.5, 3.0, 5.0):
        report(f"cost {cost}bp/side", daily_returns(closes, cost))
    daily = daily_returns(closes, 1.5)
    half = len(daily) // 2
    report("first half ", daily[:half])
    report("second half", daily[half:])
    idx = list(range(40, n - 1))
    weekday = [r for r, i in zip(daily, idx)
               if datetime.fromtimestamp(stamps[i], timezone.utc).weekday() < 5]
    report("weekday only", weekday)
    blocks = [sum(weekday[i:i + 5]) for i in range(0, len(weekday) - 4, 5)]
    print(f"5-day blocks: n {len(blocks)} mean {statistics.mean(blocks)*10000:.1f}bp "
          f"sd {statistics.pstdev(blocks)*10000:.1f}bp "
          f"P(block>0) {sum(1 for b in blocks if b > 0)/len(blocks):.2f}")


if __name__ == "__main__":
    main()
