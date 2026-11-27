import argparse
import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOTS = ROOT / 'data' / 'snapshots'
URL = 'https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=60'
PAIR = 'BTC/USD'
TIMEFRAME = '1h'
HOUR = 3600
RAW = 'kraken-ohlc.raw.json'
CANDLES = 'BTC_USD-1h.json'
MANIFEST = 'manifest.json'
FILES = (MANIFEST, RAW, CANDLES)
MAX_BYTES = 1_000_000


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()


def utc_iso(seconds):
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def normalize(raw, fetched_at, *, allow_gaps=False):
    payload = json.loads(raw)
    if payload['error'] != []:
        raise ValueError(f"Kraken OHLC error: {payload['error']}")
    result = payload['result']
    if set(result) != {'XXBTZUSD', 'last'}:
        raise ValueError('Unexpected Kraken pair key')
    rows = result['XXBTZUSD']
    # Kraken can return 720 closed candles plus the current candle.
    if not isinstance(rows, list) or not 2 <= len(rows) <= 721:
        raise ValueError('Unexpected Kraken OHLC row count')
    candles = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 8 or type(row[0]) is not int:
            raise ValueError('Malformed Kraken OHLC row or timestamp')
        seconds, *values, count = row
        if seconds <= 0 or seconds % HOUR:
            raise ValueError('Candle timestamp is not aligned to the hour')
        if candles:
            interval = seconds * 1000 - candles[-1][0]
            if interval <= 0 or (interval != HOUR * 1000 and not allow_gaps):
                raise ValueError('Gap, duplicate or out-of-order candle')
        if any(type(value) not in (str, int, float) for value in values):
            raise ValueError('Invalid OHLCV value')
        open_, high, low, close, vwap, volume = map(float, values)
        if not all(math.isfinite(value) for value in (open_, high, low, close, vwap, volume)):
            raise ValueError('Nonfinite OHLCV value')
        if not (0 < low <= min(open_, close) <= max(open_, close) <= high and vwap >= 0 and volume >= 0):
            raise ValueError('Inconsistent OHLCV value')
        if type(count) is not int or count < 0:
            raise ValueError('Invalid trade count')
        candles.append([seconds * 1000, open_, high, low, close, volume])
    forming = int(fetched_at.timestamp()) // HOUR * HOUR
    if candles[-1][0] != forming * 1000:
        raise ValueError('Stale or future Kraken candle; check UTC clock or retry the capture')
    return candles[:-1]


def snapshot(raw, fetched_at):
    candles = normalize(raw, fetched_at)
    data = json_bytes(candles)
    manifest = {
        'schema_version': 1,
        'source_url': URL,
        'fetched_at_utc': fetched_at.isoformat(),
        'pair': PAIR,
        'timeframe': TIMEFRAME,
        'first_open_utc': utc_iso(candles[0][0] // 1000),
        'last_open_utc': utc_iso(candles[-1][0] // 1000),
        'closed_rows': len(candles),
        'raw_sha256': digest(raw),
        'ohlcv_sha256': digest(data),
    }
    manifest['dataset_id'] = digest(json_bytes(manifest))
    return {MANIFEST: json_bytes(manifest), RAW: raw, CANDLES: data}


def verify(files):
    manifest = json.loads(files[MANIFEST])
    fetched_at = datetime.fromisoformat(manifest['fetched_at_utc'])
    if fetched_at.utcoffset() != UTC.utcoffset(None):
        raise ValueError('Expected a UTC fetch timestamp')
    if files != snapshot(files[RAW], fetched_at):
        raise ValueError('Snapshot manifest, raw response or OHLCV does not match')
    return manifest


def load(manifest_path):
    if manifest_path.name != MANIFEST:
        raise ValueError(f'Expected a path to {MANIFEST}')
    files = {name: (manifest_path.parent / name).read_bytes() for name in FILES}
    return verify(files), files


def freeze(files):
    manifest = verify(files)
    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    target = SNAPSHOTS / manifest['dataset_id']
    with TemporaryDirectory(dir=SNAPSHOTS) as temp:
        pending = Path(temp) / 'snapshot'
        pending.mkdir()
        for name, contents in files.items():
            (pending / name).write_bytes(contents)
        try:
            pending.rename(target)
        except OSError:
            if not target.is_dir() or load(target / MANIFEST)[1] != files:
                raise
    return target / MANIFEST


def capture():
    request = Request(URL, headers={'Cache-Control': 'no-cache', 'User-Agent': 'quant-lab/1'})
    with urlopen(request, timeout=30) as response:
        raw = response.read(MAX_BYTES + 1)
        fetched_at = datetime.now(UTC)
    if len(raw) > MAX_BYTES:
        raise ValueError('Kraken response exceeded size limit')
    return freeze(snapshot(raw, fetched_at))


def archive(manifest_path, output):
    _, files = load(manifest_path)
    with ZipFile(output, 'x', compression=ZIP_DEFLATED) as bundle:
        for name, contents in files.items():
            bundle.writestr(name, contents)
    return output


def restore(path):
    with ZipFile(path) as bundle:
        if sorted(bundle.namelist()) != sorted(FILES) or any(
            item.file_size > MAX_BYTES for item in bundle.infolist()
        ):
            raise ValueError('Unexpected snapshot archive contents')
        files = {name: bundle.read(name) for name in FILES}
    return freeze(files)


def main():
    parser = argparse.ArgumentParser(description='Capture, verify or transfer Kraken BTC/USD hourly candles')
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('capture')
    commands.add_parser('verify').add_argument('manifest', type=Path)
    pack = commands.add_parser('archive')
    pack.add_argument('manifest', type=Path)
    pack.add_argument('output', type=Path)
    commands.add_parser('restore').add_argument('archive', type=Path)
    args = parser.parse_args()
    try:
        if args.action == 'capture':
            print(capture())
        elif args.action == 'verify':
            print(load(args.manifest)[0]['dataset_id'])
        elif args.action == 'archive':
            print(archive(args.manifest, args.output))
        else:
            print(restore(args.archive))
    except (ValueError, OSError, BadZipFile, TypeError, KeyError, OverflowError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
