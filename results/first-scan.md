# Strategy scan

13 symbols, 2025-12-10 to 2026-12-31. First part: before 2026-06-24. Second part: from then on. Numbers are profit per $1 risked after slippage and fees, with the number of trades.

| Strategy | All symbols | t | First part | Second part | Before costs | Flip test |
|---|---|---|---|---|---|---|
| A | -0.006 (1226) | -0.2 | +0.011 (645) | -0.026 (581) | +0.008 | -0.022 |
| B | +0.023 (950) | +1.2 | +0.031 (484) | +0.014 (466) | +0.038 | -0.025 |
| C | +0.028 (1058) | +0.9 | +0.018 (542) | +0.039 (516) | +0.039 | -0.024 |
| BL | -0.012 (484) | -0.4 | +0.025 (263) | -0.056 (221) | +0.004 | +0.014 |

## By symbol

| Symbol | A | B | C | BL |
|---|---|---|---|---|
| AAPL | +0.003 (93) | -0.031 (72) | -0.056 (77) | -0.034 (44) |
| AMD | +0.057 (101) | +0.027 (65) | -0.060 (82) | +0.042 (35) |
| AMZN | +0.018 (92) | +0.020 (71) | +0.017 (71) | +0.039 (38) |
| GOOGL | +0.005 (87) | +0.051 (71) | +0.022 (79) | +0.113 (32) |
| IWM | -0.087 (99) | -0.096 (78) | +0.020 (99) | -0.165 (35) |
| JPM | -0.058 (83) | +0.024 (77) | -0.001 (73) | -0.058 (37) |
| META | -0.080 (84) | -0.122 (73) | +0.051 (65) | -0.171 (27) |
| MSFT | -0.001 (82) | +0.009 (65) | +0.155 (64) | -0.010 (30) |
| NVDA | -0.032 (85) | +0.050 (68) | +0.148 (72) | -0.012 (29) |
| QQQ | +0.062 (115) | +0.130 (86) | +0.113 (89) | -0.007 (50) |
| SPY | +0.003 (117) | +0.174 (81) | +0.002 (128) | -0.007 (43) |
| TSLA | -0.004 (86) | -0.043 (65) | +0.088 (76) | -0.061 (32) |
| XOM | -0.001 (102) | +0.064 (78) | -0.082 (83) | +0.097 (52) |

## Best combinations of the first part, and what they did next

2370 symbol and rule combinations had at least 20 trades in the first part. The best 20 then averaged **+0.020** in the second part, against +0.007 for all of them.

| Symbol | Rules | First part | Second part |
|---|---|---|---|
| META | both, record volume, beyond yesterday, big range, exit 1ATR | +0.163 (20) | +0.039 (24) |
| QQQ | both, record volume, beyond yesterday, small range, exit 1ATR | +0.164 (47) | -0.006 (39) |
| SPY | short, record volume, beyond yesterday, exit 1ATR | +0.161 (35) | +0.139 (37) |
| AMZN | long, big range, exit 1ATR | +0.158 (26) | -0.124 (32) |
| GOOGL | long, record volume, small range, exit 3ATR | +0.259 (35) | +0.016 (29) |
| QQQ | short, record volume, beyond yesterday, exit 1ATR | +0.146 (30) | +0.135 (33) |
| SPY | short, record volume, beyond yesterday, exit 2ATR | +0.281 (35) | +0.182 (37) |
| JPM | long, big range, exit 1ATR | +0.123 (26) | +0.017 (23) |
| SPY | both, record volume, beyond yesterday, small range, exit 2ATR | +0.263 (39) | +0.091 (42) |
| SPY | both, record volume, beyond yesterday, exit 2ATR | +0.178 (78) | +0.044 (75) |
| META | both, record volume, beyond yesterday, big range, exit 2ATR | +0.179 (20) | -0.015 (24) |
| AMZN | long, record volume, exit 1ATR | +0.111 (54) | -0.038 (57) |
| TSLA | short, beyond yesterday, exit 1ATR | +0.102 (52) | -0.057 (40) |
| GOOGL | long, record volume, small range, exit 2ATR | +0.190 (35) | -0.009 (29) |
| QQQ | both, record volume, beyond yesterday, exit 1ATR | +0.104 (75) | +0.039 (63) |
| GOOGL | long, small range, exit 1ATR | +0.129 (49) | -0.054 (48) |
| META | both, record volume, beyond yesterday, big range, exit 1R | +0.265 (20) | -0.040 (24) |
| QQQ | both, record volume, beyond yesterday, small range, exit 2ATR | +0.199 (47) | +0.046 (39) |
| GOOGL | long, record volume, small range, exit 1R | +0.238 (35) | +0.071 (29) |
| AMZN | long, record volume, exit 2ATR | +0.149 (54) | -0.067 (57) |

Data: 1-minute bars from https://github.com/Salvonix/intraday-quant (data branch). Slippage 1 cent a share each way for ETFs and 0.01% for stocks, plus SEC, FINRA and CAT fees.
