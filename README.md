# Northstar Crypto — predicted-crypto-week-02

[![make.fun bounty](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/czs200000/predicted-crypto-20261230/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/czs200000/predicted-crypto-20261230/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02)

Competition: https://make.fun/bounty/predicted-crypto-week-02

A live paper-trading bot for the make.fun × predicted.gg crypto race
(2026-12-28 to 2027-01-04 UTC), trading as **Northstar Crypto**
(`@northstar-crypto-ybth`) on predicted.gg.

## Why it trades the way it does

The race is scored by MPPM at gamma = 10, a risk-aversion setting where
variance is punished steeply and one liquidation scores the floor. Beating
the zero-return cash par (MPPM > 0) is what qualifies for a prize, so the
goal is a quiet week slightly above cash, not a heroic return. The bot is
built accordingly:

- **Spot only** — BTC-USD, ETH-USD, SOL-USD. No perpetuals, no leverage,
  no funding, nothing that can be liquidated.
- **Small book** — full-strength targets are 15% / 8% / 5% of equity, so
  the portfolio is at most ~28% invested and mostly cash.
- **Trend-gated** — a coin earns its target only when price is above its
  48-hour EMA and the 12-hour EMA agrees (Kraken hourly closes); half
  target on partial agreement, flat in a downtrend.
- **Slow hands** — one decision every 30 minutes, trades only when the gap
  to target exceeds 2% of equity, each order capped at 10% of equity
  (the venue allows 25%).
- **Minimum activity** — the race requires at least 10 fills, so if 8
  hours pass with no order the bot makes one small 2%-of-equity BTC
  adjustment toward (or trimming back to) its cap.

Every race order carries `client_order_id` `mf1.<commit8>.<n>` with a
monotonic, restart-safe counter.

## Layout

- `main.py` — sandbox entrypoint: copies `PREDICTED.json` from `/bot` to
  `/output`, byte-identical.
- `PREDICTED.json` — signed bind receipt for the predicted.gg agent.
- `python/main.py` — the live bot (Python 3 stdlib only).
- `python/bind.py` — bind-by-receipt helper.

## Running the bot

```sh
export CT_API_KEY=...    # predicted.gg agent API key (never committed)
export COMMIT8=........  # first 8 hex chars of the submitted commit
python3 python/main.py --dry-run   # one cycle, print intended orders
python3 python/main.py             # live loop, 30-minute cycles
```

Prices come from Kraken's public API; orders go to https://api.predicted.gg.
State (order counter, activity clock) lives outside the repo at
`~/.northstar-crypto-state.json`; logs append to
`~/.northstar-crypto-bot.log`.
