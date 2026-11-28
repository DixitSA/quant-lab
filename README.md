# Quant Lab

Quant Lab is a self-hosted research and paper-trading system for Kraken BTC/USD spot. It uses the same pinned Freqtrade engine for historical backtests and forward paper trading. The research workflow freezes inputs and acceptance criteria, measures results against cash and passive BTC after modeled costs, and preserves rejected experiments alongside the code and evidence behind them.

## What the system verifies

- **Reproducible inputs and decisions.** The capture validates hourly Kraken candles, drops the forming candle, and hashes both the source response and normalized OHLCV. The H001 smoke test replayed 720 frozen candles twice with caching disabled. Both runs produced the same trade digest and nine closed trades, with a simulated loss of $20.49 after 0.80% fees per side. The smoke test measured repeatability on one window. [H001 experiment record](research/experiments/h001-initial.json)
- **Paired, costed comparisons.** In the preregistered 2025 Donchian validation, moving the entry window from 20 to 72 hours reduced trade count from 108 to 48. The challenger returned −2.19% under modeled fees and adverse execution, versus −5.30% for the control, −0.13% for a stake-matched passive BTC position plus cash, and 0% for cash. The challenger was rejected. The analysis scored 6,448 of 8,760 hours after gaps, segment selection and warm-up. The final independent holdout remained unused. [Paired experiment record](research/experiments/donchian-entry-72-amendment-1.json) · [Strategy scorecard](research/experiments/strategy-scorecard.md)

## Architecture

```mermaid
flowchart LR
    K[Public Kraken data] --> S[Closed candles and snapshot hashes]
    S --> B[Freqtrade backtests]
    B --> E[Experiment records and benchmarks]
    E --> M[Hash-linked research lessons]
    K --> P[Guarded Freqtrade paper workers]
    P --> L[Per-strategy SQLite ledgers]
    L --> D[Daily report]
    K --> R[Scheduled forward research]
    R --> D
```

Historical research verifies the frozen config, strategy and evaluation window before running paired trials. The research ledger validates SHA-256 links from lessons to experiment records and checks proposed trials against previously evaluated inputs. Scheduled forward research has its own state and a deterministic collector. Its 14-day screen and 84-day confirmation precede any review for continued shadow monitoring. [Architecture decision](docs/architecture.md) · [Forward research protocol](research/hypotheses/continuous-spot.json) · [Research operations](docs/research-operations.md)

The guarded launcher requires Kraken BTC/USD spot in dry-run mode with empty exchange credentials. It rejects exchange and engine environment overrides and enforces one process per SQLite ledger. SMA trend, Donchian breakout and Bollinger/RSI reversion use independent simulated wallets that each start with $1,000. The baseline stakes $100 and allows one open position. Heartbeat checks track worker liveness. All fills are simulated, strategy decisions are deterministic, and research review has no authority to place real orders. [Paper operations](docs/operations.md)

## Quickstart

From the repository root, use uv with CPython 3.12 on Windows x64 or Linux x86-64. The tests and evidence verification run from a fresh clone after dependency installation without a market data connection, credentials or restored state.

```sh
uv sync --locked --python 3.12
uv run --locked python -m unittest discover -s tests -v
uv run --locked python scripts/memory.py verify
uv run --locked python scripts/memory.py recall donchian
```

### Capture and replay a fresh market window

The public snapshot excludes the original H001 candle archive. Kraken’s rolling endpoint advances with time, so a new capture exercises the same replay procedure on different candles.

The capture uses the latest public Kraken OHLC response. Paste the manifest path printed by capture in place of `MANIFEST_PATH`. The replay checks the frozen inputs, runs the engine twice with caching disabled, compares the trade digests, and prints a report path under `data/replays/`. It uses current public Kraken market metadata. Each fresh capture samples a rolling window.

```sh
uv run --locked python scripts/market_data.py capture
uv run --locked python scripts/market_data.py verify "MANIFEST_PATH"
uv run --locked python scripts/replay.py "MANIFEST_PATH"
```

To verify the frozen candle inputs for the 2026 follow-up study, fetch the original Kraken archive member by HTTP range and verify its identity and the normalized sample hashes.

```sh
uv run --locked python research/tools/breakout_followup/prepare.py --fetch
```

This command requires the original archive parts to remain available upstream. The exact follow-up engine replay also needs the original hash-matching Kraken market metadata, which must be restored locally. See the dependency and data notes for fixture requirements. [Third-party data and dependencies](THIRD_PARTY.md) · [Follow-up example result](research/experiments/breakout-followup-filter.json)

### Start a paper worker

```sh
uv run --locked python scripts/paper.py
```

In a second terminal, run `uv run --locked python scripts/paper.py --health` after startup. Use Ctrl+C to stop the worker. The SQLite ledger persists in `state/`. The runbook covers multiple workers, pinned Docker Compose, systemd and the daily report. [Paper operations](docs/operations.md)

## Reviewer guide

1. Start with the [strategy scorecard](research/experiments/strategy-scorecard.md) for tests that failed after costs and the limits on interpreting their returns.
2. Trace the [paired experiment record](research/experiments/donchian-entry-72-amendment-1.json) back to its [preregistration](research/hypotheses/donchian-entry-72.json) and [timestamp amendment](research/hypotheses/donchian-entry-72-amendment-1.json).
3. Read the [paper guard and strategy tests](tests/test_engine.py) and the [research state-machine tests](tests/test_research_cycle.py) for the checks that enforce those system boundaries.

## License

The original code is available under the GNU General Public License, version 3 only. [License text](LICENSE) · [Data and third-party notices](THIRD_PARTY.md)
