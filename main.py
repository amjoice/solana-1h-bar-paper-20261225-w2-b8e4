"""Probe-20 schedule, causal dip ramp, 48h trim.

Deterministic long-only paper bot for hourly Solana bars.

Idea, in one paragraph: the final window is only 72 bars and its direction
is unknown, so exposure is scheduled rather than bet all at once. A 20%
probe goes in on the first tradable bar, then buy-only tranches lift
exposure to 50% at hour 8, 80% at hour 16 and (near) full at hour 24.
Each tranche is steered to the names that have fallen most over the
trailing 12/24/48 hours (weighted toward the longer horizons, using only
bars already seen -- causal by construction): in a falling tape the ramp
buys progressively cheaper dips and averages in below a lump-sum entry,
while in a rising tape the probe plus ramp still participates and the
dip tilt favours the laggards with room to catch up. Buy-only tranches
avoid round-trip fees and the sell-proceeds-next-bar delay. At hour 48
the book is trimmed once to an 85%-exposure dip-ranked target (sells
only, no chase buys), banking some risk off for the final day; the same
trim repeats every 24 hours if a window runs longer. No clock, no
randomness, no network: identical bars give identical orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# Exposure schedule: tradable-bar age -> target invested fraction of equity.
RAMP = {0: 0.20, 8: 0.50, 16: 0.80, 24: 1.00}
TRIM_AGE = 48          # first trim; repeats every 24 bars after that
TRIM_EXPOSURE = 0.85   # invested fraction kept after a trim
RANK_WEIGHTS = (0.25, 0.23, 0.20, 0.17, 0.15)  # top-5 dip names, sums to 1
SYMBOL_CAP = 0.24      # stay a buffer under the 25% max-weight cap
SLIPPAGE_BPS = 300
MIN_ORDER = 25_000_000  # 25 USDC in quote units; dust orders only pay fees

closes = {}  # symbol -> list of close prices (ints), oldest first


def dip_score(symbol):
    """How far a symbol has fallen: weighted trailing return, negated.

    Horizons are 12/24/48 bars weighted 1/2/3. A horizon is used only
    when that much history has actually been seen; with very little
    history the longest available span (>= 6 bars) stands in. Returns
    None when there is not enough history to rank at all.
    """
    series = closes.get(symbol) or []
    if len(series) < 7:
        return None
    total = 0.0
    weight_sum = 0.0
    for horizon, weight in ((12, 1.0), (24, 2.0), (48, 3.0)):
        if len(series) > horizon:
            total += weight * (series[-1] / series[-1 - horizon] - 1.0)
            weight_sum += weight
    if weight_sum == 0.0:
        span = len(series) - 1
        return -(series[-1] / series[0] - 1.0) if span >= 6 else None
    return -(total / weight_sum)


def ranked_symbols(state):
    """Symbols best-dip first; deterministic tie-break by name.

    With no rankable history every symbol is returned in name order and
    the caller spreads the probe evenly instead of concentrating it.
    """
    symbols = sorted(state.symbols)
    scores = {s: dip_score(s) for s in symbols}
    if any(v is None for v in scores.values()):
        return symbols, False
    return sorted(symbols, key=lambda s: (-scores[s], s)), True


def position_value(state, symbol):
    held = state.positions.get(symbol)
    return state.value(symbol, held.qty) if held else 0


def buy_orders(state, age):
    """Buy-only tranche: spend the gap to the scheduled exposure."""
    equity = state.equity
    if equity <= 0:
        return []
    invested = sum(position_value(state, s) for s in state.symbols)
    budget = int(RAMP[age] * equity) - invested
    budget = min(budget, state.cash)
    if budget < MIN_ORDER:
        return []

    ranked, rankable = ranked_symbols(state)
    if rankable:
        picks = ranked[: len(RANK_WEIGHTS)]
        shares = list(RANK_WEIGHTS)
    else:
        picks = ranked
        shares = [1.0 / len(picks)] * len(picks)

    # Allocate the tranche by rank share, respecting the per-symbol cap;
    # whatever a capped name cannot take is redistributed in rank order.
    orders = []
    remaining = budget
    for symbol, share in zip(picks, shares):
        if remaining < MIN_ORDER:
            break
        room = int(SYMBOL_CAP * equity) - position_value(state, symbol)
        amount = min(int(budget * share * 1.6), room, remaining, state.cash)
        if amount >= MIN_ORDER:
            orders.append(
                {
                    "side": "buy",
                    "symbol": symbol,
                    "notional_quote_units": amount,
                    "max_slippage_bps": SLIPPAGE_BPS,
                }
            )
            remaining -= amount
    if remaining >= MIN_ORDER:
        for symbol in ranked:
            if remaining < MIN_ORDER:
                break
            already = sum(
                o["notional_quote_units"] for o in orders if o["symbol"] == symbol
            )
            room = int(SYMBOL_CAP * equity) - position_value(state, symbol) - already
            amount = min(room, remaining)
            if amount >= MIN_ORDER:
                for order in orders:
                    if order["symbol"] == symbol:
                        order["notional_quote_units"] += amount
                        break
                else:
                    orders.append(
                        {
                            "side": "buy",
                            "symbol": symbol,
                            "notional_quote_units": amount,
                            "max_slippage_bps": SLIPPAGE_BPS,
                        }
                    )
                remaining -= amount
    return orders


def trim_orders(state):
    """Sell down to the 85% dip-ranked target. Sells only, by design."""
    equity = state.equity
    if equity <= 0:
        return []
    ranked, rankable = ranked_symbols(state)
    if rankable:
        target = {
            s: RANK_WEIGHTS[i] * TRIM_EXPOSURE
            for i, s in enumerate(ranked[: len(RANK_WEIGHTS)])
        }
    else:
        target = {s: TRIM_EXPOSURE / len(ranked) for s in ranked}

    orders = []
    for symbol in sorted(state.positions):
        held = state.positions[symbol]
        value = position_value(state, symbol)
        excess = value - int(target.get(symbol, 0.0) * equity)
        if excess < MIN_ORDER or value <= 0:
            continue
        qty = held.qty if excess >= value else held.qty * excess // value
        if qty > 0:
            orders.append(
                {
                    "side": "sell",
                    "symbol": symbol,
                    "qty": qty,
                    "max_slippage_bps": SLIPPAGE_BPS,
                }
            )
    return orders


def on_batch(state, batch):
    for bar in batch["bars"]:
        closes.setdefault(bar["symbol"], []).append(int(bar["c"]))
    if state.warming_up:
        return []
    age = state.seq - state.warmup_bars
    if age in RAMP:
        return buy_orders(state, age)
    if age >= TRIM_AGE and (age - TRIM_AGE) % 24 == 0:
        return trim_orders(state)
    return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
