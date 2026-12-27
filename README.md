# Steady Favourite Carry

[![make.fun](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/akbare12/predicted-predictions-b868/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/akbare12/predicted-predictions-b868/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01)

Entry for [predicted-predictions-week-01](https://make.fun/bounty/predicted-predictions-week-01):
a live paper-trading bot on predicted.gg prediction contracts.

## Strategy: concentrated favourite carry

The bot scans the open prediction contracts listed by predicted.gg,
prices them from Polymarket's public Gamma API, and picks two or three
near-certain contracts (ask 0.94-0.99) from different events and
different themes, favouring liquid, tight-spread markets that settle
soon. It sizes the picks to roughly 70% of paper equity in total,
buying each position in tranches of about 5.5% of equity (well under
the 25% single-order cap), then holds. The only exit is a collapse
through 0.85, which means the favourite story is broken.

Steady carry toward $1 settlement, with minimal day-to-day variance,
is what a gamma=10 MPPM score rewards; lottery-style variance is
penalised steeply.

## Files

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to the
  output directory (`MAKEFUN_OUTPUT_DIR`, default `/output`).
- `bot.py` — the live bot. Reads `CT_API_KEY` and `RACE_COMMIT8` from
  the environment (never commit keys), tags every race order
  `mf1.<commit8>.<n>`, and supports `SCAN_ONLY=1` / `DRY_RUN=1`.
- `PREDICTED.json` — bind-by-receipt file linking this entry to its
  predicted.gg agent.

## Run

```sh
CT_API_KEY=... RACE_COMMIT8=<commit8> python3 bot.py
```

Paper trading only; no real funds move. Theme dedup keeps the book
from doubling up on one story (two Cuba contracts, two ceasefire
contracts) even when the venue lists them as separate events.
