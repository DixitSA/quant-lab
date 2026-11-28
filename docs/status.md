# Status

**Public release preparation · November 28, 2026.** The independently initialized portfolio checkout has its own GPL-3.0 license, public-facing documentation, CI and redacted research inputs. Use its branch for release. The GitHub repository remains private and empty. [Release handoff and résumé wording](public-release.md)

## November 27, 2026

**Unattended research is active on jarvis.** Revision `9e4fc58` runs a persistent hourly public-data collector and an event-driven review timer. At 08:54:53 UTC on November 27 it captured 720 closed Kraken BTC/USD candles and registered `calm-exposure-v1` before its first scoring hour at 09:00 UTC. Screening matures December 11 at 09:00 UTC, with evaluation on the following successful poll. It starts with zero scored hours and zero passing candidates. A second invocation preserved the cohort and observations. Both user timers are enabled with login lingering, and their one-shot services exited 0. The next scheduled ticks were 09:00 UTC for review and 09:05 UTC for capture. The 09:00 New York Telegram digest preview included research progress. All three existing paper workers retained their original processes with zero restarts.

Hourly research and reporting use zero model calls. The separate review worker uses the existing ChatGPT login at research gates. A real isolated Luna proposal and Astra review completed, and the production idle check made zero calls. After independent qualification, 84-day shadow monitoring continues automatically. Degradation returns the system to fresh challenger research. The search is limited to the protocol’s approved BTC spot rule families. No outcome establishes guaranteed profitability. Local suite 47/47, target staging 19/19, on-host systemd verification and independent simulation gate passed. [Operations](research-operations.md) · [Frozen protocol](../research/hypotheses/continuous-spot.json)

**Breakout autopsy and decision.** The saved 2025 fills split into 20 identical entries, 28 later overlapping entries and 60 entries skipped by the 72-hour rule. The skipped group lost $166.60 after stress. Delays cost $42.27 relative to taking the earlier entries. Six delayed winners became losers. With only six stressed challenger winners, volume, volatility and SMA200 comparisons support exploratory descriptions. [Fill autopsy](../research/experiments/breakout-fill-autopsy.md)

The three follow-up comparisons were frozen before scoring (rules `7a9abaf`, runner `8cffc7d`). The SMA200 filter, ATR14 trailing exit and 48-hour exit were rejected on their distinct previously unscored 2026 BTC/USD windows. All three complete historical replays reconciled on their first attempt. The 32-test suite passed and nine research lessons verified. Breakout tuning is paused. The next queued research task is a spot volatility-regime hypothesis. Paper operations continue under the deployed rules. [Results, cost sensitivity and data coverage](../research/experiments/strategy-scorecard.md)

**Breakout tuning.** The 72-hour BTC/USD breakout challenger was rejected. The original complete-calendar proposal at `c04058f` was inconclusive on source coverage. The timestamp-only amendment at `fb7e964` reserved 73 warm-up hours, then retained 6,448 of 8,760 hours across the four 2025 validation segments. The independent Astra judge approved execution and passed the resulting evidence. Five paired uncached native replays succeeded on the first attempt. The challenger reduced turnover by 55.5% and beat its parent on all four segments. Under execution stress it lost 2.19%, versus a 5.30% loss for its parent, a 0.13% loss for the same $100 passive BTC stake plus cash, and 0% for cash. These dates are now seen. The final holdout remains unused. The 25-test suite and five memory lessons verified. [All hypotheses and metrics](../research/experiments/strategy-scorecard.md) · [Experiment](../research/experiments/donchian-entry-72-amendment-1.json) · [Research memory](../agents/memory/2026-11-27-donchian-entry-72-amendment-1.json)

**Forward observations.** At 08:15 UTC on November 27, a read-only query on jarvis returned three fresh heartbeats, zero open and zero closed trades in each paper ledger. The SMA ledger began at 07:39 UTC, and the other two at 08:00 UTC. Each service was active and had zero systemd restarts. Next research item is to attribute the breakout losses using the saved fills before spending another strategy trial. The candidate filter described in the experiment lesson requires fresh validation data and independent review.

**Parallel paper deployment.** Revision `eaaf3aa` runs three independent $1,000 paper wallets on jarvis. The original BtcTrend process and ledger were retained. DonchianBreakout and BandReversion started under separate enabled systemd units with separate SQLite databases and locks. Each of the three workers logged dry-run mode and a fresh heartbeat. Telegram accepted the combined report; its systemd service exited 0. One timer covers all three at 09:00 America/New_York. The first comparison marked each wallet as starting after the report day. The host's existing workloads were preserved.

The same three strategy classes were compared in one uncached Freqtrade historical batch. All three underperformed cash on the H001 sample. The NFI BTC/ETH study was a separate offline historical experiment. The 19-test local suite passed, including candidate causality and report isolation, and all three candidate tests passed on target. See the [three-strategy result](../research/experiments/hourly-candidates.json), [NFI pilot](../research/experiments/nfi-feasibility.json), [strategy source catalog](strategy-sources.md) and [retrieval research](retrieval-research.md). The deploy and evidence gates passed for simulation only.

## Initial Ubuntu deployment

**Initial deployment.** The guarded paper worker is running on the intended Ubuntu 26.04 machine as a native systemd user service. Docker was absent. The user's existing uv and lingering user manager support the pinned Python 3.12 runtime. The deployed source revision is `e4617b1`. Freqtrade 2026.10 / CCXT 4.5.94 logged dry-run mode and a current RUNNING heartbeat. Three focused reporter tests also passed on target. A point-in-time sample reported 238 MB worker memory, zero service restarts and 85 GB free disk. The existing workloads continue alongside the paper bot.

The one-shot Telegram service uses the existing XLTD digest's verified private chat via account-private files. Telegram confirmed the first send, systemd recorded success, and the enabled persistent timer showed 2026-11-27 14:00 UTC (09:00 New York) as its next activation. Confirmation refers to API acceptance. The message covers the preceding UTC day's closed trades and realized USD P&L plus current positions and heartbeat. The first report had zero closed trades and no open positions. Native setup and recovery procedures are in [operations](operations.md). Recovery with an open paper position and the first timer-triggered delivery are outstanding observations. The original container recovery gate is specific to Compose.

**Research memory.** Use `python scripts/memory.py recall` when beginning a hypothesis and `check-trial` for a proposed experiment. H001 is the first verified lesson. The decision and its evidence survive the conversation. The memory and Telegram additions passed the 13-test local suite and independent Astra review.

## Original Windows simulation milestone

**Gate 0 passed. Gate 1 passed for native Windows simulation.** The independent Astra judge reviewed the architecture, then reviewed the paper safety, replay and restart evidence. The Ubuntu deployment gate is open pending access to the designated host. The guarded paper worker was stopped after the drill. Strategy lifecycle is **Backtested**. No live authorization exists.

## What is runnable

The project pins Freqtrade 2026.10, Python 3.12, a uv lock and an official Linux amd64-compatible image digest. The sole strategy is a long-only 24/48-hour SMA crossover. Kraken public OHLC capture, validated archive/restore, exact dataset replay, benchmark reporting, a paper-only launcher, persistent SQLite and CLI health work locally. The repository includes the [upstream comparison](research.md), [architecture](architecture.md), [operations](operations.md), two repo-local Codex skills and a bounded task queue.

## Evidence

| Check | Result |
| --- | --- |
| Dependency resolution | Installed 82 packages in a Windows project venv, Freqtrade 2026.10, CCXT 4.5.94, CPython 3.12.10. `uv lock --check` resolved 84 across the lock targets. `uv pip check` reported all installed packages compatible. |
| Critical suite | `python -m unittest discover -s tests -v` passed 8/8. Covered forming candles and provenance, gaps/duplicates/nonfinite values, hash tampering, archive round-trip, the actual endpoint row count, guarded launch, heartbeat freshness and strategy prefix invariance. |
| Real public sample | Kraken returned 721 BTC/USD hourly records. Dropped the forming bar and froze 720 consecutive closes with UTC open timestamps from 2026-10-28 01:00 through 2026-11-27 00:00. Archive creation and restore resolved the same snapshot ID. Portable archive `data/h001-kraken.zip` SHA-256 `ad1ceef23f27f70d4b4e95f8d87e2c9a328c0fdc0798436200adcc69a3c71998`. |
| Execution replay | 49 warm-up candles; requested evaluation from 2026-10-30 02:00 through 2026-11-27 00:00 UTC. Two independent uncached Freqtrade runs returned identical full trade and result hashes. Result SHA-256 `e45c507c6e9a873b2bd7c5544d51f13e576108303db3216d20e169238db39a82`. [Machine record](../research/experiments/h001-initial.json) |
| Outcome | Nine simulated trades, $1,000 initial wallet, $100 stake. Ended at $979.51266604 after a modeled 0.008 fee each side. Cash ended at $1,000, $100 passive BTC plus cash at $977.37456, and fully invested BTC at $773.74563. Spread, slippage and liquidity impact were unmodeled. No holdout or parameter search. |
| Paper startup/restart | Two distinct processes (142680, 147660) reached RUNNING against public Kraken. Each health check passed. SIGINT triggered engine cleanup. SQLite integrity passed twice. Both had bot start `2026-11-27 01:45:13.323752` UTC; worker startup advanced from `01:45:13.844201` to `04:55:38.082538`. Zero paper trades at both checks. A separate copy of the stopped ledger retained both values, zero trades and `integrity_check=ok`. |
| Container and workflows | Compose v5.8.0 accepted the manifest with `config --quiet`. Docker Hub reported the pinned Linux amd64 image. Both repo-local skills passed the installed Skill Creator validator. |

## Integration findings

Kraken returned one more row than the published 720-record description suggested. The loader accepts 720 closed rows plus the forming hour, validates continuity, and rejects a stale final timestamp. Freqtrade schema validation rejected an explicit disabled Telegram block without credentials. The supported config now omits both RPC integrations and the launcher rejects adding either. Both defects were found during actual integration.

## Items identified in the initial milestone

1. Run the [Ubuntu restore drill](operations.md) and measure memory/disk/CPU on target. Check stale-feed behavior and reconcile a simulated open position across restart. Native heartbeat health measures the latest RUNNING heartbeat; it can remain fresh for up to 180 seconds after the process exits.
2. Retain the local dataset archive separately when moving or backing up the project. Frozen candles are exact; engine replay currently consults Kraken's public market metadata, so changed exchange precision or trade limits can change a future result.
3. Freeze a longer point-in-time archive and pre-register chronological walk-forward and holdout evaluation. Add measured spread, slippage and liquidity stress before judging a strategy. The current sample and nine trades provide no basis for an allocation.
4. Before any live work, review eligibility including state and employer restrictions, tax reporting, independent risk enforcement, incident response, secret isolation and capital limits with the user. Development has no account permissions.

GitHub is private and empty by request. All source and session records are local. [Queue](../agents/queue.json)
