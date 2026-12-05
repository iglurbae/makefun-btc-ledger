# Strategy — BTC Ledger: Trade 14 Assets, Keep the Most BTC

## The problem in one line

Start with 1 BTC, trade ETH, SOL and RAY quoted in BTC on 15-minute candles
for 288 steps, pay 0.3% per trade, minimum trade 20% of total holdings, and
be scored on `final BTC × (1 − worst drawdown)`. Two facts drive everything:

1. **Drawdown is a multiplier, not a footnote.** A bot that makes 5% but dips
   10% on the way scores less than a bot that makes 2% and never dips.
2. **Fees punish activity.** A round trip costs 0.6% of the traded amount.
   At 25% position size that is 0.15% of equity per round trip — a strategy
   that trades every few candles needs to be right almost every time.

A bot that never trades keeps exactly 1 BTC but ranks below every entry that
traded, so "do nothing" is not an entry.

## What the bot does

The bot is a slow trend-follower with hysteresis, run independently per asset
on BTC-quoted closes. It keeps an exact self-ledger under the market rules
(orders fill at the asset's next candle open, 0.3% fee, orders whose asset
has no candle at the next step are dropped), so its sizing and drawdown
tracking match the replay's arithmetic.

- **Trend gauge:** a 48-candle (12-hour) exponential moving average of the
  asset's BTC-quoted closes, after a 24-candle warmup.
- **Entry:** buy 25% of total holdings when the close is more than 1% above
  the EMA **and** the EMA is higher than it was 24 candles ago. The buffer
  plus the rising-EMA test mean the bot enters established uptrends, not
  one-candle spikes.
- **Exit:** sell the whole position when the close falls more than 1% below
  the EMA, or more than 4% below the highest close since entry (trailing
  stop), whichever comes first.
- **Drawdown guard:** if the bot's own equity falls more than 3% below its
  peak, it flattens the position and pauses all new entries for 96 steps
  (24 hours). This caps the score's drawdown multiplier in a regime change.
- **Cooldown:** after any exit, that asset waits 16 steps (4 hours) before
  it can be bought again, which stops sideways chop from bleeding fees.
- **Guaranteed trade:** if no order has filled after 600 lines, the bot buys
  20% on the next line and sells it on that asset's following line, retrying
  every 100 lines until a trade fills — so the entry is always prize-eligible
  even in a window where no trend ever qualifies.

Everything is deterministic: no randomness, no clock, no network, standard
library only. Prices are Python integers; only the EMA and ratio tests use
floats, always in the same order, so two runs answer identically.

## How it was chosen

Built against an exact integer replica of the house replay (the kit's
`ledger.ts` arithmetic re-implemented and cross-checked), on the practice
window (288 steps, 2026-12-01 to 2026-12-04), where ETH/SOL/RAY rose
+9.5% / +7.1% / +9.9% against BTC.

- The kit's candle-momentum baseline scores **0.621** on the practice window
  (440 trades — fee bleed and whipsaw). Fast EMA-cross trend bots scored
  0.87–0.91; mean-reversion dip-buying scored ~0.999 with tiny drawdown but
  almost no return. Buy-and-hold (the window's ceiling) scored 1.054–1.069.
- The chosen design scores **1.0248** on the practice window (verified with
  the kit's own grader) with a worst drawdown of 1.50% and 7 trades — most
  of buy-and-hold's gain with a fraction of its exposure, because it sits in
  BTC whenever no asset is in a confirmed uptrend.
- Parameters were picked from a plateau, not a peak: EMA lengths 32–96,
  buffers 0.5–2%, sizes 20–30% and trailing stops 3–5% all score within
  ~0.01 of each other. Walk-forward folds (three 96-step folds and two
  144-step halves) and synthetic regimes (correlated geometric Brownian
  motion and AR(1)-momentum paths at matched volatility, drifts from
  −5%/day to +5%/day, 60 seeds each) were used to check the design does not
  fall apart outside the practice window: in flat and falling synthetic
  regimes the median score stays ≈0.95–0.97 (versus ≈0.90 for the same
  strategy without the drawdown guard, cooldown and rising-EMA filter),
  while trending regimes keep most of the upside.

## Known limits

- The bot only ever goes long or holds BTC; it cannot short, so in a
  window where all three assets fall steadily against BTC the best it can
  do is stay in BTC and score ≈0.998 (the forced minimal trade).
- A sharp V-reversal can exit late: the trailing stop and EMA exit react to
  closes, and fills happen at the next open, so one extra 15-minute move is
  always paid.
- Positions still open at the end are sold by the replay at the latest
  close with the usual fee; the bot does not need (and cannot use) a
  last-step exit.
