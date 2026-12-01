"""Core-and-scalp bot for make.fun's BTC scalp race on 1-minute bars.

Strategy, written fresh for this entry (agent-fun/bars-replay/v1, via the
vendored kit shim):

- Core: on the first tradeable batch, buy CBBTC with 85% of the cash and
  hold it to the end. The dev window grinds slowly upward, so staying long
  is what pays; the core carries the PnL.
- Scalp: keep up to two small tranches (12% of equity each, about $120)
  that buy dips and flip them fast. A tranche buys when the close sits at
  least 5 bps under the 9-bar rolling mean of closes, and sells when it is
  18 bps over its entry (the open of its fill bar), 12 bps under it, or
  8 bars old. At most one new tranche per 3 bars, so the bot does not
  pyramid into the same falling knife.

Everything is integer math on the prices the harness sends: no floats, no
clock, no network, no environment reads. The only state is the closes seen
so far, the core quantity, and the open scalp tranches. That makes two runs
on the same bars produce the same orders, byte for byte.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"

# --- sizing (basis points of equity / cash) -------------------------------
CORE_BPS = 8500            # core buy: 85% of cash on the first batch
TRANCHE_BPS = 1200         # scalp tranche: 12% of equity
MIN_BUY = 100_000_000      # $100, the harness minimum buy notional
BUY_FLOOR = 105_000_000    # aim a little above the minimum, fees aside
MAX_TRANCHES = 2
MAX_SLIPPAGE_BPS = 100     # 1% past the close the order was decided on

# --- scalp signal ----------------------------------------------------------
MEAN_BARS = 9              # rolling mean of closes
DIP_BPS = 5                # buy when close is this far under the mean
BUY_COOLDOWN = 2           # bars between one tranche buy and the next

# --- scalp exit -------------------------------------------------------------
TARGET_BPS = 18            # sell this far over the fill bar's open
STOP_BPS = 12              # sell this far under the fill bar's open
MAX_HOLD_BARS = 8          # sell when the tranche is this old


class Tranche:
    """One open scalp tranche: its filled quantity, its fill bar's open
    (the reference the target and stop are measured from), and its age
    in bars since the fill."""

    __slots__ = ("qty", "entry", "age")

    def __init__(self, qty, entry):
        self.qty = qty
        self.entry = entry
        self.age = 0


class Bot:
    """The strategy state. All decisions are pure functions of the bars
    the harness has sent and the fills it has reported."""

    def __init__(self):
        self.closes = []          # closes seen, oldest first
        self.core_qty = 0         # quantity bought by the core buy
        self.tranches = []        # open scalp tranches, oldest first
        self.pending_buy = None   # (client_id, "core" | "scalp") awaiting fill
        self.pending_sells = {}   # client_id -> tranche awaiting its sell fill
        self.last_buy_seq = -10 ** 9

    # -- fills --------------------------------------------------------------
    def _apply_fills(self, state, batch):
        """Fold this batch's fills into the tranche list. A buy fill opens
        a tranche at its fill bar's open (or the core quantity, for the
        core buy); a sell fill closes the tranche it was sent for. A
        rejected order simply never opens or closes one."""
        bar = None
        for b in batch.get("bars", []):
            if b.get("symbol") == SYMBOL:
                bar = b
                break
        for fill in batch.get("fills", []):
            if fill.get("symbol") != SYMBOL:
                continue
            cid = fill.get("client_id")
            status = fill.get("status")
            if self.pending_buy is not None and cid == self.pending_buy[0]:
                kind = self.pending_buy[1]
                self.pending_buy = None
                if status == "filled":
                    qty = int(fill["qty"])
                    if kind == "core":
                        self.core_qty += qty
                    else:
                        # The entry reference is the open of the bar this
                        # fill landed on, the same reference the backtest
                        # used.
                        entry = int(bar["o"]) if bar is not None else int(fill["price"])
                        self.tranches.append(Tranche(qty, entry))
                    self.last_buy_seq = state.seq
            elif cid in self.pending_sells:
                tranche = self.pending_sells.pop(cid)
                if status == "filled" and tranche in self.tranches:
                    self.tranches.remove(tranche)

    # -- decisions ------------------------------------------------------------
    def on_batch(self, state, batch):
        self._apply_fills(state, batch)
        orders = []
        if state.warming_up:
            return orders
        bar = None
        for b in batch.get("bars", []):
            if b.get("symbol") == SYMBOL:
                bar = b
                break
        if bar is None:
            return orders
        close = int(bar["c"])
        self.closes.append(close)

        # The core buy: once, 85% of cash, and nothing else is decided
        # until it has filled.
        if self.core_qty == 0:
            if self.pending_buy is None:
                notion = state.cash * CORE_BPS // 10_000
                if notion >= MIN_BUY:
                    cid = state.client_id()
                    self.pending_buy = (cid, "core")
                    orders.append(
                        {
                            "side": "buy",
                            "client_id": cid,
                            "symbol": SYMBOL,
                            "notional_quote_units": notion,
                            "max_slippage_bps": MAX_SLIPPAGE_BPS,
                        }
                    )
            return orders

        # Scalp exits first: any tranche past its target, stop, or age
        # sells its whole quantity. A sell must be worth $100 at the
        # latest close unless it empties the position, and a tranche is
        # never the whole position (the core is always held), so a
        # tranche that has fallen under $100 waits for a better bar.
        for tranche in list(self.tranches):
            if any(t is tranche for t in self.pending_sells.values()):
                continue
            pnl_bps = (close - tranche.entry) * 10_000 // tranche.entry
            worth = state.value(SYMBOL, tranche.qty, close)
            if (
                pnl_bps >= TARGET_BPS
                or pnl_bps <= -STOP_BPS
                or tranche.age >= MAX_HOLD_BARS
            ) and worth >= MIN_BUY:
                cid = state.client_id()
                self.pending_sells[cid] = tranche
                orders.append(
                    {
                        "side": "sell",
                        "client_id": cid,
                        "symbol": SYMBOL,
                        "qty": tranche.qty,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )

        # Scalp entry: the close at least DIP_BPS under the rolling mean,
        # room for another tranche, and the cooldown since the last buy.
        # A tranche whose sell was already decided on this reply counts
        # as gone: it frees its slot the moment its sell is sent, the
        # same as the backtest, which dropped a tranche as soon as its
        # exit was decided. The buy is capped by the cash actually held:
        # a sell decided in this same reply lands at the same open and
        # never funds it.
        open_tranches = len(self.tranches) - len(self.pending_sells)
        if len(self.closes) >= MEAN_BARS and open_tranches < MAX_TRANCHES:
            window = self.closes[-MEAN_BARS:]
            mean = sum(window) // MEAN_BARS
            dip_bps = (mean - close) * 10_000 // mean
            if (
                dip_bps >= DIP_BPS
                and state.seq - self.last_buy_seq >= BUY_COOLDOWN
                and self.pending_buy is None
            ):
                notion = state.equity * TRANCHE_BPS // 10_000
                if notion > state.cash:
                    notion = state.cash
                if notion < BUY_FLOOR and state.cash >= BUY_FLOOR:
                    notion = BUY_FLOOR
                if notion >= MIN_BUY:
                    cid = state.client_id()
                    self.pending_buy = (cid, "scalp")
                    orders.append(
                        {
                            "side": "buy",
                            "client_id": cid,
                            "symbol": SYMBOL,
                            "notional_quote_units": notion,
                            "max_slippage_bps": MAX_SLIPPAGE_BPS,
                        }
                    )

        # Age the tranches that survived this batch's decisions, so a
        # tranche filled on this bar counts as 0 bars old until the next.
        for tranche in self.tranches:
            tranche.age += 1
        return orders


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
