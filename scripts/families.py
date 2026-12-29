"""A general, costed backtester plus a library of strategy archetypes, so the lab
can test families beyond the sealed vol-regime rule (trend, mean-reversion,
breakout, ...). Every family is scored through the SAME cost model the sealed
forward engine uses -- `research_cycle.account` (0.8% fee + 0.1% adverse price
each side, $100 notional, $1000 wallet) -- so results are directly comparable.

Adding a family is a few lines: define make_signal(params) -> signal(i) and a
parameter grid, then register it in FAMILIES. A `null` family of random entries
is included to measure the false-discovery rate of the whole search.
"""

import random

if __package__:
    from .research_cycle import FEE, HOUR, STRESS, account
else:
    from research_cycle import FEE, HOUR, STRESS, account


# ---- indicators (stdlib, O(n) per series is fine at this scale) ------------

def sma(values, n, i):
    return sum(values[i - n + 1:i + 1]) / n if i >= n - 1 else None


def rsi(values, n, i):
    if i < n:
        return None
    gains = losses = 0.0
    for a, b in zip(values[i - n:i], values[i - n + 1:i + 1]):
        d = b - a
        gains += max(d, 0.0)
        losses += max(-d, 0.0)
    if losses == 0:
        return 100.0
    rs = (gains / n) / (losses / n)
    return 100 - 100 / (1 + rs)


def stdev(values, n, i):
    if i < n - 1:
        return None
    window = values[i - n + 1:i + 1]
    m = sum(window) / n
    return (sum((v - m) ** 2 for v in window) / n) ** 0.5


# ---- strategy archetypes: make_signal(params) -> signal(i)->(enter,exit) ---

def sma_cross(p):
    def signal(closes, highs, lows, i):
        fast, slow = sma(closes, p['fast'], i), sma(closes, p['slow'], i)
        pf, ps = sma(closes, p['fast'], i - 1), sma(closes, p['slow'], i - 1)
        if None in (fast, slow, pf, ps):
            return False, False
        return (pf <= ps and fast > slow), (pf >= ps and fast < slow)
    return signal


def rsi_reversion(p):
    def signal(closes, highs, lows, i):
        r = rsi(closes, p['period'], i)
        if r is None:
            return False, False
        return r <= p['buy_below'], r >= p['sell_above']
    return signal


def donchian_breakout(p):
    def signal(closes, highs, lows, i):
        if i < max(p['entry_n'], p['exit_n']) + 1:
            return False, False
        upper = max(highs[i - p['entry_n']:i])
        lower = min(lows[i - p['exit_n']:i])
        return closes[i] > upper, closes[i] < lower
    return signal


def bollinger_reversion(p):
    def signal(closes, highs, lows, i):
        mid, sd = sma(closes, p['period'], i), stdev(closes, p['period'], i)
        if mid is None or sd is None:
            return False, False
        return closes[i] < mid - p['k'] * sd, closes[i] >= mid
    return signal


def null_random(p):
    rng = random.Random(p['seed'])
    rate = p['rate']
    def signal(closes, highs, lows, i):
        return rng.random() < rate, rng.random() < rate
    return signal


def _grid(axes, rng, n):
    """Random sample of n distinct param dicts from the named axes."""
    import itertools
    keys = list(axes)
    combos = [dict(zip(keys, vals)) for vals in itertools.product(*axes.values())]
    combos = [c for c in combos if _ok(c)]
    rng.shuffle(combos)
    return combos[:n], combos


def _ok(c):
    if 'fast' in c and 'slow' in c:
        return c['fast'] < c['slow']
    if 'buy_below' in c and 'sell_above' in c:
        return c['buy_below'] < c['sell_above']
    return True


FAMILIES = {
    'sma_cross': {'make': sma_cross,
                  'axes': {'fast': [6, 12, 24, 48], 'slow': [48, 72, 96, 168], 'hold_hours': [96, 168, 336]}},
    'rsi_reversion': {'make': rsi_reversion,
                      'axes': {'period': [14, 24, 48], 'buy_below': [20, 30, 40], 'sell_above': [55, 65, 75],
                               'hold_hours': [48, 96, 168]}},
    'donchian_breakout': {'make': donchian_breakout,
                          'axes': {'entry_n': [24, 48, 72, 96], 'exit_n': [12, 24, 48], 'hold_hours': [96, 168, 336]}},
    'bollinger_reversion': {'make': bollinger_reversion,
                            'axes': {'period': [24, 48, 72], 'k': [1.5, 2.0, 2.5], 'hold_hours': [48, 96, 168]}},
}


# ---- general costed scorer (mirrors research_cycle.score's gate) -----------

def simulate(candles, signal, warmup, hold_hours):
    closes = [r[4] for r in candles]
    highs = [r[2] for r in candles]
    lows = [r[3] for r in candles]
    trades = []
    position = None
    for i in range(warmup + 1, len(candles)):
        stamp, opened = candles[i][0], candles[i][1]
        final = i == len(candles) - 1
        enter, leave = signal(closes, highs, lows, i - 1)
        if position is not None:
            buy_stamp, buy_price = position
            held = (stamp - buy_stamp) // HOUR
            if final or held >= hold_hours or leave:
                trades.append([buy_stamp, buy_price, stamp, opened,
                               'forced' if final else 'time' if held >= hold_hours else 'regime'])
                position = None
        elif not final and enter:
            position = stamp, opened
    return trades


def score_family(candles, make, params, warmup, minimum, protocol):
    trades = simulate(candles, make(params), warmup, params.get('hold_hours', 10 ** 9))
    first, last = candles[warmup + 1], candles[-1]
    passive = [[first[0], first[1], last[0], last[1], 'forced']]
    out = {}
    for name, t in (('strategy', trades), ('passive', passive), ('cash', [])):
        out[name] = {m: account(candles, t, warmup, fee, stress)
                     for m, fee, stress in (('gross', 0, 0), ('stressed', FEE, STRESS))}
        out[name]['natural_closes'] = sum(x[-1] != 'forced' for x in t)
    risk = 'max_marked_drawdown_fraction'
    s, ps = out['strategy']['stressed'], out['passive']['stressed']
    hurdle = protocol['minimum_stressed_excess_usd']
    checks = {'enough_natural_closes': out['strategy']['natural_closes'] >= minimum,
              'positive_gross': out['strategy']['gross']['profit_usd'] > 0,
              'stressed_cash_margin': s['profit_usd'] >= hurdle,
              'stressed_passive_margin': s['profit_usd'] - ps['profit_usd'] >= hurdle,
              'stressed_drawdown': s[risk] <= min(protocol['maximum_stressed_drawdown'], ps[risk])}
    decision = ('INCONCLUSIVE' if not checks['enough_natural_closes']
                else 'PASS' if all(checks.values()) else 'REJECT')
    return {'decision': decision, 'stressed_net_usd': round(s['profit_usd'], 2),
            'natural_closes': out['strategy']['natural_closes'],
            'max_drawdown': round(s[risk], 4)}
