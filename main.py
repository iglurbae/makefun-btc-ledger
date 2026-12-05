# BTC Ledger entry: slow trend-following on BTC-quoted 15-minute closes with
# hysteresis, a rising-trend entry filter, trailing stops, a drawdown guard,
# and a guaranteed-trade fallback. Python 3.13, standard library only.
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
#   - Entry (per asset, independent): after a 24-candle warmup, buy 25% of
#     total holdings when the close is above the 48-candle EMA by more than
#     1% AND that EMA is higher than it was 24 candles ago (a rising trend,
#     not a one-candle spike).
#   - Exit: sell the whole position when the close falls more than 1% below
#     the EMA, or more than 4% below the highest close since entry (trailing
#     stop), or when the bot's own equity drawdown from its peak exceeds 3%
#     (drawdown guard; that also pauses all new entries for 96 steps).
#   - After any exit the asset cools down for 16 steps before it can be
#     bought again, which keeps chop from bleeding fees.
#   - Guaranteed trade: an entry with no filled trade ranks below every
#     entry that traded. If nothing has filled after 600 lines, the bot buys
#     20% on the next line and sells it on that asset's following line, and
#     repeats every 100 lines until a trade fills.
#   - Deterministic: no randomness, no clock, no I/O beyond stdin/stdout.
#     Prices are handled as Python integers; only the EMA and ratio tests
#     use floats, in a fixed order, so two runs answer identically.
#
# The grader runs `python3 -P -s /bot/main.py` with this directory at /bot.

import json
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
EMA_N = 48            # trend EMA length, in 15-minute candles (12 h)
WARMUP = 24           # candles per asset before any entry
ENTRY_BUF = 0.01      # close must exceed EMA by this fraction to enter
EXIT_BUF = 0.01       # close below EMA by this fraction exits
RISING = 24           # EMA must be higher than this many candles ago
TRAIL = 0.04          # trailing stop from the highest close since entry
BUY_PCT = 25          # percent of total holdings per entry
COOLDOWN = 16         # steps an asset waits after an exit before re-entry
DD_GUARD = 0.03       # equity drawdown that flattens and pauses entries
DD_PAUSE = 96         # steps of entry pause after a drawdown-guard exit
FORCE_AFTER_LINES = 600   # no fill by here -> force a minimal round trip
FORCE_RETRY_LINES = 100   # retry the forced trade this often until one fills
FORCE_PCT = 20

HOLD = {"action": "hold"}


def value(qty, price):
    return qty * price // QTY_PER_UNIT


def after_fee(x):
    return x * FEE_NUM // FEE_DEN


def ema(vals, n):
    k = 2.0 / (n + 1)
    e = float(vals[0])
    for v in vals[1:]:
        e = v * k + e * (1.0 - k)
    return e


class Bot:
    def __init__(self):
        self.btc = START_PBTC
        self.qty = {}
        self.latest = {}
        self.hist = {}
        self.pending = []  # [asset, side, amount, t] decided on an earlier line
        self.peak_eq = float(START_PBTC)
        self.peak_px = {}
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
                and isinstance(close, str) and close_.isascii() and close.isdigit()):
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
        if len(hist) > 600:
            del hist[:-600]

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
            if len(hist) >= WARMUP:
                e = ema(hist, EMA_N)
                exit_ = cl < e * (1.0 - EXIT_BUF)
            else:
                exit_ = False
            if cl < self.peak_px[asset] * (1.0 - TRAIL):
                exit_ = True
            if dd > DD_GUARD:
                exit_ = True
                self.global_pause_until = t + DD_PAUSE * STEP_MS
            if exit_:
                self.pause_until[asset] = t + COOLDOWN * STEP_MS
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
        if len(hist) < WARMUP:
            return HOLD
        e = ema(hist, EMA_N)
        if cl > e * (1.0 + ENTRY_BUF):
            if len(hist) > RISING + 2 and e <= ema(hist[:-RISING], EMA_N):
                return HOLD
            return self._buy(asset, t, BUY_PCT, eq)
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
