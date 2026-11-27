# Paper operations

Run one paper worker per ledger. The two launch methods below maintain separate ledgers. Back up and identify the ledger before switching hosts. No real account or credentials are needed. The only service that needs market access is the paper process. The local dashboard surface is the CLI heartbeat, logs and SQLite. API, web UI, messaging and public listening ports are disabled.

## Native development

Use the locked setup in the README. Check that the host clock is synchronized. On Windows inspect `w32tm /query /status`. Start `uv run --locked python scripts/paper.py` in the foreground. Another terminal can run `uv run --locked python scripts/paper.py --health` and inspect `state/paper.log`. Expect an engine heartbeat in RUNNING state. A new launch invalidates a previous launch's timestamp. Stop with Ctrl+C and wait for process exit. A process-level lock protects against starting a second engine in the same state directory.

The health probe tests worker heartbeat freshness (180 seconds). This is separate from proof of fresh prices, exchange connectivity or acceptable exposure. Inspect exchange/candle warnings, timestamps and paper orders after an interruption. Stop the process during an unexplained discrepancy. Reconcile before resuming. A future production gate must test feed freshness and independent risk enforcement under failure.

## Ubuntu Compose

Prerequisites are access to the designated x86-64 host, synchronized time, Docker Engine with the Compose plugin, and enough persistent disk. Verify `timedatectl status`, `docker version` and `docker compose version`. Use the unprivileged upstream image and retain the checked-in digest, mounts and private network boundary. On a host with the reviewed files:

```sh
docker compose config --quiet
docker compose pull paper
docker compose up -d paper
docker compose ps paper
docker compose logs --tail 80 paper
docker compose exec -T paper python /paper/scripts/paper.py --container --health
```

Stop the simulation with `docker compose stop paper`. A normal `docker compose down` retains its named volume. Start again with `docker compose up -d paper`. Check startup logs, heartbeat and ledger continuity. Automatic host startup is intentionally pending the target recovery drill. No override files, environment credentials or public admin ports are needed.

## Backup and recovery drill

1. Stop the worker and confirm it exited before copying. Back up the entire native `state/` directory or Compose volume including SQLite sidecars. Preserve the strategy/config commit, dependency lock or image digest, and export each historical manifest separately using `python scripts/market_data.py archive MANIFEST_PATH ARCHIVE.zip`.
2. For a stopped Compose service on Ubuntu, use a dated archive outside the repository. The helper runs the pinned image as the same service user. Run in a shell with adequate disk space.

   ```sh
   docker compose stop paper
   backup="paper-$(date -u +%Y%m%dT%H%M%SZ).tar"
   docker compose run --rm --no-deps -T --entrypoint tar paper -C /freqtrade/user_data -cf - . > "../$backup"
   sha256sum "../$backup"
   tar -tf "../$backup"
   ```

3. Verify a restore on an empty disposable destination. For Compose use a **new** project name and its own unused volume. Restore only trusted archives, with the worker stopped. Substitute the saved archive path.

   ```sh
   docker compose -p quant-lab-restore run --rm --no-deps -T --entrypoint tar paper -C /freqtrade/user_data -xf - < ../PAPER_BACKUP.tar
   ```

4. Check SQLite with `PRAGMA integrity_check` and compare ledger row counts, open paper positions, orders and the stored bot start time to the stopped source. Start the restored paper worker only after these checks. Verify the new startup timestamp and current heartbeat. The old operational log alone cannot prove recovery. The target-host restore drill remains an open task.
5. Restore the historical snapshot with `python scripts/market_data.py restore ARCHIVE.zip`, verify the dataset ID against the experiment, and rerun against that manifest.

Establish disk retention and encrypted off-host backups before extended forward testing. Keep exchange credentials and production state outside research workers. For future live review, capture UTC order/fill identifiers, fee currency, cost basis and the jurisdiction-specific reporting records required by the account holder. No live configuration ships in this repository.
