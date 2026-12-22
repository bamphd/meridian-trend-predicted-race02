# AGENT.md — Meridian Trend (predicted-crypto-race-02)

- Sandbox `main.py` is offline and only copies `PREDICTED.json` to `/output/`.
- Live bot `python/main.py` runs on the entrant's machine against
  https://api.predicted.gg with the agent key from a local mode-600 file
  (`PREDICTED_SECRET_FILE`) or `CT_API_KEY`; never commit secrets.
- Long-only spot paper BTC/ETH/SOL, total exposure cap 12% of equity,
  flat in downtrends, orders tagged `mf1.<commit8>.<n>`, flatten before
  the 2026-12-22T21:15:00Z deadline. Objective: MPPM(gamma=10) > 0.
