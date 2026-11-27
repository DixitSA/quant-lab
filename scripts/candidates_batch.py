"""Run the two preregistered hourly candidates and H001 through one Freqtrade invocation."""

import argparse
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
from tempfile import mkdtemp
from zipfile import ZipFile

from market_data import CANDLES, PAIR, ROOT, TIMEFRAME, digest, json_bytes, load, utc_iso
from paper import check_config
from replay import CONFIG, ENGINE, FEE, STRATEGY, WARMUP, export_summary

CLASSES = (STRATEGY, 'DonchianBreakout', 'BandReversion')
PROPOSAL = Path('research/hypotheses/hourly-candidates.json')
REFERENCE = Path('research/experiments/h001-initial.json')


def normalized_sha(path):
    return digest((ROOT / path).read_bytes().replace(b'\r\n', b'\n'))


def trade_metrics(result, candles, start, end):
    if result['pairlist'] != [PAIR] or result['timeframe'] != TIMEFRAME:
        raise ValueError('Unexpected pair or timeframe')
    if (result['backtest_start_ts'], result['backtest_end_ts']) != (start * 1000, end * 1000):
        raise ValueError('Unexpected evaluation range')
    capital = result['starting_balance']
    if capital != 1000 or result['stake_amount'] != 100 or result['max_open_trades_setting'] != 1:
        raise ValueError('Unexpected capital or stake rules')
    traded = {row[0]: row[5] for row in candles}
    by_time = defaultdict(list)
    for trade in result['trades']:
        if (trade['pair'] != PAIR or trade['is_short'] or trade['is_open'] or trade['leverage'] != 1
                or trade['fee_open'] != FEE or trade['fee_close'] != FEE):
            raise ValueError('Unexpected trade direction, fee or state')
        for order in trade['orders']:
            stamp = order['order_filled_timestamp']
            if stamp is None:
                continue
            if not start * 1000 < stamp <= end * 1000 or not traded.get(stamp, 0) > 0:
                raise ValueError('Fill outside the executable window or with no recorded volume')
            by_time[stamp].append(order)

    cash = high = capital
    inventory = drawdown = turnover = exposed = 0
    hours = 0
    for stamp, _, _, _, close, _ in candles[WARMUP:]:
        hours += 1
        for order in by_time[stamp]:
            gross = order['amount'] * order['safe_price']
            turnover += gross
            if order['ft_is_entry']:
                cash -= gross * (1 + FEE)
                inventory += order['amount']
            else:
                cash += gross * (1 - FEE)
                inventory -= order['amount']
        equity = cash + inventory * close * (1 - FEE)
        high = max(high, equity)
        drawdown = max(drawdown, 1 - equity / high)
        exposed += inventory > 1e-8

    pnl = sum(trade['profit_abs'] for trade in result['trades'])
    if (abs(inventory) > 1e-8 or not math.isclose(cash, result['final_balance'], abs_tol=0.01)
            or not math.isclose(capital + pnl, result['final_balance'], abs_tol=0.01)):
        raise ValueError('P&L or filled order cashflow does not reconcile with Freqtrade')
    if result['total_trades'] != len(result['trades']) or result['total_trades'] != sum(result[k] for k in ('wins', 'losses', 'draws')):
        raise ValueError('Trade outcome counts do not reconcile')
    return {
        'trade_count': result['total_trades'],
        'wins': result['wins'], 'losses': result['losses'], 'draws': result['draws'],
        'trades_sha256': digest(json_bytes(result['trades'])),
        'profit_usd': result['profit_total_abs'], 'return_ratio': result['profit_total'],
        'starting_balance_usd': capital, 'ending_balance_usd': cash,
        'closed_trade_drawdown_ratio': result['max_drawdown_account'], 'marked_drawdown_ratio': drawdown,
        'turnover_usd': turnover, 'exposure_ratio_hourly_closes': exposed / hours,
        'force_exits': sum(trade['exit_reason'] == 'force_exit' for trade in result['trades']),
    }


def run(manifest_path, work, report):
    reference = json.loads((ROOT / REFERENCE).read_bytes())
    proposal = json.loads((ROOT / PROPOSAL).read_bytes())
    manifest, files = load(manifest_path)
    if manifest != reference['snapshot']:
        raise ValueError('Expected the exact frozen H001 snapshot')
    candles = json.loads(files[CANDLES])
    start, end = candles[WARMUP][0] // 1000, candles[-1][0] // 1000
    timerange = f'{start}-{end}'
    if timerange != reference['execution']['timerange'] or version('freqtrade') != ENGINE or version('ccxt') != '4.5.94':
        raise ValueError('Unexpected timerange, Freqtrade release or CCXT release')
    config = (ROOT / CONFIG).read_bytes()
    check_config(json.loads(config), {})
    source_paths = {name: Path(f'user_data/strategies/{name}.py') for name in CLASSES}
    source_hashes = {name: normalized_sha(path) for name, path in source_paths.items()}
    trial = {
        'dataset': manifest['dataset_id'],
        'window': f'{timerange}; warmup_rows={WARMUP}',
        'strategy': digest(json_bytes(source_hashes)),
        'execution': f'Freqtrade {ENGINE}; CCXT 4.5.94; config={normalized_sha(CONFIG)}; fee_per_side={FEE}; spread/slippage/liquidity unmodeled',
    }
    if trial != proposal['trial']:
        raise ValueError('Actual inputs do not match the preregistered trial')
    inputs = {work / 'paper.json': config, work / 'candles' / CANDLES: files[CANDLES]}
    inputs.update({work / 'strategy' / path.name: (ROOT / path).read_bytes() for path in source_paths.values()})
    for path, contents in inputs.items():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(contents)
    for directory in ('user_data', 'export'):
        (work / directory).mkdir()
    command = [
        '-I', '-X', 'utf8', '-m', 'freqtrade', 'backtesting', '--config', 'paper.json', '--strategy-list', *CLASSES,
        '--strategy-path', 'strategy', '--userdir', 'user_data', '--datadir', 'candles', '--data-format-ohlcv', 'json',
        '--pairs', PAIR, '--timeframe', TIMEFRAME, '--timerange', timerange, '--fee', str(FEE), '--cache', 'none',
        '--export', 'trades', '--backtest-directory', 'export', '--no-color',
    ]
    report.update({
        'snapshot': manifest, 'preregistration': {'path': PROPOSAL.as_posix(), 'sha256': normalized_sha(PROPOSAL)},
        'trial': trial, 'strategy_sha256_lf': source_hashes,
        'engine': ENGINE, 'ccxt': version('ccxt'), 'python': platform.python_version(), 'platform': platform.system(),
        'source_sha256_lf': {p.as_posix(): normalized_sha(p) for p in (
            CONFIG, Path('uv.lock'), Path('scripts/candidates_batch.py'), Path('scripts/market_data.py'),
            Path('scripts/replay.py'), Path('scripts/paper.py'),
        )},
        'engine_command': ['python', *command], 'start_utc': utc_iso(start), 'last_utc': utc_iso(end),
        'wallet_usd': 1000, 'stake_usd': 100, 'fee_rate_each_side': FEE, 'warmup_rows': WARMUP,
    })
    # Only pass system process basics to the trusted engine. No account, integration or override variables.
    env_keys = {'PATH', 'SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'TEMP', 'TMP', 'LANG', 'LC_ALL'}
    env = {name: value for name, value in os.environ.items() if name.upper() in env_keys}
    log_path = work / 'engine.log'
    with log_path.open('wb') as log:
        subprocess.run([sys.executable, *command], cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT,
                       timeout=180, check=True)
    if any(path.read_bytes() != data for path, data in inputs.items()):
        raise ValueError('Staged inputs changed during replay')
    archive, = (work / 'export').glob('backtest-result-*.zip')
    with ZipFile(archive) as bundle:
        results = json.loads(bundle.read(archive.with_suffix('.json').name))['strategy']
        for name, path in source_paths.items():
            exported = bundle.read(f'{archive.stem}_{name}.py')
            if exported != inputs[work / 'strategy' / path.name]:
                raise ValueError(f'Freqtrade exported unexpected source for {name}')
    if set(results) != set(CLASSES):
        raise ValueError('Unexpected set of strategies in engine export')
    report['archive_sha256'] = digest(archive.read_bytes())
    report['engine_log_sha256'] = digest(log_path.read_bytes())
    report['local_artifacts'] = work.relative_to(ROOT).as_posix()
    report['results'] = {name: trade_metrics(results[name], candles, start, end) for name in CLASSES}
    baseline_digest = digest(json_bytes(export_summary(archive, start, end)))
    report['h001_baseline'] = {'expected': reference['determinism']['result_sha256'][0], 'replayed': baseline_digest}
    report['h001_baseline']['exact_match'] = baseline_digest == report['h001_baseline']['expected']
    passive = candles[-1][1] / candles[WARMUP + 1][1] * (1 - FEE) / (1 + FEE) - 1
    report['benchmarks'] = {
        'cash': {'return_ratio': 0, 'ending_balance_usd': 1000},
        'btc_buy_and_hold_matched_stake': {'return_ratio': passive / 10, 'ending_balance_usd': 1000 + 100 * passive},
        'btc_buy_and_hold': {'return_ratio': passive, 'ending_balance_usd': 1000 * (1 + passive)},
        'passive_fill_convention': 'Open BTC at the first executable hourly open and liquidate at the last open. Same fee, fractional BTC.',
    }
    report['limitations'] = [
        'Each strategy has an independent simulated wallet. Freqtrade used the local closed snapshot and current public Kraken precision and market limits.',
        'Fee-only candle simulation. Spread, slippage, depth and market impact are unmodeled. Marked drawdown uses hourly closing liquidation value after modeled exit fee.',
        'Single mostly falling 28-day engineering sample. No parameter tuning, sensitivity testing, independent holdout or live/paper execution.',
    ]
    if not report['h001_baseline']['exact_match']:
        raise ValueError('BtcTrend baseline differs from prior H001 canonical result')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    directory = ROOT / 'data' / 'replays'
    directory.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(prefix='candidates-', dir=directory))
    report = {'schema_version': 1, 'hypothesis_id': 'HOURLY-CANDIDATES', 'started_at_utc': datetime.now(UTC).isoformat()}
    try:
        run(args.manifest, work, report)
        report['status'] = 'completed'
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        report.update(status='failed', error=str(error))
    output = work / 'report.json'
    output.write_bytes((json.dumps(report, indent=2, allow_nan=False) + '\n').encode())
    print(output)
    if report['status'] == 'failed':
        parser.exit(1, report['error'] + '\n')


if __name__ == '__main__':
    main()
