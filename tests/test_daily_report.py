import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import daily_report
from scripts.paper import strategy_state


def create_ledger(state, trades, started=None):
    state.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(state / "paper.sqlite")) as ledger, ledger:
        ledger.execute(
            "CREATE TABLE trades (id INTEGER PRIMARY KEY, is_open INTEGER, close_date TEXT, "
            "close_profit_abs REAL, pair TEXT, amount REAL, stake_amount REAL)"
        )
        ledger.executemany(
            "INSERT INTO trades (is_open, close_date, close_profit_abs, pair, amount, stake_amount) "
            "VALUES (?, ?, ?, 'BTC/USD', ?, 100)", trades,
        )
        if started:
            ledger.execute("CREATE TABLE KeyValueStore (id INTEGER PRIMARY KEY, key TEXT, datetime_value TEXT)")
            ledger.execute("INSERT INTO KeyValueStore VALUES (1, 'bot_start_time', ?)", (started,))


class DailyReportTest(unittest.TestCase):
    def test_daily_boundary_pnl_and_filled_positions(self):
        with TemporaryDirectory() as directory:
            state = Path(directory)
            database = state / "paper.sqlite"
            create_ledger(state, [
                (0, "2026-11-25 23:59:59.999999", 50, 0),
                (0, "2026-11-26 00:00:00.000000", 3.25, 0),
                (0, "2026-11-26 23:59:59.999999", -4.5, 0),
                (0, "2026-11-27 00:00:00.000000", 50, 0),
                (1, None, None, 0.00125),
                (1, None, None, 0),
            ])
            now = datetime.now()
            (state / "paper.started").write_text(str(now.timestamp() - 1), encoding="ascii")
            (state / "paper.log").write_text(
                f"{now.isoformat(' ')} - freqtrade.worker - INFO - Bot heartbeat. PID=1, state='RUNNING'\n",
                encoding="ascii",
            )
            before = database.read_bytes()
            report = daily_report.build_report(state, date(2026, 11, 27))
            for expected in (
                "report for 2026-11-26 UTC", "Paper heartbeat is current.", "Closed trades: 2",
                "Realized P&L: -1.25 USD", "Open positions now: 1", "BTC/USD · 0.00125000 BTC · 100.00 USD stake",
            ):
                self.assertIn(expected, report)
            self.assertEqual(database.read_bytes(), before)
            previous_day = daily_report.build_report(state, date(2026, 11, 26))
            self.assertIn("Realized P&L: 50.00 USD", previous_day)
            self.assertIn("Realized P&L: 0.00 USD", daily_report.build_report(state, date(2026, 11, 25)))
            with closing(sqlite3.connect(database)) as ledger, ledger:
                ledger.execute("UPDATE trades SET close_profit_abs = NULL WHERE id = 2")
            incomplete = daily_report.build_report(state, date(2026, 11, 27))
            self.assertIn("Closed trades: 2", incomplete)
            self.assertIn("Realized P&L is unavailable", incomplete)

    def test_digest_keeps_coverage_health_and_pnl_separate_and_sends_once(self):
        with TemporaryDirectory() as directory:
            base = Path(directory) / "state"
            breakout = strategy_state(base, "DonchianBreakout")
            reversion = strategy_state(base, "BandReversion")
            today = date(2026, 11, 27)
            create_ledger(base, [(0, "2026-11-26 01:00:00", 1, 0)], "2026-11-25 10:00:00.000000")
            create_ledger(
                breakout, [(0, "2026-11-26 22:00:00", -4, 0), (1, None, None, 0.001)],
                "2026-11-26 20:00:00.000000",
            )
            with patch.object(daily_report, "check_health", side_effect=lambda state: state == base):
                title, baseline_section, breakout_section, reversion_section = daily_report.build_digest(base, today).split("\n\n")
            self.assertIn("2026-11-26 UTC", title)
            self.assertIn("Uptime during the report day is unverified", title)
            self.assertIn("BtcTrend\nPaper heartbeat is current", baseline_section)
            self.assertIn("Coverage: ledger began 2026-11-25", baseline_section)
            self.assertIn("Realized P&L: 1.00 USD", baseline_section)
            self.assertIn("Open positions now: 0", baseline_section)
            self.assertIn("DonchianBreakout\nALERT: Paper heartbeat is missing or stale", breakout_section)
            self.assertIn("Coverage: partial first day from 2026-11-26 20:00:00 UTC", breakout_section)
            self.assertIn("Closed trades: 1", breakout_section)
            self.assertIn("Realized P&L: -4.00 USD", breakout_section)
            self.assertIn("Open positions now: 1", breakout_section)
            self.assertIn("Coverage: ledger unavailable", reversion_section)
            self.assertIn("Trade counts, realized P&L and open positions are unknown", reversion_section)
            self.assertFalse(reversion.exists())
            create_ledger(reversion, [], "2026-11-27 00:05:00.000000")
            self.assertIn("Coverage: wallet began after the report day", daily_report.build_digest(base, today))

            with (
                patch("sys.argv", ["daily_report", "--all-strategies", "--state-dir", str(base), "--send"]),
                patch.object(daily_report, "send_telegram") as sender,
                redirect_stdout(io.StringIO()),
            ):
                daily_report.main()
            sender.assert_called_once()
            for strategy in ("BtcTrend", "DonchianBreakout", "BandReversion"):
                self.assertIn(f"\n\n{strategy}\n", sender.call_args.args[0])

    def test_preview_alerts_when_state_is_missing_without_sending(self):
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as output:
            state = Path(directory)
            with (
                patch("sys.argv", ["daily_report", "--state-dir", directory]),
                patch.object(daily_report, "send_telegram") as sender,
            ):
                daily_report.main()
            sender.assert_not_called()
            self.assertIn("Paper heartbeat is missing or stale", output.getvalue())
            self.assertIn("Paper ledger is unavailable", output.getvalue())
            self.assertFalse((state / "paper.sqlite").exists())

    def test_telegram_validates_http_and_body_without_disclosing_credentials(self):
        with TemporaryDirectory() as directory:
            credentials = Path(directory)
            token = "123456789:synthetic-token"
            (credentials / "telegram_bot_token").write_text(token + "\n", encoding="ascii")
            (credentials / "telegram_chat_id").write_text("-12345\n", encoding="ascii")
            with (
                patch.dict("os.environ", {"CREDENTIALS_DIRECTORY": directory}),
                patch.object(daily_report.http.client, "HTTPSConnection") as https,
            ):
                connection = https.return_value
                response = connection.getresponse.return_value
                response.status = 200
                response.read.return_value = b'{"ok": true}'
                daily_report.send_telegram("Paper report")
                https.assert_called_once_with("api.telegram.org", timeout=10)
                args, kwargs = connection.request.call_args
                self.assertEqual(args, ("POST", f"/bot{token}/sendMessage"))
                self.assertEqual(json.loads(kwargs["body"]), {"chat_id": -12345, "text": "Paper report"})

                for status, body in ((302, b'{"ok": true}'), (200, b'{"ok": false}'), (200, b"malformed")):
                    with self.subTest(status=status, body=body):
                        connection.request.reset_mock()
                        response.status, response.read.return_value = status, body
                        with self.assertRaisesRegex(ValueError, "Telegram did not confirm delivery"):
                            daily_report.send_telegram("Paper report")
                        self.assertEqual(connection.request.call_count, 1)

                connection.request.side_effect = OSError(f"URL had {token}")
                with self.assertRaises(ValueError) as error:
                    daily_report.send_telegram("Paper report")
                self.assertNotIn(token, str(error.exception))
                self.assertIsNone(error.exception.__context__)
