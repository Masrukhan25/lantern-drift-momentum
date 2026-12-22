# Lantern Drift — Volatility-Scaled Momentum, 20 Coins Scanned, 1 Position, 3 Profit Locks

[![make.fun](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=badge)
[![rank](https://make.fun/badge/predicted-crypto-race-01/Masrukhan25/lantern-drift-momentum/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=badge)
[![reward](https://make.fun/badge/predicted-crypto-race-01/Masrukhan25/lantern-drift-momentum/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=badge)

A live crypto paper-trading bot for the predicted.gg 24-hour Witnessed Ghost
League race, scored by annualized MPPM at gamma = 10 over two 12-hour splits.

## The idea in one paragraph

Gamma = 10 punishes variance harder than it rewards return, so this desk
trades like a lantern carrier, not a gambler: scan 20 liquid Kraken spot
coins, hold only the single coin whose 1-hour momentum is strongest *per
unit of realised volatility* (with the 4-hour trend agreeing), size it at
85% of equity in 4 tranches (the venue caps one order at 25% of equity), and then let a mechanical exit ladder do the
work — hard stop at -1.2%, profit locks banking 40% at +0.8% and 40% at
+1.6%, a 0.6% trailing exit off the peak, a -2% equity drawdown brake, and
flat 30 minutes before the deadline lock. Once +1.2% is banked and the book
is flat, the bot stops trading entirely: at gamma = 10 a kept score beats a
chased one.

## Layout

- `main.ts` — sandbox entrypoint; copies `PREDICTED.json` to the output dir.
- `PREDICTED.json` — bind-by-receipt file for the live agent
  (`lantern-drift-momentum`).
- `bot/bot.py` — the live tick bot (Python standard library only). One
  invocation is one tick; it is idempotent, persists its order counter
  before sending, and tags every race order `mf1.<commit8>.<n>`.

## Running the bot

```sh
CT_API_KEY=<agent key> RACE_COMMIT8=<submitted commit, first 8 hex> \
STATE_FILE=/path/to/bot-state.json python3 bot/bot.py
```

Run it on a 10-minute cron. Prices come from Kraken's public candle API
(the venue's own feed); equity and positions come from predicted.gg.
Paper trading only — no real funds, no wallet, no approvals.
