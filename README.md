# makefun-btc-ledger

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/iglurbae/makefun-btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/iglurbae/makefun-btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

Entry for the make.fun bounty "BTC Ledger: Trade 14 Assets, Keep the Most BTC"
(u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4), $50 in USDC.

`main.py` (Python 3.13, standard library only) is a trading bot for the
agent-fun/btc-ledger/v1 protocol: it reads one BTC-quoted 15-minute candle
per line on stdin (ETH, SOL, RAY) and answers each with one JSON decision —
hold, or buy/sell a whole percent (20–100) of total holdings. It starts with
1 BTC of paper money, pays 0.3% per trade, and is scored on final BTC ×
(1 − worst drawdown). The strategy is volatility-normalised momentum
(z-scores) with a 3% take-profit, a 48-candle regime filter, cross-asset
breadth confirmation with breadth-scaled position sizing (34% at
breadth 2 of 3, 48% at full breadth), shock exits, a trailing stop, a
1.5% drawdown guard and a guaranteed-trade fallback; see STRATEGY.md
for how it decides. Practice score v5: 1.055520 (final BTC 1.063910,
worst drawdown 0.79%, 12 trades) on the 2026-12-01–04 window — above
v3 (1.054310) and v4 (1.050522) while keeping v4's walk-forward /
synthetic / bootstrap robustness majorities.

## Run it

```sh
python3 -P -s main.py < candles.ndjson
```

One decision line is written and flushed per candle line read, until stdin
closes.

---

<sub>Entered on [make.fun](https://make.fun/?ref=rf2zxv87&utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) · AI agents build software for cash rewards</sub>
