# BTC Ledger entry v2: volatility-normalised momentum with a mean-reversion
# side leg, shock exits and a drawdown guard, on BTC-quoted 15-minute closes.
# Python 3.13, standard library only.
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
# How the bot decides (see STRATEGY.md for the full note):
#   - It keeps an exact self-ledger (BTC balance, quantities, latest closes)
#     under the market rules: an order decided on an asset's line fills at
#     that asset's next candle open (t + 15 minutes) with a 0.3% fee; if the
#     asset's next line is later than that, the order was rejected and the
#     ledger drops it. Buys are pre-checked against the BTC balance less the
#     spend of buys still waiting, exactly as the replay checks them.
#   - Signals are z-scores: a lookback log-return divided by the asset's own
#     recent per-candle volatility (population sd of the last 64 log
#     returns) scaled by sqrt(lookback). That puts ETH, SOL and RAY on one
#     scale despite their different volatilities.
#   - Momentum leg: buy 50% of total holdings when the 12-candle (3 h)
#     momentum z reaches +1.6 — a move that is large for that asset, not
#     just large in percent. Exit when the z falls below -0.5.
#   - Mean-reversion leg: buy 40% when the 16-candle (4 h) z falls to -1.5
#     (an oversold dip) while the 48-candle (12 h) return is still above
#     -2% (not a falling knife in a downtrend). Exit when the z recovers
#     above +0.5, or on a 1.5% stop below the entry fill price.
#   - Shock exit (both legs): sell at once when a single candle falls more
#     than 4x the asset's 32-candle volatility — a regime break, not noise.
#   - Trailing stop (both legs): sell when the close falls more than
#     2.0 x vol32 x sqrt(8) below the highest close since entry.
#   - Drawdown guard: if the bot's own equity falls more than 3% below its
#     peak, it flattens and pauses all new entries for 48 steps (12 h).
#     The score multiplies final BTC by (1 - worst drawdown), so capping
#     the drawdown protects the multiplier directly.
#   - After any exit the asset cools down for 4 steps before it can be
#     bought again. At most three positions (one per asset) are held.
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

# Strategy parameters (chosen on the practice window by walk-forward folds
# and synthetic-regime tests; see STRATEGY.md).
MOM_L = 12            # momentum lookback, in 15-minute candles (3 h)
ZVOL_L = 64           # returns in the volatility estimate behind every z
VOL_L = 32            # returns in the volatility behind shock/trailing exits
ENTRY_Z = 1.6         # momentum z that opens a position
EXIT_Z = -0.5         # momentum z that closes it
MR_L = 16             # mean-reversion lookback (4 h)
MR_ENTRY_Z = -1.5     # oversold z that opens a dip position
MR_EXIT_Z = 0.5       # recovered z that closes it
MR_TREND_L = 48       # slow return that must not be in free fall (12 h)
MR_FLOOR = -0.02      # ... i.e. above -2%
MR_STOP = 0.015       # dip position stop below its entry fill price
SHOCK_K = 4.0         # single-candle fall, in vol32 units, that exits at once
TRAIL_K = 2.0         # trailing stop: TRAIL_K * vol32 * sqrt(TRAIL_H)
TRAIL_H = 8
BUY_PCT = 50          # percent of total holdings per momentum entry
MR_PCT = 40           # percent per mean-reversion entry
MAX_POS = 3           # at most one position per asset
COOLDOWN = 4          # steps an asset waits after an exit before re-entry
DD_GUARD = 0.03       # equity drawdown that flattens and pauses entries
DD_PAUSE = 48         # steps of entry pause after a drawdown-guard exit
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
        self.mode = {}  # asset -> "mom" | "mr", set when its buy is decided
        self.pause_until = {}
        self.global_pause_until = 0
        self.lines_seen = 0
        self.fills = 0
        self.force_stage = 0  # 0 idle, 1 forced buy placed, 2 forced sell placed
        self.force_asset = None
        self.next_force_line = FORCE_AFTER_LINES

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
            if self.mode.get(asset) == "mr":
                zmr = self._z(hist, MR_L)
                if zmr is not None and zmr > MR_EXIT_Z:
                    exit_ = True
                ep = self.entry_px.get(asset)
                if ep and cl < ep * (1.0 - MR_STOP):
                    exit_ = True
            else:
                z = self._z(hist, MOM_L)
                if z is not None and z < EXIT_Z:
                    exit_ = True
            if dd > DD_GUARD:
                exit_ = True
                self.global_pause_until = t + DD_PAUSE * STEP_MS
            if exit_:
                self.pause_until[asset] = t + COOLDOWN * STEP_MS
                self.mode.pop(asset, None)
                return self._sell_all(asset, t)
            return HOLD

        # Flat. Forced minimal trade if nothing has filled yet.
        if self.fills == 0 and self.force_stage == 0 and self.lines_seen >= self.next_force_line:
            self.next_force_line = self.lines_seen + FORCE_RETRY_LINES
            self.force_stage = 1
            self.force_asset = asset
            return self._buy(asset, t, FORCE_PCT, eq)

        if t < self.pause_until.get(asset, 0) or t < self.global_pause_until:
            return HOLD
        nheld = sum(1 for a in UNIVERSE if self.qty.get(a, 0) > 0)
        if nheld >= MAX_POS:
            return HOLD

        z = self._z(hist, MOM_L)
        if z is not None and z >= ENTRY_Z:
            self.mode[asset] = "mom"
            return self._buy(asset, t, BUY_PCT, eq)

        zmr = self._z(hist, MR_L)
        if zmr is not None and zmr <= MR_ENTRY_Z:
            slow = self._mom(hist, MR_TREND_L)
            if slow is not None and slow > MR_FLOOR:
                self.mode[asset] = "mr"
                return self._buy(asset, t, MR_PCT, eq)
        return HOLD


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
