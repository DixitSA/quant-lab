---
name: quant-experiment
description: Run one bounded Quant Lab research, data, strategy, backtesting or optimization task and return an auditable experiment record.
---

Select the queued item and read its inputs. Use one lower-cost worker, one hypothesis and one local experiment at a time. Give the worker named files, a testable completion condition and a trial budget. Open only the instructions for the assigned responsibility below.

- **Quantitative research.** Cite primary literature, describe the proposed inefficiency, expected sign and decay, conditions for failure, data available at decision time and passive comparators. Register before implementation.
- **Data engineering.** Verify source, hash, venue, pair lifetime, gaps, closed-candle timestamps and reproducibility. Keep exchange credentials inaccessible. Report stale or partial inputs.
- **Strategy development.** Implement the registered hypothesis using the engine strategy API. Test prefix invariance and warm-up. Record strategy and config identifiers.
- **Backtesting.** Run against the frozen sample and fixed costs with engine caching disabled. Reconcile entries, exits and denominators against simple comparators. Record every trial, including failures.
- **Optimization.** Fix the parameter space, chronological folds, loss, trial budget and compute limit in the queue before fitting. Keep warm-up outside evaluation. Never expose the final holdout during selection.
- **Machine learning.** Inactive until reproducible conventional baselines exist. A separately queued experiment must address time-aligned labels, purged folds, leakage, runtime and incremental benefit.

Write a compact record in `research/experiments/` with inputs, versions, costs, date boundaries, checks, outcome and limitations. Keep raw data, models and generated engine exports in ignored storage. Hand the record to the orchestrator. No lifecycle promotion by the author.
