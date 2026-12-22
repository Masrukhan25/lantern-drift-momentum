#!/usr/bin/env python3
"""Lantern Drift Momentum — live tick bot for predicted-crypto-race-01.

One invocation = one tick (cron every 10 minutes). Idempotent: all state
lives in a JSON state file plus the venue's own account/positions reads, so
a killed tick never double-orders — every order carries a persistent
monotonic client_order_id tag mf1.<commit8>.<n>, which the venue treats as
an idempotency key.

Strategy (survival-plus, MPPM gamma=10 over two 12h splits; split 1 is
already gone at 0, so split 2 must finish modestly positive):
  * Scan ~20 liquid Kraken spot coins on public Kraken candles.
  * Rank by volatility-scaled momentum: (1h return) / (1h realised vol),
    gated on 4h trend agreeing in sign.
  * Hold ONE coin at a time, ~85% of equity, entered in 3 tranches.
  * Hard stop at -1.2% from entry price; profit-lock ladder sells 40% at
    +0.8% and 40% at +1.6%; trailing exit if price falls 0.6% from peak.
  * Daily equity drawdown brake at -2%: flatten and stop for the race.
  * Flat by 18:30 WIB (11:30Z), 30 minutes before the deadline lock.
  * If equity return is already >= +1.2% and flat, stop trading and keep
    the score; variance is the enemy at gamma=10.
Paper trading only. The API key comes from the environment, never the repo.
"""

import json
import math
import os
import sys
import time
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
KEY = os.environ["CT_API_KEY"]
COMMIT8 = os.environ["RACE_COMMIT8"]
STATE_FILE = os.environ.get("STATE_FILE", "bot-state.json")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"

# symbol -> Kraken pair
UNIVERSE = {
    "BTC-USD": "XBTUSD", "ETH-USD": "ETHUSD", "SOL-USD": "SOLUSD",
    "XRP-USD": "XRPUSD", "DOGE-USD": "DOGEUSD", "ADA-USD": "ADAUSD",
    "LINK-USD": "LINKUSD", "AVAX-USD": "AVAXUSD", "NEAR-USD": "NEARUSD",
    "SUI-USD": "SUIUSD", "HYPE-USD": "HYPEUSD", "ZEC-USD": "ZECUSD",
    "XMR-USD": "XMRUSD", "LTC-USD": "LTCUSD", "UNI-USD": "UNIUSD",
    "AAVE-USD": "AAVEUSD", "INJ-USD": "INJUSD", "TAO-USD": "TAOUSD",
    "ENA-USD": "ENAUSD", "PEPE-USD": "PEPEUSD",
}
DEPLOY_FRAC = 0.85
TRANCHES = 4  # venue caps one order at 25% of equity; 4 x 21.25% = 85%
STOP_PCT = -0.012
LOCKS = [(0.008, 0.40), (0.016, 0.40)]  # (gain, fraction of original qty)
TRAIL_PCT = 0.006
DD_BRAKE = -0.02
KEEP_SCORE_AT = 0.012
FLAT_BY = datetime(2026, 12, 23, 11, 30, tzinfo=timezone.utc)  # 18:30 WIB


def http(method, url, body=None, auth=False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", UA)
    if data:
        req.add_header("Content-Type", "application/json")
    if auth:
        req.add_header("Authorization", "Bearer " + KEY)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except Exception:
                return e.code, {}
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def load_state():
    if os.path.exists(STATE_FILE):
        return json.load(open(STATE_FILE))
    return {"n": 0, "peak_equity": 0.0, "start_equity": None,
            "position": None, "done": False, "log": []}


def save_state(st):
    tmp = STATE_FILE + ".tmp"
    json.dump(st, open(tmp, "w"), indent=1)
    os.replace(tmp, STATE_FILE)


def candles(pair, interval=15):
    _, j = http("GET", f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval={interval}")
    res = j.get("result", {})
    for k, v in res.items():
        if k != "last":
            return [(float(c[4])) for c in v]  # closes
    return []


def scan():
    """Return ranked [(score, symbol, price, mom1h)] best first."""
    ranked = []
    for sym, pair in UNIVERSE.items():
        closes = candles(pair)
        if len(closes) < 20:
            continue
        price = closes[-1]
        mom1h = price / closes[-5] - 1.0          # 4 x 15m
        mom4h = price / closes[-17] - 1.0         # 16 x 15m
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 16, len(closes))]
        vol = math.sqrt(sum(r * r for r in rets)) or 1e-9
        if mom4h <= 0:
            continue
        ranked.append((mom1h / vol, sym, price, mom1h))
        time.sleep(0.35)  # Kraken public rate limit courtesy
    ranked.sort(reverse=True)
    return ranked


def place_order(st, symbol, side, qty=None, notional=None):
    st["n"] += 1
    tag = f"mf1.{COMMIT8}.{st['n']}"
    body = {"client_order_id": tag, "symbol": symbol, "asset_class": "crypto",
            "side": side, "type": "market", "time_in_force": "gtc"}
    if qty is not None:
        body["qty"] = f"{qty:.8f}".rstrip("0").rstrip(".")
    if notional is not None:
        body["notional"] = f"{notional:.2f}"
    save_state(st)  # persist counter BEFORE sending: no tag reuse after a kill
    status, j = http("POST", API + "/v1/orders", body, auth=True)
    st["log"].append({"t": datetime.now(timezone.utc).isoformat(), "tag": tag,
                      "symbol": symbol, "side": side, "qty": body.get("qty"),
                      "notional": body.get("notional"), "http": status,
                      "resp": json.dumps(j)[:400]})
    save_state(st)
    return status, j


def account():
    _, j = http("GET", API + "/v1/account", auth=True)
    return j


def positions():
    _, j = http("GET", API + "/v1/positions", auth=True)
    items = j.get("items", j.get("positions", [])) if isinstance(j, dict) else j
    return [p for p in items if abs(float(p.get("qty", 0))) > 0]


def tick():
    st = load_state()
    now = datetime.now(timezone.utc)
    acct = account()
    equity = float(acct["equity"])
    if st["start_equity"] is None:
        st["start_equity"] = equity
    st["peak_equity"] = max(st["peak_equity"], equity)
    ret = equity / st["start_equity"] - 1.0
    pos = positions()
    print(f"tick {now.isoformat()} equity={equity:.2f} ret={ret*100:.3f}% "
          f"positions={[(p.get('symbol'), p.get('qty')) for p in pos]} n={st['n']}")

    flat_deadline = now >= FLAT_BY
    brake = equity / st["peak_equity"] - 1.0 <= DD_BRAKE and st["peak_equity"] > st["start_equity"]

    # --- manage an open position -------------------------------------------
    if pos:
        p = pos[0]
        sym = p["symbol"]
        qty = float(p["qty"])
        meta = st.get("position") or {}
        entry = float(p.get("avg_cost") or meta.get("entry_price") or 0)
        closes = candles(UNIVERSE[sym])
        price = closes[-1] if closes else entry
        gain = price / entry - 1.0 if entry else 0.0
        peak = max(meta.get("peak_price", price), price)
        meta.update({"symbol": sym, "entry_price": entry, "peak_price": peak})
        st["position"] = meta
        print(f"  holding {sym} qty={qty} entry={entry} price={price} gain={gain*100:.3f}%")

        sell_frac = 0.0
        reason = ""
        if flat_deadline:
            sell_frac, reason = 1.0, "flat-by-deadline"
        elif brake:
            sell_frac, reason = 1.0, "drawdown-brake"
        elif gain <= STOP_PCT:
            sell_frac, reason = 1.0, "hard-stop"
        elif price / peak - 1.0 <= -TRAIL_PCT and gain > 0:
            sell_frac, reason = 1.0, "trailing-exit"
        else:
            done_locks = meta.get("locks_done", 0)
            if done_locks < len(LOCKS) and gain >= LOCKS[done_locks][0]:
                sell_frac = LOCKS[done_locks][1] / max(1e-9, 1 - sum(l[1] for l in LOCKS[:done_locks]))
                reason = f"profit-lock-{done_locks + 1}"
                meta["locks_done"] = done_locks + 1
        # Market orders fill only against visible ask size and the remainder
        # cancels, so deployment is built by topping up across ticks until
        # the position weight reaches the target.
        weight = qty * price / equity if equity else 0.0
        if (sell_frac == 0 and weight < DEPLOY_FRAC - 0.05
                and not flat_deadline and not brake and gain > STOP_PCT):
            for i in range(4):
                status, j = place_order(st, sym, "buy", notional=equity * 0.21)
                print(f"  TOP-UP {i+1}/4 {sym} weight={weight:.2%} http={status}")
                time.sleep(1)
            save_state(st)
            return
        if sell_frac > 0:
            sell_qty = qty if sell_frac >= 0.999 else qty * sell_frac
            # venue caps one order at 25% of equity: chunk exits at ~20%
            chunk_qty = max(1e-12, equity * 0.20 / price) if price else sell_qty
            remaining = sell_qty
            while remaining > 1e-12:
                this = min(chunk_qty, remaining)
                status, j = place_order(st, sym, "sell", qty=this)
                print(f"  SELL {reason} qty={this} http={status} {json.dumps(j)[:200]}")
                remaining -= this
                time.sleep(1)
            if sell_frac >= 0.999:
                st["position"] = None
        save_state(st)
        return

    # --- flat ---------------------------------------------------------------
    st["position"] = None
    if st["done"] or flat_deadline or brake:
        print("  flat and staying flat (done/deadline/brake)")
        save_state(st)
        return
    if ret >= KEEP_SCORE_AT:
        print(f"  return {ret*100:.2f}% banked; keeping score, no new risk")
        st["done"] = True
        save_state(st)
        return

    ranked = scan()
    for score, sym, price, mom in ranked[:5]:
        print(f"  candidate {sym} score={score:.2f} mom1h={mom*100:.3f}% price={price}")
    if not ranked or ranked[0][3] < 0.0015:
        print("  no coin clears the momentum gate; wait")
        save_state(st)
        return
    score, sym, price, mom = ranked[0]
    per_tranche = equity * DEPLOY_FRAC / TRANCHES
    for i in range(TRANCHES):
        status, j = place_order(st, sym, "buy", notional=per_tranche)
        print(f"  BUY tranche {i+1}/{TRANCHES} {sym} ${per_tranche:.0f} http={status} {json.dumps(j)[:200]}")
        time.sleep(1)
    st["position"] = {"symbol": sym, "entry_price": price, "peak_price": price, "locks_done": 0}
    save_state(st)


if __name__ == "__main__":
    tick()
