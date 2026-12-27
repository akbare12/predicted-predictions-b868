"""Favourite-carry bot for predicted.gg prediction contracts (paper only).

Strategy family B: concentrate in two or three near-certain contracts
(ask 0.94-0.99) from different events and themes, sized to ~70% of paper
equity in total, bought in small tranches. Positions are held; the
only exit is a collapse through 0.85, which says the favourite story
is broken. Steady carry suits a gamma=10 score: small, frequent mark
gains toward $1 settlement, minimal day-to-day variance.

Prices come from Polymarket's public Gamma + CLOB APIs (predicted.gg
sends no quotes). Orders go to predicted.gg with
client_order_id "mf1.<commit8>.<n>" on every race order.

Env: CT_API_KEY, RACE_COMMIT8, optional PREDICTED_API_URL,
START_N, TARGET_FRAC, DRY_RUN=1, SCAN_ONLY=1.
Stdlib only. Never commit the API key.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "favourite-carry-b868"
PRICE_LO = 0.94
PRICE_HI = 0.99
EXIT_BELOW = 0.85
MAX_SPREAD = 0.04
PICKS = 3
TARGET_FRAC = float(os.environ.get("TARGET_FRAC", "0.70"))
TRANCHE_FRAC = 0.055  # per order, well under the 25% single-order cap
MIN_VOLUME = 1000.0


def http_json(url, key=None, payload=None, method=None, retryable=None):
    if retryable is None:
        retryable = payload is None
    headers = {"Accept": "application/json", "User-Agent": UA,
               "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    verb = method or ("POST" if payload is not None else "GET")
    try:
        import requests  # urllib truncates chunked replies behind some proxies
    except ImportError:
        requests = None
    last = None
    for attempt in range(4):
        try:
            if requests is not None:
                resp = requests.request(verb, url, headers=headers,
                                        json=payload, timeout=30)
                if resp.status_code >= 400:
                    raise RuntimeError(f"HTTP {resp.status_code} {url}: "
                                       f"{resp.text[:300]}")
                return resp.json()
            data = None if payload is None else json.dumps(payload).encode()
            req = Request(url, data=data, headers=headers, method=verb)
            with urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except RuntimeError:
            raise
        except HTTPError as exc:
            raise RuntimeError(f"HTTP {exc.code} {url}: "
                               f"{exc.read().decode(errors='replace')[:300]}") from exc
        except Exception as exc:  # flaky connection: retry reads, never orders
            last = exc
            if not retryable:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed: {last}")


def symbol_for(slug, side, token):
    suffix = f"_{side}.POLYMARKET"
    name = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    room = 64 - len(suffix)
    if len(name) > room:
        digest = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()[:8].upper()
        name = f"{name[:room - 9].rstrip('_')}_{digest}"
    return name + suffix


def open_symbols(key):
    out, cursor = {}, ""
    while True:
        path = "/v1/instruments?asset_class=prediction&resolution_status=open&limit=500"
        if cursor:
            path += f"&cursor={quote(cursor, safe='')}"
        page = http_json(API + path, key)
        for item in page.get("items", []):
            if item.get("tradable") and not item.get("close_only"):
                out[item["symbol"]] = item
        cursor = page.get("next_cursor") if page.get("has_more") else ""
        if not cursor:
            return out


def gamma_markets(wanted=None):
    """Polymarket markets by predicted.gg symbol, most traded first.

    Gamma carries bestBid/bestAsk for the YES token; the NO side is the
    mirror (bid = 1 - yes_ask, ask = 1 - yes_bid). Pages load in
    parallel: the listed set is small and favourites are liquid.
    """
    from concurrent.futures import ThreadPoolExecutor

    def page(offset):
        url = ("https://gamma-api.polymarket.com/markets?active=true&closed=false"
               f"&order=volume24hr&ascending=false&limit=100&offset={offset}")
        return http_json(url)

    found = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        pages = list(pool.map(page, range(0, 1000, 100)))
    for markets in pages:
        for m in markets:
            tokens = m.get("clobTokenIds") or []
            if isinstance(tokens, str):
                tokens = json.loads(tokens)
            if not m.get("slug") or len(tokens) != 2:
                continue
            yes_bid = float(m.get("bestBid") or 0)
            yes_ask = float(m.get("bestAsk") or 0)
            if not (0 < yes_bid < yes_ask < 1):
                continue
            events = m.get("events") or [{}]
            event_id = str(events[0].get("id") or m["slug"])
            try:
                ends = datetime.fromisoformat(
                    str(m.get("endDate", "")).replace("Z", "+00:00")).timestamp()
            except ValueError:
                ends = 0.0
            sides = (("YES", yes_bid, yes_ask),
                     ("NO", 1 - yes_ask, 1 - yes_bid))
            for (side, bid, ask), token in zip(sides, tokens):
                found[symbol_for(m["slug"], side, token)] = {
                    "token": token, "event": event_id, "ends": ends,
                    "bid": bid, "ask": ask,
                    "volume": float(m.get("volume24hr") or 0),
                    "question": m.get("question", "")[:90],
                }
    return found


def candidates(key):
    listed = open_symbols(key)
    markets = gamma_markets(set(listed))
    rows = []
    usable = {s: markets[s] for s in listed if s in markets
              and markets[s]["volume"] >= MIN_VOLUME}
    print(f"listed={len(listed)} priced={len(usable)}")
    now = time.time()
    for sym, m in usable.items():
        bid, ask = m["bid"], m["ask"]
        if not (PRICE_LO <= ask <= PRICE_HI):
            continue
        if ask - bid > MAX_SPREAD or m["ends"] < now + 3600:
            continue
        # Prefer liquid, tight, mid-band favourites ending inside ~3 weeks:
        # carry to settlement is the return, stale long-dated marks are not.
        days = (m["ends"] - now) / 86400
        score = (math.log10(m["volume"] + 1) - 8 * (ask - bid)
                 - 0.02 * max(0.0, days - 21) - 2.0 * abs(ask - 0.965))
        rows.append({**m, "symbol": sym, "bid": bid, "ask": ask,
                     "event": listed[sym].get("event_id") or m["event"],
                     "days": days, "score": score})
    rows.sort(key=lambda r: r["score"], reverse=True)
    picks, seen_events, seen_themes = [], set(), []
    stop = {"WILL", "THE", "2026", "2027", "2028", "YES", "NO", "POLYMARKET"}
    for row in rows:
        if row["event"] in seen_events:
            continue
        # Theme dedup: two Cuba or two ceasefire contracts are one bet,
        # however the venue splits their event ids.
        theme = {t[:4] for t in row["symbol"].split(".")[0].split("_")
                 if len(t) >= 4 and t not in stop and not t.isdigit()}
        if any(len(theme & old) >= 1 and
               any(len(t) >= 4 for t in theme & old) and
               (theme & old) - {"WILL", "THRO", "BEFO", "DECE"}
               for old in seen_themes):
            continue
        seen_events.add(row["event"])
        seen_themes.append(theme)
        picks.append(row)
        if len(picks) >= PICKS:
            break
    return picks, rows


def account_and_positions(key):
    acct = http_json(API + "/v1/account", key)
    pos = http_json(API + "/v1/positions", key)
    held = {}
    for item in pos.get("items", []):
        qty = float(item.get("qty") or 0)
        if qty > 0:
            held[item["symbol"]] = {"qty": qty, "qty_text": str(item["qty"])}
    return acct, held


class Orders:
    def __init__(self, key, commit8):
        self.key, self.commit8 = key, commit8
        self.n = int(os.environ.get("START_N", "0"))

    def send(self, body):
        self.n += 1
        body["client_order_id"] = f"mf1.{self.commit8}.{self.n}"
        if os.environ.get("DRY_RUN") == "1":
            print("DRY", json.dumps(body))
            return {"order": {"status": "dry"}}
        resp = http_json(API + "/v1/orders", self.key, body)
        order = resp.get("order", resp)
        print(f"order {body['client_order_id']} {body['side']} {body['symbol']} "
              f"status={order.get('status')} filled={order.get('filled_qty')}")
        return resp


def main() -> int:
    key = os.environ.get("CT_API_KEY", "").strip()
    commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
    if not key:
        print("CT_API_KEY missing", file=sys.stderr)
        return 2
    picks, rows = candidates(key)
    print(f"candidates={len(rows)} picks={len(picks)}")
    for p in picks:
        print(f"  {p['symbol']} ask={p['ask']:.3f} bid={p['bid']:.3f} "
              f"vol24={p['volume']:.0f} ends_in={p['days']:.1f}d {p['question']}")
    if os.environ.get("SCAN_ONLY") == "1":
        for r in rows[:15]:
            print(f"  alt {r['symbol']} ask={r['ask']:.3f} vol24={r['volume']:.0f} "
                  f"ends_in={r['days']:.1f}d")
        return 0
    if not re.fullmatch(r"[0-9a-f]{8}", commit8):
        print("RACE_COMMIT8 must be 8 hex chars", file=sys.stderr)
        return 2
    if len(picks) < 2:
        print("fewer than 2 favourite contracts; not trading", file=sys.stderr)
        return 1

    acct, held = account_and_positions(key)
    equity = float(acct.get("equity") or 0)
    print(f"equity={equity:.2f} cash={acct.get('cash')} held={list(held)}")
    orders = Orders(key, commit8)
    by_symbol = {p["symbol"]: p for p in picks}

    # Exit rule first: a held favourite collapsing under 0.85 is sold whole.
    for sym, pos in list(held.items()):
        row = by_symbol.get(sym)
        if row and row["bid"] < EXIT_BELOW:
            orders.send({"symbol": sym, "asset_class": "prediction",
                         "side": "sell", "type": "market", "qty": pos["qty_text"],
                         "time_in_force": "gtc"})
            held.pop(sym)

    per_pick = equity * TARGET_FRAC / len(picks)
    for pick in picks:
        sym = pick["symbol"]
        have = held.get(sym, {}).get("qty", 0.0) * pick["ask"]
        remaining = per_pick - have
        while remaining > equity * 0.01:
            notional = min(remaining, equity * TRANCHE_FRAC)
            orders.send({"symbol": sym, "asset_class": "prediction",
                         "side": "buy", "type": "market",
                         "notional": f"{notional:.2f}", "time_in_force": "gtc"})
            remaining -= notional
            time.sleep(1.2)
    acct, held = account_and_positions(key)
    print(f"after equity={acct.get('equity')} cash={acct.get('cash')} "
          f"positions={ {s: p['qty'] for s, p in held.items()} }")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
