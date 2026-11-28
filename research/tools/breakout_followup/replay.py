"""Plan or replay the three independent, frozen BTC/USD breakout comparisons."""

import argparse
import gzip
import json
import math
import os
import platform
import subprocess
import sys
from collections import defaultdict
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from statistics import median
from tempfile import mkdtemp
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from pandas import read_feather
from research.tools.iteration import replay as base
from research.tools.iteration.prepare import verify


HERE = Path(__file__).resolve().parent
DATA = ROOT / 'data/breakout-followup'
PROTOCOL = Path('research/hypotheses/breakout-followup.json')
LOCK = PROTOCOL.with_name('breakout-followup-lock.json')
PROPOSALS = {key: PROTOCOL.with_name(f'breakout-followup-{key}.json') for key in ('filter', 'atr', 'time')}
PARENT = 'DonchianBreakout'
PARENT_SOURCE = base.SOURCES[PARENT]
CHALLENGERS = HERE / 'Followup.py'
WARMUP = 201


def iso(stamp):
    return datetime.fromtimestamp(stamp, UTC)


def wilder_atr(candles):
    """Independent implementation for checking the native TA-Lib decisions."""
    tr = [max(row.high - row.low, abs(row.high - prev.close), abs(row.low - prev.close))
          for prev, row in zip(candles, candles[1:])]
    atr = [math.nan] * 14 + [sum(tr[:14]) / 14]
    for move in tr[14:]:
        atr.append((13 * atr[-1] + move) / 14)
    return atr


def earliest_rule_exit(name, candles, atr, opened, closed):
    threshold = -math.inf
    for i in range(opened + 1, closed + 1):
        row = candles[i - 1]
        if name == 'DonchianTimeExit':
            if (candles[i].date - candles[opened].date).total_seconds() >= 172800:
                return i, 'time_48h'
        elif name == 'DonchianAtrExit':
            threshold = max(threshold, row.high - 3 * atr[i - 1])
            if row.close < threshold:
                return i, 'atr14_ratchet'
        elif row.volume > 0 and row.close < min(candle.low for candle in candles[i - 11:i - 1]):
            return i, 'exit_signal'
    return None


def trade_quality(values):
    winners = [pnl for pnl in values if pnl > 0]
    losers = [pnl for pnl in values if pnl < 0]
    return {
        'trades': len(values), 'wins': len(winners), 'losses': len(losers),
        'draws': len(values) - len(winners) - len(losers),
        'win_rate': len(winners) / len(values) if values else None,
        'profit_factor': sum(winners) / -sum(losers) if losers else None,
    }


def account(candles, round_trips):
    orders = defaultdict(list)
    gross, net, stressed, holding = [], [], [], []
    for buy_index, sell_index, quantity, buy_price, sell_price in round_trips:
        buy_date, sell_date = candles[buy_index].date, candles[sell_index].date
        orders[buy_date].append((1, quantity, buy_price))
        orders[sell_date].append((-1, quantity, sell_price))
        buy, sell = quantity * buy_price, quantity * sell_price
        gross.append(sell - buy)
        net.append(sell * (1 - base.FEE) - buy * (1 + base.FEE))
        stressed.append(sell * (1 - base.STRESS) * (1 - base.FEE) - buy * (1 + base.STRESS) * (1 + base.FEE))
        holding.append((sell_date - buy_date).total_seconds() / 3600)
    result = {'gross': {'profit_usd': sum(gross), **trade_quality(gross)},
              'median_holding_hours': median(holding) if holding else None}
    for label, stress, pnl in (('fee_only', 0, net), ('stressed', base.STRESS, stressed)):
        result[label] = base.value_orders(candles[WARMUP:], orders, stress) | trade_quality(pnl)
        if not math.isclose(result[label]['profit_usd'], sum(pnl), abs_tol=1e-7):
            raise ValueError('Per-trade returns do not reconcile to the order ledger')
    return result


def audit(name, result, candles):
    expected = {
        'strategy_name': name, 'pairlist': [base.PAIR], 'timeframe': '1h', 'trading_mode': 'spot',
        'backtest_start_ts': int(candles[WARMUP].date.timestamp() * 1000),
        'backtest_end_ts': int(candles[-1].date.timestamp() * 1000),
        'starting_balance': base.WALLET, 'dry_run_wallet': base.WALLET, 'stake_amount': base.STAKE,
        'max_open_trades_setting': 1, 'stoploss': -0.1, 'minimal_roi': {}, 'trailing_stop': False,
        'total_trades': len(result['trades']), 'trade_count_short': 0, 'use_exit_signal': True,
    }
    if any(result[key] != value for key, value in expected.items()):
        raise ValueError(f'Unexpected native test configuration for {name}')
    clock = {int(candle.date.timestamp() * 1000): i for i, candle in enumerate(candles)}
    atr = wilder_atr(candles) if name == 'DonchianAtrExit' else []
    preceding_exit = WARMUP
    forced = 0
    exits = defaultdict(int)
    trips = []
    for trade in result['trades']:
        if (trade['pair'] != base.PAIR or trade['is_short'] or trade['is_open'] or trade['leverage'] != 1
                or trade['fee_open'] != base.FEE or trade['fee_close'] != base.FEE
                or trade['initial_stop_loss_ratio'] != -0.1):
            raise ValueError(f'Unexpected position settings for {name}')
        opened, closed = (clock.get(trade[key], -1) for key in ('open_timestamp', 'close_timestamp'))
        if not WARMUP < opened <= closed < len(candles) or not preceding_exit <= opened < len(candles) - 1:
            raise ValueError('Order timestamps outside the clock or overlapping positions')
        preceding_exit = closed
        entry, exit_order = trade['orders']
        if not math.isfinite(trade['amount']) or trade['amount'] <= 0:
            raise ValueError('Nonpositive native order quantity')
        for order, index, opening in ((entry, opened, True), (exit_order, closed, False)):
            candle = candles[index]
            if (order['amount'] != trade['amount'] or candle.volume <= 0
                    or order['ft_order_side'] != ('buy' if opening else 'sell') or order['ft_is_entry'] != opening
                    or clock.get(order['order_filled_timestamp']) != index
                    or not math.isfinite(order['safe_price']) or order['safe_price'] <= 0):
                raise ValueError('Native order does not match audited fill')
        previous = candles[opened - 1]
        if (previous.volume <= 0 or previous.close <= max(row.high for row in candles[opened - 21:opened - 1])
                or not math.isclose(entry['safe_price'], candles[opened].open, abs_tol=0.11)
                or not math.isclose(entry['safe_price'] * entry['amount'], base.STAKE, abs_tol=0.01)):
            raise ValueError('Entry violated the 20-hour causal channel or open price')
        if name == 'DonchianTrendFilter' and previous.close <= sum(row.close for row in candles[opened - 200:opened]) / 200:
            raise ValueError('Entry violated the closed-candle SMA200 filter')
        reason = trade['exit_reason']
        exits[reason] += 1
        final = candles[closed]
        expected_exit = earliest_rule_exit(name, candles, atr, opened, closed)
        if reason == 'stop_loss':
            stop = trade['initial_stop_loss_abs']
            expected_price = final.open if stop > final.high else stop
            if expected_exit is not None or final.low > stop or not math.isclose(exit_order['safe_price'], expected_price, abs_tol=0.11):
                raise ValueError('Hard stop fill conflicts with native precedence or candle price')
        else:
            if reason == 'force_exit':
                if closed != len(candles) - 1 or expected_exit is not None:
                    raise ValueError('Force liquidation violated exit priority or boundary')
                forced += 1
            elif expected_exit != (closed, reason):
                raise ValueError(f'Exit is not the earliest causal exit for {name}')
            if not math.isclose(exit_order['safe_price'], final.open, abs_tol=0.11):
                raise ValueError('Exit price differs from native candle open')
        trips.append((opened, closed, entry['amount'], entry['safe_price'], exit_order['safe_price']))
    scored = account(candles, trips)
    if (not math.isclose(scored['fee_only']['ending_balance_usd'], result['final_balance'], abs_tol=0.01)
            or not math.isclose(scored['fee_only']['profit_usd'], result['profit_total_abs'], abs_tol=0.01)):
        raise ValueError(f'{name} position orders do not reconcile to native net P&L')
    return scored | {'natural_closes': len(trips) - forced, 'force_exits': forced, 'exit_reasons': dict(exits),
                     'trades_sha256': base.json_hash(result['trades'])}


def verdict(parent, child, passive):
    c, p = child['stressed'], parent['stressed']
    checks = {
        'minimum_natural_closes': child['natural_closes'] >= 8,
        'positive_gross': child['gross']['profit_usd'] > 0,
        'gross_beats_parent': child['gross']['profit_usd'] > parent['gross']['profit_usd'],
        'stress_beats_cash': c['profit_usd'] > 0,
        'stress_beats_parent': c['profit_usd'] > p['profit_usd'],
        'stress_beats_passive': c['profit_usd'] > passive['stressed']['profit_usd'],
        'stress_marked_drawdown_no_worse': c['marked_drawdown_ratio'] <= p['marked_drawdown_ratio'],
    }
    decision = 'INCONCLUSIVE' if not checks['minimum_natural_closes'] else 'PASS' if all(checks.values()) else 'REJECT'
    return {'decision': decision, 'checks': checks}


def load_inputs():
    frozen = json.loads((ROOT / LOCK).read_bytes())
    for relative, expected in frozen['sha256_lf'].items():
        if base.normalized_hash(ROOT / relative) != expected:
            raise ValueError(f'Frozen input content changed: {relative}')
    proposal = json.loads((ROOT / PROTOCOL).read_bytes())
    if (proposal['warmup_rows'], proposal['wallet_usd'], proposal['stake_usd'], proposal['fee_per_fill'], proposal['stress_each_side']) != (
            WARMUP, base.WALLET, base.STAKE, base.FEE, base.STRESS):
        raise ValueError('Runner and shared capital/cost protocol disagree')
    if (base.normalized_hash(ROOT / PARENT_SOURCE) != proposal['control_sha256_lf']
            or base.normalized_hash(ROOT / base.CONFIG) != proposal['config_sha256_lf']):
        raise ValueError('Parent source or common config changed')
    release = {name: version(name) for name in proposal['engine']}
    if release != proposal['engine']:
        raise ValueError('Installed Freqtrade or CCXT release differs from protocol')
    for name, expected in proposal['files'].items():
        verify((DATA / name).read_bytes(), expected, name)
    frame = read_feather(DATA / base.CANDLES)
    base.check_clock(frame, iso(proposal['window']['start']), iso(proposal['window']['end_exclusive']))
    staged = {'paper.json': (ROOT / base.CONFIG).read_bytes(),
              f'strategy/{PARENT_SOURCE.name}': (ROOT / PARENT_SOURCE).read_bytes(),
              f'strategy/{CHALLENGERS.name}': CHALLENGERS.read_bytes()}
    for name, metadata in frozen['kraken_metadata'].items():
        payload = gzip.decompress((ROOT / metadata['path']).read_bytes())
        if base.digest(payload) != metadata['sha256']:
            raise ValueError(f'Frozen Kraken metadata changed: {name}')
        staged[name] = payload
    return frozen, proposal, frame, staged, release


def run_pair(work, candidate, trimmed, staged, interval, record):
    for directory in ('candles', 'user_data', 'export', 'strategy'):
        (work / directory).mkdir()
    for name, contents in staged.items():
        (work / name).write_bytes(contents)
    staged_candles = work / 'candles' / base.CANDLES
    trimmed.to_feather(staged_candles, compression='uncompressed')
    candle_hash = base.file_hash(staged_candles)
    command = [
        '-I', '-X', 'utf8', str(Path(base.__file__).resolve()), '--engine', 'backtesting', '--config', 'paper.json',
        '--strategy-list', PARENT, candidate, '--strategy-path', 'strategy', '--userdir', 'user_data',
        '--datadir', 'candles', '--data-format-ohlcv', 'feather', '--pairs', base.PAIR, '--timeframe', '1h',
        '--timerange', f"{interval['start']}-{interval['end_exclusive'] - 3600}", '--fee', str(base.FEE),
        '--cache', 'none', '--export', 'trades', '--backtest-directory', 'export', '--no-color',
    ]
    record.update(command=['python', *command[:3], 'research/tools/iteration/replay.py', *command[4:]],
                  staged_feather_sha256=candle_hash)
    log = work / 'engine.log'
    env = {name: val for name, val in os.environ.items() if name.upper() in base.ENV_KEYS}
    with log.open('wb') as output:
        process = subprocess.run([sys.executable, *command], cwd=work, env=env, stdout=output,
                                 stderr=subprocess.STDOUT, check=False, timeout=180)
    record.update(engine_exit_code=process.returncode, engine_log_sha256=base.file_hash(log))
    if process.returncode:
        raise ValueError(f'Native command failed; see {log.relative_to(ROOT)}')
    if base.file_hash(staged_candles) != candle_hash or any((work / name).read_bytes() != value for name, value in staged.items()):
        raise ValueError('Native Freqtrade changed staged inputs')
    archive, = (work / 'export').glob('backtest-result-*.zip')
    record.update(engine_archive=archive.relative_to(work).as_posix(), engine_archive_sha256=base.file_hash(archive))
    with ZipFile(archive) as bundle:
        exported = json.loads(bundle.read(archive.with_suffix('.json').name))['strategy']
        for name, source in ((PARENT, PARENT_SOURCE), (candidate, CHALLENGERS)):
            if bundle.read(f'{archive.stem}_{name}.py') != staged[f'strategy/{source.name}']:
                raise ValueError(f'Archived strategy source differs for {name}')
    if set(exported) != {PARENT, candidate}:
        raise ValueError('Unexpected peer in paired native output')
    candles = list(trimmed.itertuples(index=False))
    scores = {name: audit(name, exported[name], candles) for name in (PARENT, candidate)}
    first, last = WARMUP + 1, len(candles) - 1
    if min(candles[first].volume, candles[last].volume) <= 0:
        raise ValueError('Nonpositive volume at the passive fill clock')
    scores['cash'] = account(candles, [])
    scores['passive'] = account(candles, [(first, last, base.STAKE / candles[first].open, candles[first].open, candles[last].open)])
    record['results'] = scores
    record['validation'] = verdict(scores[PARENT], scores[candidate], scores['passive'])


def run(mode, keys):
    frozen, protocol, frame, staged, release = load_inputs()
    previous = None
    failed = False
    for key in PROPOSALS:
        proposal = json.loads((ROOT / PROPOSALS[key]).read_bytes())
        interval = proposal['interval']
        start, end, warm = (interval[field] for field in ('start', 'end_exclusive', 'warmup_start'))
        if (previous not in (None, start) or start - warm != WARMUP * 3600
                or (end - start) // 3600 != interval['retained_hours'] or interval['excluded_hours'] != 0):
            raise ValueError('Frozen evaluation intervals or common warm-up changed')
        previous = end
        trimmed = frame.loc[frame['date'].ge(iso(warm)) & frame['date'].lt(iso(end))].reset_index(drop=True)
        base.check_clock(trimmed, iso(warm), iso(end))
        if key not in keys:
            continue
        print(f'{key}: decisions {iso(start).isoformat()} to {iso(end).isoformat()} exclusive; {len(trimmed) - WARMUP}h and {WARMUP} warm-up.', flush=True)
        if mode != 'run':
            continue
        folder = ROOT / 'data/replays'
        folder.mkdir(exist_ok=True)
        work = Path(mkdtemp(prefix=f'breakout-{key}-', dir=folder))
        record = {
            'schema_version': 1, 'hypothesis_id': proposal['hypothesis_id'], 'trial': proposal['trial'],
            'candidate': proposal['candidate'], 'started_at_utc': datetime.now(UTC).isoformat(),
            'preregistration': PROPOSALS[key].as_posix(), 'protocol': PROTOCOL.as_posix(),
            'revision': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
            'inputs': frozen, 'environment': {**release, 'python': platform.python_version(), 'platform': platform.system()},
            'source_files': protocol['files'], 'source_gaps': protocol['window']['missing_hour_opens'],
            'evaluation_clock': interval | {'first_executable': start + 3600, 'liquidation_open': end - 3600},
            'reproduction': f'uv run --frozen python research/tools/breakout_followup/replay.py run {key}',
            'local_artifacts': work.relative_to(ROOT).as_posix(),
            'limitations': protocol['limits'],
            'comparators': protocol['capital'], 'cost_model': protocol['marks'],
        }
        try:
            run_pair(work, proposal['candidate'], trimmed, staged, interval, record)
            record['status'] = 'completed'
        except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
            record.update(status='failed', validation={'decision': 'INCONCLUSIVE', 'error': str(error)})
            failed = True
        path = work / 'report.json'
        path.write_bytes((json.dumps(record, indent=2, allow_nan=False) + '\n').encode())
        print(path, flush=True)
    return int(failed)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('plan', 'run'))
    parser.add_argument('trial', choices=PROPOSALS, nargs='?')
    args = parser.parse_args()
    raise SystemExit(run(args.mode, [args.trial] if args.trial else PROPOSALS))
