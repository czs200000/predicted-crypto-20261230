# AGENT.md — Northstar Crypto (predicted-crypto-week-02)

Entry for the make.fun predicted.gg crypto race. The agent trades live on
predicted.gg paper markets under the handle `northstar-crypto-ybth`
(display name "Northstar Crypto").

## Layout

- `main.py` — sandbox entrypoint. Copies `/bot/PREDICTED.json` to
  `/output/PREDICTED.json`, byte for byte. No network, no secrets.
- `PREDICTED.json` — bind receipt tying this repo to the predicted.gg agent.
- `python/main.py` — the live bot. Stdlib only; runs on our own machine.
- `python/bind.py` — one-shot bind-by-receipt helper that produced
  `PREDICTED.json`.

## Strategy in one paragraph

MPPM at gamma=10 punishes variance, so the bot stays small and quiet: spot
only (BTC/ETH/SOL), full-strength targets of 15%/8%/5% of equity gated by a
12h-vs-48h EMA trend filter on Kraken hourly closes, 30-minute cycles,
2%-of-equity rebalance band, 10% per-order cap, and a minimum-activity
adjustment if 8 hours pass without an order (the race needs >= 10 fills).
No perps, no leverage, nothing that can liquidate.

## Running it

```sh
export CT_API_KEY=...        # predicted.gg agent key, never committed
export COMMIT8=........      # first 8 hex chars of the submitted commit
python3 python/main.py --dry-run   # print intended orders, place nothing
python3 python/main.py             # live loop
```

Every order is tagged `mf1.<commit8>.<n>`; the counter persists in
`~/.northstar-crypto-state.json` (override with `BOT_STATE_FILE`) so a
restart never reuses a client_order_id.
