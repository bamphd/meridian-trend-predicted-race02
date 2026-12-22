"""Sandbox entrypoint for predicted-crypto-race-02.

The grading sandbox is offline. All this program does is copy the
bind receipt (PREDICTED.json, committed at the repository root) to
/output/PREDICTED.json, byte for byte, so the scorer can verify the
predicted.gg agent bound to this entry. The live trading bot lives
in python/main.py and runs on the entrant's own machine.
"""

import os
import shutil
import sys


def main() -> int:
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(here, "PREDICTED.json"),
        os.path.join("/bot", "PREDICTED.json"),
        os.path.join(os.getcwd(), "PREDICTED.json"),
    ]
    source = next((p for p in candidates if os.path.isfile(p)), None)
    if source is None:
        print("PREDICTED.json not found", file=sys.stderr)
        return 1
    os.makedirs("/output", exist_ok=True)
    shutil.copyfile(source, "/output/PREDICTED.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
