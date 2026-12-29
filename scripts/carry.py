"""Delta-neutral funding-carry harvester and honest backtester.

The structural trade: hold spot long + perp short in equal notional (delta
neutral, so spot/perp price moves cancel). The perp short *receives* the
funding payment whenever funding is positive, which it is on average because
leveraged longs pay to hold their position. That average is a genuine risk
premium -- not a chart pattern -- so it is worth measuring honestly.

Honest means: round-trip fees on BOTH legs, capital diluted by the margin the
short leg must post, the FULL funding series including the negative stretches
that happen in sell-offs, and the realised drawdown of the net equity curve.
A naive carry backtest looks like free money; this one is built to find the
tail that eats the premium.

Data: Hyperliquid `fundingHistory` (public, free, US-accessible), hourly,
paginated and cached to sqlite. No key, no login.

Nothing here touches the sealed forward engine. Confirmed carry edges are
written by the caller to the gitignored vault, never to the public repo.
"""

import argparse
import json
import sqlite3
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HL_INFO = 'https://api.hyperliquid.xyz/info'
HOUR_MS = 3_600_000

# Honest cost assumptions (Hyperliquid, taker, conservative):
#   perp taker ~0.045%, spot taker ~0.07%; round trip = 2 legs in + 2 legs out.
ROUND_TRIP_BPS = 2 * (4.5 + 7.0)          # = 23 bps of notional, all-in entry+exit
MARGIN_FRAC = 0.25                         # 4x cap on the short leg: liquidation buffer
CASH_APR = 0.045                           # risk-free bar the carry must clear to matter
HOURS_YEAR = 24 * 365
# The funding series cannot see basis dislocation, delta-rebalancing slippage,
# or the fat tail where a short perp is auto-deleveraged in a squeeze. None of
# that shows up in a pure funding backtest, so a flat, deliberately conservative
# haircut stands in for it. This is an ASSUMPTION, not a measurement -- it is
# the knob that keeps the result honest. Tune it with live fills, don't trust it.
# ponytail: constant drag knob; replace with measured basis/slippage once trading.
RISK_HAIRCUT_APR = 0.02


def _post(body, timeout=30):
    req = urllib.request.Request(
        HL_INFO, data=json.dumps(body).encode(),
        headers={'Content-Type': 'application/json',
                 'User-Agent': 'quant-lab-research/1'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def coins(limit=None):
    names = [u['name'] for u in _post({'type': 'meta'})['universe']]
    return names[:limit] if limit else names


def fetch_funding(cache_db, coin, days):
    """Page hourly funding for one coin into a local cache, incrementally."""
    cache_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(cache_db)
    con.execute('CREATE TABLE IF NOT EXISTS funding '
                '(coin TEXT, ts INTEGER, rate REAL, premium REAL, PRIMARY KEY (coin, ts))')
    now = int(time.time() * 1000)
    have_max = con.execute('SELECT max(ts) FROM funding WHERE coin=?', (coin,)).fetchone()[0]
    start = max(now - days * 86_400_000, (have_max + HOUR_MS) if have_max else 0)
    added = 0
    while start < now:
        rows = _post({'type': 'fundingHistory', 'coin': coin, 'startTime': start})
        rows = [r for r in rows if r['time'] < now]
        if not rows:
            break
        con.executemany(
            'INSERT OR IGNORE INTO funding VALUES (?,?,?,?)',
            [(coin, int(r['time']), float(r['fundingRate']), float(r.get('premium', 0.0)))
             for r in rows])
        added += len(rows)
        nxt = int(rows[-1]['time']) + HOUR_MS
        if nxt <= start:
            break
        start = nxt
    con.commit()
    rows = con.execute('SELECT ts, rate FROM funding WHERE coin=? ORDER BY ts', (coin,)).fetchall()
    con.close()
    return [float(r) for _, r in rows]


# ---- honest backtest -------------------------------------------------------

def backtest(rates, round_trip_bps=ROUND_TRIP_BPS, margin_frac=MARGIN_FRAC,
             entry_apr=None, exit_apr=None, lookback=72):
    """Simulate $1 notional delta-neutral carry over an hourly funding series.

    entry_apr/exit_apr: if set, only hold when the trailing `lookback`-hour
    funding (annualised) is above entry_apr, exit below exit_apr -- a
    thresholded harvester that tries to sit out negative-funding regimes.
    If entry_apr is None, it is an always-in carry (the structural baseline).

    Returns net APR on *capital* (notional diluted by the short-leg margin),
    max drawdown of the net equity curve, fraction of held hours with negative
    funding, number of round trips, and fraction of time in market.
    """
    if not rates:
        return None
    rt = round_trip_bps / 10_000.0
    capital = 1.0 + margin_frac          # spot notional + perp margin per $1 notional
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    in_mkt = False
    held = neg = trips = held_hours = 0
    for i, r in enumerate(rates):
        if entry_apr is not None:
            window = rates[max(0, i - lookback):i]
            trail_apr = (sum(window) / len(window)) * HOURS_YEAR if window else 0.0
            if not in_mkt and trail_apr >= entry_apr:
                in_mkt = True
                equity -= rt / 2            # enter: half the round trip
                trips += 1
            elif in_mkt and trail_apr < exit_apr:
                in_mkt = False
                equity -= rt / 2            # exit: other half
        else:
            if not in_mkt:
                in_mkt = True
                equity -= rt / 2
                trips += 1
        if in_mkt:
            equity += r                     # funding accrues on $1 notional (signed)
            held += 1
            neg += (r < 0)
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    if in_mkt:
        equity -= rt / 2                    # close the open position at the end
    hours = len(rates)
    years = hours / HOURS_YEAR
    net_apr = (equity / capital) / years if years else 0.0
    srt = sorted(rates)
    p90 = srt[int(0.90 * (len(srt) - 1))] * HOURS_YEAR    # upside: high-demand regime
    return {
        'net_apr': net_apr,
        'net_apr_hc': net_apr - RISK_HAIRCUT_APR,          # after the honest risk haircut
        'gross_apr': (sum(rates) / hours) * HOURS_YEAR,
        'p90_apr': p90,
        'max_dd': max_dd / capital,
        'neg_frac': neg / held if held else 0.0,
        'trips': trips,
        'in_mkt_frac': held / hours,
        'hours': hours,
    }


def walk_forward(rates, **kw):
    """Calibrate the threshold on the first half, validate on the second.

    Picks the entry/exit APR pair that maximises net_apr in-sample, then
    reports that same rule's OUT-of-sample net_apr and drawdown. An edge that
    only exists in-sample dies here -- which is the point.
    """
    half = len(rates) // 2
    ins, oos = rates[:half], rates[half:]
    if len(ins) < 200 or len(oos) < 200:
        return None
    grid = [(e, e - 0.03) for e in (0.03, 0.05, 0.08, 0.12, 0.18, 0.25)]
    best = None
    for entry_apr, exit_apr in grid:
        r = backtest(ins, entry_apr=entry_apr, exit_apr=exit_apr, **kw)
        if r and (best is None or r['net_apr'] > best[0]['net_apr']):
            best = (r, entry_apr, exit_apr)
    always = backtest(ins, **kw)
    if best is None or always['net_apr'] >= best[0]['net_apr']:
        entry_apr = exit_apr = None        # thresholding did not help: hold always
    else:
        _, entry_apr, exit_apr = best
    oos_r = backtest(oos, entry_apr=entry_apr, exit_apr=exit_apr, **kw)
    oos_r['entry_apr'] = entry_apr
    oos_r['exit_apr'] = exit_apr
    return oos_r


# ---- cross-sectional funding dispersion -----------------------------------
# Absolute carry is regime-dependent (it needs funding to be high). The SPREAD
# between coins' funding is not: some perps pay longs while others pay shorts in
# every regime. Harvest |funding| per coin by taking the side recent funding
# predicts (short perp if funding > 0, long perp if < 0), each leg self-hedged
# with spot, diversified across many coins. The edge exists only if the sign of
# funding PERSISTS -- which a random-sign null (below) must fail to capture.

def load_aligned(cache_db, names):
    """Return (timestamps, {coin: rate}) over timestamps every listed coin shares."""
    con = sqlite3.connect(cache_db)
    series = {}
    for c in names:
        rows = con.execute('SELECT ts, rate FROM funding WHERE coin=? ORDER BY ts', (c,)).fetchall()
        if rows:
            series[c] = dict(rows)
    con.close()
    if len(series) < 2:
        return [], {}
    common = sorted(set.intersection(*(set(s) for s in series.values())))
    return common, {c: [series[c][t] for t in common] for c in series}


def backtest_xsection(aligned, lookback=72, round_trip_bps=ROUND_TRIP_BPS,
                      margin_frac=MARGIN_FRAC, signs=None):
    """Equal-weight diversified funding harvest. Each hour, each coin's position
    side is the sign of its trailing `lookback`-hour funding; realised funding is
    sign * rate (you earn the rate in the direction you bet). `signs` overrides
    the signal with a fixed per-coin,-per-hour sign array -> used for the null.
    Returns net APR on capital and the drawdown of the equal-weight equity curve.
    """
    coins_ = list(aligned)
    n = len(next(iter(aligned.values())))
    if n < 200:
        return None
    rt = round_trip_bps / 10_000.0
    capital = 1.0 + margin_frac
    equity = 0.0
    peak = max_dd = 0.0
    held = {c: 0 for c in coins_}             # current side per coin: -1/0/+1
    trips = 0
    for i in range(n):
        pnl = 0.0
        active = 0
        for ci, c in enumerate(coins_):
            r = aligned[c][i]
            if signs is not None:
                side = signs[ci][i]
            else:
                w = aligned[c][max(0, i - lookback):i]
                side = (1 if sum(w) > 0 else -1) if w else 0
            if side != held[c]:
                # Each coin holds 1/N of the notional, so its costs are 1/N too.
                equity -= rt * (abs(side) + abs(held[c])) / 2 / len(coins_)
                trips += (side != 0)
                held[c] = side
            if side != 0:
                pnl += side * r
                active += 1
        if active:
            equity += pnl / active            # equal weight across active coins
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)
    years = n / HOURS_YEAR
    return {'net_apr': (equity / capital) / years if years else 0.0,
            'max_dd': max_dd / capital, 'trips': trips, 'hours': n, 'coins': len(coins_)}


def walk_forward_xsection(cache_db, names, lookback=72, seed=0):
    """Validate the dispersion harvester out-of-sample against a random-sign null.
    The signal earns only if funding-sign persists; the null (same positions, but
    each coin's side drawn at random and frozen) earns ~0. Edge = signal OOS
    net APR beats the null by a clear margin and is positive."""
    ts, aligned = load_aligned(cache_db, names)
    if not aligned or len(ts) < 500:
        return None
    half = len(ts) // 2
    oos = {c: v[half:] for c, v in aligned.items()}
    real = backtest_xsection(oos, lookback=lookback)
    if real is None:
        return None
    import random as _r
    rng = _r.Random(seed)
    coins_ = list(oos)
    m = len(next(iter(oos.values())))
    # Null: one random side per coin, frozen across the window (no persistence to exploit).
    null_runs = []
    for s in range(20):
        rng2 = _r.Random(seed + s)
        signs = [[(1 if rng2.random() < 0.5 else -1)] * m for _ in coins_]
        nr = backtest_xsection(oos, lookback=lookback, signs=signs)
        if nr:
            null_runs.append(nr['net_apr'])
    null_mean = sum(null_runs) / len(null_runs) if null_runs else 0.0
    null_best = max(null_runs) if null_runs else 0.0
    real['null_mean_apr'] = null_mean
    real['null_best_apr'] = null_best
    real['net_apr_hc'] = real['net_apr'] - RISK_HAIRCUT_APR
    # Same bar as single-coin carry: beat cash after the haircut, and beat luck.
    real['edge'] = real['net_apr_hc'] > CASH_APR and real['net_apr'] > null_best
    real['coins_used'] = coins_
    return real


def scan(cache_db, names, days):
    out = []
    for c in names:
        try:
            rates = fetch_funding(cache_db, c, days)
        except Exception as e:
            print(f'  {c}: fetch failed ({type(e).__name__})')
            continue
        wf = walk_forward(rates)
        if wf is None:
            continue
        wf['coin'] = c
        out.append(wf)
    out.sort(key=lambda r: r['net_apr_hc'], reverse=True)
    return out


# Liquid perps where carry is actually executable at size; carry on a thin perp
# is unharvestable even if the backtest looks good. Breadth across these is the
# evidence that the funding premium is structural, not a single-coin fluke.
LIQUID = {'BTC', 'ETH', 'SOL', 'BNB', 'XRP', 'DOGE', 'AVAX', 'LTC', 'LINK', 'ARB', 'OP'}


def ledger(rows, xsection=None):
    liquid = [r for r in rows if r['coin'] in LIQUID]
    # The honest bar: clears cash AFTER the risk haircut, on a liquid perp, with
    # a tolerable funding drawdown. Breadth = how many liquid perps clear it.
    present = [r for r in liquid if r['net_apr_hc'] > CASH_APR and r['max_dd'] < 0.08
               and r['hours'] > 180 * 24]
    return {
        'as_of': int(time.time()),
        'cash_apr': CASH_APR, 'risk_haircut_apr': RISK_HAIRCUT_APR,
        'round_trip_bps': ROUND_TRIP_BPS, 'margin_frac': MARGIN_FRAC,
        'scanned': len(rows), 'liquid_scanned': len(liquid),
        'present': [r['coin'] for r in present],
        'present_count': len(present),
        'xsection': xsection,          # cross-sectional dispersion harvester, or None
        'rows': rows,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--cache', type=Path, default=ROOT / 'state' / 'funding.sqlite3')
    ap.add_argument('--out', type=Path, default=ROOT / 'state' / 'carry' / 'ledger.json')
    ap.add_argument('--days', type=int, default=365)
    ap.add_argument('--top', type=int, default=0, help='scan only the N first (most liquid) coins; 0 = all')
    ap.add_argument('--liquid', action='store_true', help='scan only the executable liquid universe (fast ticks)')
    args = ap.parse_args(argv)

    names = sorted(LIQUID) if args.liquid else coins(args.top or None)
    print(f'Scanning funding carry over ~{args.days}d across {len(names)} coins '
          f'(cash {CASH_APR:.1%}, haircut {RISK_HAIRCUT_APR:.1%}, round-trip {ROUND_TRIP_BPS:.0f}bps, margin {MARGIN_FRAC:.0%})')
    rows = scan(args.cache, names, args.days)
    # Cross-sectional dispersion harvester over the liquid coins actually fetched.
    have = [r['coin'] for r in rows]
    xs = walk_forward_xsection(args.cache, [c for c in have if c in LIQUID], lookback=168)
    led = ledger(rows, xsection=xs)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(led, indent=2), encoding='utf-8')
    print(f'\n{"coin":<8}{"netAPR":>8}{"afterHC":>9}{"gross":>8}{"p90":>8}{"maxDD":>7}{"neg%":>6}{"inMkt":>7}  rule')
    for r in rows:
        rule = 'always-in' if r['entry_apr'] is None else f'enter>{r["entry_apr"]:.0%}'
        star = ' *' if r['coin'] in led['present'] else ('  ' if r['coin'] in LIQUID else ' .')
        print(f'{r["coin"]:<8}{r["net_apr"]:>8.1%}{r["net_apr_hc"]:>9.1%}{r["gross_apr"]:>8.1%}'
              f'{r["p90_apr"]:>8.0%}{r["max_dd"]:>7.1%}{r["neg_frac"]:>6.0%}{r["in_mkt_frac"]:>7.0%}{star} {rule}')
    print(f'\n{led["present_count"]} liquid perp(s) clear cash+haircut OOS with <8% DD: '
          f'{", ".join(led["present"]) or "none"}')
    print(f'(* = clears the honest bar, . = illiquid/unharvestable at size)')
    if xs:
        print(f'cross-sectional dispersion: OOS net {xs["net_apr"]:.1%} vs null_best '
              f'{xs["null_best_apr"]:.1%} -> edge={xs["edge"]}')
    return led


def _selfcheck():
    # Constant positive funding must yield ~gross minus the single round trip.
    r = backtest([0.00002] * HOURS_YEAR)   # 0.002%/hr -> ~17.5% gross APR
    assert r['gross_apr'] > 0.17 and r['net_apr'] > 0.13, r
    assert r['max_dd'] < 0.01, r           # monotone up: no drawdown
    # All-negative funding: a short-perp carry loses; net APR must be negative.
    bad = backtest([-0.00002] * HOURS_YEAR)
    assert bad['net_apr'] < 0, bad
    # Thresholded harvester sits out a negative block and keeps the positive one.
    mixed = [0.00003] * 2000 + [-0.00005] * 2000 + [0.00003] * 2000
    wf = walk_forward(mixed)
    assert wf is not None and wf['net_apr'] > -0.05, wf
    # Cross-sectional: persistent-sign coins (one always +, one always -) must
    # be harvested positively -- the trailing-sign signal picks the right side.
    pos = [0.00003] * 4000
    neg = [-0.00003] * 4000
    xs = backtest_xsection({'A': pos, 'B': neg}, lookback=48)
    assert xs['net_apr'] > 0.10, xs            # ~|r| on both legs, few flips
    # A random-sign null on the same data should NOT reliably harvest it.
    import random as _r
    rng = _r.Random(0)
    signs = [[(1 if rng.random() < 0.5 else -1)] * 4000 for _ in range(2)]
    nxs = backtest_xsection({'A': pos, 'B': neg}, signs=signs)
    assert nxs['net_apr'] < xs['net_apr'], (nxs, xs)
    # Diversifying over identical coins must not change the return (cost scaling).
    flip = ([0.00003] * 500 + [-0.00003] * 500) * 2
    one = backtest_xsection({'A': flip})['net_apr']
    ten = backtest_xsection({str(k): flip for k in range(10)})['net_apr']
    assert abs(one - ten) < 1e-9, (one, ten)
    print('carry self-check OK')


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == 'selfcheck':
        _selfcheck()
    else:
        main()
