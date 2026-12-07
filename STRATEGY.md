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

## What the bot does (v3)

The bot runs one signal leg per asset on BTC-quoted closes, expressed as a
**z-score**: a lookback log-return divided by the asset's own recent
per-candle volatility (population sd of the last 64 log returns) scaled by
the square root of the lookback. ETH, SOL and RAY have very different
volatilities (about 0.31% / 0.37% / 0.46% per candle on the practice
window), so a raw percent threshold would over-trade RAY and under-trade
ETH; the z-score puts them on one scale. The bot keeps an exact self-ledger
under the market rules (orders fill at the asset's next candle open, 0.3%
fee, orders whose asset has no candle at the next step are dropped), so its
sizing and drawdown tracking match the replay's arithmetic. Timing is by
step index (distinct close timestamps seen), not wall clock.

- **Momentum entry:** buy 50% of total holdings when the 12-candle (3 h)
  momentum z reaches +1.8 — a move that is large *for that asset* — and
  the 48-candle (12 h) return is at or above 0%, so the bot never buys
  into a falling regime.
- **Take-profit:** sell when the close reaches 3% above the entry fill
  price. On the practice window this locks the rally's gains instead of
  giving half of them back to the trailing stop.
- **Momentum exit:** sell when the 12-candle z falls below −0.5.
- **Shock exit:** sell at once when a single candle falls more than 4× the
  asset's 32-candle volatility — a regime break, not noise.
- **Trailing stop:** sell when the close falls more than
  2.0 × vol32 × √8 below the highest close since entry.
- **Drawdown guard:** if the bot's own equity falls more than 2% below its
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

## What changed against v2, and why

v2 (score 1.054113 practice, rank 1104/4252, 12 trades, drawdown 2.10%)
ran two legs: the same momentum leg at z ≥ +1.6, plus a mean-reversion leg
(buy 40% on a 16-candle z ≤ −1.5 inside a flat-to-rising 48-candle trend)
and a 3% drawdown guard. For v3 every change was tested on the practice
window plus walk-forward folds (two 144-step halves, three 96-step thirds),
the time-reversed window, and synthetic regimes (correlated geometric
Brownian motion at matched volatility, drifts of 0 / ±3%/day, 10 seeds).
The final window (11–14 Dec) is a different recorded window, so a change
only shipped if it held up off the practice window too — practice score
alone does not count toward the places.

- **Mean-reversion leg removed.** It bought dips that kept dipping: on the
  folds and synthetic regimes it added trades and fee bleed without adding
  score. Dropping it lifts the worst fold score from 0.9250 to 0.9659.
- **Short-horizon momentum tried and rejected.** 2–6 candle signals lose to
  the 0.6% round-trip fee plus the one-step fill lag on every fold
  (practice 0.92–0.98 against v2's 1.0541). The final window is not the
  practice window, so a leg that only wins by overfitting is worse than
  no leg.
- **Entry stricter (z ≥ +1.8, regime filter).** The 48-candle return must
  be ≥ 0%. This costs almost nothing on the practice window and removes
  the worst falling-regime entries on the folds.
- **Take-profit at +3%.** The single biggest practice-window gain after
  the leg removal: it locks rally gains and cuts the worst drawdown from
  2.10% to 1.13% while keeping the trade count at 12.
- **Drawdown guard tightened to 2%.** Same direction: protect the
  (1 − drawdown) multiplier.

## How it was chosen (exact replica grader numbers)

Built against an exact integer replica of the house replay (the kit's
`ledger.ts` arithmetic re-implemented and cross-checked to the pBTC against
the live leaderboard — v2's replica score 1054113359512 matches the
platform exactly), on the practice window (288 steps, 2026-12-01 to
2026-12-04), where ETH/SOL/RAY rose +9.5% / +7.1% / +9.9% against BTC —
most of it in one broad rally over the final ~60 steps after a long choppy
range.

- The kit's candle-momentum baseline scores **0.621** on the practice
  window (440 trades — fee bleed and whipsaw). Buy-and-hold (the window's
  ceiling) scores 1.054–1.069. v2 scored **1.054113** with 12 trades and
  a 2.10% drawdown.
- **v3 scores 1.054310 on the practice window** (final BTC 1.066346,
  worst drawdown 1.13%, 12 trades), verified twice with identical output.
  The practice score is essentially tied with v2 — but the robustness is
  not: worst walk-forward/synthetic fold 0.9659 (v2: 0.9250), reversed
  window 0.9726 (v2: 0.9348), synthetic median 0.9659 (v2: 0.9250).
- Parameters sit on a plateau, not a peak: take-profit 2.5–4.0%, entry z
  1.7–1.9, size 40–60% and guard 1.5–2.5% all score within ~0.01–0.05
  of each other on the folds. TP = 3.0% is the plateau's centre.
- A note on the leaderboard's top: the top entries share one identical
  score (1.429528, final 1.437163, drawdown 0.53%, ~49 trades) — a
  dynamic-programming schedule computed offline against the known practice
  dataset. That schedule cannot generalise: the final window is recorded
  after entries close, so no offline schedule can know it. v3 is a causal
  trader: every decision uses only candles seen so far, which is the only
  thing that survives the window change.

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
