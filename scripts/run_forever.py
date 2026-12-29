"""Hands-off driver: on each tick, collect fresh closed candles, advance the
frozen forward research stage, re-mine history across generations, and refresh
the dashboard. Loops until stopped. Only an out-of-sample-confirmed survivor or
a paper-qualified cohort should ever call for your attention.

ponytail: a simple in-process loop. The production path on the Ubuntu host is
the existing systemd timers under deploy/; use those for real unattended runs.
"""

import argparse
import json
import time
import traceback
from pathlib import Path

if __package__:
    from . import carry, dashboard, discover, evolve, judge
    from .research_cycle import PROTOCOL, fetch, step
else:
    import carry
    import dashboard
    import discover
    import evolve
    import judge
    from research_cycle import PROTOCOL, fetch, step

ROOT = Path(__file__).resolve().parents[1]


def tick(state_dir):
    protocol = json.loads(PROTOCOL.read_bytes())
    status = step(state_dir, protocol, *fetch())
    print(f"forward: {status['phase']} -- {status['next_step']}")
    # Re-mine years of history across generations (vol-regime family), and across
    # all open archetypes, recording any confirmed edge straight into the memory
    # ledger. Both are gated on every out-of-sample fold.
    cache = str(state_dir / 'history.sqlite3')
    cycle = str(state_dir / 'cycle.sqlite3')
    evolve.main(['--cycle-db', cycle, '--cache', cache, '--write-lessons'])
    discover.main(['--cycle-db', cycle, '--cache', cache, '--write-lessons'])
    # Refresh the funding-carry ledger over the executable liquid universe
    # (incremental fetch, cheap once the cache is warm). Network faults here
    # must not sink the tick, so swallow and carry on with stale carry data.
    try:
        carry.main(['--cache', str(state_dir / 'funding.sqlite3'),
                    '--out', str(state_dir / 'carry' / 'ledger.json'), '--liquid'])
    except Exception:
        traceback.print_exc()
    dashboard.main()
    # The judge -- not the dashboard -- is the sole authority on whether anything
    # clears the user's bar. Latch a loud, unmissable flag only when it says so.
    verdict = judge.main()
    alert = state_dir / 'ALERT.txt'
    if verdict['present']:
        alert.write_text(
            f'PRESENT as of {time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}: '
            f'{", ".join(verdict["present_sources"])}. '
            'See state/judge.json, state/last-tick.txt and the private state/vault/. '
            'Review before any capital.\n', encoding='utf-8')
    elif alert.exists():
        alert.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, default=ROOT / 'state')
    parser.add_argument('--interval', type=int, default=3600, help='seconds between ticks')
    parser.add_argument('--once', action='store_true', help='run a single tick and exit')
    args = parser.parse_args()
    while True:
        try:
            tick(args.state_dir)
        except Exception:  # keep the lab alive across transient data/network faults
            traceback.print_exc()
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == '__main__':
    main()
