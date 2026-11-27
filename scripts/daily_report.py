import argparse
import http.client
import json
import math
import os
import re
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

if __package__:
    from .paper import ROOT, STRATEGIES, check_health, strategy_state
else:
    from paper import ROOT, STRATEGIES, check_health, strategy_state


SECRET_DIR = Path("/run/secrets")
RESEARCH_MAX_AGE = timedelta(hours=2)
RESEARCH_PHASES = {
    "screening": ("screening", "Collect through the fixed screening end."),
    "confirmation": ("confirmation", "Collect wholly new data through the fixed confirmation end."),
    "review_required": ("review required", "Await independent review of the pending evidence."),
    "replenishment_required": ("replenishment required", "Continue collecting while the next library is reviewed."),
    "monitoring": ("Paper-qualified shadow monitoring", "Continue through the fixed 84-day block."),
    "review_approved_stop": ("review approved stop", "Independent review approved and the research cycle stopped."),
}
RESEARCH_DECISIONS = {
    "PASS": "PASS", "REJECT": "REJECT", "INCONCLUSIVE": "INCONCLUSIVE",
    "REVIEW_APPROVED": "review approved", "REVIEW_REJECTED": "review rejected",
}
REVIEW_STATES = {
    "idle": "pending",
    "pending": "pending",
    "retry_wait": "waiting to retry",
    "backoff": "paused for backoff",
    "unhealthy": "unhealthy",
    "exhausted": "unhealthy (attempt limit reached)",
    "handoff_ready": "handoff ready",
    "superseded": "pending (previous request superseded)",
}
REVIEW_ERRORS = {
    "CalledProcessError", "FileNotFoundError", "IntegrityError", "JSONDecodeError", "KeyError", "OSError",
    "OperationalError", "PermissionError", "SubprocessError", "TimeoutError", "TimeoutExpired", "TypeError",
    "UnicodeDecodeError", "ValueError",
}


def ledger_coverage(ledger: sqlite3.Connection, report_day: date, today: date) -> str:
    try:
        row = ledger.execute(
            "SELECT datetime_value FROM KeyValueStore WHERE key = 'bot_start_time' ORDER BY id LIMIT 1"
        ).fetchone()
        recorded = datetime.fromisoformat(row[0]) if row and row[0] else None
    except (sqlite3.Error, TypeError, ValueError):
        recorded = None
    if recorded is None:
        return "Coverage: ledger start unknown."
    started = recorded.astimezone(UTC) if recorded.tzinfo else recorded.replace(tzinfo=UTC)
    stamp = f"{started:%Y-%m-%d %H:%M:%S} UTC"
    if started.date() >= today:
        return f"Coverage: wallet began after the report day ({stamp})."
    if started.date() == report_day and started.time() != datetime.min.time():
        return f"Coverage: partial first day from {stamp}."
    return f"Coverage: ledger began {stamp}."


def report_lines(state: Path, today: date, *, include_coverage: bool = False) -> list[str]:
    report_day = today - timedelta(days=1)
    healthy = check_health(state)
    lines = ["Paper heartbeat is current." if healthy else "ALERT: Paper heartbeat is missing or stale."]

    database = (state / "paper.sqlite").absolute().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(database, uri=True, timeout=3)) as ledger:
            ledger.execute("BEGIN")
            closed, with_profit, profit = ledger.execute(
                """
                SELECT COUNT(*), COUNT(close_profit_abs), SUM(close_profit_abs)
                FROM trades
                WHERE is_open = 0 AND close_date >= ? AND close_date < ?
                """,
                (report_day.isoformat(), today.isoformat()),
            ).fetchone()
            positions = ledger.execute(
                "SELECT pair, amount, stake_amount FROM trades WHERE is_open = 1 AND amount > 0 ORDER BY id"
            ).fetchall()
            if include_coverage:
                lines.append(ledger_coverage(ledger, report_day, today))
    except sqlite3.Error:
        if include_coverage:
            lines.append("Coverage: ledger unavailable.")
        lines.append("ALERT: Paper ledger is unavailable. Trade counts, realized P&L and open positions are unknown.")
        return lines

    lines.append(f"Closed trades: {closed}")
    if not closed:
        lines.append("Realized P&L: 0.00 USD")
    elif with_profit == closed and profit is not None and math.isfinite(profit):
        lines.append(f"Realized P&L: {profit:.2f} USD")
    else:
        lines.append("ALERT: Realized P&L is unavailable for one or more closed trades.")
    lines.append(f"Open positions now: {len(positions)}")
    for pair, amount, stake in positions:
        base = pair.partition("/")[0]
        lines.append(f"{pair} · {amount:.8f} {base} · {stake:.2f} USD stake")
    return lines


def build_report(state: Path, today: date) -> str:
    title = f"Quant Lab paper report for {today - timedelta(days=1)} UTC"
    return "\n".join([title, *report_lines(state, today)])


def utc_status_time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() != timedelta(0):
        raise ValueError("Expected a UTC timestamp")
    return stamp


def read_status(path: Path) -> dict:
    with path.open("rb") as source:
        payload = source.read(16_385)
    if len(payload) > 16_384:
        raise ValueError("Oversize status")
    status = json.loads(payload)
    if not isinstance(status, dict):
        raise ValueError("Expected a status object")
    return status


def reviewer_lines(path: Path, status: dict, now: datetime) -> list[str]:
    try:
        health = read_status(path)
        state = REVIEW_STATES[health["state"]]
        sequence, evidence = status.get("library_sequence"), status.get("pending_evidence_sha256")
        event = None
        if status["phase"] == "replenishment_required" and type(sequence) is int:
            event = f"library-{sequence + 1}"
        elif status["phase"] == "review_required" and isinstance(evidence, str):
            event = f"evidence-{evidence}"
        if event is not None and health.get("event") not in (None, event):
            return ["Reviewer · pending"]
        retry_at = health.get("retry_at", 0)
        if type(retry_at) is not int or retry_at < 0:
            raise ValueError("Invalid reviewer retry timestamp")
        retry = datetime.fromtimestamp(retry_at, UTC) if retry_at else None
    except FileNotFoundError:
        return ["Reviewer · pending"]
    except (OSError, OverflowError, KeyError, TypeError, ValueError, RecursionError):
        return ["ALERT: Reviewer health is unavailable or invalid."]

    calls, error = health.get("calls"), health.get("last_error")
    call_count = f" · calls {calls}" if type(calls) is int and 0 <= calls <= 1_000_000 else ""
    lines = [f"Reviewer · {state}{call_count}"]
    if retry is not None and health["state"] in {"retry_wait", "backoff"}:
        label = "Next reviewer retry" if retry > now else "Reviewer retry due since"
        lines.append(f"{label} · {retry:%Y-%m-%d %H:%M} UTC")
    if isinstance(error, str) and error in REVIEW_ERRORS:
        lines.append(f"Reviewer last error · {error}")
    return lines


def research_lines(base: Path, now: datetime) -> list[str]:
    research = base / "research"
    try:
        status = read_status(research / "status.json")
        if type(status["schema_version"]) is not int or status["schema_version"] != 1:
            raise ValueError("Unsupported status schema")
        phase, next_step = RESEARCH_PHASES[status["phase"]]
        updated = utc_status_time(status["updated_at_utc"])
        if updated > now + timedelta(minutes=1):
            raise ValueError("Future status")
        counters = ("cohorts_started", "cohorts_failed", "screening_passes", "confirmation_passes", "observed_candles", "gap_events")
        if any(type(status[key]) is not int or status[key] < 0 for key in counters):
            raise ValueError("Invalid evidence counts")
    except FileNotFoundError:
        return ["Research status has not been recorded yet."]
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return ["ALERT: Research status is unavailable or invalid."]

    lines = [f"Phase · {phase}"]
    if now - updated > RESEARCH_MAX_AGE:
        lines.insert(0, "ALERT: Research status is stale (over 2 hours old).")
    candidate, cohort = status.get("candidate"), status.get("cohort")
    if isinstance(candidate, str) and re.fullmatch(r"[a-z][a-z0-9-]{2,63}", candidate):
        cohort_label = f" · cohort {cohort}" if type(cohort) is int and 0 <= cohort <= 1_000_000 else ""
        lines.append(f"Candidate · {candidate}{cohort_label}")
    lines.extend([
        f"Cohorts · {status['cohorts_started']} started · {status['cohorts_failed']} failed",
        f"Evidence · screening passes {status['screening_passes']} · confirmation passes {status['confirmation_passes']}",
        f"Capture · closed candles {status['observed_candles']} · gap events {status['gap_events']}",
        f"Status updated · {updated:%Y-%m-%d %H:%M} UTC",
    ])
    for key, label in (("latest_closed_open_utc", "Latest observed candle open"),
                       ("stage_start_utc", "Block start"), ("next_eligible_at_utc", "Next eligible time")):
        try:
            stamp = utc_status_time(status.get(key))
        except (TypeError, ValueError):
            continue
        lines.append(f"{label} · {stamp:%Y-%m-%d %H:%M} UTC")
    hours, planned = status.get("stage_hours_observed"), status.get("stage_hours_planned")
    if type(hours) is int and type(planned) is int and 0 <= hours <= planned <= 100_000 and planned:
        lines.append(f"Block progress · {hours}/{planned} closed hours")
    blocks, passes = status.get("monitoring_blocks_completed"), status.get("monitoring_passes")
    if (type(blocks) is int and type(passes) is int and 0 <= passes <= blocks <= 1_000_000
            and (blocks or status["phase"] == "monitoring")):
        lines.append(f"Monitoring · {blocks} completed · {passes} passed")
    outcome, net = status.get("latest_decision"), status.get("latest_stressed_net_usd")
    if isinstance(outcome, str) and outcome in RESEARCH_DECISIONS:
        lines.append(f"Latest decision · {RESEARCH_DECISIONS[outcome]}")
    if type(net) in (int, float) and -1e9 <= net <= 1e9:
        lines.append(f"Latest completed block stressed P&L · {net:+.2f} USD")
    lines.append(f"Next step · {next_step}")
    if status["phase"] in {"review_required", "replenishment_required"}:
        lines.extend(reviewer_lines(research / "review-health.json", status, now))
    return lines


def build_digest(base: Path, today: date, *, now: datetime | None = None) -> str:
    lines = [
        f"Quant Lab paper comparison for {today - timedelta(days=1)} UTC",
        "Independent simulated wallets. Ledger dates show record coverage. Uptime during the report day is unverified.",
    ]
    for strategy in STRATEGIES:
        lines.extend(["", strategy])
        try:
            state = strategy_state(base, strategy)
        except (OSError, RuntimeError, ValueError):
            lines.append("ALERT: Paper state unavailable. Coverage, heartbeat and trade figures are unknown.")
        else:
            lines.extend(report_lines(state, today, include_coverage=True))
    lines.extend(["", "Research cycle", *research_lines(base, now or datetime.now(UTC))])
    return "\n".join(lines)


def send_telegram(message: str) -> None:
    credentials = Path(os.environ.get("CREDENTIALS_DIRECTORY") or SECRET_DIR)
    try:
        token = (credentials / "telegram_bot_token").read_text(encoding="ascii").strip()
        chat_id = (credentials / "telegram_chat_id").read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        raise ValueError("Telegram secret files are missing or unreadable.") from None
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"-?[0-9]{1,16}", chat_id):
        raise ValueError("Telegram secret files must contain a bot token and a numeric chat ID.")

    payload = json.dumps({"chat_id": int(chat_id), "text": message}).encode("utf-8")
    try:
        with closing(http.client.HTTPSConnection("api.telegram.org", timeout=10)) as connection:
            connection.request(
                "POST", f"/bot{token}/sendMessage", body=payload, headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            if 200 <= response.status < 300:
                result = json.loads(response.read(65536))
                if isinstance(result, dict) and result.get("ok") is True:
                    return
    except (OSError, http.client.HTTPException, ValueError):
        pass
    raise ValueError("Telegram did not confirm delivery.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Report paper trades for the preceding UTC calendar day.")
    parser.add_argument("--state-dir", type=Path, default=ROOT / "state", help="Directory with paper ledger and logs.")
    parser.add_argument("--all-strategies", action="store_true", help="Report the full roster under the native state directory.")
    parser.add_argument("--send", action="store_true", help="Send to Telegram using credential files.")
    args = parser.parse_args()

    today = datetime.now(UTC).date()
    message = (build_digest if args.all_strategies else build_report)(args.state_dir, today)
    if args.send:
        try:
            send_telegram(message)
        except ValueError as error:
            parser.exit(1, f"Paper report delivery failed. {error}\n")
        print("Telegram confirmed delivery of the paper report.")
    else:
        print(message)


if __name__ == "__main__":
    main()
