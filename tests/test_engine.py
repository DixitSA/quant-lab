import json
import os
import sqlite3
import sys
import unittest
from contextlib import closing, redirect_stderr
from copy import deepcopy
from datetime import datetime
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from scripts import paper
from scripts.paper import CONFIG, check_config, check_health


class PaperEngineTest(unittest.TestCase):
    def test_rejects_unsafe_config_and_environment(self):
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        check_config(config, {})
        for changes in (
            {"dry_run": False}, {"trading_mode": "futures"}, {"margin_mode": "cross"},
            {"api_server": {"enabled": True}}, {"api_server": {"enabled": False, "password": "present"}},
            {"telegram": {"enabled": True}}, {"add_config_files": ["other.json"]},
            {"fee": 0}, {"force_entry_enable": True},
        ):
            with self.subTest(fields=tuple(changes)), self.assertRaises(ValueError):
                check_config(config | changes, {})
        for credential in ("key", "secret", "password", "ccxt_config"):
            unsafe = deepcopy(config)
            unsafe["exchange"][credential] = "present"
            with self.subTest(credential=credential), self.assertRaises(ValueError):
                check_config(unsafe, {})
        for variable in ("FREQTRADE__DRY_RUN", "freqtrade__exchange__key", "KRAKEN_API_SECRET", "CCXT_API_KEY"):
            with self.subTest(variable=variable), self.assertRaises(ValueError):
                check_config(config, {variable: ""})

    def test_health_excludes_a_previous_launch(self):
        now = datetime.now()
        with TemporaryDirectory() as directory:
            state = Path(directory)
            self.assertFalse(check_health(state))
            (state / "paper.log").write_text(
                f"{now.isoformat(sep=' ')} - freqtrade.worker - INFO - Bot heartbeat. PID=1, state='RUNNING'\n",
                encoding="utf-8",
            )
            started = state / "paper.started"
            started.write_text(str(now.timestamp() + 1), encoding="ascii")
            self.assertFalse(check_health(state))
            started.write_text(str(now.timestamp() - 1), encoding="ascii")
            self.assertTrue(check_health(state))

    def test_challengers_use_separate_ledgers_and_locks_with_same_guarded_settings(self):
        original_config = json.loads(CONFIG.read_text(encoding="utf-8"))
        original_dir = Path.cwd()
        launched = []

        def start_engine(argv):
            state = Path.cwd()
            settings = json.load(sys.stdin)
            self.assertEqual(argv[argv.index("--userdir") + 1], str(state))
            self.assertIn("--dry-run", argv)
            with closing(sqlite3.connect(state / "paper.lock", timeout=0)) as contender:
                with self.assertRaises(sqlite3.OperationalError):
                    contender.execute("BEGIN IMMEDIATE")
            self.assertTrue((state / "paper.started").exists())
            with closing(sqlite3.connect(state / "paper.sqlite")) as ledger:
                ledger.execute("CREATE TABLE fixture (strategy TEXT)")
            launched.append((state, settings))

        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            baseline = root / "state"
            baseline.mkdir()
            with (
                patch.object(paper, "ROOT", root),
                patch.dict(sys.modules, {"freqtrade.main": Mock(main=start_engine)}),
                patch.dict(os.environ, clear=True),
                patch.object(sys, "stdin"),
                closing(sqlite3.connect(baseline / "paper.lock")) as baseline_lock,
            ):
                baseline_lock.execute("BEGIN IMMEDIATE")
                try:
                    for strategy in paper.STRATEGIES[1:]:
                        with patch.object(sys, "argv", ["paper", "--strategy", strategy]):
                            paper.main()
                finally:
                    os.chdir(original_dir)
            self.assertEqual(
                launched,
                [(baseline / "lanes" / strategy, original_config | {"strategy": strategy})
                 for strategy in paper.STRATEGIES[1:]],
            )
            self.assertFalse((baseline / "paper.sqlite").exists())
            self.assertTrue(all((lane / "paper.sqlite").exists() for lane, _ in launched))

    def test_launcher_refuses_invalid_strategy_and_challengers_in_compose(self):
        for flags in (["--strategy", "btctrend"], ["--strategy", "../../BtcTrend"],
                      ["--container", "--strategy", "DonchianBreakout"]):
            with self.subTest(flags=flags), patch.object(sys, "argv", ["paper", *flags]), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as exit_status:
                    paper.main()
                self.assertEqual(exit_status.exception.code, 2)

    def test_long_only_signals_use_only_current_and_earlier_candles(self):
        from pandas import DataFrame
        from user_data.strategies.BtcTrend import BtcTrend

        strategy = BtcTrend({})
        self.assertFalse(strategy.can_short)
        self.assertEqual(strategy.timeframe, "1h")
        self.assertEqual(strategy.startup_candle_count, 49)
        closes = [100] * 60 + list(range(101, 121)) + list(range(119, 39, -1))
        candles = DataFrame({"close": closes, "volume": [1] * len(closes)})

        def signals(data):
            indicators = strategy.populate_indicators(data.copy(), {})
            entries = strategy.populate_entry_trend(indicators, {})
            return strategy.populate_exit_trend(entries, {})

        full = signals(candles)
        self.assertEqual(list(full.index[full["enter_long"] == 1]), [60])
        self.assertEqual(int(full["exit_long"].sum()), 1)
        self.assertTrue(full.iloc[:95].equals(signals(candles.iloc[:95])))


if __name__ == "__main__":
    unittest.main()
