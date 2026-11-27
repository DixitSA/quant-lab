# NFI Kraken pilot replay

Use the pinned upstream X8 source and the official Kraken archive members identified in `research/experiments/nfi-feasibility.json`. The trial window ends on October 1, 2026 at 00:00 UTC, with the boundary excluded. The prospective holdout stays sealed.

1. Download the five Kraken ZIP parts from `historical_archive.part_url_template` and verify the published part hashes. Concatenate in numbered order. Verify the published ZIP SHA-256. Extract only `XBTUSDT` and `ETHUSDT` members at 5, 15, 60, 240 and 1440 minutes into `data/nfi/archive/`. Confirm the recorded member hashes. A bounded range reader can fetch those same members and check their ZIP CRC and recorded SHA-256 using fewer bytes.
2. Download `NostalgiaForInfinityX8.py` from GitHub at `upstream.revision` into `data/nfi/upstream/`. Verify its SHA-256. Recreate both public market fixtures from the verbatim UTF-8 response bodies under `market_metadata.frozen_http_responses` in the experiment record. Use each recorded path and verify each SHA-256. A new market metadata snapshot is a changed input.
3. Run the normalization and trial check with the project Python environment. `prepare_data.py` creates the exact configuration and ten Feather files. Check each output against `normalized_inputs` in the experiment record.

   ```sh
   python research/tools/nfi/prepare_data.py
   python scripts/memory.py check-trial research/hypotheses/nfi-kraken-btc-eth-pilot.json
   ```

4. Use an unprivileged Linux user with Bubblewrap, libseccomp, uv and user namespaces. From the repository root, run the prepared offline runner. Use a fresh output path for each authorized replay.

   ```sh
   bash research/tools/nfi/run.sh prepare
   bash research/tools/nfi/run.sh \
     data/nfi/config.json data/nfi/candles \
     data/nfi/upstream/NostalgiaForInfinityX8.py data/nfi/kraken-assetpairs.json \
     data/nfi/runner/pilot 20260709-20261001
   ```
5. Audit the exported trade ZIP. The evaluator reconstructs cash and inventory from fee-bearing fills, then marks exposure and liquidation equity on archived 5-minute closes. Any fills in no-trade intervals invalidate the estimate for decision use. Freqtrade's forced exits use the last candle open, while passive benchmarks use its close.

   ```sh
   python research/tools/nfi/evaluate.py data/nfi/runner/<output>/<backtest-result>.zip
   ```
