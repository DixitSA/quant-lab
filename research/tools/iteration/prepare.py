"""Restore and verify the frozen Kraken BTC/USD iteration dataset."""

from argparse import ArgumentParser
from datetime import datetime
from hashlib import sha256
from io import BytesIO, RawIOBase, SEEK_CUR, SEEK_END, SEEK_SET
from json import loads
from math import isfinite
from pathlib import Path, PurePosixPath
from subprocess import check_output
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pyarrow as pa
from pyarrow.feather import write_feather

ROOT = Path(__file__).resolve().parents[3]
RECORD = ROOT / 'research/hypotheses/iteration-data.json'
DATA = ROOT / 'data/iteration'
CSV_NAME = 'XBTUSD_60.csv'
FEATHER_NAME = 'BTC_USD-1h.feather'
COLUMNS = ('date', 'open', 'high', 'low', 'close', 'volume')
HOUR = 3600


def fingerprint(payload):
    return {'bytes': len(payload), 'sha256': sha256(payload).hexdigest()}


def verify(payload, expected, name):
    if fingerprint(payload) != expected:
        raise ValueError(f'Digest or byte length mismatch for {name}')


class RangeReader(RawIOBase):
    """Present Kraken's five concatenated ZIP parts to zipfile using bounded ranges."""

    def __init__(self, source):
        self.url_prefix = source['part_url_prefix']
        self.parts = source['part_sizes_bytes']
        self.size = sum(self.parts)
        self.position = 0
        self.transferred = 0

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=SEEK_SET):
        base = {SEEK_SET: 0, SEEK_CUR: self.position, SEEK_END: self.size}[whence]
        if base + offset < 0:
            raise OSError('negative seek')
        self.position = base + offset
        return self.position

    def read(self, count=-1):
        remaining = self.size - self.position
        count = remaining if count < 0 else min(count, remaining)
        if self.transferred + count > 16 * 1024**2:
            raise OSError('archive read budget exceeded')
        result = bytearray()
        while count > 0:
            part, local = divmod(self.position, self.parts[0])
            length = min(count, self.parts[part] - local)
            end = local + length - 1
            interval = f'{local}-{end}'
            raw = check_output([
                'curl', '-fsS', '-D', '-', '--suppress-connect-headers', '--range', interval,
                '--max-time', '30', '--max-filesize', str(length), f'{self.url_prefix}{part:02}',
            ])
            headers, separator, block = raw.partition(b'\r\n\r\n')
            status, *fields = headers.lower().splitlines()
            content_range = f'content-range: bytes {interval}/{self.parts[part]}'.encode()
            if not separator or status.split()[1:2] != [b'206'] or content_range not in fields:
                raise OSError(f'expected HTTP 206 and {content_range!r}')
            if len(block) != length:
                raise OSError('incorrect range length')
            result.extend(block)
            self.position += length
            self.transferred += length
            count -= length
        return bytes(result)


def fetch_member(source):
    with RangeReader(source) as reader, ZipFile(reader) as archive:
        entry, = (entry for entry in archive.infolist() if PurePosixPath(entry.filename).name == CSV_NAME)
        payload = archive.read(entry)  # zipfile validates the member CRC on full read.
        identity = dict(fingerprint(payload), path=entry.filename, zip_crc32=f'{entry.CRC:08x}')
        return payload, identity, reader.transferred


def select_window(payload, start, end):
    rows = []
    for line in BytesIO(payload):
        stamp = int(line.split(b',', 1)[0])
        if start <= stamp < end:
            rows.append(line)
    return b''.join(rows)


def normalize(payload, start, end, missing):
    expected = set(range(start, end, HOUR))
    if start >= end or start % HOUR or end % HOUR or missing - expected:
        raise ValueError('Invalid UTC window or gap manifest')
    expected = sorted(expected - missing)
    lines = payload.splitlines()
    if len(lines) != len(expected):
        raise ValueError('Archive row count differs from the recorded UTC window and gaps')

    rows = []
    for line, expected_stamp in zip(lines, expected, strict=True):
        timestamp, opened, high, low, close, volume, trades = line.split(b',')
        stamp = int(timestamp)
        if stamp != expected_stamp:
            raise ValueError(f'Expected UTC timestamp {expected_stamp}, found {stamp}')
        opened, high, low, close, volume = map(float, (opened, high, low, close, volume))
        if not all(map(isfinite, (opened, high, low, close, volume))):
            raise ValueError(f'Nonfinite OHLCV at {stamp}')
        if not (0 < low <= min(opened, close) <= max(opened, close) <= high and volume > 0 and int(trades) > 0):
            raise ValueError(f'Invalid OHLCV or trade count at {stamp}')
        rows.append((stamp * 1000, opened, high, low, close, volume))

    date, *prices = zip(*rows)
    arrays = [pa.array(date, type=pa.timestamp('ms', tz='UTC'))]
    arrays.extend(pa.array(column, type=pa.float64()) for column in prices)
    sink = pa.BufferOutputStream()
    write_feather(pa.Table.from_arrays(arrays, names=COLUMNS), sink, compression='uncompressed', version=2)
    return sink.getvalue().to_pybytes()


def utc_timestamp(value):
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None or instant.utcoffset().total_seconds() or instant.microsecond:
        raise ValueError(f'Expected a whole-second UTC timestamp, found {value}')
    return int(instant.timestamp())


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--fetch', action='store_true', help='Use Kraken HTTPS ranges to restore the in-window CSV')
    args = parser.parse_args()
    record = loads(RECORD.read_text(encoding='utf-8'))
    window = record['window']
    start, end = (utc_timestamp(window[key]) for key in ('start_utc', 'end_utc_exclusive'))
    missing = set(map(utc_timestamp, window['missing_hour_opens_utc']))
    files = record['files']
    if args.fetch:
        member, identity, transferred = fetch_member(record['source'])
        if identity != record['source']['member']:
            raise ValueError('Kraken archive member identity changed')
        payload = select_window(member, start, end)
        print(f'Verified ZIP member CRC and SHA-256 using {transferred:,} archive bytes.')
    else:
        payload = (DATA / CSV_NAME).read_bytes()

    verify(payload, files[CSV_NAME], CSV_NAME)
    feather = normalize(payload, start, end, missing)
    verify(feather, files[FEATHER_NAME], FEATHER_NAME)
    DATA.mkdir(parents=True, exist_ok=True)
    contents = {DATA / CSV_NAME: payload, DATA / FEATHER_NAME: feather}
    for path in contents:
        if path.exists():
            verify(path.read_bytes(), files[path.name], path.name)

    with TemporaryDirectory(dir=DATA) as temporary:
        for path, content in contents.items():
            if not path.exists():
                staged = Path(temporary) / path.name
                staged.write_bytes(content)
                staged.replace(path)
    print(f'Verified {(end - start) // HOUR - len(missing):,} BTC/USD hourly candles in {DATA / FEATHER_NAME}, '
          f'with {len(missing)} recorded missing opens.')


if __name__ == '__main__':
    main()
