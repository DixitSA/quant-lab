import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from datetime import UTC, date, datetime, timedelta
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
                title, baseline_section, breakout_section, reversion_section, research_section = (
                    daily_report.build_digest(base, today).split("\n\n")
                )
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
            self.assertIn("Research status has not been recorded yet", research_section)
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

    def test_research_summary_is_read_only_and_tolerates_invalid_or_stale_status(self):
        now = datetime(2026, 11, 27, 14, tzinfo=UTC)
        snapshot = {
            "schema_version": 1, "updated_at_utc": "2026-11-27T13:05:00Z", "phase": "confirmation",
            "candidate": "volatility-regime", "cohort": 2, "cohorts_started": 2, "cohorts_failed": 1,
            "screening_passes": 1, "confirmation_passes": 0, "observed_candles": 105, "gap_events": 1,
            "next_eligible_at_utc": "2026-12-01T00:00:00+00:00", "latest_closed_open_utc": "2026-11-27T12:00:00Z",
            "next_step": "Wait for the confirmation window to close.",
        }
        with TemporaryDirectory() as directory:
            base = Path(directory)
            status_path = base / "research" / "status.json"
            status_path.parent.mkdir()
            status_path.write_text(json.dumps(snapshot), encoding="utf-8")
            before = status_path.read_bytes()
            with (
                patch("sys.argv", ["daily_report", "--state-dir", directory, "--all-strategies"]),
                patch.object(daily_report, "datetime", wraps=datetime) as clock,
                patch.object(daily_report, "send_telegram") as sender,
                redirect_stdout(io.StringIO()) as output,
            ):
                clock.now.return_value = now
                daily_report.main()
                first = output.getvalue()
                daily_report.main()
                self.assertEqual(output.getvalue(), first * 2)
                sender.assert_not_called()
            self.assertEqual(status_path.read_bytes(), before)
            for expected in (
                "Phase · confirmation", "Candidate · volatility-regime · cohort 2",
                "Cohorts · 2 started · 1 failed", "screening passes 1 · confirmation passes 0",
                "closed candles 105 · gap events 1", "Status updated · 2026-11-27 13:05 UTC",
                "Latest observed candle open · 2026-11-27 12:00 UTC", "Next eligible time · 2026-12-01 00:00 UTC",
                "Next step · Collect wholly new data through the fixed confirmation end.",
            ):
                self.assertIn(expected, first)
            self.assertNotIn("Research status is stale", first)
            stale = daily_report.build_digest(base, now.date(), now=now + timedelta(hours=2))
            self.assertIn("Research status is stale", stale)
            self.assertIn("Phase · confirmation", stale)

            for invalid in (
                b"{", b"null", json.dumps(dict(snapshot, schema_version=2)).encode(),
                json.dumps(dict(snapshot, observed_candles=True)).encode(),
                json.dumps(dict(snapshot, updated_at_utc="2026-11-27T12:00:00")).encode(),
                json.dumps(dict(snapshot, updated_at_utc="2026-11-28T12:00:00Z")).encode(),
            ):
                with self.subTest(invalid=invalid):
                    status_path.write_bytes(invalid)
                    report = daily_report.build_digest(base, now.date(), now=now)
                    self.assertIn("Research status is unavailable or invalid", report)
                    self.assertIn("Paper ledger is unavailable", report)
                    self.assertEqual(status_path.read_bytes(), invalid)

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

    def test_monitoring_preview_shows_valid_progress_and_ignores_invalid_details(self):
        now = datetime(2026, 11, 27, 14, tzinfo=UTC)
        snapshot = {
            "schema_version": 1, "updated_at_utc": now.isoformat(), "phase": "monitoring",
            "candidate": "volatility-regime", "cohorts_started": 2, "cohorts_failed": 1, "screening_passes": 1,
            "confirmation_passes": 1, "observed_candles": 512, "gap_events": 0,
            "stage_start_utc": "2026-11-26T00:00:00Z", "next_eligible_at_utc": "2027-02-18T00:00:00Z",
            "stage_hours_observed": 38, "stage_hours_planned": 2016, "monitoring_blocks_completed": 2,
            "monitoring_passes": 2, "latest_decision": "PASS", "latest_stressed_net_usd": 22.355,
        }
        with TemporaryDirectory() as directory:
            base = Path(directory)
            status_path = base / "research" / "status.json"
            status_path.parent.mkdir()
            status_path.write_text(json.dumps(snapshot), encoding="utf-8")
            report = daily_report.build_digest(base, now.date(), now=now)
            for value in (
                "Phase · Paper-qualified shadow monitoring", "Block start · 2026-11-26 00:00 UTC",
                "Block progress · 38/2016 closed hours", "Next eligible time · 2027-02-18 00:00 UTC",
                "Monitoring · 2 completed · 2 passed", "Latest decision · PASS",
                "Latest completed block stressed P&L · +22.36 USD", "Next step · Continue through the fixed 84-day block.",
            ):
                self.assertIn(value, report)
            self.assertNotIn("Reviewer", report)

            invalid = dict(snapshot, candidate="123:private-token", stage_start_utc="private-text",
                           stage_hours_observed=True, next_eligible_at_utc="private-text", monitoring_passes=3,
                           latest_decision=["private-text"], latest_stressed_net_usd=float("inf"),
                           next_step="private-text", handoff_error="private-text")
            status_path.write_text(json.dumps(invalid), encoding="utf-8")
            report = daily_report.build_digest(base, now.date(), now=now)
            self.assertIn("Phase · Paper-qualified shadow monitoring", report)
            self.assertIn("Paper ledger is unavailable", report)
            for value in ("private", "Block start", "Next eligible time", "Block progress", "Monitoring ·",
                          "Latest decision", "Latest completed block"):
                self.assertNotIn(value, report)

    def test_reviewer_health_shows_current_request_and_weekly_retry(self):
        now = datetime(2026, 11, 27, 14, tzinfo=UTC)
        snapshot = {
            "schema_version": 1, "updated_at_utc": now.isoformat(), "phase": "replenishment_required",
            "library_sequence": 3, "cohorts_started": 2, "cohorts_failed": 2, "screening_passes": 0,
            "confirmation_passes": 0, "observed_candles": 105, "gap_events": 1,
        }
        health = {"state": "backoff", "event": "library-4", "calls": 8,
                  "retry_at": int((now + timedelta(days=7)).timestamp()), "last_error": "TimeoutExpired"}
        with TemporaryDirectory() as directory:
            base = Path(directory)
            research = base / "research"
            research.mkdir()
            status_path, health_path = (research / filename for filename in ("status.json", "review-health.json"))
            status_path.write_text(json.dumps(snapshot), encoding="utf-8")

            def report(at=now):
                return daily_report.build_digest(base, at.date(), now=at)

            self.assertIn("Reviewer · pending", report())
            health_path.write_text(json.dumps(health), encoding="utf-8")
            before = health_path.read_bytes()
            for value in ("Reviewer · paused for backoff · calls 8", "Next reviewer retry · 2026-12-04 14:00 UTC",
                          "Reviewer last error · TimeoutExpired", "Paper ledger is unavailable"):
                self.assertIn(value, report())
            self.assertIn("Reviewer retry due since", report(now + timedelta(days=8)))
            self.assertEqual(before, health_path.read_bytes())

            health_path.write_text(json.dumps(dict(health, event="library-3")), encoding="utf-8")
            self.assertIn("Reviewer · pending", report())
            self.assertNotIn("Next reviewer retry", report())
            digest = "a" * 64
            status_path.write_text(json.dumps(dict(snapshot, phase="review_required", pending_evidence_sha256=digest)),
                                   encoding="utf-8")
            health_path.write_text(json.dumps(dict(health, state="retry_wait", event=f"evidence-{digest}", calls=1,
                                                   retry_at=int((now + timedelta(minutes=15)).timestamp()))), encoding="utf-8")
            self.assertIn("Reviewer · waiting to retry · calls 1", report())
            self.assertIn("Next reviewer retry · 2026-11-27 14:15 UTC", report())
            health_path.write_text(json.dumps({"state": "unhealthy", "last_error": "raw message\nunsafe output"}), encoding="utf-8")
            self.assertIn("Reviewer · unhealthy", report())
            self.assertNotIn("unsafe output", report())
            health_path.write_text("{", encoding="utf-8")
            self.assertIn("Reviewer health is unavailable or invalid", report())
            status_path.write_text(json.dumps(dict(snapshot, phase="screening")), encoding="utf-8")
            self.assertNotIn("Reviewer", report())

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
