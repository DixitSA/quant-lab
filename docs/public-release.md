# Portfolio release handoff

The sibling checkout `../quant-lab-public` contains the public candidate on `main`. Its first commit is `c1f1cca6d853922291c5e16059e5b35ff5b0817d`. Its Git origin points to `DixitSA/quant-lab`. The development checkout retains private deployment notes and the original evidence. Future publication should use only the reviewed public branch and its descendants. Merging the private branch would bring its history into the public repository.

The public README includes the architecture diagram, a reviewer walkthrough, the locked test commands and a fresh-data replay. Original source code is licensed under GPL-3.0-only. Third-party notices explain inputs that readers obtain separately. The public NFI report retains the original evidence digest, records the redaction and has its own verified memory links.

## Release checks

- The release tree contains 103 tracked files. The independent review passed all 48 tests and all nine research evidence checks against this tree. Every relative Markdown file link resolved.
- A separate clean clone of the exact release commit installed from the lockfile on Windows, passed 48 tests and verified nine lessons. Its direct Kraken archive restore reproduced 4,545 frozen hourly candles with zero missing opens. A fresh public capture produced snapshot `c561a61aa7f362efd82f5be0a0761324f2a45ee7b3f9c1e93b605d3d695cc005`. Two uncached native Freqtrade replays each produced nine trades with digest `4bc23e97ed937175e1a7c32204dd08eadc4103d1bc9fbb491b7ce754045d25e2`. This release smoke used different candles from H001.
- Gitleaks 8.30.1 found no matches in all 19 reachable development commits or in the single public commit. Private host and notification identifiers were separately removed from the public tree.
- CI uses Ubuntu 24.04, Python 3.12, a locked environment, read-only repository permissions and commit-pinned GitHub Actions. The workflow passed actionlint. A hosted GitHub run awaits the first push.
- No candle archives, raw exchange API responses, local ledgers, credentials or private Git ancestors are included. Historical publication checks found that three of four original Kraken metadata responses remained retrievable. Exact reconstruction of the fourth requires the archived input. The public restore helper rejects changed bytes.

## Publishing later

On November 30, the reviewed commit was packaged with `git archive` in `../quant-lab-release/quant-lab-c1f1cca.zip`. The adjacent `SHA256SUMS` records `1c4f0b27eec8598a0bf9d025df99869e325a26d6d2611b66dfaae69eca51b9ae`. Independent verification matched all 103 files byte for byte against the public commit and found no additional files. Gitleaks and actionlint passed again.

The extracted ZIP installed 82 locked packages with CPython 3.12.10 on Windows, passed all 48 tests and verified all nine research lessons without a Git checkout.

When the owner authorizes publication, first check the candidate's HEAD, Git status, branch history and remote. Push only the public checkout's `main` to the private repository and inspect the hosted CI result. Changing repository visibility and announcing a release are separate owner decisions. The paper services run independently of this checkout.

## Résumé wording

Built a self-hosted quantitative research and paper-trading platform with hash-verified market data, reproducible Freqtrade backtests, and isolated SQLite paper wallets. Used preregistered, cost-adjusted tests to reject a BTC breakout strategy that cut turnover by 55.5% yet lost 2.19% under execution stress.
