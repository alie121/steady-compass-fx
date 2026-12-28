"""Steady Compass FX live bot for predicted-forex-week-01.

Runs on the entrant's own machine against https://api.predicted.gg.
Environment:
  CT_API_KEY    predicted.gg agent API key (never committed)
  MF_COMMIT8    first 8 hex chars of the submitted commit, for mf1 tags
  STATE_PATH    state file path (default: state.json beside this file)
  PREDICTED_API_URL  override API base (default https://api.predicted.gg)

Usage: python3 bot.py [--once] [--dry-run] [--interval 300]
Every race order carries client_order_id mf1.<commit8>.<seq> with a
monotonic seq persisted in the state file, so retries are idempotent.
"""

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strategy as st

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
KRAKEN = "https://api.kraken.com/0/public"
HERE = os.path.dirname(os.path.abspath(__file__))


def log(msg):
    print(f"{datetime.now(timezone.utc).isoformat()} {msg}", flush=True)


class Client:
    """predicted.gg REST client. Prefers curl (robust through proxies),
    falls back to urllib. Retries reuse the same client_order_id."""

    def __init__(self, api_key):
        self.key = api_key
        self.use_curl = subprocess.run(["which", "curl"], capture_output=True).returncode == 0

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        last = None
        for attempt in range(5):
            try:
                if self.use_curl:
                    cmd = ["curl", "-sS", "-X", method, "-w", "\n%{http_code}",
                           "-H", f"Authorization: Bearer {self.key}",
                           "-H", "Content-Type: application/json",
                           "-H", "User-Agent: steady-compass-fx/1.0"]
                    if data is not None:
                        cmd += ["--data-binary", "@-"]
                    cmd.append(API + path)
                    p = subprocess.run(cmd, input=data, capture_output=True, timeout=60)
                    out = p.stdout.decode(errors="replace")
                    if p.returncode != 0 or "\n" not in out:
                        raise RuntimeError(p.stderr.decode(errors="replace")[:200])
                    payload, _, code = out.rpartition("\n")
                    return int(code), json.loads(payload) if payload.strip() else {}
                req = urllib.request.Request(API + path, data=data, method=method, headers={
                    "Authorization": f"Bearer {self.key}",
                    "Content-Type": "application/json",
                    "User-Agent": "steady-compass-fx/1.0",
                })
                with urllib.request.urlopen(req, timeout=60) as r:
                    payload = r.read()
                    return r.status, json.loads(payload) if payload else {}
            except Exception as exc:  # transport error: retry with backoff
                last = exc
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"{method} {path} failed: {last}")


def kraken_json(path):
    for attempt in range(4):
        try:
            p = subprocess.run(["curl", "-sS", KRAKEN + path], capture_output=True, timeout=60)
            d = json.loads(p.stdout)
            if not d.get("error"):
                return d["result"]
        except Exception:
            pass
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"kraken {path} failed")


def fetch_prices():
    pairs = ",".join(st.PAIRS.values())
    result = kraken_json(f"/Ticker?pair={pairs}")
    by_pair = {}
    for key, v in result.items():
        by_pair[key] = (float(v["b"][0]) + float(v["a"][0])) / 2
    prices = {}
    for symbol, pair in st.PAIRS.items():
        for key, mid in by_pair.items():
            if key.replace("Z", "") == pair or key == pair:
                prices[symbol] = mid
    return prices


def fetch_closes():
    closes = {}
    today = datetime.now(timezone.utc).date()
    for symbol, pair in st.PAIRS.items():
        result = kraken_json(f"/OHLC?pair={pair}&interval=1440")
        rows = [v for k, v in result.items() if k != "last"][0]
        # Drop the still-forming current UTC day candle.
        complete = [float(r[4]) for r in rows
                    if datetime.fromtimestamp(r[0], timezone.utc).date() < today]
        closes[symbol] = complete
    return closes


class Bot:
    def __init__(self, dry_run=False):
        self.dry = dry_run
        self.commit8 = os.environ.get("MF_COMMIT8", "00000000")
        self.state_path = os.environ.get("STATE_PATH", os.path.join(HERE, "state.json"))
        self.state = self._load_state()
        key = os.environ.get("CT_API_KEY", "")
        self.client = Client(key) if key else None

    def _load_state(self):
        try:
            return json.load(open(self.state_path))
        except Exception:
            return {"seq": 0, "session": None, "anchor_equity": None,
                    "slice": 0, "slice1_at": None, "halted": False,
                    "stops": {}, "stopped_out": [], "attempts": {}}

    def save(self):
        if self.dry:
            return
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.state, f, indent=2)
        os.replace(tmp, self.state_path)

    def next_tag(self):
        self.state["seq"] += 1
        return f"mf1.{self.commit8}.{self.state['seq']}"

    def order(self, symbol, side, qty, effect, otype="market", stop=None, limit=None):
        body = {"client_order_id": self.next_tag(), "symbol": symbol,
                "asset_class": "fx", "side": side, "type": otype,
                "time_in_force": "gtc", "qty": str(qty), "position_effect": effect}
        if stop is not None:
            body["stop_price"] = f"{stop:.5f}"
        if limit is not None:
            body["limit_price"] = f"{limit:.5f}"
        if self.dry:
            log(f"DRY order {body}")
            return 0, {}
        status, resp = self.client.call("POST", "/v1/orders", body)
        log(f"order {symbol} {side} qty={qty} {effect} {otype} -> {status} "
            f"{json.dumps(resp)[:220]}")
        self.save()
        return status, resp

    def cancel(self, order_id):
        if self.dry or not order_id:
            return
        status, resp = self.client.call("DELETE", f"/v1/orders/{order_id}")
        log(f"cancel {order_id} -> {status}")

    def account(self):
        _, resp = self.client.call("GET", "/v1/account")
        return resp

    def positions(self):
        _, resp = self.client.call("GET", "/v1/positions")
        items = resp.get("positions") or resp.get("items") or []
        out = {}
        for p in items:
            qty = float(p.get("qty") or p.get("quantity") or 0)
            if p.get("side") == "short":
                qty = -abs(qty)
            if qty:
                out[p["symbol"]] = qty
        return out

    def flatten(self, positions, reason):
        log(f"flatten ({reason}): {positions}")
        for symbol, oid in list(self.state["stops"].items()):
            self.cancel(oid)
        self.state["stops"] = {}
        for symbol, qty in positions.items():
            self.order(symbol, "sell" if qty > 0 else "buy", abs(qty), "close")
        self.save()

    def cycle(self):
        now = datetime.now(timezone.utc)
        session, phase = st.phase_at(now)
        if phase == "closed":
            log("market closed / outside sessions; idle")
            return
        if self.state["session"] != session:
            self.state.update({"session": session, "anchor_equity": None, "slice": 0,
                               "slice1_at": None, "halted": False, "stops": {},
                               "stopped_out": [], "attempts": {}})
            log(f"new session {session}")
        acct = self.account()
        equity = float(acct["equity"])
        if self.state["anchor_equity"] is None:
            unreal = float(acct.get("unrealized_pnl") or 0)
            self.state["anchor_equity"] = equity - unreal
            log(f"anchor equity {self.state['anchor_equity']:.2f}")
        anchor = self.state["anchor_equity"]
        day_ret = equity / anchor - 1
        positions = self.positions()
        log(f"session {session} phase {phase} equity {equity:.2f} day {day_ret*100:.3f}% "
            f"positions {positions}")

        if phase == "flatten":
            if positions:
                self.flatten(positions, "scheduled")
            return
        if self.state["halted"]:
            if positions:
                self.flatten(positions, "halted")
            return
        if day_ret >= st.PROFIT_LOCK or day_ret <= st.DRAWDOWN_GUARD:
            log(f"lock/guard hit at {day_ret*100:.3f}%")
            self.state["halted"] = True
            self.flatten(positions, "lock/guard")
            return

        prices = fetch_prices()
        # Detect stop-outs: a pair we held with a resting stop is now flat.
        for symbol in list(self.state["stops"]):
            if symbol not in positions and symbol not in self.state["stopped_out"]:
                self.state["stopped_out"].append(symbol)
                log(f"{symbol} stopped out; no re-entry this session")
                del self.state["stops"][symbol]

        if phase != "enter":
            return
        start, _, _ = st.session_window(session)
        ny_now = now.astimezone(st.NEW_YORK)
        if self.state["slice"] == 0 and ny_now >= start.replace(hour=18, minute=0):
            self.state["slice"] = 1
            self.state["slice1_at"] = now.isoformat()
        elif self.state["slice"] == 1:
            slice1 = datetime.fromisoformat(self.state["slice1_at"])
            late_start = slice1.astimezone(st.NEW_YORK) > start.replace(hour=19, minute=45)
            if ny_now >= start.replace(hour=20, minute=0) or (
                    late_start and (now - slice1).total_seconds() >= 900):
                self.state["slice"] = 2
        if self.state["slice"] == 0:
            log("waiting for first entry slice")
            return
        fraction = 0.6 if self.state["slice"] == 1 else 1.0

        closes = fetch_closes()
        signals = {s: st.blend_signal(closes[s]) for s in st.PAIRS}
        weights = st.target_weights(signals)
        log(f"signals { {s: round(v,3) for s,v in signals.items()} } "
            f"weights { {s: round(v,4) for s,v in weights.items()} } slice {self.state['slice']}")

        for symbol, weight in weights.items():
            if symbol in self.state["stopped_out"]:
                continue
            price = prices.get(symbol)
            if not price:
                continue
            target_notional = weight * equity * fraction
            held_qty = positions.get(symbol, 0.0)
            held_notional = held_qty * st.usd_per_unit(symbol, price)
            delta = target_notional - held_notional
            if held_qty and target_notional and (held_qty > 0) != (target_notional > 0):
                self.cancel(self.state["stops"].pop(symbol, None))
                self.order(symbol, "sell" if held_qty > 0 else "buy", abs(held_qty), "close")
                continue
            if abs(delta) < max(1500.0, 0.15 * abs(target_notional)):
                self._maybe_stop(symbol, held_qty, price)
                continue
            attempts = self.state["attempts"].get(symbol, 0)
            if attempts >= 8:
                continue
            self.state["attempts"][symbol] = attempts + 1
            qty = st.qty_for_notional(symbol, price, delta)
            if qty <= 0:
                continue
            effect = "open" if held_qty == 0 or (held_qty > 0) == (delta > 0) else "close"
            self.order(symbol, "buy" if delta > 0 else "sell", qty, effect)
        self.save()

    def _maybe_stop(self, symbol, held_qty, price):
        if not held_qty or symbol in self.state["stops"]:
            return
        long = held_qty > 0
        stop = price * (1 - st.STOP_MOVE) if long else price * (1 + st.STOP_MOVE)
        limit = stop * (1 - 0.0015) if long else stop * (1 + 0.0015)
        status, resp = self.order(symbol, "sell" if long else "buy", abs(held_qty),
                                  "close", otype="stop_limit", stop=stop, limit=limit)
        oid = (resp.get("order") or {}).get("id") or resp.get("order_id")
        if status in (200, 201, 202) and oid:
            self.state["stops"][symbol] = oid
            self.save()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--interval", type=int, default=300)
    args = ap.parse_args()
    bot = Bot(dry_run=args.dry_run)
    while True:
        try:
            bot.cycle()
        except Exception as exc:
            log(f"cycle error: {exc}")
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
