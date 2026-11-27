# Donchian breakout fill autopsy

The 72-hour entry rule improved stressed P&L by **$124.33** across the four saved 2025 segments. It avoided **$166.60** of net losses from unmatched 20-hour trades and gave back **$42.27** on later entries into overlapping positions. Both rules still lost money. [Paired replay](donchian-entry-72-amendment-1.json)

| Saved fills | Trades | Gross P&L | Fee-only net | Stressed net | Stressed wins / losses |
| --- | ---: | ---: | ---: | ---: | ---: |
| Same entry and exit under both rules, per rule | 20 | +$14.13 | −$17.98 | −$22.00 | 5 / 15 |
| Overlapping trades, 20-hour entry | 28 | +$27.23 | −$17.79 | −$23.42 | 7 / 21 |
| Overlapping trades, later 72-hour entry | 28 | −$15.43 | −$60.10 | −$65.69 | 1 / 27 |
| 20-hour entries with zero 72-hour overlap | 60 | −$59.13 | −$154.66 | −$166.60 | 1 / 59 |
| 20-hour total | 108 | −$17.78 | −$190.43 | −$212.02 | 13 / 95 |
| 72-hour total | 48 | −$1.30 | −$78.09 | −$87.69 | 6 / 42 |

The 28 delays ranged from 1 to 47 hours, with an 8-hour median. Under stress, six prior winners became losers, one stayed a winner and 21 losses stayed losses. Fee-only results show seven wins turned into losses, one held and 20 losses stayed losses. The largest stressed reversal was a **+$3.52** 20-hour trade from December 2 at 14:00 UTC. Waiting 13 hours gave **−$2.23** on the same exit. The best fully skipped winner earned **+$0.31** stressed on a March 4 entry. The best retained winner earned **+$5.26** on an April 21 entry under both rules. Among skipped losses, median loss was **−$0.96 gross** across 55 trades and **−$2.74 stressed** across 59. The December 17 trade was worst in both models at **−$4.30 gross** and **−$6.06 stressed**. [Fill calculations](breakout-fill-autopsy.json)

Exact / overlapping / unmatched 20-hour counts were **2 / 6 / 11** in Q1, **9 / 10 / 19** in Q2, **4 / 8 / 15** in Q3 and **5 / 4 / 15** in Q4. There were zero unmatched 72-hour trades. Matching reserves exact entries first, then pairs strictly overlapping holding intervals in entry order, once per trade per fold. Independent wallet state can affect which signals fill. Modelled costs are 0.8% per fill and a further 0.10% adverse price per side for stress. [Fill calculations](breakout-fill-autopsy.json)

| Decision-time features, classified by stressed outcome | n | Signal UTC 00–07 / 08–15 / 16–23 | Median prior ATR24 | Close at or above SMA200 / observed | Volume ≥2× prior mean |
| --- | ---: | ---: | ---: | ---: | ---: |
| 20-hour retained winners | 12 | 3 / 6 / 3 | 0.466% | 7 / 11 | 8 / 12 |
| 20-hour retained losers | 36 | 12 / 14 / 10 | 0.456% | 28 / 35 | 21 / 36 |
| 20-hour skipped winner | 1 | 0 / 0 / 1 | 1.545% | 1 / 1 | 1 / 1 |
| 20-hour skipped losers | 59 | 11 / 30 / 18 | 0.499% | 25 / 57 | 23 / 59 |
| 72-hour winners | 6 | 2 / 1 / 3 | 0.330% | 5 / 6 | 6 / 6 |
| 72-hour losers | 42 | 13 / 11 / 18 | 0.479% | 35 / 40 | 31 / 42 |

The proposed 1.8% ATR hurdle exceeded the prior ATR24 on every saved entry. All six stressed 72-hour winners had prior ATR24 below 0.5%. The time and volume bins describe these fills, with small winner counts and substantial overlap between winners and losers. ATR24 uses the 24 hours before the decision candle and scales by the prior close. SMA200 includes the decision close. Volume uses the decision candle divided by the preceding 20-hour mean. Archive gaps left SMA200 unavailable for four 20-hour entries and two 72-hour entries. These observations argue against using the proposed hurdle or choosing a new threshold from the same data. [Feature definitions, full buckets and trade ranges](breakout-fill-autopsy.json)

The four 2025 replay ZIPs and trade lists matched their recorded hashes. The recomputed ledgers reconciled gross, fee-only and stressed P&L by fold. This audit reads archived data and saved fills only. The selected segments are exploratory for any successor, and the final holdout remains unused.
