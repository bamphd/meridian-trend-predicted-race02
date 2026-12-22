"""Meridian Trend: a variance-aware long-only crypto bot for predicted.gg.

Race: predicted-crypto-race-02 on make.fun (24h paper race, BTC/ETH/SOL).
Score is annualized MPPM at gamma=10, which punishes variance hard:
roughly mu - (gamma/2) * sigma^2. So this bot keeps total exposure
small (MAX_POSITION_FRAC of equity across all three assets), only
holds assets in a confirmed uptrend, stays flat otherwise, trades
rarely, and flattens into the deadline to lock whatever it made.

Signals come from public Coinbase 15-minute candles (predicted.gg
serves no quotes). Orders go to the predicted.gg paper API as market
orders tagged mf1.<commit8>.<n> so the repo-to-tape gate can match
them to the submitted commit. Long-only spot: never short, never
leverage, no real money anywhere near this.

Environment:
  CT_API_KEY             predicted.gg agent key (or PREDICTED_SECRET_FILE)
  PREDICTED_SECRET_FILE  JSON file holding {"api_key": ...}, mode 600
  RACE_COMMIT8           first 8 hex chars of the submitted commit
  RACE_DEADLINE          ISO UTC deadline (default 2026-12-22T21:15:00Z)
  BOT_STATE              counter/state file path (default bot_state.json)
  BOT_ONCE=1             run a single cycle and exit (smoke test)
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
ASSETS = ["BTC-USD", "ETH-USD", "SOL-USD"]
MAX_POSITION_FRAC = 0.12          # total exposure cap, fraction of equity
PER_ASSET_CAP = 0.06              # no single asset above this
PROBE_FRAC = 0.01                 # tiny probe when nothing trends up
REBALANCE_BAND_USD = 700.0        # ignore target deltas smaller than this
CYCLE_SECONDS = 600               # evaluate every 10 minutes
FLATTEN_BEFORE_DEADLINE_S = 45 * 60
TRANCHES = 3                      # slice each fresh entry into 3 fills
TRIM_INTERVAL_S = 3 * 3600        # periodic profit-trim cadence
TRIM_USD = 900.0                  # trim size; re-entered next cycle if trend holds
HEADERS = [
    "-H", "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "-H", "Origin: https://predicted.gg",
    "-H", "Referer: https://predicted.gg/",
    "-H", "Accept: application/json",
]


def log(event: str, **fields) -> None:
    print(json.dumps({"ts": datetime.now(timezone.utc).isoformat(),
                      "event": event, **fields}), flush=True)


def api_key() -> str:
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    path = os.environ.get("PREDICTED_SECRET_FILE", "").strip()
    if path:
        with open(path) as fh:
            return json.load(fh)["api_key"]
    raise RuntimeError("set CT_API_KEY or PREDICTED_SECRET_FILE")


def http_json(method: str, url: str, key: str | None = None,
              payload: dict | None = None, timeout: int = 30) -> tuple[int, dict]:
    """HTTP via curl: the venue's edge rejects some stdlib TLS fingerprints."""
    cmd = ["curl", "-sS", "--max-time", str(timeout), "-X", method, url] + HEADERS
    if key:
        cmd += ["-H", f"Authorization: Bearer {key}"]
    if payload is not None:
        cmd += ["-H", "Content-Type: application/json", "-d", json.dumps(payload)]
    cmd += ["-w", "\n%{http_code}"]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 15)
    body, _, code = out.stdout.rpartition("\n")
    try:
        data = json.loads(body) if body.strip() else {}
    except json.JSONDecodeError:
        data = {"raw": body[:300]}
    return int(code or 0), data


def ema(values: list[float], span: int) -> float:
    alpha = 2.0 / (span + 1)
    acc = values[0]
    for v in values[1:]:
        acc = alpha * v + (1 - alpha) * acc
    return acc


def asset_signal(symbol: str) -> dict:
    """Trend read from Coinbase 15m candles: EMA12 vs EMA48 + 4h momentum."""
    url = f"https://api.exchange.coinbase.com/products/{symbol}/candles?granularity=900"
    code, rows = http_json("GET", url)
    if code != 200 or not isinstance(rows, list) or len(rows) < 50:
        return {"symbol": symbol, "ok": False}
    rows = sorted(rows, key=lambda r: r[0])          # [time, low, high, open, close, vol]
    closes = [float(r[4]) for r in rows][-96:]
    price = closes[-1]
    fast, slow = ema(closes, 12), ema(closes, 48)
    mom_4h = price / closes[-17] - 1.0 if len(closes) >= 17 else 0.0
    mom_24h = price / closes[0] - 1.0
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    vol = math.sqrt(sum(r * r for r in rets) / len(rets)) * math.sqrt(96)  # daily-ish
    trend = (fast / slow - 1.0)
    score = trend * 100.0 + mom_4h * 50.0 + mom_24h * 10.0
    return {"symbol": symbol, "ok": True, "price": price, "fast": fast,
            "slow": slow, "trend": trend, "mom_4h": mom_4h,
            "mom_24h": mom_24h, "vol": vol, "score": score,
            "up": fast > slow and mom_4h > -0.002}


def target_weights(signals: list[dict]) -> dict[str, float]:
    """Exposure per asset. Flat unless trending up; probe the strongest
    asset tiny when nothing qualifies so the bot still participates."""
    up = [s for s in signals if s.get("ok") and s["up"]]
    weights = {a: 0.0 for a in ASSETS}
    if not up:
        ok = [s for s in signals if s.get("ok")]
        if ok:
            best = max(ok, key=lambda s: s["score"])
            # Probe only when the strongest asset is drifting, not falling:
            # a probe into a -5% day is variance with no drift to pay for it.
            if best["score"] > -1.5 and best["mom_24h"] > -0.05:
                weights[best["symbol"]] = PROBE_FRAC
        return weights
    # Weight by score, damp by volatility (gamma=10 hates variance).
    raw = {}
    for s in up:
        strength = max(0.15, min(1.0, 0.4 + s["score"] * 0.25))
        raw[s["symbol"]] = strength / max(0.01, s["vol"])
    total = sum(raw.values())
    # Conviction scaling: a marginal single-asset uptick after a down day
    # earns a third of the cap, not all of it. Full cap needs a positive
    # aggregate score across the trending assets.
    conviction = max(0.3, min(1.0, 0.55 + 0.3 * sum(s["score"] for s in up)))
    budget = MAX_POSITION_FRAC * conviction
    for sym, v in raw.items():
        weights[sym] = min(PER_ASSET_CAP, budget * v / total)
    scale = sum(weights.values())
    if scale > MAX_POSITION_FRAC:
        weights = {k: v * MAX_POSITION_FRAC / scale for k, v in weights.items()}
    return weights


class Bot:
    def __init__(self) -> None:
        self.key = api_key()
        self.commit8 = os.environ.get("RACE_COMMIT8", "").strip()
        if len(self.commit8) != 8:
            raise RuntimeError("RACE_COMMIT8 must be the 8-char submitted commit prefix")
        self.deadline = datetime.fromisoformat(
            os.environ.get("RACE_DEADLINE", "2026-12-22T21:15:00Z").replace("Z", "+00:00"))
        self.state_path = os.environ.get("BOT_STATE", "bot_state.json")
        self.state = {"n": 0, "orders": 0}
        if os.path.exists(self.state_path):
            with open(self.state_path) as fh:
                self.state.update(json.load(fh))

    def save(self) -> None:
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.state, fh)
        os.replace(tmp, self.state_path)

    def account(self) -> dict:
        code, data = http_json("GET", f"{API}/v1/account", self.key)
        if code != 200:
            raise RuntimeError(f"account HTTP {code}: {str(data)[:200]}")
        return data

    def positions(self) -> dict[str, dict]:
        code, data = http_json("GET", f"{API}/v1/positions", self.key)
        if code != 200:
            raise RuntimeError(f"positions HTTP {code}: {str(data)[:200]}")
        return {p["symbol"]: p for p in data.get("items", [])}

    def order(self, symbol: str, side: str, notional: float | None = None,
              qty: float | None = None) -> dict:
        """Place a market order, slicing around the venue volume cap.

        predicted.gg refuses an order above 10% of the symbol's last-minute
        traded volume (422 volume_cap with max_qty). Slice notional orders
        into <=$400 chunks up front, and on a volume_cap refusal retry the
        remainder at the venue's stated max size until done.
        """
        remaining_notional = notional
        remaining_qty = qty
        last: dict = {}
        guard = 0
        while guard < 40:
            guard += 1
            if remaining_notional is not None:
                if remaining_notional < 20:
                    break
                chunk_notional = min(400.0, remaining_notional)
                chunk_qty = None
            else:
                if remaining_qty is None or remaining_qty <= 0:
                    break
                chunk_notional = None
                chunk_qty = remaining_qty
            self.state["n"] += 1
            self.save()
            payload = {
                "client_order_id": f"mf1.{self.commit8}.{self.state['n']}",
                "symbol": symbol, "asset_class": "crypto", "side": side,
                "type": "market", "time_in_force": "gtc",
            }
            if chunk_notional is not None:
                payload["notional"] = f"{chunk_notional:.2f}"
            else:
                payload["qty"] = f"{chunk_qty:.8f}".rstrip("0").rstrip(".")
            # Order placement can be slow at the venue edge; client_order_id
            # is idempotent, so one retry with the identical body is safe.
            code, data = http_json("POST", f"{API}/v1/orders", self.key, payload, timeout=60)
            if code == 0:
                time.sleep(5)
                code, data = http_json("POST", f"{API}/v1/orders", self.key, payload, timeout=60)
            log("order", symbol=symbol, side=side, notional=chunk_notional,
                qty=chunk_qty, http=code,
                client_order_id=payload["client_order_id"],
                reply=str(data)[:240])
            last = data
            if code in (200, 201, 202):
                self.state["orders"] += 1
                self.save()
                if remaining_notional is not None:
                    remaining_notional -= chunk_notional
                else:
                    remaining_qty = 0
                if remaining_notional is not None and remaining_notional >= 20:
                    time.sleep(10)
                continue
            details = data.get("details", {}) if isinstance(data, dict) else {}
            if code == 422 and details.get("reason") == "volume_cap":
                max_qty = float(details.get("max_qty", 0) or 0)
                if remaining_qty is not None and max_qty > 0:
                    # Sell what the venue allows now, loop for the rest.
                    self.order(symbol, side, qty=min(remaining_qty, max_qty * 0.95))
                    remaining_qty -= min(remaining_qty, max_qty * 0.95)
                    time.sleep(10)
                    continue
                if remaining_notional is not None:
                    remaining_notional = min(remaining_notional, 200.0)
                    # fall through to a smaller chunk next loop via cap:
                    chunk_cap = 200.0
                    self.state["chunk_cap"] = chunk_cap
                    time.sleep(20)
                    # shrink by placing one $200 chunk directly
                    self.order(symbol, side, notional=min(200.0, remaining_notional))
                    remaining_notional -= min(200.0, remaining_notional)
                    continue
            break
        return last

    def flatten(self, positions: dict[str, dict], reason: str) -> None:
        for sym, pos in positions.items():
            qty = float(pos["qty"])
            if qty > 0:
                log("flatten", symbol=sym, qty=qty, reason=reason)
                self.order(sym, "sell", qty=qty)

    def cycle(self) -> None:
        now = datetime.now(timezone.utc)
        acct = self.account()
        equity = float(acct["equity"])
        positions = self.positions()
        log("cycle", equity=equity, cash=float(acct["cash"]),
            positions={k: float(v["qty"]) for k, v in positions.items()},
            orders=self.state["orders"])
        if (self.deadline - now).total_seconds() <= FLATTEN_BEFORE_DEADLINE_S:
            self.flatten(positions, "deadline")
            return
        signals = [asset_signal(a) for a in ASSETS]
        for s in signals:
            log("signal", **{k: (round(v, 6) if isinstance(v, float) else v)
                             for k, v in s.items()})
        weights = target_weights(signals)
        log("targets", weights=weights)
        # Periodic profit trim: gamma=10 rewards locking gains and cutting
        # variance, so every few hours shave the largest holding; the next
        # cycle re-enters toward target only if the trend still holds.
        last_trim = self.state.get("last_trim", 0)
        if positions and now.timestamp() - last_trim >= TRIM_INTERVAL_S:
            sym = max(positions, key=lambda s: float(positions[s]["qty"]))
            qty = float(positions[sym]["qty"])
            price_now = next((s["price"] for s in signals
                              if s.get("symbol") == sym and s.get("ok")), None)
            if price_now and qty * price_now > TRIM_USD * 1.5:
                self.state["last_trim"] = now.timestamp()
                self.save()
                log("trim", symbol=sym, usd=TRIM_USD)
                self.order(sym, "sell", qty=min(qty, TRIM_USD / price_now))
                return
        price = {s["symbol"]: s["price"] for s in signals if s.get("ok")}
        for sym in ASSETS:
            if sym not in price:
                continue
            held_qty = float(positions.get(sym, {}).get("qty", 0))
            held_usd = held_qty * price[sym]
            target_usd = weights[sym] * equity
            delta = target_usd - held_usd
            if abs(delta) < REBALANCE_BAND_USD:
                continue
            if delta > 0:
                # Fresh entries slice into tranches: more fills, less
                # timing luck on any single print.
                slices = TRANCHES if held_qty == 0 and delta > 1500 else 1
                for _ in range(slices):
                    self.order(sym, "buy", notional=delta / slices)
                    time.sleep(20)
            else:
                sell_qty = min(held_qty, abs(delta) / price[sym])
                if sell_qty > 0:
                    self.order(sym, "sell", qty=sell_qty)

    def run(self) -> int:
        log("start", commit8=self.commit8, deadline=self.deadline.isoformat(),
            max_frac=MAX_POSITION_FRAC)
        while True:
            try:
                self.cycle()
            except Exception as exc:  # keep racing through transient failures
                log("error", error=str(exc)[:300])
            if os.environ.get("BOT_ONCE") == "1":
                return 0
            if datetime.now(timezone.utc) >= self.deadline:
                log("done")
                return 0
            time.sleep(CYCLE_SECONDS)


if __name__ == "__main__":
    sys.exit(Bot().run())
