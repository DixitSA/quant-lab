"""Run one Kraken spot backtest with the frozen public CCXT responses."""

import errno
import json
import os
from pathlib import Path
import resource
import socket
import sys


def export_seccomp():
    # WSL can support socket families beyond the network namespace. Only allow Unix
    # sockets, including the event loop's socketpair, and block io_uring setup.
    import ctypes

    class ArgCompare(ctypes.Structure):
        _fields_ = [
            ("argument", ctypes.c_uint),
            ("operation", ctypes.c_int),
            ("data_a", ctypes.c_uint64),
            ("data_b", ctypes.c_uint64),
        ]

    lib = ctypes.CDLL("libseccomp.so.2")
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_rule_add_array.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint, ctypes.POINTER(ArgCompare)
    ]
    lib.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    context = lib.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not context:
        raise RuntimeError("seccomp_init failed")
    deny = 0x00050000 | errno.EPERM  # SCMP_ACT_ERRNO
    non_unix = ArgCompare(0, 1, socket.AF_UNIX, 0)  # SCMP_CMP_NE
    try:
        for name, condition in ((b"socket", non_unix), (b"socketpair", non_unix), (b"io_uring_setup", None)):
            syscall = lib.seccomp_syscall_resolve_name(name)
            if syscall < 0 or lib.seccomp_rule_add_array(context, deny, syscall, int(condition is not None), condition):
                raise RuntimeError(f"Could not install filter rule for {name.decode()}")
        if lib.seccomp_export_bpf(context, sys.stdout.fileno()):
            raise RuntimeError("Could not export seccomp filter")
    finally:
        lib.seccomp_release(context)


def freeze_kraken():
    from copy import deepcopy
    import ccxt
    import ccxt.async_support

    fixtures = {}
    for endpoint, file, expected in (
        ("Assets", "assets", {"XXBT", "XETH", "USDT"}),
        ("AssetPairs", "pairs", {"XBTUSDT", "ETHUSDT"}),
    ):
        payload = json.loads(Path(f"/inputs/{file}.json").read_text())
        if payload["error"] or set(payload["result"]) != expected:
            raise RuntimeError(f"Unexpected Kraken fixture contents for {endpoint}")
        fixtures[endpoint] = payload

    def request(self, path, api=("public",), method="GET", params=None, config=None):
        if tuple(api) != ("public",) or method != "GET" or params or path not in fixtures:
            raise RuntimeError(f"Unexpected CCXT Kraken request: {method} {api} {path}")
        print(f"Replay Kraken public GET {path}")
        return deepcopy(fixtures[path])

    async def async_request(self, path, api=("public",), method="GET", params=None, config=None):
        return request(self, path, api, method, params, config)

    ccxt.kraken.request = request
    ccxt.async_support.kraken.request = async_request


def probe():
    assert os.getuid() != 0
    assert len(os.sched_getaffinity(0)) == 1
    assert os.environ["HOME"] == "/scratch"
    assert all(not Path(path).exists() for path in ("/home", "/mnt", "/run", "/inputs/strategy"))
    assert len(list(Path("/proc").glob("[0-9]*"))) <= 2
    status = Path("/proc/self/status").read_text()
    assert "CapEff:\t0000000000000000" in status
    assert "Seccomp:\t2" in status
    assert resource.getrlimit(resource.RLIMIT_AS) == (6 * 1024**3,) * 2
    assert resource.getrlimit(resource.RLIMIT_CPU) == (300, 300)
    vsock = getattr(socket, "AF_VSOCK", 40)
    for family in (socket.AF_INET, socket.AF_INET6, socket.AF_NETLINK, vsock):
        try:
            with socket.socket(family):
                raise AssertionError(f"Unexpected socket family {family}")
        except OSError as error:
            assert error.errno == errno.EPERM
    for name in ("/inputs/config.json", "/inputs/assets.json", "/inputs/pairs.json", "/offline.py"):
        try:
            os.close(os.open(name, os.O_WRONLY))
        except OSError as error:
            assert error.errno == errno.EROFS
        else:
            raise AssertionError(f"Unexpected writable mount: {name}")

    import ccxt
    import freqtrade
    from freqtrade.commands import Arguments
    from freqtrade.configuration import Configuration
    from freqtrade.enums import RunMode
    from freqtrade.resolvers import ExchangeResolver

    assert freqtrade.__version__ == "2026.10" and ccxt.__version__ == "4.5.94"
    cli = ["backtesting", "--config", "/inputs/config.json", "--userdir", "/scratch/user_data"]
    config = Configuration(Arguments(cli).get_parsed_arg(), RunMode.BACKTEST).get_config()
    exchange = ExchangeResolver.load_exchange(config)
    assert set(exchange.markets) == {"BTC/USDT", "ETH/USDT"}
    for symbol in sorted(exchange.markets):
        market = exchange.markets[symbol]
        assert market["active"] and market["spot"]
        print(f"{symbol}: precision={market['precision']}, limits={market['limits']}")
    print(f"Isolation and Kraken market probe passed for Python {sys.version.split()[0]}, "
          f"Freqtrade {freqtrade.__version__}, CCXT {ccxt.__version__}.")


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "seccomp":
        export_seccomp()
    else:
        Path("/scratch/user_data").mkdir()
        freeze_kraken()
        if mode == "probe":
            probe()
        else:
            from freqtrade.main import main

            assert mode == "backtest"
            main([
                "backtesting", "--config", "/inputs/config.json", "--datadir", "/inputs/candles",
                "--userdir", "/scratch/user_data", "--strategy-path", "/inputs/strategy",
                "--strategy", "NostalgiaForInfinityX8", "--timerange", sys.argv[2],
                "--data-format-ohlcv", "feather", "--cache", "none", "--export", "trades",
                "--backtest-directory", "/output", "--logfile", "/output/freqtrade.log", "--no-color",
            ])
