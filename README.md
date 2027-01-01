# Opening range breakout bot (Alpaca paper account)

Paper trades strategy A on SPY and QQQ with up to $10,000. It can also run the other strategies from the Algovibes video
["I Doubted the World's #1 Scalper. He Humbled Me."](https://www.youtube.com/watch?v=da0QI0C0eIk)
on an Alpaca **paper** account. The code only knows Alpaca's paper address, so it cannot place real orders.

## Setup

1. Create a free Alpaca account, open a **paper** account that only this bot uses, and generate its API keys.
2. Put this folder in a GitHub repository, including the hidden `.github` folder.
3. In the repository: **Settings > Secrets and variables > Actions > New repository secret**. Add
   `ALPACA_API_KEY` and `ALPACA_SECRET_KEY`. Never put keys in a file.
4. **Actions > Backtest > Run workflow**. It checks the keys first, then shows the results on the run's page.
5. **Trade (paper)** runs on weekdays by itself. To pause it: **Actions > Trade (paper) > ... > Disable workflow**.

After each day, `results/summary.md` and `results/trades.csv` are updated in the repository.

**GitHub's terms.** GitHub says its free machines should not run work unrelated to building or testing the
repository's software. A bot that runs all day is a grey area and GitHub could stop it. Use a public repository:
its minutes are free, while this needs about five times a private one's monthly allowance. Your keys stay
encrypted, but the code, the logs and the paper results are visible to everyone.

### On your own computer or server instead

    pip install -r requirements.txt
    export ALPACA_API_KEY=... ALPACA_SECRET_KEY=...
    python -m orb check
    python -m orb backtest --start 2021-01-01
    python -m orb live          # start before 9:45 New York time; runs until the close

## Testing other markets

**Actions > Scan markets > Run workflow** tests A, B, C, BL and all 216 combinations of the video's switches on any
list of symbols, on Alpaca's history (from 2016). It can take an hour or more. On your own machine:

    python -m orb scan --symbols SPY,QQQ,AAPL --start 2016-01-01

Results are profit per $1 risked, after costs. The days are split in two, so that what looked best in the first part can
be judged on the second. With thousands of combinations some always look good by luck: only trust one that holds up in
the second part too. The video does not name its six exits; the scan uses close, 1R, 2R, 1 ATR, 2 ATR and 3 ATR.

`results/long-scan.md` has 20 symbols from 2016 to 2026. `results/first-scan.md` is the earlier 13-month test, which the long one did not confirm.

## Rules

The first 15 minutes (9:30-9:45 New York) set the range. A 5-minute close outside it is the entry. The stop is the
other side of the range. One trade per direction per day, and everything is closed 2 minutes before the bell.

| | Direction | Candle has the most volume since the range ended | Close beyond yesterday's high/low | Range vs 10-day average | Target |
|---|---|---|---|---|---|
| A | long | | yes | any | same distance as the stop |
| B | both | yes | yes | smaller | 2 x ATR(14), 15-minute bars |
| C | both | yes | | bigger | none: stop or close |
| BL | long | yes | yes | smaller | 2 x ATR(14), 15-minute bars |

B's target comes from the author's reply in the video's comments. `BL` is "the survivor", the long side of B.

### Choices the video leaves open
- **C's exit** is never stated. Here it holds until the stop or the close.
- **Yesterday's high/low** uses regular hours (9:30-16:00).
- **The first candle after the range** counts as the highest volume so far, as there is nothing to compare it with.
- **ATR** uses Wilder's smoothing.

### Differences from the video
- QQQ instead of Nasdaq futures, which Alpaca does not offer.
- The video allows about 13x leverage. Alpaca's limit is 4x, so days with a tight stop risk less than 2%.
- The capital is split equally between every strategy and market. Each risks up to 2% of its own share.
- On Alpaca's free plan, live prices and volume come from one exchange (IEX), a small part of all trading. The
  volume rule will sometimes disagree with the backtest, which uses the full market.

## Slippage and fees

Alpaca's paper account charges neither, so its balance looks better than reality. The bot takes them off in
`results/`: 1 cent per share each way, plus the SEC, FINRA and CAT fees. The fee rates are those of January 2027,
and the backtest applies them to every year. Borrowing costs and dividends are not included.

## Settings

Add these under **Settings > Secrets and variables > Actions > Variables**:

| Name | Default | |
|---|---|---|
| `STRATEGIES` | `A` | any of A, B, C, BL |
| `SYMBOLS` | `SPY,QQQ` | markets to trade |
| `CAPITAL` | `10000` | dollars the bot trades with, even if the account holds more |
| `RISK_PCT` | `2` | % of each share per trade |
| `MAX_LEVERAGE` | `3.8` | |
| `SLIPPAGE_PER_SHARE` | `0.01` | dollars, each way |
| `DATA_FEED` | `iex` | `sip` needs Alpaca's paid data plan |

## If something goes wrong

- **GitHub starts late.** It tries three times each morning. Entries that were missed are skipped, not chased.
- **The run dies.** Stops and targets are stored at Alpaca and keep working. A position left open is closed the next
  time the bot runs.
- **A red run that says COULD NOT CLOSE THE POSITION**: close it in the Alpaca dashboard.

This is a test project, not financial advice.
