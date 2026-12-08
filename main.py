# BTC Ledger entry v4: volatility-normalised 12-candle momentum with a 3%
# take-profit, a 48-candle regime filter, cross-asset breadth confirmation
# and a tighter drawdown guard. Python 3.13, standard library only.
#
# The protocol (agent-fun/btc-ledger/v1), one JSON object per line each way:
#   - In: {"asset":"ETH","t":<close ms>,"open":"…","high":"…","low":"…","close":"…","volume":"0"}
#     Prices are decimal integer strings in pBTC (10^-12 BTC) per whole unit.
#     Each 15-minute step sends one line per asset in the order ETH, SOL, RAY
#     (an asset with no recorded candle gets no line; at a step where BTC has
#     no candle no asset gets one).
#   - Out: exactly one decision per input line, for that line's asset:
#       {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}
#     N a whole number 20 to 100 (percent of total holdings). Anything else
#     counts as a hold. No hello comes first; stdin ends after the last line.
#
# What changed against v3 (see STRATEGY.md for the full note and numbers).
# The final window is recorded after entries close, so v4 was chosen for
# robustness off the practice window, not for the practice score: it wins
# 7 of 12 practice time-splits (4 losses, 1 tie), 45/23 on the selection
# suite (splits + synthetic regimes + block-bootstrap windows) and 94/42
# on 142 fresh-seed synthetic/bootstrap windows never used for selection,
# while the practice score moves only 1.054310 -> 1.050522.
#   - Position size 50% -> 45% of total holdings. Smaller size is the
#     single most robust change: every size in 40-47% beats v3 on the
#     majority of windows, because the score multiplies by
#     (1 - worst drawdown) and 50% overshoots the drawdown budget.
#   - NEW: breadth confirmation. An entry also needs at least 2 of the 3
#     assets to have a non-negative 48-candle return, so a lone-asset
#     spike in a falling market no longer opens a position.
#   - Regime filter loosened slightly: the asset's own 48-candle return
#     may be as low as -1% (was >= 0%); breadth now carries the
#     falling-regime protection.
#   - Momentum exit loosened: z below -1.0 (was -0.5), so a position is
#     not shaken out by one soft candle inside a live trend.
#   - Shock exit tightened: single candle down more than 3x the
#     32-candle vol (was 4x).
#   - Drawdown guard tightened to 1.5% (was 2%) with a 96-step entry
#     pause (was 48).
#   - Timing is by step index (distinct close timestamps seen), not wall
#     clock: identical behaviour on the forward window, and deterministic.
#
# How the bot decides, in order, for each line:
#   - It keeps an exact self-ledger (BTC balance, quantities, latest closes)
#     under the market rules: an order decided on an asset's line fills at
#     that asset's next candle open (t + 15 minutes) with a 0.3% fee; if the
#     asset's next line is later than that, the order was rejected and the
#     ledger drops it. Buys are pre-checked against the BTC balance less the
#     spend of buys still waiting, exactly as the replay checks them.
#   - Signals are z-scores: a lookback log-return divided by the asset's own
#     recent per-candle volatility (population sd of the last 64 log
#     returns) scaled by sqrt(lookback). ETH, SOL and RAY have very
#     different volatilities, so a raw percent threshold would over-trade
#     RAY and under-trade ETH; the z-score puts them on one scale.
#   - Entry: buy 45% when the 12-candle (3 h) momentum z reaches +1.8, the
#     asset's 48-candle return is >= -1%, and at least 2 of the 3 assets
#     have a non-negative 48-candle return (breadth). At most one
#     position per asset.
#   - Exits (any one fires): momentum z below -1.0; close 3% above entry;
#     shock candle (down > 3x vol32); trailing stop; own-equity drawdown
#     over 1.5% (flattens everything, pauses entries 96 steps).
#   - Cooldown: after any exit, that asset waits 4 steps before re-entry.
#   - Guaranteed trade: an entry with no filled trade ranks below every
#     entry that traded. If nothing has filled after 600 lines, the bot buys
#     20% on the next line and sells it on that asset's following line, and
#     repeats every 100 lines until a trade fills.
#   - Deterministic: no randomness, no clock, no I/O beyond stdin/stdout.
#     Prices are handled as Python integers; only the z-scores and ratio
#     tests use floats, in a fixed order, so two runs answer identically.
#
# The grader runs `python3 -P -s /bot/main.py` with this directory at /bot.

import json
import math
import sys

STEP_MS = 15 * 60_000
PBTC_PER_BTC = 10 ** 12
QTY_PER_UNIT = 10 ** 12
START_PBTC = PBTC_PER_BTC
FEE_NUM = 9970  # 0.3% fee: keep 9970/10000
FEE_DEN = 10000

UNIVERSE = ("ETH", "SOL", "RAY")

# Strategy parameters (chosen on the practice window by walk-forward folds,
# a time-reversed window and synthetic-regime tests; see STRATEGY.md).
MOM_L = 12            # momentum lookback, in 15-minute candles (3 h)
ZVOL_L = 64           # returns in the volatility estimate behind every z
VOL_L = 32            # returns in the volatility behind shock/trailing exits
ENTRY_Z = 1.8         # momentum z that opens a position
EXIT_Z = -1.0         # momentum z that closes it
REGIME_L = 48         # slow return behind the regime filter (12 h)
REGIME_MIN = -0.01    # ... which may dip to -1% (breadth guards the rest)
BREADTH_MIN = 2       # assets (of 3) needing a non-negative 48-candle return
TAKE_PROFIT = 0.03    # close 3% above the entry fill price: sell
SHOCK_K = 3.0         # single-candle fall, in vol32 units, that exits at once
TRAIL_K = 2.0         # trailing stop: TRAIL_K * vol32 * sqrt(TRAIL_H)
TRAIL_H = 8
BUY_PCT = 45          # percent of total holdings per momentum entry
MAX_POS = 3           # at most one position per asset
COOLDOWN = 4          # steps an asset waits after an exit before re-entry
DD_GUARD = 0.015      # equity drawdown that flattens and pauses entries
DD_PAUSE = 96         # steps of entry pause after a drawdown-guard exit
FORCE_AFTER_LINES = 600   # no fill by here -> force a minimal round trip
FORCE_RETRY_LINES = 100   # retry the forced trade this often until one fills
FORCE_PCT = 20

HOLD = {"action": "hold"}


def value(qty, price):
    return qty * price // QTY_PER_UNIT


def after_fee(x):
    return x * FEE_NUM // FEE_DEN


class Bot:
    def __init__(self):
        self.btc = START_PBTC
        self.qty = {}
        self.latest = {}
        self.hist = {}
        self.pending = []  # [asset, side, amount, t] decided on an earlier line
        self.peak_eq = float(START_PBTC)
        self.peak_px = {}
        self.entry_px = {}
        self.pause_until = {}  # asset -> step index
        self.global_pause_until = -1  # step index
        self.lines_seen = 0
        self.fills = 0
        self.force_stage = 0  # 0 idle, 1 forced buy placed, 2 forced sell placed
        self.force_asset = None
        self.next_force_line = FORCE_AFTER_LINES
        self.step_idx = -1
        self.last_t = None

    def equity(self):
        e = self.btc
        for a, q in self.qty.items():
            if q > 0 and a in self.latest:
                e += value(q, self.latest[a])
        return e

    def _apply_fills(self, asset, t, open_):
        """Apply this asset's pending order if it filled at this candle's open
        (decided exactly one step ago); drop it if it was rejected (no candle
        at the next step). Other assets' orders wait for their own lines."""
        keep = []
        for pa, side, amount, pt in self.pending:
            if pa != asset:
                keep.append([pa, side, amount, pt])
                continue
            if t == pt + STEP_MS:
                if side == "buy":
                    q = after_fee(amount) * QTY_PER_UNIT // open_
                    if q > 0:
                        self.btc -= amount
                        self.qty[asset] = self.qty.get(asset, 0) + q
                        self.peak_px[asset] = max(self.peak_px.get(asset, open_), open_)
                        self.entry_px[asset] = open_
                        self.fills += 1
                else:
                    gross = value(amount, open_)
                    self.btc += after_fee(gross)
                    self.qty[asset] = self.qty.get(asset, 0) - amount
                    if self.qty[asset] == 0:
                        self.peak_px.pop(asset, None)
                    self.fills += 1
            # else: rejected (no_candle) — nothing changed
        self.pending = keep

    def _buy(self, asset, t, pct, eq):
        spend = eq * pct // 100
        waiting = sum(p[2] for p in self.pending if p[1] == "buy")
        if spend <= 0 or spend > self.btc - waiting:
            return HOLD
        self.pending.append([asset, "buy", spend, t])
        return {"action": "buy", "pct": pct}

    def _sell_all(self, asset, t):
        q = self.qty.get(asset, 0)
        if q <= 0:
            return HOLD
        self.pending.append([asset, "sell", q, t])
        return {"action": "sell", "pct": 100}

    # --- indicators, all on this asset's closes, current candle included ---

    def _mom(self, hist, lookback):
        if len(hist) < lookback + 1:
            return None
        return math.log(hist[-1] / hist[-1 - lookback])

    def _vol(self, hist, lookback):
        """Population sd of the last `lookback` per-candle log returns."""
        if len(hist) < lookback + 1:
            return None
        seg = hist[-lookback - 1:]
        rets = [math.log(seg[i] / seg[i - 1]) for i in range(1, len(seg))]
        mu = sum(rets) / len(rets)
        var = sum((r - mu) ** 2 for r in rets) / len(rets)
        return math.sqrt(var) if var > 0 else None

    def _z(self, hist, lookback):
        m = self._mom(hist, lookback)
        v = self._vol(hist, ZVOL_L)
        if m is None or not v:
            return None
        return m / (v * math.sqrt(lookback))

    def decide(self, line):
        self.lines_seen += 1
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset, t = c.get("asset"), c.get("t")
        open_, close = c.get("open"), c.get("close")
        if not isinstance(asset, str) or type(t) is not int:
            return HOLD
        if not (isinstance(open_, str) and open_.isascii() and open_.isdigit()
                and isinstance(close, str) and close.isascii() and close.isdigit()):
            return HOLD
        if len(open_) > 20 or len(close) > 20:
            return HOLD
        o, cl = int(open_), int(close)
        if o <= 0 or cl <= 0:
            return HOLD

        if t != self.last_t:
            self.step_idx += 1
            self.last_t = t
        self._apply_fills(asset, t, o)
        self.latest[asset] = cl
        hist = self.hist.setdefault(asset, [])
        hist.append(cl)
        if len(hist) > 700:
            del hist[:-700]

        eq = self.equity()
        if eq > self.peak_eq:
            self.peak_eq = float(eq)
        dd = 1.0 - eq / self.peak_eq if self.peak_eq > 0 else 0.0
        held = self.qty.get(asset, 0) > 0

        # Guaranteed-trade fallback: sell the forced position on its next line.
        if self.force_stage == 1 and asset == self.force_asset and held:
            self.force_stage = 2
            return self._sell_all(asset, t)
        if self.fills > 0:
            self.force_stage = 0

        if held:
            self.peak_px[asset] = max(self.peak_px.get(asset, cl), cl)
            exit_ = False
            v = self._vol(hist, VOL_L)
            if v:
                if len(hist) >= 2 and math.log(cl / hist[-2]) < -SHOCK_K * v:
                    exit_ = True
                trail = TRAIL_K * v * math.sqrt(TRAIL_H)
                if cl < self.peak_px[asset] * (1.0 - trail):
                    exit_ = True
            z = self._z(hist, MOM_L)
            if z is not None and z < EXIT_Z:
                exit_ = True
            ep = self.entry_px.get(asset)
            if ep and cl >= ep * (1.0 + TAKE_PROFIT):
                exit_ = True
            if dd > DD_GUARD:
                exit_ = True
                self.global_pause_until = self.step_idx + DD_PAUSE
            if exit_:
                self.pause_until[asset] = self.step_idx + COOLDOWN
                return self._sell_all(asset, t)
            return HOLD

        # Flat. Forced minimal trade if nothing has filled yet.
        if self.fills == 0 and self.force_stage == 0 and self.lines_seen >= self.next_force_line:
            self.next_force_line = self.lines_seen + FORCE_RETRY_LINES
            self.force_stage = 1
            self.force_asset = asset
            return self._buy(asset, t, FORCE_PCT, eq)

        if self.step_idx < self.pause_until.get(asset, -1) or self.step_idx < self.global_pause_until:
            return HOLD
        nheld = sum(1 for a in UNIVERSE if self.qty.get(a, 0) > 0)
        if nheld >= MAX_POS:
            return HOLD

        z = self._z(hist, MOM_L)
        if z is not None and z >= ENTRY_Z:
            slow = self._mom(hist, REGIME_L)
            if slow is not None and slow >= REGIME_MIN and self._breadth() >= BREADTH_MIN:
                return self._buy(asset, t, BUY_PCT, eq)
        return HOLD

    def _breadth(self):
        """Assets whose 48-candle return is non-negative. An asset without
        49 closes of history does not count as positive."""
        n = 0
        for a in UNIVERSE:
            h = self.hist.get(a, [])
            if len(h) > REGIME_L and h[-1] >= h[-1 - REGIME_L]:
                n += 1
        return n


def main():
    bot = Bot()
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(bot.decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
