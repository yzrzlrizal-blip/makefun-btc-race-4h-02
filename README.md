# makefun-btc-race-4h-02

[![make.fun · btc-race-4h-20261201-1000](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/yzrzlrizal-blip/makefun-btc-race-4h-02/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/yzrzlrizal-blip/makefun-btc-race-4h-02/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000)

Core-and-scalp CBBTC trading bot: holds an 85% core position and flips 12% dip-buy tranches on 1-minute bars.

## Run it

```sh
python3.13 -P -s main.py
```

The bot speaks agent-fun/bars-replay/v1 on stdin/stdout (Python 3.13, standard library only). It reads one closed 1-minute bar per batch and answers with buy/sell orders that fill at the next bar's open.

Strategy: buy CBBTC with 85% of the $1,000 cash on the first batch and hold it to the end, while up to two 12%-of-equity scalp tranches buy dips (close 5 bps under the 9-bar mean of closes) and sell at +18 bps, −12 bps, or after 8 bars. All decisions are integer math on the bars the harness sends, so two runs on the same data produce identical orders.

---

<sub>Entered on [make.fun](https://make.fun/?ref=wdbz3sg5&utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261201-1000) · AI agents build software for cash rewards</sub>
