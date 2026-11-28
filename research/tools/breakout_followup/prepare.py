"""Restore the bounded official BTC/USD sample using the frozen archive identity."""

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from research.tools.iteration.prepare import CSV_NAME, FEATHER_NAME, fetch_member, normalize, select_window, verify
from research.tools.iteration.replay import normalized_hash


DATA = ROOT / 'data/breakout-followup'
PROTOCOL = Path('research/hypotheses/breakout-followup.json')


def restore(fetch):
    protocol = json.loads((ROOT / PROTOCOL).read_bytes())
    source_path = ROOT / protocol['source']['path']
    if normalized_hash(source_path) != protocol['source']['manifest_sha256_lf']:
        raise ValueError('The official Kraken archive source manifest has changed')
    start, end, missing = (protocol['window'][key] for key in ('start', 'end_exclusive', 'missing_hour_opens'))
    if fetch:
        source = json.loads(source_path.read_bytes())['source']
        member, identity, transferred = fetch_member(source)
        if identity != source['member']:
            raise ValueError('Official archive member identity changed')
        print(f'Verified archive member CRC and SHA-256 with {transferred:,} transferred bytes.')
        csv = select_window(member, start, end)
    else:
        csv = (DATA / CSV_NAME).read_bytes()
    verify(csv, protocol['files'][CSV_NAME], CSV_NAME)
    feather = normalize(csv, start, end, set(missing))
    verify(feather, protocol['files'][FEATHER_NAME], FEATHER_NAME)
    DATA.mkdir(parents=True, exist_ok=True)
    for name, content in ((CSV_NAME, csv), (FEATHER_NAME, feather)):
        target = DATA / name
        if target.exists():
            verify(target.read_bytes(), protocol['files'][name], name)
        else:
            with target.open('xb') as output:
                output.write(content)
    print(f"Verified {protocol['window']['rows']:,} frozen BTC/USD hourly candles and {len(missing)} missing opens.")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true')
    restore(parser.parse_args().fetch)
