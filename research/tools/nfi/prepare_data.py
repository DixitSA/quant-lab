"""Prepare the preregistered NFI pilot inputs from frozen Kraken archive members."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps, loads
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / 'data' / 'nfi'
START = datetime(2026, 7, 9, tzinfo=UTC)
END = datetime(2026, 10, 1, tzinfo=UTC)
TIMEFRAMES = {'5': '5m', '15': '15m', '60': '1h', '240': '4h', '1440': '1d'}
COLUMNS = ['date', 'open', 'high', 'low', 'close', 'volume', 'trades']


def main():
    record = loads((ROOT / 'research/experiments/nfi-feasibility.json').read_text(encoding='utf-8'))
    measurements = record['historical_archive']['measurements']
    candles = DATA / 'candles'
    candles.mkdir(exist_ok=True)
    for market, pair in (('XBTUSDT', 'BTC_USDT'), ('ETHUSDT', 'ETH_USDT')):
        for minutes, timeframe in TIMEFRAMES.items():
            archive = DATA / 'archive' / f'{market}_{minutes}.csv'
            if sha256(archive.read_bytes()).hexdigest() != measurements[archive.name]['sha256']:
                raise ValueError(f'Archive digest mismatch for {archive.name}')

            frame = pd.read_csv(archive, names=COLUMNS)
            # Preserve the last traded interval before the requested warm-up boundary for inspection.
            warmup_edge = START - timedelta(minutes=int(minutes) * 710)
            previous = frame.loc[frame['date'] < int(warmup_edge.timestamp()), 'date']
            if previous.empty:
                raise ValueError(f'Missing warm-up coverage for {archive.name}')
            first = previous.iloc[-1]
            frame = frame.loc[frame['date'].between(first, int(END.timestamp()), inclusive='left')].copy()
            frame['date'] = pd.to_datetime(frame['date'], unit='s', utc=True)
            frame.drop(columns='trades').reset_index(drop=True).to_feather(candles / f'{pair}-{timeframe}.feather')

    config = {
        'dry_run': True,
        'dry_run_wallet': 10000,
        'trading_mode': 'spot',
        'margin_mode': '',
        'strategy': 'NostalgiaForInfinityX8',
        'max_open_trades': 6,
        'stake_currency': 'USDT',
        'stake_amount': 'unlimited',
        'tradable_balance_ratio': 0.99,
        'fee': 0.008,
        'force_entry_enable': False,
        'exchange': {'name': 'kraken', 'key': '', 'secret': '', 'pair_whitelist': ['BTC/USDT', 'ETH/USDT'], 'pair_blacklist': []},
        'pairlists': [{'method': 'StaticPairList'}],
        'entry_pricing': {'price_side': 'other', 'use_order_book': False},
        'exit_pricing': {'price_side': 'other', 'use_order_book': False},
        'order_types': {'entry': 'limit', 'exit': 'limit', 'stoploss': 'limit', 'stoploss_on_exchange': False},
        'unfilledtimeout': {'entry': 3, 'exit': 2, 'exit_timeout_count': 0, 'unit': 'minutes'},
        'dataformat_ohlcv': 'feather',
    }
    (DATA / 'config.json').write_bytes((dumps(config, indent=2) + '\n').encode('utf-8'))


if __name__ == '__main__':
    main()
