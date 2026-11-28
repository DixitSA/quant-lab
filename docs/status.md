# Engineering and research status

This portfolio snapshot covers milestones recorded through November 2026. Its results describe historical simulations and a paper deployment.

| Capability | Evidence |
| --- | --- |
| Reproducible research | Two uncached Freqtrade replays of the frozen H001 inputs produced identical trade digests. [Experiment](../research/experiments/h001-initial.json) |
| Strategy evaluation | A slower BTC breakout reduced turnover and lost 2.19% under modeled costs across four validation segments. Cash was flat. Three subsequent preregistered changes failed their separate after-cost tests. [Scorecard](../research/experiments/strategy-scorecard.md) |
| Fill attribution | The slower rule skipped 60 entries and delayed 28 others. The saved fills quantify the losses avoided and the upside surrendered. [Autopsy](../research/experiments/breakout-fill-autopsy.md) |
| Paper operations | Three guarded Freqtrade workers maintain separate simulated wallets, ledgers and heartbeats. An independent service summarizes their state. [Operations](operations.md) |
| Prospective research | An hourly collector schedules a 14-day screen. A passing rule earns a fresh 84-day confirmation. Independent approval starts additional paper monitoring. [Protocol](../research/hypotheses/continuous-spot.json) |

The research collector values simulated orders at candle opens with explicit cost stress. Actual fills, latency, and market impact require further evidence. There is no live-performance record. [Scientific and operational gates](roadmap.md)
