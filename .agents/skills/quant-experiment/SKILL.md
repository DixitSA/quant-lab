---
name: quant-experiment
description: Run one bounded Quant Lab research, data, strategy, backtesting or optimization task and return an auditable experiment record.
---

Select the queued item and read its inputs. Use one lower-cost worker, one hypothesis and one local experiment at a time. Give the worker named files, a testable completion condition and a trial budget. Open only the instructions for the assigned responsibility below.

1. Run `python scripts/memory.py recall "H001"`, substituting the relevant hypothesis or topic. Read matching lessons and their evidence before choosing the next trial.
2. Pre-register the proposed trial with `hypothesis_id`, `trial`, `reason` and a measurable `acceptance` in a JSON file under `research/hypotheses/` before evaluation. Copy the prior `trial` fields, then update the inputs that actually changed. Use the frozen dataset or manifest ID, exact evaluation window or split manifest ID, strategy source digest, and pinned engine/config/cost assumptions. Supply `new_evidence` with a repository-relative `path` and `sha256` only when a new experiment record justifies repeating the same inputs. Run `python scripts/memory.py check-trial <proposal.json>` before starting. Keep deliberate identical engineering replays within one trial record.

- **Quantitative research.** Cite primary literature, describe the proposed inefficiency, expected sign and decay, conditions for failure, data available at decision time and passive comparators. Register before implementation.
- **Data engineering.** Verify source, hash, venue, pair lifetime, gaps, closed-candle timestamps and reproducibility. Keep exchange credentials inaccessible. Report stale or partial inputs.
- **Strategy development.** Implement the registered hypothesis using the engine strategy API. Test prefix invariance and warm-up. Record strategy and config identifiers.
- **Backtesting.** Run against the frozen sample and fixed costs with engine caching disabled. Reconcile entries, exits and denominators against simple comparators. Record every trial, including failures.
- **Optimization.** Fix the parameter space, chronological folds, loss, trial budget and compute limit in the queue before fitting. Keep warm-up outside evaluation. Never expose the final holdout during selection.
- **Machine learning.** Inactive until reproducible conventional baselines exist. A separately queued experiment must address time-aligned labels, purged folds, leakage, runtime and incremental benefit.

Write a compact JSON record in `research/experiments/` with the pre-registration link, inputs, versions, costs, date boundaries, checks, outcome and limitations. Keep raw data, models and engine exports in ignored storage. Add a dated JSON lesson to `agents/memory/`, following `2026-11-27-h001-smoke.json`. Capture what happened, what remains untested, the next change and its acceptance condition. Compute the evidence SHA-256 with `python -c "from scripts.memory import ROOT, evidence_digest; print(evidence_digest(ROOT, 'research/experiments/<record>.json'))"`. The hash normalizes CRLF to LF so the link survives Windows and Linux checkouts. Run `python scripts/memory.py verify` and hand both records to the orchestrator. For corrections, add a new lesson that cites the prior lesson ID in its context and preserve the original evidence.

Keep the final holdout outside selection and memory inputs. A human or independent reviewer must authorize its single logged use for a frozen candidate and record the evidence and date for lifecycle promotion in the registry. The memory check establishes input differences and evidence identity. The reviewer decides whether the change or new evidence warrants a trial or promotion. Live authorization remains with the user.

## Iterating on a discovered strategy

Track the upstream source, license, frozen parent revision and local modifications. State why the change might earn money after costs, which observation would contradict it and what can be known at signal time. Use a research-only challenger. Leave the running paper version pinned so its forward history remains interpretable.

1. Choose one change to an entry, exit, sizing or filter rule. Name the unchanged control, the family of related trials and its cumulative budget. Count failures and abandoned variants. A new filename or a small parameter change still belongs to the same family.
2. Freeze and commit the proposal before reading performance. Specify the eligible data, warm-up, calendar folds, cost scenarios, matched exposure benchmarks, minimum observations and pass criteria. Give an independent Astra judge the proposal before execution. Preserve the verdict and the revision it reviewed.
3. Compare parent and challenger under identical execution assumptions. Save each fold, net results under cost stress, trade counts and drawdowns. Attribute any improvement to changes in turnover, exposure or trade outcomes when the evidence permits it. An improvement over a losing parent can still fail the cash or passive benchmark.
4. Record the decision and the strongest contrary evidence in project memory. Tag evaluated periods as seen for this strategy family. Later ideas informed by those results are exploratory on those dates. Require new evidence before another parameter trial and reserve fresh chronological data for confirmation.
5. Queue one bounded follow-up. A failed trial may justify a diagnostic or stopping the family. A passing result may justify an independently approved, separately versioned forward comparison with its own paper ledger. Each forward run starts with explicit stopping rules. Production promotion requires separate user authorization.
