# H001 · BTC/USD hourly trend

**Purpose.** A fixed rule should let two reviewers reconstruct a signal using only candles closed at the decision time, then reproduce the simulated trade with the same engine. The economic hypothesis for later testing is that persistent price moves can compensate for whipsaw losses and round-trip costs.

The moving-average rule family has a published history in equity indices. Time-series momentum has also been studied in diversified futures at longer horizons. Neither sample establishes an edge for an hourly Kraken spot strategy. [Brock, Lakonishok and LeBaron (1992)](https://doi.org/10.1111/j.1540-6261.1992.tb04681.x) · [Moskowitz, Ooi and Pedersen (2012)](https://doi.org/10.1016/j.jfineco.2011.11.003)

**Initial trial.** Use one predetermined parameter set, BTC/USD, UTC hourly bars, long or cash, one open position and an explicit fee on entry and exit. No parameter search. Score engineering success by input identity, causal signals and reproducible executions. Preserve losses and zero-trade runs. Registry and experiment records identify exact parameters, execution behavior and observed results.

**Falsification in a later research gate.** Compare against cash, BTC buy-and-hold for the same dates and a passive position with matched capital at risk. Pre-register multiple chronological regimes before inspection, lock time splits and fee assumptions, record every search, reserve a final holdout and forward-test with public quotes. Expect turnover, sideways markets, opening gaps and execution costs to be material failure modes. Annualized inference from the initial rolling sample would be unreliable.
