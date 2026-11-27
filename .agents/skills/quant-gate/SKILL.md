---
name: quant-gate
description: Coordinate a Quant Lab milestone or independently audit simulation evidence, risk controls and operational readiness before promotion.
---

The orchestrator selects one queue item, checks for duplicates and assigns explicit scope to a lower-cost worker. Read the current gate from `docs/roadmap.md`. Invoke Astra only for an independent, read-only gate judgment. Pass the raw evidence, decisions and acceptance conditions. Return PASS or BLOCK for the named scope, exact findings and missing evidence. Gate findings go back to the owning worker. A passing engineering gate cannot authorize capital.

- **Auditor.** Reconstruct the run from inputs, verify causal signals and fills, challenge universes and split boundaries, fees, spread, liquidity, repeated searches, cherry-picking and unexplained cross-engine differences.
- **Risk.** Review concentration, sizing, correlation, liquidity, drawdown and daily-loss limits by strategy and portfolio. Treat missing limits or unenforced controls as blockers for live operation. Only the user supplies real capital or loss tolerance.
- **Operations.** Measure health, disk/clock, stale feeds, restart and reconciliation against the current runbook. Verify backups and capture refusal behavior in failure drills. Use the paper configuration and keep secrets inaccessible.

The orchestrator updates the queue, status and registry from the judge's findings. Retain the specific approval authority at each lifecycle step. A scheduled job, if later enabled, may research or report only. There is no automatic production deployment.
