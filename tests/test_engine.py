import json
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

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
