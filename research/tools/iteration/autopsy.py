"""Attribute the saved 2025 Donchian fills without running a strategy."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from json import dumps, loads
from math import fsum, isclose
from pathlib import Path
from statistics import mean, median
from zipfile import ZipFile

from pandas import read_feather

from research.tools.iteration.replay import CANDLES, DATA, FEE, ROOT, STRESS, file_hash, json_hash, normalized_hash


REPLAY = ROOT / 'research/experiments/donchian-entry-72-amendment-1.json'
PARENT = 'DonchianBreakout'
CHILD = 'Donchian72'
HOUR_MS = 3_600_000


@dataclass(frozen=True)
class Trade:
    opened: int
    closed: int
    gross_usd: float
    fee_net_usd: float
    stressed_net_usd: float
    exit_reason: str


def stamp_iso(stamp):
    return datetime.fromtimestamp(stamp / 1000, UTC).isoformat()


def value_trade(raw):
    entry, exit_order = raw['orders']
    cost = entry['amount'] * entry['safe_price']
    proceeds = exit_order['amount'] * exit_order['safe_price']
    gross = proceeds - cost
    fee_net = proceeds * (1 - FEE) - cost * (1 + FEE)
    stress_net = proceeds * (1 - STRESS) * (1 - FEE) - cost * (1 + STRESS) * (1 + FEE)
    if not isclose(fee_net, raw['profit_abs'], abs_tol=0.000001):
        raise ValueError('Filled orders disagree with exported trade P&L')
    return Trade(raw['open_timestamp'], raw['close_timestamp'], gross, fee_net, stress_net, raw['exit_reason'])


def overlaps(a, b):
    return max(a.opened, b.opened) < min(a.closed, b.closed)


def match_entries(parent, child):
    """Reserve equal-time entries, then pair earliest remaining overlapping intervals once."""
    pending = {trade.opened: trade for trade in child}
    matches = []
    unmatched_parent = []
    for trade in parent:
        if trade.opened in pending:
            matches.append(('exact', trade, pending.pop(trade.opened)))
        else:
            unmatched_parent.append(trade)
    leftovers = []
    for trade in unmatched_parent:
        partner = next((item for item in pending.values() if overlaps(trade, item)), None)
        if partner is None:
            leftovers.append(trade)
        else:
            matches.append(('overlap', trade, pending.pop(partner.opened)))
    return sorted(matches, key=lambda pair: pair[1].opened), leftovers, list(pending.values())


def signal_features(candles, opened):
    """Decision is the close of the hour immediately before the saved entry."""
    signal = opened - HOUR_MS

    def prior(count, offset=0):
        starts = range(signal - (count + offset - 1) * HOUR_MS, signal - offset * HOUR_MS + 1, HOUR_MS)
        rows = [candles.get(stamp) for stamp in starts]
        return rows if all(row is not None for row in rows) else []

    decision = candles[signal]
    hour = datetime.fromtimestamp(opened / 1000, UTC).hour
    history = prior(25, offset=1)
    atr_ratio = None
    if history:
        true_ranges = [max(row.high - row.low, abs(row.high - old.close), abs(row.low - old.close))
                       for old, row in zip(history, history[1:])]
        atr_ratio = mean(true_ranges) / history[-1].close
    history = prior(200)
    sma_ratio = decision.close / mean(row.close for row in history) - 1 if history else None
    history = prior(20, offset=1)
    volume_ratio = decision.volume / mean(row.volume for row in history) if history else None
    return hour, atr_ratio, sma_ratio, volume_ratio


def summary(trades):
    metrics = {}
    for name in ('gross_usd', 'fee_net_usd', 'stressed_net_usd'):
        values = [getattr(trade, name) for trade in trades]
        losses = [amount for amount in values if amount < 0]
        metrics[name] = {
            'sum': fsum(values), 'median': median(values) if values else None,
            'min': min(values) if values else None, 'max': max(values) if values else None,
            'wins': sum(amount > 0 for amount in values), 'losses': len(losses),
            'median_loss': median(losses) if losses else None,
            'draws': sum(amount == 0 for amount in values),
        }
    return {'trades': len(trades), 'forced_exits': sum(trade.exit_reason == 'force_exit' for trade in trades), **metrics}


def feature_buckets(trades, candles):
    features = [signal_features(candles, trade.opened) for trade in trades]
    specs = (
        ('decision_close_utc_hour', (8, 16), ('00–07', '08–15', '16–23')),
        ('prior_atr_24_fraction', (0.005, 0.01, 2 * (FEE + STRESS)), ('<0.5%', '0.5–<1%', '1–<1.8%', '>=1.8%')),
        ('decision_close_vs_sma_200', (0,), ('below', 'at_or_above')),
        ('decision_volume_vs_prior_mean_20', (1, 2), ('<1x', '1–<2x', '>=2x')),
    )
    buckets = {}
    for index, (name, boundaries, labels) in enumerate(specs):
        values = [features_row[index] for features_row in features]
        counts = Counter('missing' if value is None else labels[sum(value >= edge for edge in boundaries)]
                         for value in values)
        present = [value for value in values if value is not None]
        buckets[name] = {label: counts[label] for label in (*labels, 'missing')}
        if index > 0:
            buckets[name]['median_observed'] = median(present) if present else None
    return {'trades': len(trades), 'features': buckets}


def read_trades(path, run):
    if file_hash(path) != run['engine_archive_sha256']:
        raise ValueError(f'Archive checksum mismatch for {path}')
    with ZipFile(path) as archive:
        raw = loads(archive.read(path.with_suffix('.json').name))['strategy']
    results = {}
    for name in (PARENT, CHILD):
        baseline = run['results'][name]
        trades = raw[name]['trades']
        if json_hash(trades) != baseline['trades_sha256'] or len(trades) != baseline['closed_trades']:
            raise ValueError(f'Trade checksum or count mismatch for {run["id"]} {name}')
        values = sorted(map(value_trade, trades), key=lambda trade: trade.opened)
        for model, attribute in (('fee_only', 'fee_net_usd'), ('stressed', 'stressed_net_usd')):
            if not isclose(fsum(getattr(trade, attribute) for trade in values), baseline[model]['profit_usd'],
                           abs_tol=0.000001):
                raise ValueError(f'Filled-order ledger does not reconcile for {run["id"]} {name} {model}')
        starts = {trade.opened for trade in values}
        if len(starts) != len(values) or any(a.closed > b.opened for a, b in zip(values, values[1:])):
            raise ValueError(f'Duplicate or overlapping fills within {run["id"]} {name}')
        results[name] = values
    return results


def trade_detail(trade):
    return {'entry_utc': stamp_iso(trade.opened), 'exit_utc': stamp_iso(trade.closed),
            'gross_usd': trade.gross_usd, 'fee_net_usd': trade.fee_net_usd, 'stressed_net_usd': trade.stressed_net_usd}


def best_winner(trades):
    winners = [trade for trade in trades if trade.stressed_net_usd > 0]
    return trade_detail(max(winners, key=lambda item: item.stressed_net_usd)) if winners else None


def outcomes_after_delay(pairs, metric):
    def outcome(trade):
        value = getattr(trade, metric)
        return 'win' if value > 0 else 'loss' if value < 0 else 'draw'

    return dict(sorted(Counter(f'{outcome(a)}_to_{outcome(b)}' for a, b in pairs).items()))


def analyze():
    record = loads(REPLAY.read_bytes())
    feather = DATA / CANDLES
    if file_hash(feather) != record['snapshot_files'][CANDLES]['sha256']:
        raise ValueError('Frozen feature source does not match the replay snapshot')
    frame = read_feather(feather)
    candles = {int(row.date.timestamp() * 1000): row for row in frame.itertuples(index=False)}
    folds = {}
    cohorts = {PARENT: defaultdict(list), CHILD: defaultdict(list)}
    delayed = []
    exact_equal = 0
    validation = [run for run in record['runs'] if run['purpose'] == 'validation']
    if ([run['id'] for run in validation] != ['2025-Q1', '2025-Q2', '2025-Q3', '2025-Q4']
            or any(run['status'] != 'complete' for run in validation)):
        raise ValueError('Expected the four saved 2025 validation segments')
    for run in validation:
        path = ROOT / record['local_artifacts'] / run['id'] / run['engine_archive']
        results = read_trades(path, run)
        parent, child = results[PARENT], results[CHILD]
        matches, missed, unique = match_entries(parent, child)
        delayed.extend((a, b) for kind, a, b in matches if kind == 'overlap')
        exact_equal += sum(a == b for kind, a, b in matches if kind == 'exact')
        groups = {
            PARENT: {'exact': [a for kind, a, _ in matches if kind == 'exact'],
                     'overlap': [a for kind, a, _ in matches if kind == 'overlap'], 'unmatched': missed},
            CHILD: {'exact': [b for kind, _, b in matches if kind == 'exact'],
                    'overlap': [b for kind, _, b in matches if kind == 'overlap'], 'unmatched': unique},
        }
        for name, group in groups.items():
            if sorted((trade for trades in group.values() for trade in trades), key=lambda item: item.opened) != results[name]:
                raise ValueError(f'Matches do not partition every {run["id"]} {name} trade exactly once')
            for key, trades in group.items():
                cohorts[name][key].extend(trades)
        folds[run['id']] = {
            'selection': {key: run['selection'][key] for key in ('start', 'end_exclusive', 'retained_hours')},
            'archive': path.relative_to(ROOT).as_posix(), 'archive_sha256': run['engine_archive_sha256'],
            'trade_sha256': {name: run['results'][name]['trades_sha256'] for name in groups},
            'counts': {name: {key: len(trades) for key, trades in group.items()} for name, group in groups.items()},
            'stressed_net_by_match_usd': {name: {key: fsum(trade.stressed_net_usd for trade in trades)
                                                for key, trades in group.items()} for name, group in groups.items()},
            'unmatched_with_any_overlap': {PARENT: sum(any(overlaps(a, b) for b in child) for a in missed),
                                           CHILD: sum(any(overlaps(a, b) for a in parent) for b in unique)},
            'overlapping_nonexact_entries': [{'parent_entry_utc': stamp_iso(a.opened), 'child_entry_utc': stamp_iso(b.opened),
                                              'delay_hours': (b.opened - a.opened) // HOUR_MS}
                                             for kind, a, b in matches if kind == 'overlap'],
        }

    totals, profiles = {}, {}
    for name, groups in cohorts.items():
        kept = groups['exact'] + groups['overlap']
        all_trades = kept + groups['unmatched']
        for model, attribute in (('fee_only', 'fee_net_usd'), ('stressed', 'stressed_net_usd')):
            expected = record['validation']['aggregate'][name][model]['profit_usd']
            if not isclose(fsum(getattr(trade, attribute) for trade in all_trades), expected, abs_tol=0.000001):
                raise ValueError(f'Aggregated {model} ledger does not reconcile for {name}')
        totals[name] = {key: summary(trades) for key, trades in {**groups, 'matched': kept, 'all': all_trades}.items()}
        for label, trades in (('matched', kept), ('unmatched', groups['unmatched'])):
            totals[name][label]['largest_stressed_winner'] = best_winner(trades)
            profiles[f'{name}_{label}'] = {
                outcome: feature_buckets([trade for trade in trades if sign * trade.stressed_net_usd > 0], candles)
                for outcome, sign in (('winners', 1), ('losers', -1))
            }
    delays_hours = [(b.opened - a.opened) // HOUR_MS for a, b in delayed]
    flipped = [(a, b) for a, b in delayed if a.stressed_net_usd > 0 > b.stressed_net_usd]
    largest_flip = max(flipped, key=lambda pair: pair[0].stressed_net_usd) if flipped else ()
    avoided = cohorts[PARENT]['unmatched']
    return {
        'schema_version': 1, 'evidence': REPLAY.relative_to(ROOT).as_posix(), 'evidence_sha256_lf': normalized_hash(REPLAY),
        'feature_source_sha256': record['snapshot_files'][CANDLES]['sha256'],
        'method': {
            'scope': 'Four saved 2025 validation segments only. Zero new strategy runs or threshold searches.',
            'matching': 'Within each fold reserve exact entry timestamps; pair remaining positively overlapping holding intervals one-to-one in parent then child entry order. A close touching another open is not an overlap. Unmatched fills may overlap already matched fills.',
            'pnl': 'Gross price P&L equals sold less bought notional. Fee net charges 0.8% per side. Stressed net applies 0.10% adverse price per side before fees to the same fills. Winners and losers are strictly positive or negative in their indicated model.',
            'features': 'One hour before entry is the decision candle open; that candle closes at entry. UTC bins use its close time. ATR24 is the simple mean of true ranges for the 24 candles before the decision candle, divided by the prior close. SMA200 uses the 200 closes through the decision close. Volume compares the decision candle with the preceding 20-volume mean.',
            'gaps': 'Required OHLCV hours must all exist in the frozen archive. Earlier uninterrupted hours may precede a replay fold. A gap produces a missing value for the affected feature. No imputation.',
            'limits': 'The four retained folds and outcome-conditioned groups are exploratory. Fills also depend on each wallet being flat; unmatched fills do not prove the alternate breakout signal was absent. No holdout or 2026 candle used.',
        },
        'folds': folds, 'totals': totals,
        'attribution': {
            'identical_exact_pairs': exact_equal,
            'nonexact_entry_delays_hours': {'min': min(delays_hours), 'median': median(delays_hours), 'max': max(delays_hours)},
            'paired_outcomes_after_delay': {metric: outcomes_after_delay(delayed, metric)
                                            for metric in ('gross_usd', 'fee_net_usd', 'stressed_net_usd')},
            'largest_stressed_win_to_loss': {name: trade_detail(trade)
                                             for name, trade in zip((PARENT, CHILD), largest_flip)},
            'worst_avoided_gross_trade': trade_detail(min(avoided, key=lambda trade: trade.gross_usd)),
            'worst_avoided_stressed_trade': trade_detail(min(avoided, key=lambda trade: trade.stressed_net_usd)),
        },
        'signal_profiles_by_stressed_outcome': profiles,
    }


if __name__ == '__main__':
    print(dumps(analyze(), indent=2, ensure_ascii=True, allow_nan=False))
