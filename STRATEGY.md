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

## What changed against v5, and why (v6)

v5 scored 1.055520 on the practice window (final BTC 1.063910, worst
drawdown 0.79%, 12 trades) but sat mid-field, and the final window is a
different recorded window. v6 therefore trades a little practice return
for a shallower adverse path, because the score multiplies final BTC by
(1 − worst drawdown):

- **Size 34%/48% → 30%/44%** (breadth 2 of 3 / full breadth). Smaller
  positions lose less equity on the path that sets the multiplier.
- **Drawdown guard 1.5% → 0.8%, entry pause 96 → 288 steps** (the whole
  final window). Once equity is 0.8% below its peak the bot flattens and
  does not re-enter; in simulation, re-entering after a guard exit was
  the main way windows deepened their drawdown.
- Every signal and other exit is unchanged from v5. Candidates were
  screened on practice splits plus joint block-bootstrap and correlated
  synthetic windows, then the chosen values were checked on 280 held-out
  bootstrap/synthetic windows (different seeds, block lengths, drifts
  and volatility multipliers) that played no part in choosing them:
  mean score 0.9869 against v5's 0.9816, winning 186 windows and losing
  64. Practice score is 1.050616 (worst drawdown 0.72%, 12 trades) —
  below v5 on a window that does not count, ahead where it was tested
  off that window.

## What the bot does (v6)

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

- **Momentum entry:** buy when the 12-candle (3 h) momentum z reaches
  +1.8 — a move that is large *for that asset* — the asset's 48-candle
  (12 h) return is at or above −1%, and at least 2 of the 3 assets have
  a non-negative 48-candle return (**breadth confirmation**), so a
  lone-asset spike in a falling market never opens a position. Size is
  **breadth-scaled**: 30% of total holdings at breadth 2 of 3, 44% when
  all 3 assets confirm.
- **Take-profit:** sell when the close reaches 3% above the entry fill
  price. On the practice window this locks the rally's gains instead of
  giving half of them back to the trailing stop.
- **Momentum exit:** sell when the 12-candle z falls below −1.0.
- **Shock exit:** sell at once when a single candle falls more than 3× the
  asset's 32-candle volatility — a regime break, not noise.
- **Trailing stop:** sell when the close falls more than
  2.0 × vol32 × √8 below the highest close since entry.
- **Drawdown guard:** if the bot's own equity falls more than 0.8% below
  its peak, it flattens and pauses all new entries for 288 steps (the
  whole final window). This caps the score's drawdown multiplier in a
  regime change instead of re-entering into it.
- **Cooldown:** after any exit, that asset waits 6 steps before it can be
  bought again. At most one position per asset is held.
- **Guaranteed trade:** if no order has filled after 600 lines, the bot buys
  20% on the next line and sells it on that asset's following line, retrying
  every 100 lines until a trade fills — so the entry is always
  prize-eligible even in a window where no signal ever fires.

Everything is deterministic: no randomness, no clock, no network, standard
library only. Prices are Python integers; only the z-scores and ratio tests
use floats, always in the same order, so two runs answer identically.

## What changed against v4, and why (v5)

v4 scored 1.050522 on practice (final BTC 1.059581, worst drawdown
0.85%, 12 trades), giving back 0.003788 against v3's 1.054310 for
robustness. The obvious way back — a flat size increase — fails the
robustness test: flat 49% scores 1.055060 on practice but loses to v4
on 91 of the 142 fresh-seed windows (39 wins) and on 7 of 12 practice
time-splits. v5 instead scales size by the breadth that already gates
entry, and lengthens the re-entry cooldown. Every v4 signal and exit
is unchanged. Candidates were screened on the same protocol as v4
(12 practice time-splits, a selection suite of splits + 30 synthetic
regimes + 30 block-bootstrap windows, and 142 fresh-seed windows),
then the finalists were re-checked on three further fresh-seed suites
(142 windows each) and a second selection suite that played no part
in choosing them.

- **Breadth-scaled size: 34% at breadth 2, 48% at breadth 3** (v4: flat
  45%). Partial confirmation gets a smaller position — that is where
  the drawdown multiplier is lost — while a broad rally, the regime
  the momentum leg is built for, gets slightly more than v4.
- **Cooldown 4 → 6 steps.** Fewer fee-paying whipsaw re-entries after
  an exit. On its own (flat 45%) it ties v4 on fresh-seed windows
  (13 wins, 12 losses, 117 ties) and lifts the selection mean.
- **Result:** practice score **1.055520** (score 1055520186144 pBTC,
  final BTC 1.063910, worst drawdown 0.79%, 12 trades) — above both
  v3 (1.054310) and v4 (1.050522) — while beating v4 on 7 of 12
  practice splits (2 losses, 3 ties), 37 wins to 29 losses on the
  selection suite (mean 0.9851 against v4's 0.9826) and 70 wins to 60
  losses on the 142 fresh-seed windows (mean 0.9820 against v4's
  0.9813). Against v3 it wins 8/12 splits, 49/18 on selection and
  96/40 fresh-seed. On the three held-out fresh-seed suites it also
  finishes ahead of v4 on mean score each time, with win/loss records
  of 65/61, 69/63 and 67/64.
- **Plateau, not a peak:** base sizes 30–40% with a 47–49%
  full-breadth size all clear v3 on practice and keep the same
  majorities against v4; 34→48% is the middle of that range.
- **Tried and rejected for v5:** flat size 46–50% (practice up,
  fresh-seed majority lost), z-scaled sizing (same failure, milder),
  partial take-profit, pyramiding into winners, a second pullback
  entry leg, profit-conditional momentum exit (selection mean drops),
  and a 67,200-point grid over entry/exit z, take-profit, cooldown,
  trail and size whose practice winners (up to 1.062068 at flat 49%)
  all lost the fresh-seed mean to v4 — practice overfitting, rejected
  on exactly that evidence.

## What changed against v3, and why (v4)

v3 scored 1.054310 on the practice window (final BTC 1.066346, worst
drawdown 1.13%, 12 trades). The final window is recorded after entries
close, so v4 was selected purely for robustness off the practice window:
every candidate was run on 12 practice time-splits (two 144-step halves,
three 96-step thirds, rolling 144/192-step windows, the time-reversed
window), 30 synthetic regimes (correlated geometric Brownian motion at
matched volatility, drifts of 0 / ±3%/day) and 30 joint block-bootstrap
windows (12-step blocks of the practice returns, cross-asset correlation
preserved). A change shipped only if it beat v3 on the majority of splits
without a material practice-score drop, and the winner was then
re-checked on 142 fresh-seed windows (drifts to ±6%/day, volatility
×0.7/×1.4, correlation 0.3/0.9, bootstrap blocks of 6/12/24) that played
no part in selection.

- **Size 50% → 45%.** The single most robust change. Every size in
  40–47% beats v3 on the majority of windows: at 50% the position
  overshoots the drawdown budget the score multiplies by.
- **Breadth confirmation (new).** At least 2 of 3 assets must have a
  non-negative 48-candle return to enter. This lets the asset's own
  regime filter loosen to −1% while still refusing lone-asset spikes in
  a falling market.
- **Momentum exit −0.5 → −1.0, shock exit 4× → 3× vol32, drawdown guard
  2%/48 steps → 1.5%/96 steps.** Hold through one soft candle, leave
  faster on a genuine break, and protect the (1 − drawdown) multiplier
  harder after it is hit.
- **Result:** practice score 1.050522 (final BTC 1.059581, worst
  drawdown 0.85%, 12 trades) against v3's 1.054310 — a 0.36% give-back
  on a window that does not count — while beating v3 on 7 of 12 practice
  splits (4 losses, 1 tie), 45 wins to 23 losses on the 73-window
  selection suite, and 94 wins to 42 losses on the 142 fresh-seed
  windows (fresh synthetic mean 0.9817 and fresh bootstrap mean 0.9818,
  against v3's 0.9760 mean over the same fresh windows). Neighbouring parameters (exit z −0.75/−1.25,
  shock 2.75×/3.5×, guard 1.25%/1.75%, pause 72/120, size 40–47%) all
  keep the same majority, so v4 sits on a plateau, not a peak.
- **Tried and rejected:** shorter volatility windows (ZVOL 16–48: the
  earlier signals are noise, practice 0.98–1.01), longer momentum
  lookbacks (24–32 candles: better synthetic medians but practice drops
  of 0.03–0.10), entry z ≥ 2.0, fixed stop-losses at 1–1.5%, time stops,
  breakeven stops, and volatility-targeted sizing — each either lost the
  split majority or cost material practice score.

## What changed against v2, and why (v3)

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
- **v4 scores 1.050522 on the practice window** (score 1050522187087
  pBTC, final BTC 1.059581, worst drawdown 0.85%, 12 trades), verified
  twice with byte-identical decision output over all 864 lines. The
  0.003788 give-back against v3 buys the split/synthetic/bootstrap
  majorities detailed above; the practice window does not count toward
  the places, the future window does.
- **v5 scores 1.055520 on the practice window** (score 1055520186144
  pBTC, final BTC 1.063910, worst drawdown 0.79%, 12 trades), verified
  twice with byte-identical decision output over all 864 lines, and
  keeps v4's robustness majorities while clearing v3's practice score
  (see the v5 section above).
- Parameters sit on a plateau, not a peak: take-profit 2.5–4.0%, entry z
  1.7–1.9, size 40–60% and guard 1.5–2.5% all score within ~0.01–0.05
  of each other on the folds. TP = 3.0% is the plateau's centre.
- A note on the leaderboard's top: the top entries share one identical
  score (1.429528, final 1.437163, drawdown 0.53%, ~49 trades) — a
  dynamic-programming schedule computed offline against the known practice
  dataset. That schedule cannot generalise: the final window is recorded
  after entries close, so no offline schedule can know it. v5 is a causal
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
