# Architecture decision 001 · Paper trading foundation

**Accepted for implementation, 2026-11-26.** One Kraken BTC/USD hourly spot market on a single CPU host. The smallest useful experiment is a public data snapshot, one reviewable strategy, a replay in the same engine that simulates orders, and persistent paper state. The Ubuntu target is 6 cores and 24 GB. Component sizes and throughput on that host remain unmeasured.

| Responsibility | Owner and boundary |
| --- | --- |
| Historical inputs | Capture Kraken's public OHLC response, exclude the final forming candle, validate closed hourly rows, preserve source and input hashes. Replay a frozen snapshot. This capture returned 720 closed records plus the partial candle. |
| Strategy | One long-only hourly trend hypothesis in a Freqtrade strategy. It declares signals. It cannot grant permission to run with exchange credentials. |
| Simulated execution | Freqtrade 2026.10 and its CCXT adapter handle market metadata, order simulation, position accounting, backtest engine and the SQLite paper ledger. Engine and config are shared with the paper path. Candle fills remain hypothetical. |
| Analytics | Use Freqtrade's exported results plus a compact experiment record. Compare to cash and same-window BTC. Preserve the inputs needed to explain a decision. |
| Operation | One guarded local paper process with public exchange egress. No public port or exchange key. Persist the database outside the image. Inspect logs and state locally. |
| Control plane | Codex operates only during bounded development and research tasks. Humans control lifecycle promotion and deployment. No cloud/API spend is budgeted. |

The official release, PyPI distribution and Docker manifest agree on 2026.10. Python 3.12 is a supported native development environment. The pinned Linux container and the Windows uv lock are separate dependency resolutions. Record the actual engine, dependencies and execution platform for comparisons. [Official release](https://github.com/freqtrade/freqtrade/releases/tag/2026.10) · [Installation](https://www.freqtrade.io/en/stable/installation/) · [Container guide](https://www.freqtrade.io/en/stable/docker_quickstart/)

**Alternatives and triggers.** A second engine would introduce separate fill and strategy semantics before there is evidence it adds value. Revisit NautilusTrader for event-level multi-asset execution, HftBacktest for queue-aware microstructure, and VectorBT for broad hypothesis screening when single-engine replay is the bottleneck. Add partitioned Parquet and DuckDB for a multi-asset archive and analytical scans. SQLite is sufficient for one writer's trade ledger. Introduce independent portfolio enforcement before a second strategy shares capital. The research matrix records adoption and restrictions.

**Decisions still open.** A rolling REST snapshot cannot supply multi-regime validation. A long archive needs versioned pair availability, UTC normalization, trade-to-candle reconciliation and gap rules. Costed experiments need measured spread, slippage and liquidity assumptions. Forward testing requires synchronized clocks, restart and stale-feed evidence. Actual residency, employment restrictions, tax treatment, account tier and real capital limits are unknown. These gate any future account use.

**Gate 0.** Independent Astra architecture review passed with conditions to verify the exact replay inputs, repeated trading decisions, fail-closed paper launch, SQLite restart and explicit transaction cost assumptions. Native and Compose evidence must be reported separately.
