# Polymarket sports trading bot

A Polymarket trading bot for sports. It compares each Polymarket game price with the fair price from up to 70 sportsbooks, prints the games where Polymarket is 5 points or more away, and can buy the underpriced side with your own Polymarket account.

One Python file. Prices come from the [dino.markets](https://dino.markets) odds API, which returns sportsbook and Polymarket prices for the same game in one request. The step by step guide is at https://dino.markets/guides/polymarket-sports-trading-bot/

## What it prints

```
$ python3 bot.py --league nba,nfl --min-gap 4
Game                                      Starts (UTC)      Side                   Polymarket  Fair   Gap   Books
Denver Broncos at New York Jets           2026-12-13 18:00  Denver Broncos         0.660       0.600  -6.0  46
Houston Texans at Washington Commanders   2026-12-13 18:00  Washington Commanders  0.500       0.451  -4.9  46
Tampa Bay Buccaneers at Baltimore Ravens  2026-12-13 18:00  Tampa Bay Buccaneers   0.490       0.444  -4.6  46
New Orleans Saints at Carolina Panthers   2026-12-13 18:00  Carolina Panthers      0.750       0.707  -4.4  46
Kansas City Chiefs at Cincinnati Bengals  2026-12-13 18:00  Kansas City Chiefs     0.520       0.476  -4.4  46
```

Output of 2 December 2026.

- **Polymarket** is the price of one share that pays $1 if that side wins.
- **Fair** is the sportsbook price with the bookmaker margin removed (see below).
- **Gap** is Fair minus Polymarket, in points of probability. A positive gap means Polymarket sells that side for less than the sportsbooks think it is worth. A negative gap means it is dearer.
- **Books** is how many sportsbook sites the fair price was built from. A brand's sites in different countries count separately.

## Run it

You need Python 3.9 or newer and a dino.markets API key. The Free plan gives 1,000 credits a month with no card, and one run costs 1 credit per league. Get a key at https://dino.markets/signup/

```bash
git clone https://github.com/dino-markets/polymarket-sports-trading-bot
cd polymarket-sports-trading-bot
export DINO_API_KEY=your-api-key
python3 bot.py
```

With no options it reads the NBA and prints gaps of 5 points or more.

## Options

| Option | Default | What it does |
|---|---|---|
| `--league` | `nba` | League values, comma separated: `nba,nfl,nhl,ncaab`. The full list is at https://dino.markets/odds |
| `--market` | `moneyline` | `moneyline`, or `moneyline_3way` for soccer |
| `--min-gap` | `5` | Smallest gap to print and trade, in points |
| `--min-books` | `3` | Sportsbooks needed before a fair price is trusted |
| `--pages` | `1` | Pages of up to 100 games to read per league, 1 credit each |
| `--json` | off | Print JSON in place of the table |
| `--trade` | off | Place real orders (next section) |
| `--stake` | `5` | Dollars per order |
| `--max-orders` | `3` | Most orders in one run |

## Trading

Without `--trade` the bot only reads prices. With it, the bot buys each side whose gap is `--min-gap` or more, which means Polymarket is cheaper than fair.

```bash
pip install polymarket-client        # Polymarket's own SDK, Python 3.11 or newer
export POLYMARKET_PRIVATE_KEY=0x...  # the key that signs for your Polymarket account
export POLYMARKET_WALLET=0x...       # the wallet address on your Polymarket profile
python3 bot.py --league nba,nfl --trade --stake 5 --max-orders 3
```

What an order is:

- A buy of `--stake` dollars of that side, at the price in the table or better. Fees come on top.
- Fill and kill. Whatever does not fill at once is cancelled, so no order is left resting on the book.
- One order per market. Each order is written to `orders.json`, next to `bot.py`, before it is sent. A market recorded there as bought is skipped on later runs. So is one whose answer never came back, because that order may have gone through: check your account, then remove its entry to let the bot try again. A market where nothing was bought is tried again on the next run.

What it skips: games in play and sides where Polymarket is dearer than fair. It never sells.

Trade once on polymarket.com first, so that wallet is funded and approved for trading. The bot does not set that up.

Your private key stays on your computer. Polymarket's SDK signs each order with it locally and sends only the signed order. dino.markets receives your dino.markets API key and nothing else.

The order step is new. Start with the default $5 stake. Each order prints `bought`, `none` or `check`, and `orders.json` keeps the same record.

## How the fair price is built

1. For each sportsbook, turn every decimal price into a probability (1 divided by the price). These add up to more than 1. The extra is the bookmaker's margin.
2. Divide each probability by the book's total, so the book adds up to exactly 1.
3. Take the median across all sportsbooks for each side, then scale the sides to add up to 1.

Prediction markets and betting exchanges are left out of the fair price, so it comes from sportsbooks only.

## Limits

- The gap and the price cap do not include Polymarket fees or the cost of moving money in and out.
- A big gap is sometimes a stale price or news one side has not caught up with. dino.markets reads Polymarket about every 10 seconds and sportsbooks every 30 seconds to 5 minutes.
- Sportsbooks can be wrong. A fair price from many books is a good estimate, and no more than that.
- You can lose money. This is a tool, not advice.

## Kalshi

The same bot for Kalshi: https://github.com/dino-markets/kalshi-sports-trading-bot

## License

MIT
