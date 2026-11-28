# Kraken spot strategy scorecard

## Breakout regime and exit tests

Three changes were frozen at `7a9abaf` before any new score was opened. Each was compared to the original 20-hour entry and 10-hour exit in its own previously unscored BTC/USD window. All scheduled hourly candles were present. Each wallet started at $1,000 with a fixed $100 stake. Stress includes a 0.8% fee per fill plus a 0.10% adverse price adjustment per side. Returns below are dollar P&L. [Fill autopsy](breakout-fill-autopsy.md) · [Preregistration](../hypotheses/breakout-followup.json)

| Change and 2026 dates (UTC, exclusive end) | Trades | Parent gross | Variant gross | Parent stressed net | Variant stressed net | Passive stressed net | Decision |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Close above SMA200, Jan 1–Apr 1 | 17 | +$4.45 | +$5.88 | −$42.39 | −$24.78 | −$23.91 | Reject |
| Trailing 3× ATR14 exit, Apr 1–May 16 | 19 | +$0.57 | +$0.66 | −$31.84 | −$33.55 | +$13.91 | Reject |
| Exit after 48 hours, May 16–Jul 1 | 10 | −$3.02 | −$1.20 | −$20.99 | −$19.19 | −$27.55 | Reject |

Cash returned $0 throughout. The SMA and ATR modifications added $1.43 and $0.09 of gross P&L respectively to already gross-positive controls. Each variant failed the frozen after-cost criteria. The exit trials changed which subsequent signals could fill when the wallet was occupied. Cross-row comparisons include different market periods. The prospective holdout remains unused. [SMA200](breakout-followup-filter.json) · [ATR exit](breakout-followup-atr.json) · [48-hour exit](breakout-followup-time.json)

As a post-run sensitivity, holding the native quantities, fills and 0.10% price stress fixed and substituting a hypothetical 0.10% fee per fill gives −$0.93 for SMA200, −$6.94 for ATR and −$5.20 for 48 hours. This changes only the fee charged on each stressed fill. The account fee tier is unknown and the original gate used the preregistered 0.8% fee.

## Paired breakout study

The latest experiment changed the breakout entry window and retained the same 10-hour exit. Both variants ran on each identical sample. All rows below include 0.8% modeled fees per fill. Validation combines trades across four separately funded segments. Its return denominator is $4,000 and its drawdown is the worst segment's hourly peak-to-trough decline.

| Period and breakout | Trades | Wins | Win rate | Profit factor | Wallet return | Max marked drawdown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2024 diagnostic, 20h | 96 | 24 | 25.00% | 0.335 | −12.35% | 12.52% |
| 2024 diagnostic, 72h | 49 | 13 | 26.53% | 0.393 | −5.64% | 6.13% |
| 2025 validation, 20h | 108 | 14 | 12.96% | 0.122 | −4.76% | 6.48% |
| 2025 validation, 72h | 48 | 6 | 12.50% | 0.174 | −1.95% | 2.47% |

The extra 10 bp of adverse execution on each side brought the validation returns to −5.30% for the parent, −2.19% for the challenger and −0.13% for a $100 BTC holding plus cash. The challenger lost $1.30 on its simulated fills before costs, then incurred $76.79 of fees and $9.60 of adverse price adjustments. It was rejected. The timestamp-only amendment retained 6,448 of 8,760 validation hours. The 2024 diagnostic used fixed rules, the 2025 validation was preregistered, and a final independent holdout remains unused. [Audited comparison](donchian-entry-72-amendment-1.json)

### Coverage and costs

The 2025 breakout archive contains 8,751 of 8,760 hourly opens. Nine hours are absent, in January, August and November. The single-contiguous-segment rule and its warm-up excluded another 2,303 observed hours, leaving 6,448 scored hours (73.6%). Entire stretches either side of gaps fell outside the comparison. If outages or the omitted stretches coincide with particular market conditions, the return and risk estimates can change. The study did not establish the direction of that bias. [Frozen source clock](../hypotheses/iteration-data.json) · [Segment selection](../hypotheses/donchian-entry-72-amendment-1.json)

The 0.8% per side was a flat fee assumption for market orders. On November 27, 2026 Kraken Pro listed 0.40% maker and 0.80% taker for its Tier 1 standard spot schedule. Kraken changed its schedule in July 2026, so applying today's rate to earlier years tests current cost economics. The account's actual tier and historical fees have not been verified. The additional 0.10% each side in the stressed result is a separate adverse price assumption. The runner holds the simulated fills fixed when calculating that sensitivity. [Kraken Pro fees](https://www.kraken.com/pro/fees) · [Effective date](https://support.kraken.com/articles/cross-platform-fee-tier-changes)

## Earlier feasibility runs

The three hourly BTC/USD strategies lost money after modeled fees in the same historical smoke test. Donchian 20/10 lost the least and had the smallest marked drawdown of the three. In a separate two-pair pilot, NFI closed one profitable BTC/USDT trade and trailed its passive BTC/ETH basket.

| Strategy and sample | Closed trades | Wins / losses | Win rate | Profit factor | Net P&L | Wallet return | Peak marked drawdown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SMA 24/48 (`BtcTrend`), hourly smoke | 9 | 1 / 8 | 11.11% | 0.029925 | −$20.49 | −2.0487% | 2.0644% |
| Donchian 20/10 (`DonchianBreakout`), hourly smoke | 6 | 0 / 6 | 0.00% | 0 | −$15.98 | −1.5978% | 1.5978% |
| Bollinger/RSI (`BandReversion`), hourly smoke | 8 | 1 / 7 | 12.50% | 0.000532 | −$29.24 | −2.9239% | 2.9239% |
| NFI X8 `v18.0.322`, five-minute pilot | 1 | 1 / 0 | 100.00% | Undefined | +2.34436 USDT | +0.02344% | 1.1314% |

**Hourly BTC/USD smoke.** October 30, 2026 02:00 UTC through the November 27 00:00 UTC candle open. Each run began with $1,000 and used a $100 fixed stake and at most one open position. The close counts include one forced exit for SMA. Cash ended at $1,000 (0%). A $100 passive BTC position plus $900 cash ended at $977.37 (−2.2625%) and fully invested passive BTC ended at $773.75 (−22.6254%). SMA and Donchian finished above the $100 passive benchmark. All three fell short of cash. This was a fixed-rule engineering sample with no independent out-of-sample evaluation. [Hourly experiment record](hourly-candidates.json)

**NFI BTC/USDT and ETH/USDT pilot.** July 9, 2026 00:00 UTC through the September 30 23:55 UTC candle open. Cash ended at 10,000 USDT (0%). Passive BTC returned +32.2861%, passive ETH +51.6987%, and the equal-weight basket +41.9924% (14,199.24 USDT). The run used long-only Kraken spot, a static two-pair list, a 10,000 USDT wallet, six configured sizing slots, at most two concurrent positions, dynamic stake sizing and limit orders. Pinned X8 uses 5-minute signals, higher-timeframe pair inputs (15m, 1h, 4h, 1d), BTC context (5m and 4h), custom exits and position adjustment. The recorded BTC position used a scalp entry, one add and one final exit. ETH contributed zero trades. The pinned revision postdates this retrospective sample, and the pilot had one close, no independent holdout, no cost stress and no repeat run. The audit found all three fills on observed trading candles. Actual limit fills at the simulated sizes remain unverified. [NFI experiment record](nfi-feasibility.json)

Profit factor is the sum of positive closed-trade P&L divided by the absolute sum of negative closed-trade P&L, using the trade export’s quote currency after modeled fees. When the loss denominator is zero, profit factor is undefined. Win rate is wins divided by all closed trades. Peak marked drawdown is the largest percentage drop from peak liquidation equity, including open inventory and an assumed exit fee, sampled at hourly closes for the smoke and five-minute closes for NFI. Passive benchmarks entered at the first executable open and liquidated at the last evaluated open. Both studies modeled 0.8% per side and omitted spread, slippage, depth and impact. Local engine ZIP hashes, per-trade P&L and the archived-candle mark and benchmark calculations were checked against the linked experiment records.

The strategy sources reviewed for the MACD/BB, MACD/ADX, EMA, grid, DCA, market-making and arbitrage ideas remain source research. Their review produced no comparable execution evidence. [Strategy source catalog](../../docs/strategy-sources.md)

## Learning and forward observation

The NFI replay held inventory at 18.24% of five-minute closes and had one completed position. Its bullish-period benchmark used the entire wallet. The engine ran through the period, but the available evidence does not identify which upstream filters explain the low participation. The single falling-market SMA and band pilots also provide too few trades to isolate whipsaw or persistent downtrends as causes. Any retest of these two strategies needs a separately specified regime hypothesis and fresh evaluation data.

The three paper strategies use fixed rules on completed hourly candles. SMA compares 24- and 48-hour mean closes. Donchian compares the current close with prior high and low channels. BandReversion uses the 20-bar mean and standard deviation of typical price, Wilder RSI(14) and a mean exit. All three gate signals on positive volume. NFI also uses deterministic rules. FreqAI and LightGBM have not been trained or deployed. The research workflow retrieves past hypotheses, costs, failed trials and audit outcomes from hash-linked JSON lessons. A researcher can propose one change and an independent reviewer checks the evidence before promotion.

At 08:15 UTC on November 27, 2026, read-only inspection of all three Ubuntu paper ledgers found zero open and zero closed trades. The ledger start times were 07:39 UTC for SMA and 08:00 UTC for the other two. All three workers had fresh heartbeats. Overfitting and forward degradation remain unresolved. The breakout study already shows weak returns before costs and large losses after fees in the selected 2025 segments. The queued diagnostic will attribute the breakout losses using the existing fills before proposing another parameter trial. [Research queue](../../agents/queue.json)
