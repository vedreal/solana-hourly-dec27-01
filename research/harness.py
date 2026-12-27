"""Local protocol harness: feeds kit dev bars to main.ts over stdin/stdout,
fills orders at next open with fee 10bps + slippage 5bps + constant-product
impact vs pool depth, flattens at the end. Approximation of the house replay
for local testing only; not the grader."""
import gzip, json, pathlib, subprocess, sys

KIT = pathlib.Path.home() / "workspace/makefun/kit-checks-20261227-0921/u-anhtan7d123-hourly-solana-trading-bb48c7e2/u-anhtan7d123-hourly-solana-trading-bb48c7e2-kit"
W = pathlib.Path(__file__).resolve().parent.parent
man = json.loads((KIT / "dataset/manifest.json").read_text())
SYMS = [s["symbol"] for s in man["symbols"]]
META = {s["symbol"]: s for s in man["symbols"]}
BARS = {s: [json.loads(l) for l in gzip.open(KIT / f"dataset/bars/{s}.ndjson.gz", "rt")] for s in SYMS}
CAPITAL = 10_000_000_000  # micro-USDC
FEE_BPS, SLIP_BPS = 10, 5

def price(s, raw): return raw / 10 ** META[s]["price_scale"]
def value(s, qty, raw_price):
    return qty * raw_price * 10 ** 6 // 10 ** (META[s]["qty_scale"] + META[s]["price_scale"])

def run(start=0, length=136, warmup=0):
    proc = subprocess.Popen(["node", str(W / "main.ts")], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True, cwd=W)
    def send(obj):
        proc.stdin.write(json.dumps(obj) + "\n"); proc.stdin.flush()
    def recv():
        line = proc.stdout.readline()
        if not line: raise RuntimeError("bot closed stdout")
        return json.loads(line)
    send({"type": "hello", "protocol": "agent-fun/bars-replay/v1", "seed": "42",
          "symbols": [{"symbol": s, "mint": META[s]["mint"], "price_scale": META[s]["price_scale"],
                       "qty_scale": META[s]["qty_scale"]} for s in SYMS],
          "capital": {"quote": "USDC", "quote_scale": 6, "quote_units": str(CAPITAL)},
          "bar_interval": "1h", "first_close_ms": BARS[SYMS[0]][start]["t"],
          "caps": {"max_open_positions": 10, "max_orders_per_bar": 16, "max_weight_bps": 2500,
                   "shorts": False, "leverage": False},
          "fees": {"fee_bps": FEE_BPS, "slippage_bps": SLIP_BPS, "min_notional_quote_units": "1000000"},
          "latency_bars": 1, **({"warmup_bars": warmup} if warmup else {})})
    cash, pos, pending, fills, trades, turnover, costs = CAPITAL, {}, [], [], 0, 0, 0
    equity_curve, replies = [], []
    total = warmup + length
    for seq in range(total):
        idx = start + seq - warmup
        # fill pending at this bar's open (only in scored phase)
        fills = []
        if pending and seq >= warmup:
            buy_budget = pending_cash
            for o in pending:
                s, bar = o["symbol"], BARS[o["symbol"]][idx]
                o_raw, depth = int(bar["o"]), [int(d) for d in bar["o_depth"]]
                impact = sum(1 / d for d in depth)  # per micro-USDC
                if o["side"] == "sell":
                    qty = min(int(o["qty"]), pos.get(s, 0))
                    gross = value(s, qty, o_raw)
                    cost = int(gross * ((FEE_BPS + SLIP_BPS) / 1e4 + gross * impact))
                    cash += gross - cost; pos[s] = pos.get(s, 0) - qty
                    trades += 1; turnover += gross; costs += cost
                    fills.append({**o, "status": "filled", "reason": None, "decided_bar": seq - 1,
                                  "fill_bar": seq, "price": str(o_raw), "qty": str(qty),
                                  "notional_quote_units": str(gross), "fee_quote_units": str(cost)})
                else:
                    amt = min(int(o["notional_quote_units"]), buy_budget, cash)
                    if amt < 1_000_000:
                        fills.append({**o, "status": "rejected", "reason": "insufficient_cash",
                                      "decided_bar": seq - 1, "fill_bar": seq, "price": "0", "qty": "0",
                                      "notional_quote_units": "0", "fee_quote_units": "0"})
                        continue
                    cost = int(amt * ((FEE_BPS + SLIP_BPS) / 1e4 + amt * impact))
                    net = amt - cost
                    qty = net * 10 ** (META[s]["qty_scale"] + META[s]["price_scale"]) // (o_raw * 10 ** 6)
                    cash -= amt; buy_budget -= amt; pos[s] = pos.get(s, 0) + qty
                    trades += 1; turnover += amt; costs += cost
                    fills.append({**o, "status": "filled", "reason": None, "decided_bar": seq - 1,
                                  "fill_bar": seq, "price": str(o_raw), "qty": str(qty),
                                  "notional_quote_units": str(amt), "fee_quote_units": str(cost)})
            pending = []
        bars = []
        for s in SYMS:
            b = BARS[s][idx]
            bars.append({"symbol": s, "t": b["t"], "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"],
                         "v": b["v"], "o_depth": b["o_depth"], "c_depth": b["c_depth"]})
        equity = cash + sum(value(s, q, int(BARS[s][idx]["c"])) for s, q in pos.items())
        equity_curve.append(equity)
        send({"type": "batch", "seq": seq, "t": bars[0]["t"], "bars": bars, "fills": fills,
              "account": {"cash_quote_units": str(cash),
                          "positions": [{"symbol": s, "qty": str(q), "cost_quote_units": "0"}
                                        for s, q in pos.items() if q > 0],
                          "equity_quote_units": str(equity)}})
        reply = recv(); replies.append(reply)
        assert reply["type"] == "reply" and reply["seq"] == seq, reply
        assert len(reply["orders"]) <= 16
        if seq >= warmup and seq < total - 1:
            pending, pending_cash = reply["orders"], cash
    # flatten at last close
    idx = start + length - 1; final = cash
    for s, q in pos.items():
        if q <= 0: continue
        gross = value(s, q, int(BARS[s][idx]["c"]))
        depth = [int(d) for d in BARS[s][idx]["c_depth"]]
        cost = int(gross * ((FEE_BPS + SLIP_BPS) / 1e4 + gross * sum(1 / d for d in depth)))
        final += gross - cost; trades += 1; turnover += gross; costs += cost
    send({"type": "done", "seq": total, "reason": "end_of_data",
          "account": {"cash_quote_units": str(final), "positions": [], "equity_quote_units": str(final)}})
    proc.stdin.close(); proc.wait(timeout=30)
    peak, dd = CAPITAL, 0.0
    for e in equity_curve + [final]:
        peak = max(peak, e); dd = max(dd, 1 - e / peak)
    return {"ret": final / CAPITAL - 1, "pnl_usd": (final - CAPITAL) / 1e6, "trades": trades,
            "turnover_x": turnover / CAPITAL, "costs_usd": costs / 1e6, "max_dd": dd,
            "replies": replies}

if __name__ == "__main__":
    for start, length in [(0, 72), (24, 72), (48, 72), (64, 72), (0, 136)]:
        r = run(start, length)
        print(f"start={start} len={length} ret={r['ret']:+.2%} pnl=${r['pnl_usd']:+.2f} "
              f"trades={r['trades']} turnover={r['turnover_x']:.1f}x costs=${r['costs_usd']:.2f} dd={r['max_dd']:.1%}")
    a, b = run(0, 72), run(0, 72)
    print("deterministic replies:", a["replies"] == b["replies"])
    r = run(24, 72, warmup=24)
    print(f"warmup24+72 ret={r['ret']:+.2%} trades={r['trades']} dd={r['max_dd']:.1%}")
