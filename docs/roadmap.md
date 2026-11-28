# Milestones and decision rights

| Phase | Exit evidence | Implementation boundary |
| --- | --- | --- |
| 0 · Architecture | Dated shortlist, environment inspection, upstream version/license review, independent architecture judgment | Select a single engine and venue |
| 1 · Paper foundation | Immutable public sample, validated candles, reference strategy, two matching Freqtrade replays, guarded dry-run, persistent state, local visibility and a restart drill on target | A smoke experiment measures plumbing |
| 2 · Research platform | Pre-registered, chronological train/validation windows, walk-forward with burn-in and purging when labels overlap, sealed final holdout, passive/cash/simple benchmarks, cost and parameter stress results | Introduce additional libraries only against a measured need |
| 3 · Automated research | Deduplicated bounded queue, role-specific handoffs, independent audit records, enforced experiment budgets and reproducible reports | Invoke agents on demand |
| 4 · Adaptive research | Simple baseline established, reproducible improvement across regimes, forward comparison, feasible CPU budget | Evaluate ML, ensembles, regime classification |
| 5 · Production review | Independent portfolio limits and circuit breakers, duplicate-order/partial-fill and outage reconciliation, restore and rollback drills, monitoring, compliance/tax and security review, written approval | Separate user-approved live configuration and limits |

## Strategy registry

Proposed → Implemented → Backtested → Independently Validated → Paper Trading → Eligible for Review → Approved for Live Trading → Retired. Record a human or independent reviewer, linked evidence and date at each change. Operational smoke testing can exercise a candidate without promoting its research status. A failed or inconclusive hypothesis stays in the registry. The user alone authorizes live use.

## Scientific acceptance

Record dataset membership, delistings where applicable, UTC boundaries, warm-up, execution timing, order sizing, fee per side, spread, slippage, liquidity and financing assumptions. Choose trials and evaluation rules before using validation data. Record the number of trials, overlapping datasets, correlations, parameter neighborhoods, costs under stress, effective sample size and all failed trials. Use additional dates/assets/regimes until there is real coverage. Label each type of fill and each unmodeled cost. Run engine lookahead/recursive diagnostics and independent chronological-prefix checks. Reserve the final holdout for a frozen candidate and log its single authorized use.

Report net and benchmark-relative return, meaningful annualization, Sharpe/Sortino/Calmar assumptions, maximum drawdown and duration, expectancy, profit factor, win rate, average win/loss, completed trades, turnover, exposure, costs, by-regime results, sensitivity and out-of-sample degradation. Label undefined statistics and short samples. Forward performance and independent risk review are separate requirements.
