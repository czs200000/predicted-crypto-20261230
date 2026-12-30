#!/usr/bin/env python3
"""Northstar Crypto live bot for predicted-crypto-week-02 (predicted.gg).

Scoring is MPPM at gamma=10, which punishes variance hard: a quiet week that
finishes a little above cash beats a loud week with a big drawdown. So this
bot is deliberately boring:

  * Spot only (BTC-USD, ETH-USD, SOL-USD). No perps, no leverage, nothing
    that can liquidate.
  * Small exposure. Full-strength targets are 15% / 8% / 5% of equity, so
    even fully invested the book is ~28% long and 72% cash.
  * Trend-gated. A symbol only gets its target when price sits above its
    48-hour EMA and the 12-hour EMA agrees; half target when only price
    agrees; flat otherwise. We would rather sit in cash (par) than fight a
    downtrend.
  * Slow. One decision cycle every 30 minutes, trades only when the gap to
    target exceeds 2% of equity, each order capped at 10% of equity (well
    under the venue's 25%-per-order rule).
  * Minimum activity. The race needs >= 10 fills. If 8 hours pass with no
    order, the bot makes one small 2%-of-equity BTC adjustment (buying
    toward the cap, or trimming if already there), so a flat, trendless
    week still produces fills at negligible variance cost.

Prices come from Kraken's public API (predicted.gg serves no quotes).
Every order carries client_order_id "mf1.<commit8>.<n>" with a monotonic
counter persisted in a state file outside the repo, so restarts never reuse
an id. Standard library only.

Environment:
  CT_API_KEY      predicted.gg agent API key (required, never committed)
  COMMIT8         first 8 hex chars of the submitted commit (required live)
  CT_API_URL      API base, default https://api.predicted.gg
  POLL_SEC        seconds between cycles, default 1800
  BOT_STATE_FILE  state JSON path, default ~/.northstar-crypto-state.json
  BOT_LOG_FILE    log path, default ~/.northstar-crypto-bot.log

Usage:
  python3 python/main.py            # run forever
  python3 python/main.py --once     # one cycle, real orders
  python3 python/main.py --dry-run  # one cycle, print intended orders only
"""

import argparse
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API_BASE = os.environ.get("CT_API_URL", "https://api.predicted.gg").rstrip("/")
KRAKEN = "https://api.kraken.com/0/public"
USER_AGENT = "northstar-crypto-bot/1.0"

# symbol -> (kraken pair, full-strength target fraction of equity)
BOOK = {
    "BTC-USD": ("XBTUSD", 0.15),
    "ETH-USD": ("ETHUSD", 0.08),
    "SOL-USD": ("SOLUSD", 0.05),
}
MAX_ORDER_FRAC = 0.10      # per-order cap, fraction of equity
REBALANCE_BAND = 0.02      # ignore gaps smaller than this fraction of equity
ACTIVITY_GAP_SEC = 8 * 3600
ACTIVITY_FRAC = 0.02       # size of a minimum-activity adjustment
QTY_DECIMALS = 6


def log(msg: str) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = f"[{stamp}] {msg}"
    print(line, flush=True)
    path = os.environ.get("BOT_LOG_FILE", os.path.expanduser("~/.northstar-crypto-bot.log"))
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass  # logging must never kill the bot


def http_json(url: str, api_key: str | None = None, payload: dict | None = None):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    # The venue occasionally drops a connection without responding; reads
    # are safe to retry, writes are not (a landed order must not double).
    attempts = 1 if data is not None else 3
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except (ConnectionError, TimeoutError, urllib.error.URLError):
            if attempt == attempts - 1:
                raise
            time.sleep(2 * (attempt + 1))


def api(api_key: str, path: str, payload: dict | None = None):
    return http_json(API_BASE + path, api_key=api_key, payload=payload)


def kraken_closes(pair: str) -> list[float]:
    """Hourly closes, oldest first, from Kraken's public OHLC endpoint."""
    doc = http_json(f"{KRAKEN}/OHLC?pair={pair}&interval=60")
    if doc.get("error"):
        raise RuntimeError(f"kraken {pair}: {doc['error']}")
    for key, rows in doc["result"].items():
        if key == "last":
            continue
        return [float(r[4]) for r in rows]  # r[4] is the close
    raise RuntimeError(f"kraken {pair}: empty result")


def ema(values: list[float], span: int) -> float:
    k = 2.0 / (span + 1)
    acc = values[0]
    for v in values[1:]:
        acc = v * k + acc * (1 - k)
    return acc


def trend_strength(closes: list[float]) -> float:
    """1.0 full target, 0.5 half, 0.0 flat, from 12h vs 48h EMA alignment."""
    if len(closes) < 60:
        return 0.0
    price = closes[-1]
    fast = ema(closes[-72:], 12)
    slow = ema(closes[-168:], 48)
    if price > slow and fast > slow:
        return 1.0
    if price > slow:
        return 0.5
    return 0.0


class State:
    """Restart-safe counter + activity clock, stored outside the repo."""

    def __init__(self, path: str):
        self.path = path
        self.counter = 0
        self.last_order_ts = 0.0
        self.orders_sent = 0
        try:
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.counter = int(saved.get("counter", 0))
            self.last_order_ts = float(saved.get("last_order_ts", 0.0))
            self.orders_sent = int(saved.get("orders_sent", 0))
        except (OSError, ValueError):
            pass
        # Never reuse an id even if the state file was lost: the clock-based
        # floor keeps ids monotonic across machines and wipes.
        self.counter = max(self.counter, int(time.time()))

    def save(self) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"counter": self.counter,
                       "last_order_ts": self.last_order_ts,
                       "orders_sent": self.orders_sent}, fh)
        os.replace(tmp, self.path)

    def next_id(self, commit8: str) -> str:
        self.counter += 1
        return f"mf1.{commit8}.{self.counter}"


def floor_qty(qty: float) -> str:
    scale = 10 ** QTY_DECIMALS
    return f"{math.floor(qty * scale) / scale:.{QTY_DECIMALS}f}"


class Bot:
    def __init__(self, api_key: str, commit8: str, dry_run: bool):
        self.api_key = api_key
        self.commit8 = commit8
        self.dry_run = dry_run
        state_path = os.environ.get(
            "BOT_STATE_FILE", os.path.expanduser("~/.northstar-crypto-state.json"))
        self.state = State(state_path)

    def place(self, symbol: str, side: str, qty: float, why: str) -> bool:
        qty_text = floor_qty(qty)
        if float(qty_text) <= 0:
            return False
        order_id = self.state.next_id(self.commit8)
        body = {
            "client_order_id": order_id,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "qty": qty_text,
            "time_in_force": "gtc",
        }
        if self.dry_run:
            log(f"DRY-RUN would {side} {qty_text} {symbol} id={order_id} ({why})")
            return True
        try:
            accepted = api(self.api_key, "/v1/orders", payload=body)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            log(f"order refused {side} {qty_text} {symbol}: HTTP {exc.code} {detail}")
            return False
        receipt = accepted.get("receipt") or {}
        self.state.last_order_ts = time.time()
        self.state.orders_sent += 1
        self.state.save()
        log(f"{side} {qty_text} {symbol} id={order_id} "
            f"order={receipt.get('order_id')} ({why})")
        return True

    def cycle(self) -> None:
        account = api(self.api_key, "/v1/account")
        equity = float(account.get("equity") or 0.0)
        if not math.isfinite(equity) or equity <= 0:
            raise RuntimeError(f"bad equity in account response: {equity!r}")
        held: dict[str, float] = {}
        positions_doc = api(self.api_key, "/v1/positions") or {}
        items = (positions_doc.get("items") if isinstance(positions_doc, dict)
                 else positions_doc) or []
        for item in items:
            if isinstance(item, dict) and item.get("symbol"):
                held[str(item["symbol"])] = float(item.get("qty") or 0.0)

        traded = False
        exposure = 0.0
        prices: dict[str, float] = {}
        for symbol, (pair, full_frac) in BOOK.items():
            closes = kraken_closes(pair)
            price = closes[-1]
            prices[symbol] = price
            strength = trend_strength(closes)
            target_usd = equity * full_frac * strength
            current_usd = held.get(symbol, 0.0) * price
            exposure += current_usd
            gap = target_usd - current_usd
            log(f"{symbol} px={price:.2f} trend={strength:.1f} "
                f"held=${current_usd:,.0f} target=${target_usd:,.0f}")
            if abs(gap) < equity * REBALANCE_BAND:
                continue
            step = min(abs(gap), equity * MAX_ORDER_FRAC)
            if gap > 0:
                traded |= self.place(symbol, "buy", step / price,
                                     f"toward target, gap ${gap:,.0f}")
            else:
                sell_qty = min(held.get(symbol, 0.0), step / price)
                traded |= self.place(symbol, "sell", sell_qty,
                                     f"toward target, gap ${gap:,.0f}")
        log(f"equity=${equity:,.2f} exposure=${exposure:,.0f} "
            f"({exposure / equity:.1%}) orders_sent={self.state.orders_sent}")

        # Minimum activity: keep the fill count honest in a flat week.
        idle = time.time() - self.state.last_order_ts
        if not traded and idle > ACTIVITY_GAP_SEC:
            btc_price = prices["BTC-USD"]
            btc_usd = held.get("BTC-USD", 0.0) * btc_price
            step_usd = equity * ACTIVITY_FRAC
            if btc_usd + step_usd <= equity * BOOK["BTC-USD"][1]:
                self.place("BTC-USD", "buy", step_usd / btc_price,
                           "minimum-activity top-up")
            elif held.get("BTC-USD", 0.0) > 0:
                self.place("BTC-USD", "sell",
                           min(held["BTC-USD"], step_usd / btc_price),
                           "minimum-activity trim")
            else:
                log("minimum-activity skipped: nothing held and cap reached")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--once", action="store_true", help="one cycle then exit")
    parser.add_argument("--dry-run", action="store_true",
                        help="one cycle, print intended orders, place nothing")
    args = parser.parse_args()

    api_key = os.environ.get("CT_API_KEY", "").strip()
    if not api_key:
        print("CT_API_KEY is required", file=sys.stderr)
        return 2
    commit8 = os.environ.get("COMMIT8", "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{8}", commit8):
        if args.dry_run:
            commit8 = "dryrun00"
        else:
            print("COMMIT8 must be the first 8 hex chars of the submitted commit",
                  file=sys.stderr)
            return 2
    poll_sec = float(os.environ.get("POLL_SEC", "1800"))
    bot = Bot(api_key, commit8, dry_run=args.dry_run)
    log(f"northstar-crypto starting dry_run={args.dry_run} commit8={commit8} "
        f"poll={poll_sec:.0f}s")

    backoff = 60.0
    while True:
        try:
            bot.cycle()
            backoff = 60.0
        except urllib.error.HTTPError as exc:
            wait = backoff * 4 if exc.code == 429 else backoff
            log(f"cycle HTTP {exc.code}; retrying in {wait:.0f}s")
            if args.once or args.dry_run:
                return 1
            time.sleep(wait)
            backoff = min(backoff * 2, 1800.0)
            continue
        except Exception as exc:  # keep the week-long run alive through blips
            log(f"cycle error: {exc!r}; retrying in {backoff:.0f}s")
            if args.once or args.dry_run:
                return 1
            time.sleep(backoff)
            backoff = min(backoff * 2, 1800.0)
            continue
        if args.once or args.dry_run:
            return 0
        time.sleep(poll_sec)


if __name__ == "__main__":
    raise SystemExit(main())
