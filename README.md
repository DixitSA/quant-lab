# Quant Lab

Quant Lab runs a reproducible Kraken BTC/USD spot experiment and a credential-free Freqtrade paper worker. One strategy crosses 24-hour and 48-hour simple moving averages using closed hourly bars. The simulated wallet starts at $1,000, allocates $100 per position, and allows one open position. These settings are examples for testing. The fee assumption is 0.80% per side.

## Reproduce the native experiment

Install uv and use CPython 3.12 on Windows x64 or Linux x86-64. Run from this directory. The capture prints the path to an immutable manifest. Substitute it for `MANIFEST_PATH` below.

```text
uv sync --locked --python 3.12
uv run --locked python -m unittest discover -s tests -v
uv run --locked python scripts/market_data.py capture
uv run --locked python scripts/market_data.py verify MANIFEST_PATH
uv run --locked python scripts/replay.py MANIFEST_PATH
```

Each replay runs the installed Freqtrade engine twice with its result cache disabled, checks the normalized input bytes, compares the exported trades, and prints the report path. Public Kraken access is required for market metadata. To reproduce this session's exact historical input, use the existing manifest or restore the saved archive. A fresh capture samples a later window.

```text
uv run --locked python scripts/market_data.py restore data/h001-kraken.zip
```

The archive and engine exports live under ignored `data/`. Transfer the archive separately with a clone. The experiment record includes the expected snapshot ID and SHA-256 hashes. [Initial experiment](research/experiments/h001-initial.json)

## Start and inspect a paper session

```text
uv run --locked python scripts/paper.py
```

In a second terminal, use `uv run --locked python scripts/paper.py --health`. Stop with Ctrl+C. The launcher rejects exchange credentials, configuration overlays and attempts to enable live trading. It stores paper state under `state/`. For the pinned Ubuntu Compose configuration and backup instructions, see the [operations runbook](docs/operations.md).

## Daily reports and research memory

Three independent paper wallets run BtcTrend, DonchianBreakout and BandReversion. Each starts with $1,000 of simulated USD. The Ubuntu user timer sends one combined private Telegram report at 09:00 America/New_York. It covers closed trades and realized USD P&L for the preceding UTC day, plus current open positions and paper heartbeat. Preview with `python scripts/daily_report.py --all-strategies`. [Service setup](docs/operations.md#ubuntu-user-services)

Start a research session with `python scripts/memory.py recall`. Each lesson identifies the experiment, its evidence hash, the outcome and the acceptance criteria for the next change. [Project conventions](AGENTS.md)

## Project context

- [Session status and evidence](docs/status.md)
- [Three-strategy comparison](research/experiments/hourly-candidates.json), [strategy sources](docs/strategy-sources.md) and [retrieval research](docs/retrieval-research.md)
- [Architecture decision](docs/architecture.md) and [upstream research](docs/research.md)
- [Strategy registry](strategies/registry/btc-trend.json) and [research hypothesis](research/hypotheses/btc-trend.md)
- [Milestones and validation gates](docs/roadmap.md)
- [Repository instructions](AGENTS.md) and [next tasks](agents/queue.json)
