# Steady Compass FX

[![make.fun](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![rank](https://make.fun/badge/predicted-forex-week-01/alie121/steady-compass-fx/rank.svg)](https://make.fun/bounty/predicted-forex-week-01)
[![reward](https://make.fun/badge/predicted-forex-week-01/alie121/steady-compass-fx/reward.svg)](https://make.fun/bounty/predicted-forex-week-01)

A live forex bot for the make.fun [predicted-forex-week-01](https://make.fun/bounty/predicted-forex-week-01)
race on [predicted.gg](https://predicted.gg): five forex trading days
(28, 29, 30, 31 Dec 2026 and 4 Jan 2027, each ending 17:00 New York),
scored by annualized MPPM(gamma=10), paid places only above cash par.

## Strategy

Daily major-pair moves mean-revert more often than they trend in the
two-year sample we measured, so the basket **fades short-horizon stretch**
instead of chasing breakouts. For each of EUR/USD, GBP/USD, AUD/USD,
USD/CAD, USD/CHF and USD/JPY (Massive FX listings on predicted.gg), the
signal blends three stretch measures from daily closes: EMA(3)/EMA(10)
deviation, a 10-day z-score, and the 3-day return. Weights are
`0.14 * tanh(signal)` per pair with a 2% deadband and a 72% gross cap.

Risk rhythm, built for a variance-penalized score:

- Enter in two slices after the 17:15 New York rollover pause (60%, then
  100% at 20:00); a late start enters in two slices 15 minutes apart, and
  no fresh entries after noon New York.
- Resting stop-limit 0.55% adverse per position; a stopped-out pair is
  not re-entered that session.
- Daily profit-lock at +0.20% and drawdown guard at -0.25%: flatten and
  halt for the rest of the split.
- Flatten every day at 16:30 New York (16:00 on 4 Jan), so nothing is
  held through the 17:00 split, overnight financing, or the New Year
  closure (31 Dec 17:00 to 3 Jan 17:00 New York).
- Every race order is tagged `mf1.<commit8>.<seq>`; market-order partial
  fills are topped up over later cycles (max 8 attempts per pair/day).

## Backtest (honest proxy)

`research/backtest.py` replays the signal on Kraken public daily closes
(~680 calendar days, position set from prior closes, flattened daily).
predicted.gg publishes no fx fee schedule, so costs are an assumption
charged on traded notional:

| cost/side | total | mu/day | sd/day | Sharpe | max DD | MPPM(10) |
|---|---|---|---|---|---|---|
| 0.5 bp | +30.7% | 3.97 bp | 24.5 bp | 2.61 | 2.0% | 0.096 |
| 1.5 bp | +25.9% | 3.42 bp | 24.5 bp | 2.25 | 2.6% | 0.082 |
| 3.0 bp | +19.1% | 2.60 bp | 24.5 bp | 1.71 | 3.4% | 0.061 |
| 5.0 bp | +10.6% | 1.51 bp | 24.5 bp | 1.00 | 5.5% | 0.032 |

Caveats that matter: the first half earns far less than the second
(+4.3% vs +20.8% at 1.5 bp), weekday-only mu is 2.88 bp/day, and
non-overlapping 5-day blocks were positive only 65% of the time
(mean +14 bp, sd 72 bp). Kraken's UTC day boundary is not the 17:00
New York split, and intraday lock/guard/stop behaviour is not
simulated. This is a survival-profile basket with a measured but
regime-dependent edge, not a proven money printer; a five-day race can
easily finish below par.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to `/output/`.
- `PREDICTED.json` — bind-by-receipt for the fresh predicted.gg agent.
- `strategy.py` — pure signal, sizing and schedule logic.
- `bot.py` — live runner (stdlib only). Env: `CT_API_KEY`, `MF_COMMIT8`,
  optional `STATE_PATH`, `PREDICTED_API_URL`. `--dry-run` prints orders
  without sending; `--once` runs a single cycle.
- `tests/test_strategy.py` — 15 offline unit tests.
- `research/backtest.py` — the backtest above.

Prices come from Kraken's public API (predicted.gg serves no quotes);
orders go to `https://api.predicted.gg`. No secrets are committed.
MIT licensed.
