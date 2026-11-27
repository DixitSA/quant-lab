"""Replay the registered Donchian entry lookback trial in isolated native Freqtrade."""

import gzip
import ipaddress
import json
import math
import os
import platform
import subprocess
import sys
from collections import defaultdict
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / 'data/iteration'
PROPOSAL = Path('research/hypotheses/donchian-entry-72.json')
MANIFEST = Path('research/hypotheses/iteration-data.json')
AMENDMENT = Path('research/hypotheses/donchian-entry-72-amendment-1.json')
CANDLES = 'BTC_USD-1h.feather'
PAIR = 'BTC/USD'
HOUR = timedelta(hours=1)
WARMUP = 73
WALLET = 1000
STAKE = 100
FEE = 0.008
STRESS = 0.001
SOURCES = {
    'DonchianBreakout': Path('user_data/strategies/DonchianBreakout.py'),
    'Donchian72': Path(__file__).resolve().with_name('Donchian72.py').relative_to(ROOT),
}
CONFIG = Path('configs/paper.json')
ENV_KEYS = {'PATH', 'SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'TEMP', 'TMP', 'LANG', 'LC_ALL'}


def digest(data):
    return sha256(data).hexdigest()


def file_hash(path):
    return digest(path.read_bytes())


def normalized_hash(path):
    return digest(path.read_bytes().replace(b'\r\n', b'\n'))


def json_hash(value):
    return digest(json.dumps(value, separators=(',', ':'), sort_keys=True, allow_nan=False).encode())


def engine(argv):
    """Use CCXT's Kraken parser with frozen public responses and deny external sockets."""
    def network_guard(event, args):
        if event == 'socket.connect':
            address = args[1]
            # On Windows the asyncio wake-up socket pair internally connects on loopback.
            if isinstance(address, tuple) and not ipaddress.ip_address(address[0]).is_loopback:
                raise RuntimeError('External network access during offline replay')
        if event in {'socket.getaddrinfo', 'socket.gethostbyname', 'socket.gethostbyaddr', 'socket.sendto'}:
            raise RuntimeError(f'Network access during offline replay: {event}')

    sys.addaudithook(network_guard)
    import ccxt
    import ccxt.async_support
    from freqtrade.main import main

    fixtures = {
        'Assets': json.loads(Path('kraken-assets.json').read_bytes()),
        'AssetPairs': json.loads(Path('kraken-pairs.json').read_bytes()),
    }
    if any(fixture['error'] for fixture in fixtures.values()) or set(fixtures['AssetPairs']['result']) != {'XXBTZUSD'}:
        raise ValueError('Unexpected frozen Kraken metadata')

    def request(self, path, api=('public',), method='GET', params=None, config=None):
        if tuple(api) != ('public',) or method != 'GET' or params or path not in fixtures:
            raise RuntimeError(f'Unexpected CCXT request: {method} {api} {path}')
        return deepcopy(fixtures[path])

    async def async_request(self, path, api=('public',), method='GET', params=None, config=None):
        return request(self, path, api, method, params, config)

    ccxt.kraken.request = request
    ccxt.async_support.kraken.request = async_request
    main(argv)


def check_clock(frame, start, end):
    from pandas import date_range

    clock = date_range(start, end, freq='h', inclusive='left')
    if len(frame) != len(clock) or not (frame['date'].array == clock.array).all():
        raise ValueError('Missing, duplicate, unordered or out-of-window source candles')
    for date, opened, high, low, close, volume in frame.itertuples(index=False, name=None):
        if (not all(math.isfinite(value) for value in (opened, high, low, close, volume))
                or not 0 < low <= min(opened, close) <= max(opened, close) <= high or volume < 0):
            raise ValueError(f'Invalid source OHLCV at {date}')


def value_orders(candles, orders, stress):
    """Mark USD cash plus fee/stress-adjusted liquidation at every hourly close."""
    cash = peak = WALLET
    amount = turnover = drawdown = fees = adverse = 0.0
    exposure = fills = 0
    for candle in candles:
        for side, quantity, price in orders.get(candle.date, ()):
            gross = quantity * price
            execution = gross * (1 + side * stress)
            fees += execution * FEE
            adverse += abs(execution - gross)
            turnover += gross
            cash -= execution * (side + FEE)
            amount += side * quantity
            fills += 1
            if cash < -1e-8 or amount < -1e-8:
                raise ValueError('Negative cash or inventory in ledger')
        equity = cash + amount * candle.close * (1 - stress) * (1 - FEE)
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
        exposure += amount > 1e-8
    if abs(amount) > 1e-8 or fills != sum(map(len, orders.values())):
        raise ValueError('Unclosed inventory or order outside mark clock')
    return {
        'profit_usd': cash - WALLET, 'starting_balance_usd': WALLET, 'ending_balance_usd': cash,
        'return_ratio': cash / WALLET - 1, 'marked_drawdown_ratio': drawdown,
        'turnover_usd': turnover, 'fees_usd': fees, 'adverse_price_cost_usd': adverse,
        'exposure_ratio_hourly_closes': exposure / len(candles), 'filled_orders': fills,
    }


def audit_result(name, result, candles):
    start, end = candles[WARMUP].date, candles[-1].date
    expected = {
        'strategy_name': name, 'pairlist': [PAIR], 'timeframe': '1h', 'trading_mode': 'spot',
        'backtest_start_ts': int(start.timestamp() * 1000), 'backtest_end_ts': int(end.timestamp() * 1000),
        'starting_balance': WALLET, 'dry_run_wallet': WALLET, 'stake_amount': STAKE,
        'max_open_trades_setting': 1, 'stoploss': -0.10, 'minimal_roi': {}, 'trailing_stop': False,
        'total_trades': len(result['trades']), 'trade_count_short': 0, 'use_exit_signal': True,
    }
    for key, value in expected.items():
        if result[key] != value:
            raise ValueError(f'{name} engine export has unexpected {key}: {result[key]!r}')
    row_index = {int(candle.date.timestamp() * 1000): i for i, candle in enumerate(candles)}
    lookback = 20 if name == 'DonchianBreakout' else 72
    orders = defaultdict(list)
    prior_close = WARMUP
    force_exits = 0
    for trade in result['trades']:
        if (trade['pair'] != PAIR or trade['is_short'] or trade['is_open'] or trade['leverage'] != 1
                or trade['fee_open'] != FEE or trade['fee_close'] != FEE or trade['initial_stop_loss_ratio'] != -0.10):
            raise ValueError('Invalid spot trade direction, size, fee or state')
        if len(trade['orders']) != 2:
            raise ValueError('Expected one filled entry and one filled exit per trade')
        entry, exit_order = trade['orders']
        open_index, close_index = (row_index.get(trade[key], -1) for key in ('open_timestamp', 'close_timestamp'))
        if not WARMUP < open_index <= close_index < len(candles) or not prior_close <= open_index < len(candles) - 1:
            raise ValueError('Fill falls outside the executable clock or overlaps another trade')
        prior_close = close_index
        for order, index, side, direction, key in (
            (entry, open_index, 1, 'buy', 'open_timestamp'),
            (exit_order, close_index, -1, 'sell', 'close_timestamp'),
        ):
            if (order['order_filled_timestamp'] != trade[key] or order['ft_order_side'] != direction
                    or order['ft_is_entry'] != (side == 1) or order['amount'] != trade['amount']
                    or not math.isfinite(order['amount']) or order['amount'] <= 0 or candles[index].volume <= 0
                    or not math.isfinite(order['safe_price']) or order['safe_price'] <= 0):
                raise ValueError('Invalid filled order or nonpositive-volume fill clock')
            orders[candles[index].date].append((side, order['amount'], order['safe_price']))
        decision = candles[open_index - 1]
        history = candles[open_index - lookback - 1:open_index - 1]
        if (decision.volume <= 0 or decision.close <= max(row.high for row in history)
                or not math.isclose(entry['safe_price'], candles[open_index].open, abs_tol=0.11)
                or not math.isclose(entry['amount'] * entry['safe_price'], STAKE, abs_tol=0.01)):
            raise ValueError('Entry disagrees with causal breakout or native open-price fill')
        reason = trade['exit_reason']
        exit_candle = candles[close_index]
        if reason == 'exit_signal':
            decision = candles[close_index - 1]
            if decision.volume <= 0 or decision.close >= min(row.low for row in candles[close_index - 11:close_index - 1]):
                raise ValueError('Exit disagrees with causal breakdown')
        elif reason == 'force_exit':
            if close_index != len(candles) - 1:
                raise ValueError('Forced exit must fall on the final fold candle')
            force_exits += 1
        elif reason != 'stop_loss' or not exit_candle.low - 0.11 <= exit_order['safe_price'] <= exit_candle.high + 0.11:
            raise ValueError('Unexpected exit reason or native stop fill')
        if reason in {'exit_signal', 'force_exit'} and not math.isclose(exit_order['safe_price'], exit_candle.open, abs_tol=0.11):
            raise ValueError('Regular or forced exit disagrees with the executable open')

    fee_only = value_orders(candles[WARMUP:], orders, 0)
    stressed = value_orders(candles[WARMUP:], orders, STRESS)
    if (not math.isclose(fee_only['ending_balance_usd'], result['final_balance'], abs_tol=0.01)
            or not math.isclose(fee_only['profit_usd'], result['profit_total_abs'], abs_tol=0.01)):
        raise ValueError('Filled-order ledger disagrees with native Freqtrade wallet or P&L')
    return {
        'closed_trades': result['total_trades'], 'natural_closes': result['total_trades'] - force_exits,
        'forced_exits': force_exits, 'trades_sha256': json_hash(result['trades']),
        'fee_only': fee_only, 'stressed': stressed,
    }


def benchmarks(candles):
    first, last = candles[WARMUP + 1], candles[-1]
    if first.volume <= 0 or last.volume <= 0:
        raise ValueError('Passive comparator has a nonpositive-volume fill clock')
    quantity = STAKE / first.open
    passive = {first.date: [(1, quantity, first.open)], last.date: [(-1, quantity, last.open)]}
    return {
        'cash': {'fee_only': value_orders(candles[WARMUP:], {}, 0), 'stressed': value_orders(candles[WARMUP:], {}, STRESS)},
        'passive': {'fee_only': value_orders(candles[WARMUP:], passive, 0), 'stressed': value_orders(candles[WARMUP:], passive, STRESS)},
    }


def decision(runs):
    validations = [run for run in runs if run['purpose'] == 'validation']
    expected_ids = ['2025-Q1', '2025-Q2', '2025-Q3', '2025-Q4']
    if [run['id'] for run in validations] != expected_ids or any(run['status'] != 'complete' for run in validations):
        return {'decision': 'INCONCLUSIVE', 'reason': 'Four complete chronological validation folds are required.'}
    totals = {}
    for name in (*SOURCES, 'cash', 'passive'):
        results = [run['results'][name] for run in validations]
        totals[name] = {
            'natural_closes': sum(result.get('natural_closes', 0) for result in results),
            'forced_exits': sum(result.get('forced_exits', 0) for result in results),
        }
        for model in ('fee_only', 'stressed'):
            metrics = [result[model] for result in results]
            totals[name][model] = {
                key: sum(metric[key] for metric in metrics) for key in (
                    'profit_usd', 'turnover_usd', 'fees_usd', 'adverse_price_cost_usd', 'filled_orders',
                )
            }
            totals[name][model].update(
                return_ratio=totals[name][model]['profit_usd'] / (len(expected_ids) * WALLET),
                worst_fold_marked_drawdown_ratio=max(metric['marked_drawdown_ratio'] for metric in metrics),
            )
    child, parent, passive = (totals[name] for name in ('Donchian72', 'DonchianBreakout', 'passive'))
    stressed_child, stressed_parent = child['stressed'], parent['stressed']
    quarter_wins = sum(
        run['results']['Donchian72']['stressed']['profit_usd'] > run['results']['DonchianBreakout']['stressed']['profit_usd']
        for run in validations
    )
    checks = {
        'stress_net_positive': stressed_child['profit_usd'] > 0,
        'stress_beats_parent': stressed_child['profit_usd'] > stressed_parent['profit_usd'],
        'stress_beats_passive': stressed_child['profit_usd'] > passive['stressed']['profit_usd'],
        'parent_beaten_in_three_quarters': quarter_wins >= 3,
        'sufficient_nonforced_closes': child['natural_closes'] >= 20,
        'lower_turnover': child['fee_only']['turnover_usd'] < parent['fee_only']['turnover_usd'],
        'worst_stress_drawdown_no_worse': stressed_child['worst_fold_marked_drawdown_ratio'] <= stressed_parent['worst_fold_marked_drawdown_ratio'],
    }
    outcome = 'PASS' if all(checks.values()) else 'REJECT' if checks['sufficient_nonforced_closes'] else 'INCONCLUSIVE'
    return {'decision': outcome, 'checks': checks, 'quarter_wins': quarter_wins, 'aggregate': totals}


def select_fold(timestamps, fold):
    """Pick the prespecified longest eligible segment using timestamps alone."""
    nominal_start, nominal_end = (datetime.fromisoformat(fold[key]) for key in ('start', 'end_exclusive'))
    runs = []
    run_start = last = timestamps[0]
    for stamp in timestamps[1:]:
        if stamp != last + HOUR:
            runs.append((run_start, last + HOUR))
            run_start = stamp
        last = stamp
    runs.append((run_start, last + HOUR))

    candidates = []
    for first, stop in runs:
        start = max(first + WARMUP * HOUR, nominal_start)
        end = min(stop, nominal_end)
        if end - start >= 3 * HOUR:
            candidates.append((start, end))
    if not candidates:
        raise ValueError(f'No complete eligible segment for {fold["id"]}')
    start, end = min(candidates, key=lambda item: (item[0] - item[1], item[0]))
    nominal_hours = (nominal_end - nominal_start) // HOUR
    retained_hours = (end - start) // HOUR
    excluded = [(left, right) for left, right in ((nominal_start, start), (end, nominal_end)) if right > left]
    return {
        'warmup_start': (start - WARMUP * HOUR).isoformat(), 'start': start.isoformat(),
        'end_exclusive': end.isoformat(), 'nominal_hours': nominal_hours, 'retained_hours': retained_hours,
        'first_executable_open': (start + HOUR).isoformat(), 'liquidation_candle_open': (end - HOUR).isoformat(),
        'executable_opens': retained_hours - 1, 'excluded_hours': nominal_hours - retained_hours,
        'coverage_ratio': retained_hours / nominal_hours,
        'excluded_ranges_utc': [{'start': left.isoformat(), 'end_exclusive': right.isoformat(), 'hours': (right - left) // HOUR}
                                for left, right in excluded],
    }


def load_trial(report):
    from pandas import date_range, read_feather

    proposal, amendment, manifest = (json.loads((ROOT / name).read_bytes()) for name in (PROPOSAL, AMENDMENT, MANIFEST))
    if (normalized_hash(ROOT / PROPOSAL) != amendment['original']['sha256_lf']
            or normalized_hash(ROOT / MANIFEST) != amendment['frozen_data']['manifest_sha256_lf']):
        raise ValueError('Original protocol or immutable data manifest differs from the amendment')
    source_hashes = {name: normalized_hash(ROOT / path) for name, path in SOURCES.items()}
    if source_hashes != proposal['strategy_sha256_lf'] or normalized_hash(ROOT / CONFIG) != proposal['config_sha256_lf']:
        raise ValueError('Strategy or execution configuration changed after preregistration')
    releases = {name: version(name) for name in ('freqtrade', 'ccxt', 'pandas', 'pyarrow')}
    if releases['freqtrade'] != '2026.10' or releases['ccxt'] != '4.5.94':
        raise ValueError('Replay requires the pinned Freqtrade and CCXT releases')
    staged = {'paper.json': (ROOT / CONFIG).read_bytes()}
    staged.update({f'strategy/{path.name}': (ROOT / path).read_bytes() for path in SOURCES.values()})
    for name, fixture in proposal['kraken_metadata'].items():
        payload = gzip.decompress(Path(__file__).with_name(name + '.gz').read_bytes())
        if digest(payload) != fixture['sha256']:
            raise ValueError(f'Frozen metadata checksum mismatch for {name}')
        staged[name] = payload
    for name, artifact in manifest['files'].items():
        path = DATA / name
        if path.stat().st_size != artifact['bytes'] or file_hash(path) != artifact['sha256']:
            raise ValueError(f'Frozen historical data checksum mismatch for {name}')
    if manifest['files'][CANDLES]['sha256'] != amendment['frozen_data']['feather_sha256']:
        raise ValueError('Manifest does not identify the preregistered Feather input')
    frame = read_feather(DATA / CANDLES)
    dates = frame['date']
    window = manifest['window']
    clock = date_range(window['start_utc'], window['end_utc_exclusive'], freq='h', inclusive='left')
    missing = [stamp.isoformat() for stamp in clock.difference(dates)]
    if (list(frame.columns) != ['date', 'open', 'high', 'low', 'close', 'volume']
            or str(dates.dt.tz) != 'UTC' or not dates.is_unique or not dates.is_monotonic_increasing
            or not dates.isin(clock).all() or len(dates) != window['total_rows']
            or missing != window['missing_hour_opens_utc']):
        raise ValueError('Observed historical candle clock differs from the frozen manifest')
    report.update({
        'trial': amendment['trial'], 'original_trial': amendment['original'],
        'inputs': {path.as_posix(): normalized_hash(ROOT / path) for path in (
            PROPOSAL, AMENDMENT, MANIFEST, CONFIG, *SOURCES.values(), Path('uv.lock'), Path(__file__).relative_to(ROOT),
        )},
        'snapshot_files': manifest['files'], 'kraken_metadata': proposal['kraken_metadata'],
        'source_gaps_utc': missing, 'environment': {**releases, 'python': platform.python_version(), 'platform': platform.system()},
        'execution': proposal['execution'],
        'reproduction_command': 'uv run --frozen python research/tools/iteration/replay.py',
    })
    return proposal['folds_utc'], amendment['frozen_split_utc'], frame, staged


def run_fold(work, run, frame, staged):
    selection = run['selection']
    warmup_start, start, end = (datetime.fromisoformat(selection[key]) for key in ('warmup_start', 'start', 'end_exclusive'))
    frame = frame.loc[frame['date'].ge(warmup_start) & frame['date'].lt(end)].reset_index(drop=True)
    check_clock(frame, warmup_start, end)
    candles = list(frame.itertuples(index=False))
    for relative, contents in staged.items():
        path = work / relative
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(contents)
    for directory in ('candles', 'user_data', 'export'):
        (work / directory).mkdir()
    data_file = work / 'candles' / CANDLES
    frame.to_feather(data_file, compression='uncompressed')
    staged_hash = file_hash(data_file)
    command = [
        'backtesting', '--config', 'paper.json', '--strategy-list', *SOURCES, '--strategy-path', 'strategy',
        '--userdir', 'user_data', '--datadir', 'candles', '--data-format-ohlcv', 'feather', '--pairs', PAIR,
        '--timeframe', '1h', '--timerange', f'{int(start.timestamp())}-{int((end - HOUR).timestamp())}',
        '--fee', str(FEE), '--cache', 'none', '--export', 'trades', '--backtest-directory', 'export', '--no-color',
    ]
    run.update(command=['python', '-I', '-X', 'utf8', 'research/tools/iteration/replay.py', '--engine', *command],
               staged_feather_sha256=staged_hash)
    env = {key: value for key, value in os.environ.items() if key.upper() in ENV_KEYS}
    log = work / 'engine.log'
    with log.open('wb') as output:
        process = subprocess.run([sys.executable, '-I', '-X', 'utf8', str(Path(__file__).resolve()), '--engine', *command],
                                 cwd=work, env=env, stdout=output, stderr=subprocess.STDOUT, timeout=180, check=False)
    run.update(engine_exit_code=process.returncode, engine_log_sha256=file_hash(log))
    if process.returncode:
        raise ValueError(f'Freqtrade exited {process.returncode}. See {log.relative_to(ROOT)}')
    if file_hash(data_file) != staged_hash or any((work / path).read_bytes() != value for path, value in staged.items()):
        raise ValueError('Staged immutable inputs changed during replay')
    archive, = (work / 'export').glob('backtest-result-*.zip')
    run.update(engine_archive=archive.relative_to(work).as_posix(), engine_archive_sha256=file_hash(archive))
    with ZipFile(archive) as bundle:
        results = json.loads(bundle.read(archive.with_suffix('.json').name))['strategy']
        for name, path in SOURCES.items():
            if bundle.read(f'{archive.stem}_{name}.py') != staged[f'strategy/{path.name}']:
                raise ValueError(f'Exported source differs for {name}')
    if set(results) != set(SOURCES):
        raise ValueError('Unexpected paired strategies in engine export')
    run['results'] = {name: audit_result(name, results[name], candles) for name in SOURCES} | benchmarks(candles)


def replay(plan_only=False):
    report = {
        'schema_version': 1, 'hypothesis_id': 'DONCHIAN-ENTRY-72-AMENDMENT-1',
        'started_at_utc': datetime.now(UTC).isoformat(), 'runs': [],
        'limitations': [
            'Calendar coverage is reduced by selecting a complete segment per fold. 2024 is diagnostic only.',
            'Current Kraken market metadata frozen at experiment preparation governs tick and size precision throughout history.',
            'The adverse-execution stress reprices fixed actual simulated orders. Historical spreads, depth, slippage and fill probabilities remain unmeasured.',
            'Marked drawdown samples hourly closes and cash after the final liquidation. Intrahour risk remains unmeasured. The last hourly candle may trigger a native stop before forced liquidation.',
            'Independent reset folds and fixed stake. Outcomes characterize this historical sample. All 2026 OHLCV and the prospective holdout remain excluded.',
        ],
    }
    base = ROOT / 'data/replays'
    base.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(prefix='donchian72-', dir=base))
    report['local_artifacts'] = work.relative_to(ROOT).as_posix()
    output = work / 'report.json'
    try:
        folds, frozen_split, frame, staged = load_trial(report)
        dates = frame['date'].tolist()
        for fold in folds:
            run = {**fold, 'status': 'planned'}
            report['runs'].append(run)
            run['selection'] = select_fold(dates, fold)
            expected = frozen_split[fold['id']]
            if {key: run['selection'][key] for key in expected} != expected:
                raise ValueError(f'Fold {fold["id"]} changed from the frozen eligibility split')
        for run in report['runs']:
            try:
                if not plan_only:
                    directory = work / run['id']
                    directory.mkdir()
                    run_fold(directory, run, frame, staged)
                    run['status'] = 'complete'
            except (KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
                run.update(status='failed', error=str(error))
        report['validation'] = decision(report['runs']) if not plan_only else {'decision': 'NOT_RUN'}
    except (KeyError, ValueError, OSError) as error:
        report['validation'] = {'decision': 'INCONCLUSIVE', 'reason': str(error)}
    output.write_bytes((json.dumps(report, indent=2, allow_nan=False) + '\n').encode())
    print(output)
    failed = report['validation']['decision'] == 'INCONCLUSIVE' or any(run['status'] == 'failed' for run in report['runs'])
    return int(failed)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--engine']:
        engine(sys.argv[2:])
    elif sys.argv[1:] in ([], ['--plan']):
        raise SystemExit(replay(plan_only=sys.argv[1:] == ['--plan']))
    else:
        raise SystemExit('Usage: replay.py [--plan]')
