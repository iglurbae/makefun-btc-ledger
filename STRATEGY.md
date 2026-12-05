# Strategy — BTC Ledger: Trade 14 Assets, Keep the Most BTC

## The problem in one line

Start with 1 BTC, trade ETH, SOL and RAY quoted in BTC on 15-minute candles
for 288 steps, pay 0.3% per trade, minimum trade 20% of total holdings, and
be scored on `final BTC × (1 − worst drawdown)`. Two facts drive everything:

1. **Drawdown is a multiplier, not a footnote.** A bot that makes 5% but dips
   10% on the way scores less than a bot that makes 2% and never dips.
2. **Fees punish activity.** A round trip costs 0.6% of the traded amount.
   At 50% position size that is 0.3% of equity per round trip — a strategy
   that trades every few candles needs to be right almost every time.

A bot that never trades keeps exactly 1 BTC but ranks below every entry that
traded, so "do nothing" is not an entry.

## What the bot does (v2)

The bot runs two signal legs per asset on BTC-quoted closes, both expressed
as **z-scores**: a lookback log-return divided by the asset's own recent
per-candle volatility (population sd of the last 64 log returns) scaled by
the square root of the lookback. ETH, SOL and RAY have very different
volatilities (about 0.31% / 0.37% / 0.46% per candle on the practice
window), so a raw percent threshold would over-trade RAY and under-trade
ETH; the z-score puts them on one scale. The bot keeps an exact self-ledger
under the market rules (orders fill at the asset's next candle open, 0.3%
fee, orders whose asset has no candle at the next step are dropped), so its
sizing and drawdown tracking match the replay's arithmetic.

- **Momentum leg:** buy 50% of total holdings when the 12-candle (3 h)
  momentum z reaches +1.6 — a move that is large *for that asset*. Exit
  when the z falls below −0.5.
- **Mean-reversion leg:** buy 40% when the 16-candle (4 h) z falls to −1.5
  (an oversold dip) while the 48-candle (12 h) return is still above −2%,
  so the bot buys dips inside a flat-to-rising regime, not falling knives
  in a downtrend. Exit when the z recovers above +0.5, or on a 1.5% stop
  below the entry fill price.
- **Shock exit:** sell at once when a single candle falls more than 4× the
  asset's 32-candle volatility — a regime break, not noise.
- **Trailing stop:** sell when the close falls more than
  2.0 × vol32 × √8 below the highest close since entry.
- **Drawdown guard:** if the bot's own equity falls more than 3% below its
  peak, it flattens and pauses all new entries for 48 steps (12 h). This
  caps the score's drawdown multiplier in a regime change.
- **Cooldown:** after any exit, that asset waits 4 steps before it can be
  bought again. At most one position per asset is held.
- **Guaranteed trade:** if no order has filled after 600 lines, the bot buys
  20% on the next line and sells it on that asset's following line, retrying
  every 100 lines until a trade fills — so the entry is always
  prize-eligible even in a window where no signal ever fires.

Everything is deterministic: no randomness, no clock, no network, standard
library only. Prices are Python integers; only the z-scores and ratio tests
use floats, always in the same order, so two runs answer identically.

## How it was chosen

Built against an exact integer replica of the house replay (the kit's
`ledger.ts` arithmetic re-implemented and cross-checked to the pBTC against
the live leaderboard), on the practice window (288 steps, 2026-12-01 to
2026-12-04), where ETH/SOL/RAY rose +9.5% / +7.1% / +9.9% against BTC —
most of it in one broad rally over the final ~60 steps after a long choppy
range.

- The kit's candle-momentum baseline scores **0.621** on the practice
  window (440 trades — fee bleed and whipsaw). Buy-and-hold (the window's
  ceiling) scores 1.054–1.069. The previous version of this entry (slow
  EMA-48 trend-following) scored **1.0248** with 7 trades.
- This version scores **1.0541** on the practice window (verified with an
  exact replica of the kit's grader) with a worst drawdown of 2.10% and 12
  trades: the momentum leg captures the broad rally, the mean-reversion
  leg adds a few small dip recoveries during the choppy range, and the
  shock/trailing exits keep the drawdown near 2% despite 50% sizing.
- Parameters were picked from a plateau, not a peak: entry z 1.5–1.8,
  momentum lookbacks 12, trailing multipliers 2.0–2.5 and dip sizes
  33–50% all score within ~0.01 of each other. Walk-forward folds (two
  144-step halves, three 96-step thirds, and the time-reversed window)
  and synthetic regimes (correlated geometric Brownian motion and
  AR(1)-momentum / mean-reversion paths at matched volatility, drifts of
  ±3%/day, 15–30 seeds each) were used to check the design does not fall
  apart outside the practice window: synthetic medians stay ≈0.94–0.97
  (versus ≈0.95–1.00 for the slower v1, which trades less), while the
  practice-window gain over v1 is +2.9% of score. The chosen point trades
  a little synthetic bleed for materially better capture of real trending
  windows, which is what the final replay (a real recorded window, like
  the practice one) rewards.

## Known limits

- The bot only ever goes long or holds BTC; it cannot short, so in a
  window where all three assets fall steadily against BTC the best it can
  do is stay in BTC and score ≈0.998 (the forced minimal trade).
- The z-scores need 64 returns of volatility history, so the first
  possible signal is around step 65 of 288; a rally confined to the first
  day would be missed.
- A sharp V-reversal can exit late: the trailing stop and shock exit react
  to closes, and fills happen at the next open, so one extra 15-minute
  move is always paid.
- Positions still open at the end are sold by the replay at the latest
  close with the usual fee; the bot does not need (and cannot use) a
  last-step exit.
