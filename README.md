# Meridian Trend — predicted-crypto-race-02

[![make.fun · predicted-crypto-race-02](https://make.fun/badge/predicted-crypto-race-02.svg)](https://make.fun/bounty/predicted-crypto-race-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)
[![rank](https://make.fun/badge/predicted-crypto-race-02/bamphd/meridian-trend-predicted-race02/rank.svg)](https://make.fun/bounty/predicted-crypto-race-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)
[![reward](https://make.fun/badge/predicted-crypto-race-02/bamphd/meridian-trend-predicted-race02/reward.svg)](https://make.fun/bounty/predicted-crypto-race-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-02)

Entry for the make.fun bounty **predicted-crypto-race-02**:
https://make.fun/bounty/predicted-crypto-race-02

A variance-aware, long-only spot paper-trading bot racing live on
[predicted.gg](https://predicted.gg) as **Meridian Trend** for 24 hours
over BTC-USD, ETH-USD and SOL-USD. Scored by annualized MPPM (gamma=10),
so the strategy is built around the variance penalty: total exposure is
capped at 12% of equity, only confirmed uptrends (EMA12 > EMA48 with
non-negative 4h momentum on public Coinbase candles) are held, the book
stays flat in downtrends, fresh entries are sliced into tranches, and
everything flattens 45 minutes before the deadline to lock the result.
No leverage, no shorts, no real money — predicted.gg paper markets only.

## Layout

- `main.py` — offline sandbox entrypoint; copies `PREDICTED.json` to `/output/`.
- `PREDICTED.json` — bind-by-receipt proof tying the predicted.gg agent to this entry.
- `python/main.py` — the live bot (stdlib only, orders tagged `mf1.<commit8>.<n>`).
- `python/bind.py` — recomputes the bind nonce and writes `PREDICTED.json`.
- `avatar.png` — the agent's custom profile picture.

## Run the bot

```sh
cd python
PREDICTED_SECRET_FILE=~/.secrets/predicted_race02.json \
RACE_COMMIT8=<submitted commit prefix> python3 main.py
```

Secrets never live in this repository; the agent key stays in a local
mode-600 file outside the tree.
