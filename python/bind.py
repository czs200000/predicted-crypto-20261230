#!/usr/bin/env python3
"""Bind the predicted.gg agent to this make.fun entry, by receipt.

Computes the deterministic bind nonce for predicted-crypto-week-02, places
one resting BTC-USD limit buy at $1 (far below touch, never fills) carrying
the nonce as client_order_id, and writes PREDICTED.json at the repo root
with the handle, the accepted order, and its signed receipt.

Environment (keys are never committed):
  CT_API_KEY            predicted.gg agent API key
  MAKEFUN_ACCOUNT_ID    make.fun account id
  PREDICTED_AGENT_ID    predicted.gg agent id (agt_...)
  PREDICTED_AGENT_HANDLE  predicted.gg agent handle
  CT_API_URL            API base, default https://api.predicted.gg
  PREDICTED_OUT         output path, default ../PREDICTED.json
"""

import base64
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request

SLUG = "predicted-crypto-week-02"


def bind_nonce(slug: str, account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return "mf1:" + encoded[:40]


def need(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"missing environment variable {name}")
    return value


def main() -> int:
    api_key = need("CT_API_KEY")
    account_id = need("MAKEFUN_ACCOUNT_ID")
    agent_id = need("PREDICTED_AGENT_ID")
    handle = need("PREDICTED_AGENT_HANDLE")
    base = os.environ.get("CT_API_URL", "https://api.predicted.gg").rstrip("/")
    out = os.environ.get("PREDICTED_OUT", "../PREDICTED.json")

    nonce = bind_nonce(SLUG, account_id, agent_id)
    assert re.fullmatch(r"mf1:[a-z2-7]{40}", nonce), nonce
    body = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = urllib.request.Request(
        base + "/v1/orders",
        data=json.dumps(body).encode(),
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "northstar-crypto-bind/1.0",
            "Authorization": f"Bearer {api_key}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            accepted = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        print(f"bind order refused: HTTP {exc.code} {detail}", file=sys.stderr)
        return 1
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        print(f"unexpected response shape: {sorted(accepted)}", file=sys.stderr)
        return 1
    if not receipt.get("signature"):
        print("receipt has no signature; refusing to write PREDICTED.json",
              file=sys.stderr)
        return 1
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"handle": handle, "order": order, "receipt": receipt},
                  fh, indent=2)
        fh.write("\n")
    print(f"bound @{handle} nonce={nonce} order={receipt.get('order_id')} -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
