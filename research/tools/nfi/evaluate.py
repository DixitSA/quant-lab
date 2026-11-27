"""Reconcile an NFI pilot export against the preregistered archive intervals."""

import argparse
from collections import defaultdict
from hashlib import sha256
from datetime import timedelta
from json import dumps, loads
from math import isclose, isfinite
from pathlib import Path
from zipfile import ZipFile

import pandas as pd

from prepare_data import DATA, END, START

CLASS = 'NostalgiaForInfinityX8'
PAIRS = ('BTC/USDT', 'ETH/USDT')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def evaluate(path):
    with ZipFile(path) as archive:
        export = loads(archive.read(path.with_suffix('.json').name))
        strategy_sha = sha256(archive.read(path.stem + '_' + CLASS + '.py')).hexdigest()
    require(strategy_sha == sha256((DATA / 'upstream' / (CLASS + '.py')).read_bytes()).hexdigest(), 'Unexpected strategy export')
    stats = export['strategy'][CLASS]
    trades = stats['trades']
    require(len(trades) == stats['total_trades'], 'Trade count differs from engine totals')
    require(set(stats['pairlist']) == set(PAIRS), 'Unexpected engine pairlist')
    require(stats['max_open_trades_setting'] == 6, 'Unexpected configured trade slots')
    require(stats['backtest_start_ts'] == START.timestamp() * 1000, 'Unexpected evaluation start')
    require(stats['backtest_end_ts'] == (END.timestamp() - 300) * 1000, 'Unexpected evaluation end')
    at = defaultdict(list)
    by_pair = {pair: [] for pair in PAIRS}
    order_counts = dict.fromkeys(('initial_entries', 'position_adds', 'partial_exits', 'final_exits'), 0)

    archived_prices = {}
    passive_returns = {}
    for pair in PAIRS:
        market = pair.replace('/', '_')
        frame = pd.read_feather(DATA / 'candles' / (market + '-5m.feather')).set_index('date')
        archived_prices[pair] = frame['close'].to_dict()
        first_executable_open = frame.loc[START + timedelta(minutes=5), 'open']
        final_open = frame.loc[END - timedelta(minutes=5), 'open']
        passive_returns[pair] = final_open * 0.992 / (first_executable_open * 1.008) - 1

    for trade in trades:
        pair = trade['pair']
        require(pair in PAIRS and not trade['is_short'] and trade['leverage'] == 1, 'Trade outside pilot scope')
        require(not trade['is_open'], 'Unreconciled open position in engine export')
        require(trade['fee_open'] == trade['fee_close'] == 0.008, 'Unexpected fee')
        require(isfinite(trade['profit_abs']), 'Non-finite P&L')
        by_pair[pair].append(trade['profit_abs'])
        filled = [order for order in trade['orders'] if order['order_filled_timestamp'] is not None]
        entries = sum(order['ft_is_entry'] for order in filled)
        exits = len(filled) - entries
        require(entries >= 1 and exits >= 1, 'Closed trade lacks entry or exit fills')
        order_counts['initial_entries'] += 1
        order_counts['position_adds'] += entries - 1
        order_counts['partial_exits'] += exits - 1
        order_counts['final_exits'] += 1
        for order in filled:
            stamped = order['order_filled_timestamp']
            stamp = pd.Timestamp(stamped, unit='ms', tz='UTC')
            require(START <= stamp < END and stamped % 300_000 == 0, 'Fill outside evaluation grid')
            units, price = order['amount'], order['safe_price']
            require(isfinite(units) and isfinite(price) and units > 0 and price > 0, 'Invalid exported fill')
            at[stamp].append((pair, units, price, order['ft_is_entry']))

    pnl = sum(trade['profit_abs'] for trade in trades)
    require(isclose(pnl, stats['profit_total_abs'], abs_tol=0.01), 'Trade P&L differs from engine total')
    opening = stats['starting_balance']
    require(opening == 10000 and isclose(opening + pnl, stats['final_balance'], abs_tol=0.01), 'Engine cash mismatch')
    wins = sum(trade['profit_abs'] > 0 for trade in trades)
    losses = sum(trade['profit_abs'] < 0 for trade in trades)
    draws = len(trades) - wins - losses
    require((wins, losses, draws) == (stats['wins'], stats['losses'], stats['draws']), 'Win/loss/draw discrepancy')

    cash = peak = opening
    turnover = drawdown = exposed_bars = 0
    inventory = dict.fromkeys(PAIRS, 0.0)
    last = dict.fromkeys(PAIRS, 0.0)
    gaps = []
    periods = pd.date_range(START, END, freq='5min', inclusive='left')
    for stamp in periods:
        for pair, units, price, is_entry in at.get(stamp, []):
            turnover += units * price
            if stamp not in archived_prices[pair]:
                gaps.append({'pair': pair, 'timestamp_utc': stamp.isoformat(), 'side': 'buy' if is_entry else 'sell'})
            inventory[pair] += units if is_entry else -units
            cash += -units * price * 1.008 if is_entry else units * price * 0.992
        for pair in PAIRS:
            last[pair] = archived_prices[pair].get(stamp, last[pair])
        equity = cash + sum(inventory[pair] * last[pair] * 0.992 for pair in PAIRS)
        peak = max(peak, equity)
        drawdown = max(drawdown, (peak - equity) / peak)
        exposed_bars += any(units > 1e-8 for units in inventory.values())

    # Freqtrade precision can leave dust smaller than one lot step after position adjustment.
    require(all(abs(units) < 1e-7 for units in inventory.values()), f'Residual base inventory {inventory}')
    require(isclose(equity, stats['final_balance'], abs_tol=0.05), f'Order-flow reconstruction {equity} differs from engine balance {stats["final_balance"]}')

    return {
        'archive_sha256': sha256(path.read_bytes()).hexdigest(),
        'exported_strategy_sha256': strategy_sha,
        'trades_sha256': sha256(dumps(trades, sort_keys=True).encode()).hexdigest(),
        'total_trades': len(trades), 'wins': wins, 'losses': losses, 'draws': draws,
        'win_rate': wins / len(trades) if trades else None,
        'return_ratio': stats['profit_total'], 'net_pnl_usdt': pnl, 'ending_balance_usdt': stats['final_balance'],
        'closed_trade_drawdown_ratio': stats['max_relative_drawdown'], 'marked_drawdown_ratio': drawdown,
        'engine_wallet_drawdown_ratio': stats['wallet_stats'].get('max_relative_drawdown'),
        'exposure_ratio_5m_closes': exposed_bars / len(periods), 'turnover_usdt': turnover,
        'order_counts': order_counts,
        'per_pair': {pair: {'trades': len(results), 'wins': sum(p > 0 for p in results), 'net_pnl_usdt': sum(results)} for pair, results in by_pair.items()},
        'no_trade_interval_fills': gaps,
        'forced_exits_at_final_open': sum(trade['exit_reason'] == 'force_exit' for trade in trades),
        'reconstructed_ending_equity_usdt': equity,
        'passive_return_ratio_first_executable_open_to_final_open': {
            **passive_returns, 'equal_weight_buy_and_hold': sum(passive_returns.values()) / len(PAIRS),
        },
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    print(dumps(evaluate(parser.parse_args().archive), indent=2))
