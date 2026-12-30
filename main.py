#!/usr/bin/env python3
"""Sandbox entrypoint for predicted-crypto-week-02.

The make.fun sandbox runs this file offline, twice, and compares the bytes.
All it does is copy the bind receipt PREDICTED.json from the bot directory
(/bot by default) into the output directory (/output by default). The live
trading bot lives in python/main.py and runs on our own machine; nothing in
this file touches the network or any secret.
"""

import os
import shutil
import sys


def main() -> int:
    bot_dir = os.environ.get("MAKEFUN_BOT_DIR", "/bot")
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    source = os.path.join(bot_dir, "PREDICTED.json")
    target = os.path.join(output_dir, "PREDICTED.json")
    try:
        os.makedirs(output_dir, exist_ok=True)
        with open(source, "rb") as fh:
            payload = fh.read()
        with open(target, "wb") as fh:
            fh.write(payload)
    except OSError as exc:
        print(f"could not copy PREDICTED.json: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
