"""The judge: one strict authority that decides whether anything the lab has
found is worth the user's attention. It encodes the bar the user set --
*profitable after honest costs, past its own benchmark, out-of-sample, inside
a drawdown limit, and broad enough not to be a fluke* -- so nobody has to
eyeball the ledgers. Only a candidate that clears every clause of its rule is
`present`; everything else is logged with the exact clause it failed and kept
quiet.

Sources judged:
  - funding carry      state/carry/ledger.json      (structural premium)
  - historical evolver state/evolution/ledger.json  (vol-regime survivors)
  - multi-family disc. state/discovery/ledger.json  (archetypes vs luck)
  - forward loop       state/status.json            (prospective paper gate)

Writes state/judge.json. Returns the verdict. run_forever latches ALERT.txt on
`present`; the dashboard prints the verdict. Nothing here is a trading
authorization -- it decides what is worth a human look, not what to trade.
"""

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / 'state'
MIN_CARRY_BREADTH = 3    # liquid perps that must clear the bar together


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _candidate(name, present, reasons, detail):
    return {'source': name, 'present': present, 'reasons': reasons, 'detail': detail}


def judge_carry(led):
    """Carry is present when several LIQUID perps clear cash after the honest risk
    haircut, out-of-sample, inside the drawdown limit. ledger.ledger() already
    applied exactly that bar, so trust its `present` list; breadth across liquid
    perps is what upgrades it from fluke to structural."""
    if not led:
        return _candidate('funding-carry', False, ['no carry ledger yet'], {})
    present = led.get('present') or []
    n = len(present)
    reasons = []
    if n == 0:
        reasons.append('no liquid perp clears cash+haircut OOS with <8% drawdown')
    else:
        best = max((r for r in led['rows'] if r['coin'] in present),
                   key=lambda r: r['net_apr_hc'])
        reasons.append(f'{n} liquid perp(s) clear the bar: {", ".join(present)}')
        reasons.append(f'best {best["coin"]} {best["net_apr_hc"]:.1%} net-of-haircut APR '
                       f'(gross {best["gross_apr"]:.1%}, maxDD {best["max_dd"]:.1%})')
        reasons.append('structural (broad across liquid perps)' if n >= MIN_CARRY_BREADTH
                       else 'thin breadth -- treat as single-name, not yet structural')
    xs = led.get('xsection')
    if xs:
        reasons.append(f'cross-sectional dispersion OOS {xs["net_apr"]:.1%} vs null_best '
                       f'{xs["null_best_apr"]:.1%} ({"edge" if xs.get("edge") else "no edge / costs dominate"})')
    # Best-of-many coins will clear the bar by luck, so one or two is not enough.
    present_flag = n >= MIN_CARRY_BREADTH or bool(xs and xs.get('edge'))
    return _candidate('funding-carry', present_flag, reasons,
                      {'present': present, 'count': n,
                       'xsection_edge': bool(xs and xs.get('edge')),
                       'haircut_apr': led.get('risk_haircut_apr'),
                       'cash_apr': led.get('cash_apr')})


def judge_evolver(led):
    """A vol-regime survivor is present only if it passed EVERY walk-forward
    fold and its worst holdout fold still cleared costs with money left over."""
    if not led:
        return _candidate('historical-evolver', False, ['no evolver ledger yet'], {})
    confirmed = led.get('confirmed') or []
    survivors = [r for r in confirmed
                 if r.get('folds_passed') == r.get('folds_total')
                 and (r.get('out_of_sample') or {}).get('stressed_net_usd', 0) > 0]
    reasons = ([f'{len(survivors)} survivor(s) passed every fold with positive worst-fold net']
               if survivors else
               [f'{len(confirmed)} confirmed, none clears every fold with positive worst-fold net'])
    return _candidate('historical-evolver', bool(survivors), reasons,
                      {'survivors': len(survivors), 'confirmed': len(confirmed)})


def judge_discovery(led):
    """A discovered archetype beats luck only by a MARGIN over the false-
    discovery null -- a single lucky survivor over a 1-survivor null is noise."""
    if not led:
        return _candidate('multi-family', False, ['no discovery ledger yet'], {})
    real = led.get('real_confirmed') or 0
    null = led.get('null_confirmed') or 0
    present = real > 0 and real >= null + 2
    reasons = [f'real-confirmed {real} vs luck baseline {null} '
               f'({"clears by margin" if present else "within luck"})']
    return _candidate('multi-family', present, reasons, {'real': real, 'null': null})


def judge_forward(status):
    """The prospective forward loop reaching paper-qualified is the sealed
    engine's own gate -- a genuine, lookahead-free signal."""
    if not status:
        return _candidate('forward-loop', False, ['no forward status yet'], {})
    q = bool(status.get('paper_qualified'))
    return _candidate('forward-loop', q,
                      ['paper-qualified (prospective gate reached)' if q
                       else f'phase {status.get("phase")}, not yet paper-qualified'],
                      {'phase': status.get('phase')})


def assess(state=STATE):
    cands = [
        judge_carry(load(state / 'carry' / 'ledger.json')),
        judge_evolver(load(state / 'evolution' / 'ledger.json')),
        judge_discovery(load(state / 'discovery' / 'ledger.json')),
        judge_forward(load(state / 'status.json')),
    ]
    present = [c for c in cands if c['present']]
    return {
        'as_of': int(time.time()),
        'present': bool(present),
        'present_sources': [c['source'] for c in present],
        'candidates': cands,
    }


def main(state=STATE, write=True):
    v = assess(state)
    if write:
        (state).mkdir(parents=True, exist_ok=True)
        (state / 'judge.json').write_text(json.dumps(v, indent=2), encoding='utf-8')
    head = ('PRESENT -> ' + ', '.join(v['present_sources'])) if v['present'] else 'nothing clears the bar'
    print(f'JUDGE: {head}')
    for c in v['candidates']:
        mark = 'PASS' if c['present'] else '  . '
        print(f'  [{mark}] {c["source"]}')
        for r in c['reasons']:
            print(f'         - {r}')
    return v


def _selfcheck():
    # Empty state: judge must find nothing present and must not crash.
    v = assess(Path('/nonexistent-judge-state'))
    assert v['present'] is False and v['present_sources'] == [], v
    # One lucky coin -> not present; three liquid coins together -> present.
    row = {'net_apr_hc': 0.05, 'gross_apr': 0.08, 'max_dd': 0.01}
    for coins, want in ((['LINK'], False), (['BTC', 'ETH', 'LINK'], True)):
        led = {'present': coins, 'rows': [{'coin': c, **row} for c in coins]}
        assert judge_carry(led)['present'] is want, coins
    # Discovery within luck -> not present; clear margin -> present.
    assert judge_discovery({'real_confirmed': 1, 'null_confirmed': 1})['present'] is False
    assert judge_discovery({'real_confirmed': 4, 'null_confirmed': 1})['present'] is True
    print('judge self-check OK')


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == 'selfcheck':
        _selfcheck()
    else:
        main()
