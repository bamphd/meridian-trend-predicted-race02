"""Bind this entry's predicted.gg agent to the make.fun account.

Computes the deterministic bind nonce for predicted-crypto-race-02,
places one far-below-touch resting limit buy on BTC-USD carrying that
nonce as client_order_id, and writes {handle, order, receipt} to
PREDICTED.json at the repository root. The resting order at $1 never
fills; it exists only so the signed receipt proves the agent is ours.

Env: CT_API_KEY (or PREDICTED_SECRET_FILE), MAKEFUN_ACCOUNT_ID,
PREDICTED_AGENT_ID, PREDICTED_AGENT_HANDLE.
"""

import base64
import hashlib
import json
import os
import subprocess
import sys

SLUG = "predicted-crypto-race-02"
API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")


def nonce(account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(preimage).digest()
    return "mf1:" + base64.b32encode(digest).decode().rstrip("=").lower()[:40]


def main() -> int:
    key = os.environ.get("CT_API_KEY", "").strip()
    if not key and os.environ.get("PREDICTED_SECRET_FILE"):
        key = json.load(open(os.environ["PREDICTED_SECRET_FILE"]))["api_key"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    payload = {
        "client_order_id": nonce(account_id, agent_id),
        "symbol": "BTC-USD", "asset_class": "crypto", "side": "buy",
        "type": "limit", "qty": "0.0001", "limit_price": "1",
        "time_in_force": "gtc",
    }
    cmd = ["curl", "-sS", "--max-time", "30", "-X", "POST", f"{API}/v1/orders",
           "-H", f"Authorization: Bearer {key}",
           "-H", "Content-Type: application/json",
           "-H", "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                 "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
           "-H", "Origin: https://predicted.gg",
           "-H", "Referer: https://predicted.gg/",
           "-d", json.dumps(payload), "-w", "\n%{http_code}"]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
    body, _, code = out.stdout.rpartition("\n")
    data = json.loads(body)
    if int(code or 0) not in (200, 201, 202) or "receipt" not in data:
        print(f"bind failed HTTP {code}: {body[:400]}", file=sys.stderr)
        return 1
    out_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "..", "PREDICTED.json")
    with open(out_path, "w") as fh:
        json.dump({"handle": handle, "order": data["order"],
                   "receipt": data["receipt"]}, fh, indent=2)
        fh.write("\n")
    print(f"bound @{handle} nonce={payload['client_order_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
