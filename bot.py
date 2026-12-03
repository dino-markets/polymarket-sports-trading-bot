#!/usr/bin/env python3
"""Polymarket sports trading bot.

Reads sportsbook and Polymarket prices from the dino.markets odds API, removes
each sportsbook's margin to get a fair price, and prints the games where
Polymarket is at least --min-gap points away from it. With --trade it buys the
sides Polymarket prices below fair, capped by --stake and --max-orders.

Without --trade it only reads prices. Python 3.9+ and the standard library for
the table; --trade needs Python 3.11+ and `pip install polymarket-client`.
"""

import argparse
import datetime
import json
import os
import statistics
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.dino.markets/v2/odds"
VENUE = "polymarket"
VENUE_NAME = "Polymarket"
LEDGER = "orders.json"

# The fair price is built from sportsbooks only, so prediction markets and
# betting exchanges are left out of it.
NOT_SPORTSBOOKS = {
    "kalshi", "polymarket", "polymarket_us", "limitless", "fanaticsmarkets",
    "betfair_ex_eu", "betfair_ex_uk", "smarkets", "matchbook",
}


def fetch(league, market, key, cursor=None):
    params = {"league": league, "markets": market}
    if cursor:
        params["cursor"] = cursor
    request = urllib.request.Request(
        API + "?" + urllib.parse.urlencode(params),
        headers={"Authorization": "Bearer " + key, "User-Agent": "dino-markets-trading-bot"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        try:
            message = json.load(error).get("message", "")
        except ValueError:
            message = ""
        sys.exit(f"dino.markets answered {error.code} for league '{league}': {message}")
    except urllib.error.URLError as error:
        sys.exit(f"Could not reach dino.markets: {error.reason}")


def main_market(book, market):
    for m in book.get("markets", []):
        if m.get("key") == market and m.get("period") == "game" and m.get("main"):
            return m
    return None


def implied(book, market):
    """Side -> implied probability (1 / decimal price) for one book."""
    m = main_market(book, market)
    out = {}
    for o in (m or {}).get("outcomes", []):
        price = float(o["price"])
        if price <= 1:
            return {}
        out[o.get("side") or o["name"]] = 1 / price
    return out


def fair_price(event, market, sides):
    """Median of each sportsbook's no-margin probability, scaled to sum to 1."""
    per_side = {side: [] for side in sides}
    books = 0
    for book in event.get("books", []):
        if book["key"] in NOT_SPORTSBOOKS:
            continue
        probs = implied(book, market)
        if set(probs) != set(sides):
            continue
        total = sum(probs.values())
        for side, p in probs.items():
            per_side[side].append(p / total)
        books += 1
    if books == 0:
        return {}, 0
    medians = {side: statistics.median(values) for side, values in per_side.items()}
    total = sum(medians.values())
    return {side: m / total for side, m in medians.items()}, books


def scan(events, market, min_books):
    rows = []
    for event in events:
        venue = next((b for b in event.get("books", []) if b["key"] == VENUE), None)
        m = main_market(venue, market) if venue else None
        if not m or len(m.get("outcomes", [])) < 2:
            continue
        quotes = implied(venue, market)
        fair, books = fair_price(event, market, list(quotes))
        if books < min_books:
            continue
        game = f"{event['away']['name']} at {event['home']['name']}"
        for o in m["outcomes"]:
            side = o.get("side") or o["name"]
            rows.append({
                "game": game,
                "start": event["start_time"][:16].replace("T", " "),
                "live": bool(event.get("live")),
                "side": o["name"],
                "price": quotes[side],
                "fair": fair[side],
                "gap": (fair[side] - quotes[side]) * 100,
                "books": books,
                "market_id": o.get("market_id"),
            })
    return rows


def print_table(rows):
    header = ["Game", "Starts (UTC)", "Side", VENUE_NAME, "Fair", "Gap", "Books"]
    lines = [[
        r["game"],
        r["start"] + (" live" if r["live"] else ""),
        r["side"],
        f"{r['price']:.3f}",
        f"{r['fair']:.3f}",
        f"{r['gap']:+.1f}",
        str(r["books"]),
    ] for r in rows]
    widths = [max(len(row[i]) for row in [header] + lines) for i in range(len(header))]
    for row in [header] + lines:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())


def load_ledger():
    try:
        with open(LEDGER) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_ledger(ledger):
    with open(LEDGER, "w") as f:
        json.dump(ledger, f, indent=2)


def open_client():
    key = os.environ.get("POLYMARKET_PRIVATE_KEY")
    if not key:
        sys.exit("--trade needs POLYMARKET_PRIVATE_KEY (and POLYMARKET_WALLET if your funds sit in another wallet).")
    try:
        from polymarket import SecureClient
    except ImportError:
        sys.exit("--trade needs Polymarket's SDK: pip install polymarket-client (Python 3.11+).")
    return SecureClient.create(private_key=key, wallet=os.environ.get("POLYMARKET_WALLET") or None)


def place(client, row, stake):
    """Buy `stake` dollars of one outcome, never paying above the price we saw.

    Fill-and-kill: whatever does not fill at once is cancelled, so the bot
    leaves no resting orders behind.
    """
    return client.place_market_order(
        token_id=row["market_id"],
        side="BUY",
        amount=f"{stake:.2f}",
        max_price=f"{row['price']:.3f}",
        order_type="FAK",
    )


def trade(rows, args):
    """Buy each side the venue prices below fair, once per market."""
    ledger = load_ledger()
    picks = []
    for r in rows:
        if r["gap"] < args.min_gap:
            continue  # the venue is dearer than fair: nothing to buy
        if r["live"]:
            reason = "game is in play"
        elif not r["market_id"]:
            reason = "no market id in the answer"
        elif r["market_id"] in ledger:
            reason = "already bought in an earlier run"
        else:
            picks.append(r)
            continue
        print(f"skip  {r['side']} ({r['game']}): {reason}")
    picks = picks[:args.max_orders]
    if not picks:
        print("Nothing to buy.")
        return
    client = open_client()
    for r in picks:
        label = f"{r['side']} at {r['price']:.3f} or better, ${args.stake:.2f} ({r['game']})"
        # Written before the order goes out: if the run dies mid-order, the
        # next run skips this market instead of buying it twice.
        ledger[r["market_id"]] = {"side": r["side"], "game": r["game"], "price": round(r["price"], 4),
                                  "stake": args.stake, "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                                  "result": "sent"}
        save_ledger(ledger)
        try:
            answer = place(client, r, args.stake)
            ledger[r["market_id"]]["result"] = str(answer)
            print(f"buy   {label}: {answer}")
        except Exception as error:  # the venue refused, or nothing was on offer at that price
            ledger[r["market_id"]]["result"] = f"failed: {error}"
            print(f"fail  {label}: {error}")
        save_ledger(ledger)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--league", default="nba",
                        help="dino.markets league values, comma separated (default: nba)")
    parser.add_argument("--market", default="moneyline",
                        help="moneyline, or moneyline_3way for soccer (default: moneyline)")
    parser.add_argument("--min-gap", type=float, default=5.0,
                        help="smallest gap to act on, in points of probability (default: 5)")
    parser.add_argument("--min-books", type=int, default=3,
                        help="sportsbooks needed to trust a fair price (default: 3)")
    parser.add_argument("--pages", type=int, default=1,
                        help="pages of up to 100 games to read per league, 1 credit each (default: 1)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    parser.add_argument("--trade", action="store_true",
                        help=f"place real orders on {VENUE_NAME} with your own account")
    parser.add_argument("--stake", type=float, default=5.0, help="dollars per order (default: 5)")
    parser.add_argument("--max-orders", type=int, default=3, help="most orders in one run (default: 3)")
    args = parser.parse_args()

    key = os.environ.get("DINO_API_KEY")
    if not key:
        sys.exit("Set DINO_API_KEY first. Get a free key at https://dino.markets/signup/")

    rows = []
    for league in [name.strip() for name in args.league.split(",") if name.strip()]:
        cursor = None
        for _ in range(args.pages):
            answer = fetch(league, args.market, key, cursor)
            rows += scan(answer.get("events", []), args.market, args.min_books)
            cursor = answer.get("next_cursor")
            if not cursor:
                break

    rows = [r for r in rows if abs(r["gap"]) >= args.min_gap]
    rows.sort(key=lambda r: -abs(r["gap"]))
    if args.json:
        print(json.dumps(rows, indent=2))
    elif rows:
        print_table(rows)
    else:
        print(f"No {VENUE_NAME} price is {args.min_gap:g}+ points from the sportsbook fair price right now.")
    if args.trade:
        print()
        trade(rows, args)


if __name__ == "__main__":
    main()
