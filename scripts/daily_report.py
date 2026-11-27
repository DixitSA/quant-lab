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


def build_digest(base: Path, today: date) -> str:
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
