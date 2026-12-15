"""Pump.fun 6H Paper Sprint (Dec 15) — deterministic paper bot.

Protocol agent-fun/replay/v2: hello/batch/done JSON lines on stdin,
one reply per batch on stdout. Paper money only, no network.

Strategy (momentum scalp with hard risk exits):
- Track every mint's bonding-curve price (virtual SOL / virtual
  tokens), buy/sell flow, and real SOL reserves from trade events.
- Buy 0.03 SOL only into fresh coins showing real traction: at
  least 4 distinct buyers, near-zero selling, price up 5-50% from
  first sight, and 1-20 SOL of real reserves (past the empty-curve
  rug zone, before the curve is nearly complete). At most 32
  entries — just above the 20-coin minimum bar — because every
  extra round trip pays ~2.5% in curve fees.
- Sell on +30% take-profit, -15% stop-loss, a 15% trailing stop
  once up 25%, or a 10-minute time stop — whichever fires first.
  One round trip per coin, never re-enter.
- Fully deterministic: candidates are sorted by score then mint,
  no randomness, no wall clock (event block_time / slots only).
"""
import json
import sys

BUY_LAMPORTS = 30_000_000          # 0.03 SOL per entry
MAX_TRADES = 32                    # just above the 20-coin minimum bar
MAX_OPEN = 10
MAX_ORDERS = 4
TAKE_PROFIT = 1.30
STOP_LOSS = 0.85
TRAIL_ARM = 1.25
TRAIL_DROP = 0.85
TIME_STOP_SEC = 600
TIME_STOP_SLOTS = 1500


class Bot:
    def __init__(self):
        self.caps_open = MAX_OPEN
        self.caps_orders = MAX_ORDERS
        self.coins = {}      # mint -> flow/price state
        self.entry = {}      # mint -> (block_time, slot) of our buy fill
        self.peak = {}       # mint -> best value/cost ratio seen
        self.pending_buy = set()
        self.traded = set()  # one round trip per coin, never re-enter
        self.entries = 0
        self.counter = 0

    def cid(self):
        self.counter += 1
        return f"o{self.counter}"

    def on_hello(self, msg):
        caps = msg.get("caps") or {}
        if caps.get("max_open_positions"):
            self.caps_open = min(MAX_OPEN, int(caps["max_open_positions"]))
        if caps.get("max_orders_per_batch"):
            self.caps_orders = min(MAX_ORDERS, int(caps["max_orders_per_batch"]))

    def coin(self, mint):
        return self.coins.setdefault(mint, {
            "first": None, "price": None, "buys": 0, "sells": 0,
            "buy_vol": 0, "sell_vol": 0, "real_sol": 0, "done": False,
            "buyers": set(),
        })

    def on_event(self, ev):
        mint = ev.get("mint")
        if not mint:
            return
        c = self.coin(mint)
        kind = ev.get("event")
        if kind == "CompleteEvent":
            c["done"] = True
            return
        if kind != "TradeEvent":
            return
        vsol = int(ev.get("virtual_sol_reserves") or 0)
        vtok = int(ev.get("virtual_token_reserves") or 0)
        if vsol > 0 and vtok > 0:
            c["price"] = vsol / vtok
            if c["first"] is None:
                c["first"] = c["price"]
        c["real_sol"] = int(ev.get("real_sol_reserves") or 0)
        amount = int(ev.get("sol_amount") or 0)
        if ev.get("is_buy"):
            c["buys"] += 1
            c["buy_vol"] += amount
            if ev.get("user"):
                c["buyers"].add(ev["user"])
        else:
            c["sells"] += 1
            c["sell_vol"] += amount

    def on_mark(self, mark):
        mint = mark.get("mint")
        if not mint:
            return
        c = self.coin(mint)
        vsol = int(mark.get("virtual_quote_reserves") or 0)
        vtok = int(mark.get("virtual_token_reserves") or 0)
        if vsol > 0 and vtok > 0:
            c["price"] = vsol / vtok
            if c["first"] is None:
                c["first"] = c["price"]
        c["real_sol"] = int(mark.get("real_quote_reserves") or c["real_sol"])

    def on_fill(self, fill, now_time, now_slot):
        mint = fill.get("mint")
        if fill.get("status") != "filled":
            self.pending_buy.discard(mint)
            return
        if fill.get("side") == "buy":
            self.pending_buy.discard(mint)
            self.entries += 1  # only filled buys count toward the cap
            self.entry.setdefault(mint, (now_time, now_slot))
            self.peak.setdefault(mint, 1.0)
        elif fill.get("side") == "sell":
            self.entry.pop(mint, None)
            self.peak.pop(mint, None)
            self.traded.add(mint)

    def sell_orders(self, positions, now_time, now_slot):
        orders = []
        for pos in positions:
            mint = pos["mint"]
            c = self.coins.get(mint)
            if not c or not c["price"]:
                continue
            tokens = int(pos.get("token_amount") or 0)
            cost = int(pos.get("cost_lamports") or 0)
            if tokens <= 0 or cost <= 0:
                continue
            ratio = tokens * c["price"] / cost
            self.peak[mint] = max(self.peak.get(mint, 1.0), ratio)
            started = self.entry.get(mint, (now_time, now_slot))
            aged = (now_time - started[0] >= TIME_STOP_SEC
                    or now_slot - started[1] >= TIME_STOP_SLOTS)
            exit_now = (
                ratio >= TAKE_PROFIT
                or ratio <= STOP_LOSS
                or (self.peak[mint] >= TRAIL_ARM
                    and ratio <= self.peak[mint] * TRAIL_DROP)
                or aged
                or c["done"]
            )
            if exit_now:
                orders.append({
                    "side": "sell", "client_id": self.cid(), "mint": mint,
                    "token_amount": str(tokens), "max_slippage_bps": 1500,
                })
        return orders

    def buy_orders(self, held, cash, slots_left):
        slots_left = min(slots_left, MAX_TRADES - self.entries)
        if slots_left <= 0 or cash < BUY_LAMPORTS:
            return []
        scored = []
        for mint, c in self.coins.items():
            if (mint in held or mint in self.pending_buy
                    or mint in self.traded or c["done"]):
                continue
            if not c["price"] or not c["first"]:
                continue
            if c["buys"] < 4 or len(c["buyers"]) < 4:
                continue
            if c["sell_vol"] > c["buy_vol"] // 10:  # near-zero selling
                continue
            if c["buy_vol"] < 500_000_000:  # under 0.5 SOL of flow: dust
                continue
            move = c["price"] / c["first"]
            if move < 1.05 or move > 1.5:
                continue
            if not (1_000_000_000 <= c["real_sol"] <= 20_000_000_000):
                continue
            score = move * (c["buy_vol"] / max(c["sell_vol"], 1))
            scored.append((-score, mint))
        scored.sort()
        orders = []
        for _, mint in scored[:slots_left]:
            if cash < BUY_LAMPORTS * (len(orders) + 1):
                break
            self.pending_buy.add(mint)
            orders.append({
                "side": "buy", "client_id": self.cid(), "mint": mint,
                "quote_lamports": str(BUY_LAMPORTS),
                "max_slippage_bps": 800,
            })
        return orders

    def on_batch(self, msg):
        now_slot = int(msg.get("slot") or 0)
        now_time = 0
        for ev in msg.get("events") or []:
            self.on_event(ev)
            bt = int(ev.get("block_time") or 0)
            if bt > now_time:
                now_time = bt
        for mark in msg.get("marks") or []:
            self.on_mark(mark)
        for fill in msg.get("fills") or []:
            self.on_fill(fill, now_time, now_slot)
        account = msg.get("account") or {}
        positions = account.get("positions") or []
        cash = int(account.get("cash_lamports") or 0)
        orders = self.sell_orders(positions, now_time, now_slot)
        held = {p["mint"] for p in positions}
        room = min(self.caps_open - len(positions),
                   self.caps_orders - len(orders))
        orders += self.buy_orders(held, cash, room)
        return {"type": "reply", "seq": msg.get("seq"),
                "orders": orders[: self.caps_orders]}


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        kind = msg.get("type")
        if kind == "hello":
            bot.on_hello(msg)
        elif kind == "batch":
            out.write(json.dumps(bot.on_batch(msg)) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
