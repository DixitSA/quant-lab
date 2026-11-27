# Paper operations

Run one paper worker per ledger. Native and Compose launches maintain separate ledgers. Back up and identify the ledger before switching hosts. Paper uses public market data. Inspect CLI health, logs and SQLite locally. The paper process has no API, web UI, messaging integration or public listening ports.

## Native development

Use the locked setup in the README. Check that the host clock is synchronized. On Windows inspect `w32tm /query /status`. Start `uv run --locked python scripts/paper.py` in the foreground. Another terminal can run `uv run --locked python scripts/paper.py --health` and inspect `state/paper.log`. Expect an engine heartbeat in RUNNING state. A new launch invalidates a previous launch's timestamp. Stop with Ctrl+C and wait for process exit. A process-level lock protects against starting a second engine in the same state directory.

The health probe tests worker heartbeat freshness (180 seconds). This is separate from proof of fresh prices, exchange connectivity or acceptable exposure. Inspect exchange/candle warnings, timestamps and paper orders after an interruption. Stop the process during an unexplained discrepancy. Reconcile before resuming. A future production gate must test feed freshness and independent risk enforcement under failure.

## Ubuntu user services

Use the dedicated account's reviewed checkout at `$HOME/quant-lab` with `uv` installed. Stop any foreground paper worker using that checkout's ledger before starting the service. Check the synchronized clock and confirm that the account has `Linger=yes` so its user systemd manager runs across logouts and reboots. The host administrator can enable lingering if needed.

```sh
cd "$HOME/quant-lab"
timedatectl status
loginctl show-user "$USER" -p Linger
uv sync --locked
install -d -m 0700 "$HOME/.config/systemd/user"
install -m 0644 deploy/quant-lab-paper.service deploy/quant-lab-paper@.service deploy/quant-lab-report.service \
  deploy/quant-lab-report.timer "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now quant-lab-paper.service
journalctl --user -u quant-lab-paper.service -n 60
.venv/bin/python scripts/paper.py --health
```

Wait for the first RUNNING heartbeat before judging the health check. Stop paper with `systemctl --user stop quant-lab-paper.service`. The next start uses the existing native ledger. The timer can report the latest persisted state while the worker is stopped.

### Parallel paper comparison

`BtcTrend` remains in `state/` under `quant-lab-paper.service`. The two challenger instances use the same guarded hourly Kraken BTC/USD spot settings. Each starts with its own simulated $1,000 wallet and keeps its own database, process lock, logs and heartbeat in `state/lanes/DonchianBreakout/` or `state/lanes/BandReversion/`.

```sh
systemctl --user enable --now quant-lab-paper@DonchianBreakout.service quant-lab-paper@BandReversion.service
systemctl --user status quant-lab-paper.service 'quant-lab-paper@*.service'
.venv/bin/python -B scripts/paper.py --strategy DonchianBreakout --health
.venv/bin/python -B scripts/paper.py --strategy BandReversion --health
```

Stop or restart a challenger by its exact unit name. Leave its state directory in place to resume the same simulation. `--strategy` accepts exactly `BtcTrend`, `DonchianBreakout` and `BandReversion`. The default command and Compose worker run `BtcTrend`.

### Daily private Telegram report

The notifier is a separate one-shot service. It reads all three paper ledgers and heartbeats locally and sends one digest at 09:00 New York time, including daylight-saving changes. It lists closed trades and realized USD P&L for the preceding UTC day, plus current positions and heartbeat for each wallet. Ledger start dates identify partial first days. Runtime gaps during the report day are unverified. You can preview the digest without credentials.

```sh
cd "$HOME/quant-lab"
.venv/bin/python -B scripts/daily_report.py --state-dir state --all-strategies
systemd-analyze calendar '*-*-* 09:00:00 America/New_York'
```

Omit `--all-strategies` to inspect a single ledger at the supplied directory.

On the current Ubuntu host, the private destination from the existing XLTD digest is already provisioned. The two report credential files have mode 0600. To rotate, update them locally and start the report service once. The existing XLTD sender uses its own configuration. Use its configured destination without starting a second Telegram listener.

For a new setup, use [BotFather](https://t.me/BotFather) to create a dedicated report bot. Open its private chat in Telegram and press **Start**. Run the following setup in an interactive terminal on the Ubuntu host. It prompts for the token without echoing it, verifies the intended private chat using a one-time phrase, and saves the two values in account-private files outside the checkout. [Telegram Bot API](https://core.telegram.org/bots/api#getupdates)

```sh
install -d -m 0700 "$HOME/.config/quant-lab/telegram"
python3 - <<'PY'
import getpass
import json
import os
from pathlib import Path
import re
import secrets
from urllib.request import urlopen

directory = Path.home() / ".config/quant-lab/telegram"
token_file = directory / "telegram_bot_token"
chat_file = directory / "telegram_chat_id"
if token_file.exists() or chat_file.exists():
    raise SystemExit("Credential files already exist. Review them locally before setting up again.")

with open("/dev/tty") as terminal:
    token = getpass.getpass("BotFather token: ").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{20,}", token):
        raise SystemExit("Invalid bot token format.")
    phrase = "quant-lab-" + secrets.token_hex(8)
    print(f"Send {phrase} to the bot in your private chat, then press Enter here.", flush=True)
    terminal.readline()

try:
    with urlopen(f"https://api.telegram.org/bot{token}/getUpdates", timeout=10) as response:
        updates = json.load(response)
except (OSError, ValueError):
    raise SystemExit("Could not read Telegram updates. Check the token and connectivity.") from None

matches = set()
for update in updates.get("result", []):
    message = update.get("message", {})
    chat = message.get("chat", {})
    if message.get("text") == phrase and chat.get("type") == "private":
        matches.add(chat["id"])
if not updates.get("ok") or len(matches) != 1:
    raise SystemExit("One matching private chat is required. Send the phrase to the new bot and try again.")

os.umask(0o077)
with token_file.open("x", encoding="ascii") as output:
    output.write(token + "\n")
with chat_file.open("x", encoding="ascii") as output:
    output.write(str(matches.pop()) + "\n")
PY
```

The report service receives the files via `LoadCredential=`. Keep the names and mode `0600`. File permissions protect the source credentials from other accounts. Processes running as this account can still read the source files. [systemd credentials](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html#Credentials)

To send a report now, start the service and confirm the message in the bot's private chat. Then enable its timer and check the next activation. Each manual start can send another message.

```sh
systemctl --user start quant-lab-report.service
journalctl --user -u quant-lab-report.service -n 30
systemctl --user enable --now quant-lab-report.timer
systemctl --user list-timers --all quant-lab-report.timer
```

The timer catches up once after a missed schedule using the current snapshot. It keeps no historical delivery queue and does not retry failures. Check the report journal and Telegram chat before retrying a timed-out request, since Telegram may already have accepted it. Disable scheduled sends with `systemctl --user disable --now quant-lab-report.timer`. [systemd timer behavior](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html#Persistent=)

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

1. Stop each worker whose ledger you will copy and confirm it exited. Back up the entire native `state/` directory, including the challenger directories under `state/lanes/`, or the Compose volume. Include SQLite sidecars. Preserve the strategy/config commit, dependency lock or image digest, and export each historical manifest separately using `python scripts/market_data.py archive MANIFEST_PATH ARCHIVE.zip`.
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
