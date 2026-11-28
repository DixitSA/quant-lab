# License, data and attribution

Quant Lab's original source code is licensed under the GNU General Public License, version 3 only (SPDX identifier `GPL-3.0-only`). The license text is included in [LICENSE](LICENSE).

| Component | How Quant Lab uses it | Upstream |
| --- | --- | --- |
| Freqtrade and CCXT | The Python lock installs the trading engine and its exchange adapter. Their licenses and notices travel with those distributions. | [Freqtrade license](https://github.com/freqtrade/freqtrade/blob/2026.10/LICENSE) · [CCXT license](https://github.com/ccxt/ccxt/blob/master/LICENSE.txt) |
| NostalgiaForInfinity X8 | One retrospective study evaluated a pinned external strategy. The portfolio release contains the study and replay harness. Obtain the upstream implementation separately under its own license. | [Pinned strategy and license](https://github.com/iterativv/NostalgiaForInfinity/tree/923dd84fb575ce45879a7ac0355282051212303b) |
| Published strategy ideas | The local breakout and mean-reversion baselines implement documented signal rules. The research catalog identifies the references, upstream licenses and differences in signal and execution semantics. | [Strategy source catalog](docs/strategy-sources.md) |
| Kraken market data | Download market inputs directly from Kraken under the applicable terms. The portfolio release includes derived study results, source URLs and checksums. Kraken retains its rights in its data and API responses. | [Historical OHLCVT](https://support.kraken.com/articles/360047124832-downloadable-historical-ohlcvt-open-high-low-close-volume-trades-data) · [Kraken terms](https://www.kraken.com/legal/global-terms) |

## Reproducing a result

The README's tests and research-memory check work with the tracked files once the pinned Python dependencies are installed. The fresh-capture example requests public Kraken data and produces a new dated experiment. Historical OHLCV reconstruction verifies the recorded archive member and dataset hashes.

An exact historical Freqtrade replay also needs the market-definition responses captured for that trial. The public snapshot retains their digests and omits the raw responses. A changed upstream response is a different input. Readers can still audit the original cost assumptions, covered dates, benchmark calculations, fill attribution and recorded decisions. [Historical experiment](research/experiments/breakout-followup-filter.json) · [NFI replay inputs](research/tools/nfi/README.md)

The public snapshot begins with its own Git history. Short Git revisions embedded in older records identify runs in the development repository. File paths and SHA-256 digests in the records identify the corresponding public inputs wherever included. The NFI record documents its public redaction.

For the paired BTC/USD trials, restore market metadata with the following commands. The helper accepts only the paths and SHA-256 values recorded in the project. The unfiltered Assets endpoint had changed by the public release check, so the first command needs the original uncompressed response. The pair-specific endpoint still matched. If an endpoint changes again, supply its archived response with `--raw`.

```sh
python scripts/restore_market_metadata.py research/tools/iteration/kraken-assets.json.gz --raw "/path/to/original/kraken-assets.json"
python scripts/restore_market_metadata.py research/tools/iteration/kraken-pairs.json.gz
```

The [fresh rolling replay](README.md#capture-and-replay-a-fresh-market-window) runs independently of both historical fixtures.
