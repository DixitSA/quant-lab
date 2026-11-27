import argparse
import json
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp
from zipfile import ZipFile

from market_data import CANDLES, HOUR, PAIR, ROOT, TIMEFRAME, digest, json_bytes, load, utc_iso
from paper import check_config

ENGINE = '2026.10'
STRATEGY = 'BtcTrend'
WARMUP = 49
FEE = 0.008
CONFIG = Path('configs/paper.json')
STRATEGY_SOURCE = Path('user_data/strategies/BtcTrend.py')


def export_summary(archive, start, end):
    with ZipFile(archive) as bundle:
        result = json.loads(bundle.read(archive.with_suffix('.json').name))['strategy'][STRATEGY]
    if (result['backtest_start_ts'], result['backtest_end_ts']) != (start * 1000, end * 1000):
        raise ValueError('Freqtrade used different backtest dates')
    if result['pairlist'] != [PAIR]:
        raise ValueError('Freqtrade used a different pair list')
    trades = result['trades']
    if any(trade['fee_open'] != FEE or trade['fee_close'] != FEE for trade in trades):
        raise ValueError('Freqtrade applied different fees')
    return {
        'trade_count': result['total_trades'],
        'trades_sha256': digest(json_bytes(trades)),
        'profit_usd': result['profit_total_abs'],
        'return_ratio': result['profit_total'],
        'starting_balance_usd': result['starting_balance'],
        'ending_balance_usd': result['final_balance'],
        'closed_trade_drawdown_ratio': result['max_drawdown_account'],
    }


def run_once(work, label, expected_hashes, start, end):
    export = work / label
    export.mkdir()
    args = [
        '-I', '-X', 'utf8', '-m', 'freqtrade', 'backtesting', '--config', 'paper.json', '--strategy', STRATEGY,
        '--strategy-path', 'strategy', '--userdir', 'user_data', '--datadir', 'candles',
        '--data-format-ohlcv', 'json', '--pairs', PAIR, '--timeframe', TIMEFRAME,
        '--timerange', f'{start}-{end}', '--fee', str(FEE), '--cache', 'none',
        '--export', 'trades', '--backtest-directory', label, '--no-color',
    ]
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith('FREQTRADE__')}
    for path, expected in expected_hashes.items():
        if digest(path.read_bytes()) != expected:
            raise ValueError(f'Replay input digest changed: {path.name}')
    with (export / 'engine.log').open('wb') as log:
        result = subprocess.run(
            [sys.executable, *args], cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT,
            timeout=180, check=False,
        )
    if result.returncode:
        raise ValueError(f'Freqtrade exited {result.returncode}; see {export / "engine.log"}')
    for path, expected in expected_hashes.items():
        if digest(path.read_bytes()) != expected:
            raise ValueError(f'Replay input digest changed: {path.name}')
    archive, = export.glob('backtest-result-*.zip')
    return {
        'command': ['python', *args],
        'archive': archive.relative_to(work).as_posix(),
        'archive_sha256': digest(archive.read_bytes()),
        'engine_log_sha256': digest((export / 'engine.log').read_bytes()),
        'ohlcv_sha256': expected_hashes[work / 'candles' / CANDLES],
        'result': export_summary(archive, start, end),
    }


def replay(manifest_path, work, report):
    manifest, files = load(manifest_path)
    candles = json.loads(files[CANDLES])
    if len(candles) < WARMUP + 3:
        raise ValueError(f'At least {WARMUP + 3} closed candles are required')
    start = candles[WARMUP][0] // 1000
    end = candles[-1][0] // 1000
    engine_version = version('freqtrade')
    if engine_version != ENGINE:
        raise ValueError(f'Expected Freqtrade {ENGINE}; found {engine_version}')
    config = (ROOT / CONFIG).read_bytes()
    settings = json.loads(config)
    check_config(settings, os.environ)
    strategy = (ROOT / STRATEGY_SOURCE).read_bytes()
    inputs = {
        work / 'paper.json': config,
        work / 'strategy' / STRATEGY_SOURCE.name: strategy,
        work / 'candles' / CANDLES: files[CANDLES],
    }
    (work / 'user_data').mkdir()
    for path, data in inputs.items():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    expected_hashes = {path: digest(data) for path, data in inputs.items()}
    if expected_hashes[work / 'candles' / CANDLES] != manifest['ohlcv_sha256']:
        raise ValueError('Replay candle bytes differ from the snapshot')
    report.update({
        'snapshot': manifest,
        'execution': {
            'engine': engine_version,
            'python': platform.python_version(),
            'platform': platform.system(),
            'ccxt': version('ccxt'),
            'source_sha256': {
                path.as_posix(): digest((ROOT / path).read_bytes().replace(b'\r\n', b'\n'))
                for path in (CONFIG, STRATEGY_SOURCE, Path('uv.lock'), Path('scripts/replay.py'),
                             Path('scripts/market_data.py'), Path('scripts/paper.py'))
            },
            'fee_per_side': FEE,
            'warmup_rows': WARMUP,
            'timerange': f'{start}-{end}',
            'start_utc': utc_iso(start),
            'end_utc': utc_iso(end),
        },
        'assumptions': [
            'Rolling snapshot used for an engineering smoke test, with no parameter search or holdout.',
            'Spot, long or cash. Freqtrade simulates orders from hourly OHLCV using its documented fill and stop rules.',
            'Fee charged at entry and exit. No spread, slippage, order-book depth or live-fill claims.',
            'Freqtrade uses current public Kraken market metadata, including trade precision and limits, at replay time.',
            'Archive digests identify individual exports. Result and trade digests exclude wall-clock run metadata.',
        ],
        'runs': [],
    })
    for label in ('run-1', 'run-2'):
        report['runs'].append(run_once(work, label, expected_hashes, start, end))
    first, second = (run['result'] for run in report['runs'])
    report['determinism'] = {
        'match': first == second,
        'result_sha256': [digest(json_bytes(result)) for result in (first, second)],
    }
    if first != second:
        raise ValueError('Independent Freqtrade results differ')
    entry_price, exit_price = candles[WARMUP + 1][1], candles[-1][1]
    btc_return = exit_price / entry_price * (1 - FEE) / (1 + FEE) - 1
    capital = first['starting_balance_usd']
    report['benchmarks'] = {
        'cash': {'return_ratio': 0, 'ending_balance_usd': capital},
        'btc_buy_and_hold_matched_stake': {
            'stake_usd': settings['stake_amount'],
            'return_ratio': settings['stake_amount'] * btc_return / capital,
            'ending_balance_usd': capital + settings['stake_amount'] * btc_return,
        },
        'btc_buy_and_hold': {
            'entry_utc': utc_iso(start + HOUR), 'entry_open_usd': entry_price,
            'exit_utc': utc_iso(end), 'exit_open_usd': exit_price,
            'return_ratio': btc_return, 'ending_balance_usd': capital * (1 + btc_return),
            'assumptions': 'All starting cash, fractional BTC, same per-side fee, no spread or slippage.',
        },
    }


def main():
    parser = argparse.ArgumentParser(description='Run and compare two Freqtrade backtests of a frozen snapshot')
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    directory = ROOT / 'data' / 'replays'
    directory.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(prefix='replay-', dir=directory))
    report = {'schema_version': 1, 'hypothesis_id': 'H001', 'started_at_utc': datetime.now(UTC).isoformat()}
    try:
        replay(args.manifest, work, report)
        report['status'] = 'completed'
    except Exception as error:
        report['status'] = 'failed'
        report['error'] = str(error)
    output = work / 'report.json'
    output.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(output)
    if report['status'] == 'failed':
        parser.exit(1, report['error'] + '\n')


if __name__ == '__main__':
    main()
