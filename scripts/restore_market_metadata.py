"""Restore a frozen Kraken market fixture only when its raw digest matches."""

import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    lock = json.loads((ROOT / 'research/hypotheses/breakout-followup-lock.json').read_bytes())
    report = json.loads((ROOT / 'research/experiments/nfi-feasibility.json').read_bytes())
    fixtures = {
        item['path']: (item['source_url'], item['sha256'])
        for item in lock['kraken_metadata'].values()
    }
    fixtures.update({
        item['path']: (item['url'], item['sha256'])
        for item in report['market_metadata']['frozen_http_responses']
    })

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixture', choices=fixtures)
    parser.add_argument('--raw', type=Path, help='Local original, uncompressed HTTP response body')
    args = parser.parse_args(argv)
    url, expected = fixtures[args.fixture]
    target = ROOT / args.fixture
    try:
        if args.raw is None:
            with urlopen(url, timeout=15) as response:
                raw = response.read()
        else:
            raw = args.raw.read_bytes()
        actual = sha256(raw).hexdigest()
        if actual != expected:
            parser.exit(
                1, f'{args.fixture}: SHA-256 mismatch (expected {expected}, got {actual}). '
                'Supply the original raw body with --raw. No file was written.\n'
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = gzip.compress(raw, mtime=0) if target.suffix == '.gz' else raw
        with target.open('xb') as output:
            output.write(payload)
    except FileExistsError:
        parser.exit(1, f'{args.fixture} already exists. Move it aside before restoring.\n')
    except OSError as error:
        parser.exit(1, f'{args.fixture}: {error}\n')
    print(f'Restored {args.fixture} (raw SHA-256 {expected})')


if __name__ == '__main__':
    main()
