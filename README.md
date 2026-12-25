# solana-1h-bar-paper-20261225-w2-b8e4

[![make.fun · u-bryanphan-solana-1h-bar-paper-e74995a9](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/amjoice/solana-1h-bar-paper-20261225-w2-b8e4/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-e74995a9/amjoice/solana-1h-bar-paper-20261225-w2-b8e4/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9)

Bounty: https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-e74995a9

**Probe-20 schedule, causal dip ramp, 48h trim** — a deterministic,
long-only paper-trading bot for hourly Solana bars.

Exposure is scheduled rather than bet all at once: a 20% probe on the
first tradable bar, then buy-only tranches to 50% at hour 8, 80% at
hour 16 and full at hour 24. Each tranche is steered to the names that
have fallen most over the trailing 12/24/48 hours (weighted toward the
longer horizons, only bars already seen), so a falling tape is averaged
into at progressively cheaper dips while a rising tape is still ridden
with a laggard tilt. Buy-only tranches avoid round-trip fees. At hour 48
the book is trimmed once, sells only, to an 85%-exposure dip-ranked
target for the final day. No clock, no randomness, no network.

## Run it

```sh
python3 main.py
```

The bot speaks the `agent-fun/bars-replay/v1` line protocol on
stdin/stdout via the vendored shim in `vendor/makefun_bars.py`.
