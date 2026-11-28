# Hourly research operations

The user timer starts a one-shot cycle at minute 05 of each UTC hour. A persistent timer can trigger once after downtime. The runner uses current public data and the research state to determine progress. Keep the state directory when stopping, upgrading or restarting it. [systemd timer behavior](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html#Persistent=)

The cycle runs stock Python with an empty inherited environment and private file permissions. It uses `state/research/`, outside the paper wallet paths, and works without API credentials or an LLM. Systemd applies a 150-second timeout, 25% of one CPU, 192 MiB of memory and 16 tasks. The user service runs under the same Unix account as the other project services.

Only fresh, prescheduled hours count toward the 14-day screen and subsequent 84-day confirmation. Each confirmation also evaluates three fixed four-week blocks. The collector polls five minutes past the hour and prices hypothetical trades at candle opens with the frozen cost stress. Actual fills and reaction latency are unmeasured. An Astra-approved candidate enters continued 84-day shadow monitoring. If it fails, the search resumes with fresh dates. Approval has no authority over real orders. [Frozen protocol](../research/hypotheses/continuous-spot.json)

## Install on the reviewed Ubuntu checkout

Run as the project user from `$HOME/quant-lab`. Check that the clock is synchronized and that the user manager is configured to remain available across logouts and reboots.

```sh
cd "$HOME/quant-lab"
timedatectl status
loginctl show-user "$USER" -p Linger
systemd-analyze calendar '*-*-* *:05:00 UTC'
systemd-analyze --user verify deploy/quant-lab-research.service deploy/quant-lab-research.timer
install -d -m 0700 "$HOME/.config/systemd/user" "$HOME/quant-lab/state/research"
install -m 0644 deploy/quant-lab-research.service deploy/quant-lab-research.timer "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now quant-lab-research.timer
systemctl --user list-timers --all quant-lab-research.timer
```

Use this command for an immediate cycle and check its journal and atomic status snapshot. A successful one-shot service returns to `inactive` after it exits.

```sh
systemctl --user start quant-lab-research.service
systemctl --user show quant-lab-research.service -p ActiveState -p Result -p ExecMainStatus
journalctl --user -u quant-lab-research.service -n 50 --no-pager
python3 -m json.tool "$HOME/quant-lab/state/research/status.json"
```

## Diagnose, pause or resume

Check the timer's last and next activation, then the service journal and `status.json`. Use its phase and next eligible time to distinguish a running cycle waiting for evidence from a failed poll. For a stale or missing snapshot, check the clock, public feed reachability, journal and research state permissions. A caught-up timer starts one cycle after downtime. Any remaining gaps depend on verified source data and the runner's recorded evidence.

To pause, stop the timer and any in-flight cycle. Resume against the existing research state. Following unit file changes, reinstall them with mode `0644`, run `systemctl --user daemon-reload`, then restart the timer. Keep the paper services and their timers running during research maintenance.

```sh
systemctl --user disable --now quant-lab-research.timer
systemctl --user stop quant-lab-research.service

systemctl --user enable --now quant-lab-research.timer
systemctl --user list-timers --all quant-lab-research.timer
```

## Event-driven review

The companion `quant-lab-research-review.timer` checks for a new decision every 15 minutes. It exits locally during ordinary collection. When a library is exhausted, a bounded Luna call proposes a declarative research rule and Astra independently judges the proposal. A separate Astra review can assess a candidate only after both prospective periods pass. The review worker uses the host's existing ChatGPT CLI session, a clean working directory, restricted tools, and bounded retries. No API-key setup is needed. The daily digest reports review backoff. `~/.local/bin/codex login status` checks subscription login without displaying credentials.

Install the two review unit files beside the research units after `state/research` exists. Run `systemctl --user daemon-reload` and `systemctl --user enable --now quant-lab-research-review.timer`. To pause the whole research pipeline also stop and disable that timer and stop its one-shot service. Production paper wallets and the daily Telegram timer are separate.

## Preview the daily digest

The existing private daily report reads the research snapshot once alongside the paper summaries. It shows phase, cohort and evidence counts, capture coverage, update time and the next eligibility time if available. An unreadable or invalid snapshot affects the research section only. After two hours the report marks a snapshot stale and displays its last recorded figures. Preview without Telegram credentials or an external send.

```sh
cd "$HOME/quant-lab"
.venv/bin/python -B scripts/daily_report.py --state-dir state --all-strategies
```
