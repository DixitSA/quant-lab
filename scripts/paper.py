import argparse
import io
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/paper.json"
BASELINE = "BtcTrend"
STRATEGIES = (BASELINE, "DonchianBreakout", "BandReversion")
EXCHANGE = {
    "name": "kraken",
    "key": "",
    "secret": "",
    "pair_whitelist": ["BTC/USD"],
    "pair_blacklist": [],
}
CONFIG_KEYS = {
    "strategy", "timeframe", "dry_run", "dry_run_wallet", "trading_mode",
    "margin_mode", "max_open_trades", "stake_currency", "stake_amount",
    "tradable_balance_ratio", "fee", "exchange", "pairlists", "entry_pricing",
    "exit_pricing", "order_types", "unfilledtimeout", "db_url", "initial_state",
    "force_entry_enable", "dataformat_ohlcv",
    "dataformat_trades", "internals",
}


def check_config(config: dict, env: dict) -> None:
    if any(name.upper().startswith(("FREQTRADE_", "KRAKEN_", "CCXT_")) for name in env):
        raise ValueError("Remove Freqtrade overrides and exchange environment variables before starting paper.")
    if not isinstance(config, dict) or config.keys() != CONFIG_KEYS:
        raise ValueError("Paper requires the fixed config fields.")
    if config["dry_run"] is not True or config["trading_mode"] != "spot" or config["margin_mode"] != "":
        raise ValueError("Paper requires spot mode and dry_run=true.")
    if config["exchange"] != EXCHANGE:
        raise ValueError("Paper requires the public Kraken BTC/USD configuration.")
    if config["force_entry_enable"] is not False:
        raise ValueError("Paper requires disabled force entries.")
    if (
        config["strategy"] != BASELINE or config["timeframe"] != "1h"
        or config["db_url"] != "sqlite:///paper.sqlite" or config["fee"] != 0.008
        or config["stake_currency"] != "USD" or config["max_open_trades"] != 1
        or config["pairlists"] != [{"method": "StaticPairList"}]
    ):
        raise ValueError("Paper requires BtcTrend, hourly candles, the local SQLite store and the fixed fee.")


def strategy_state(base: Path, strategy: str) -> Path:
    if strategy not in STRATEGIES:
        raise ValueError("Paper strategy is outside the approved roster.")
    if strategy == BASELINE:
        return base
    lane = Path("lanes") / strategy
    state = base / lane
    if state.resolve() != base.resolve() / lane:
        raise ValueError("Challenger state must be kept in its designated directory.")
    return state


def check_health(state: Path) -> bool:
    try:
        started = float((state / "paper.started").read_text(encoding="ascii"))
        with (state / "paper.log").open("rb") as log:
            log.seek(max(0, log.seek(0, os.SEEK_END) - 65536))
            lines = log.read().decode("utf-8", errors="replace").splitlines()
        for line in reversed(lines):
            timestamp, _, message = line.partition(" - freqtrade.worker - INFO - Bot heartbeat.")
            if message:
                heartbeat = datetime.fromisoformat(timestamp).timestamp()
                return started <= heartbeat and 0 <= datetime.now().timestamp() - heartbeat < 180 and "state='RUNNING'" in message
    except (OSError, ValueError):
        return False
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Start or check the paper-only BTC/USD worker.")
    parser.add_argument("--health", action="store_true", help="Check the latest running heartbeat.")
    parser.add_argument("--strategy", choices=STRATEGIES, default=BASELINE, help="Select an approved strategy.")
    parser.add_argument("--container", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.container and args.strategy != BASELINE:
        parser.error("The Compose worker supports BtcTrend only.")
    try:
        state = strategy_state(Path("/freqtrade/user_data") if args.container else ROOT / "state", args.strategy)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(2, f"Paper state refused: {error}\n")
    if args.health:
        healthy = check_health(state)
        print("Paper heartbeat is current." if healthy else "Paper heartbeat is missing or stale.")
        raise SystemExit(0 if healthy else 1)
    try:
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        check_config(config, os.environ)
    except (OSError, ValueError) as error:
        parser.exit(2, f"Paper launch refused: {error}\n")
    config["strategy"] = args.strategy

    from freqtrade.main import main as freqtrade_main

    state.mkdir(parents=True, exist_ok=True)
    os.chdir(state)
    lock = sqlite3.connect(state / "paper.lock", timeout=0, isolation_level=None)
    try:
        lock.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError:
        parser.exit(2, "Paper state is already in use or inaccessible.\n")
    try:
        (state / "paper.started").write_text(str(datetime.now().timestamp()), encoding="ascii")
        sys.stdin = io.StringIO(json.dumps(config))
        freqtrade_main([
            "trade", "--config", "-", "--dry-run", "--userdir", str(state),
            "--strategy-path", str(ROOT / "user_data/strategies"),
            "--logfile", str(state / "paper.log"),
        ])
    finally:
        lock.close()


if __name__ == "__main__":
    main()
