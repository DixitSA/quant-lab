# Donchian entry-window trials

The local rule traces back to the prior-channel breakout idea in the MIT-licensed 3K Trading Bot V2, reviewed at `ce1656d3589db4446330d981f5cf2c8b770d29e6`. Our spot implementation uses a fixed $100 stake and a 10-hour low to exit. The source catalog records the differences from the upstream implementation. [Pinned source](https://github.com/3kpro/3K_Trading_Bot_V2/blob/ce1656d3589db4446330d981f5cf2c8b770d29e6/bot.py) · [Catalog](../../docs/strategy-sources.md)

| Version | Question | Evidence |
| --- | --- | --- |
| DonchianBreakout, 20-hour entry | Does the baseline implement closed-bar breakout decisions and reconcile fills on a short sample? | [Baseline experiment](../experiments/hourly-candidates.json) |
| Donchian72, 72-hour entry | Can a longer entry window save enough in turnover costs to beat the parent, cash and matched passive exposure under stress? | [Frozen proposal](donchian-entry-72.json), local commit `c04058f` |
| DonchianTrendFilter | Add a strict close above SMA200 to the original 20/10. | [Historical result: rejected](../experiments/breakout-followup-filter.json) |
| DonchianAtrExit | Replace the original exit with a trailing 3× Wilder ATR14 rule. | [Historical result: rejected](../experiments/breakout-followup-atr.json) |
| DonchianTimeExit | Replace the original exit with a 48-hour time limit. | [Historical result: rejected](../experiments/breakout-followup-time.json) |

The first tuning budget allows exactly one challenger and zero fitted parameters. The earlier baseline smoke used a separate sample. Restarts for engineering checks and revisions to address source-data gaps consume no additional strategy choices. Record them against the same trial. Any further choice informed by results counts toward the same family's search history.

## Independent review before evaluation

The Astra design judge passed the original comparison at `c04058f`. Inspection of UTC timestamps then found 20 missing hourly candles across six gaps. The full-calendar protocol requires complete observed candles, so its original decision is **inconclusive**. No strategy scores had been opened. The judge accepted a separate amendment for implementation. Its coverage rule selects each fold's longest scoreable continuous interval using timestamps alone. Every original hurdle stays in effect. The formal execution review requires frozen boundaries and an audit of the runnable comparison.

The 72-hour trial and three one-change follow-ups used four variants beyond the parent. Independent review approved the 2026 comparisons at `8cffc7d`. The later SMA and ATR tests marginally improved gross P&L over their matched controls. All three lost money after fees and all three failed the frozen acceptance rules. Research on further breakout variations is paused. The 2025 and January–June 2026 scores are now seen for this family. [Research scorecard](../experiments/strategy-scorecard.md)
