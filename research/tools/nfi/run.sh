#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd -P)
adapter="$repo/research/tools/nfi/offline.py"
runner="$repo/data/nfi/runner"
cache="$HOME/.cache/quant-lab/nfi"
sites="$cache/venv/lib/python3.12/site-packages"
assets="$runner/kraken-assets.json"
pin=cdde45d5b5a2d1c3de23922182801dfd2f51e4833822fd95b721258a9606a09c
lock=0a8f78d3f3313883c1dcf4c331c003dd1a3cffad859634e8e81c5274ddad5f2c

cd "$repo"
sha256sum --check --status <<<"$lock  uv.lock"
if [[ ${1:-} == prepare && $# == 1 ]]; then
    mkdir -p -- "$cache"
    export UV_CACHE_DIR="$cache/downloads" UV_PYTHON_INSTALL_DIR="$cache/python"
    export UV_PROJECT_ENVIRONMENT="$cache/venv" UV_LINK_MODE=copy
    uv=${UV_BIN:-"$HOME/.local/bin/uv"}
    flock --nonblock "$cache/job.lock" "$uv" sync --locked --no-dev --python 3.12.10 --managed-python
    exit
fi

mode=backtest
if [[ ${1:-} == probe ]]; then
    shift
    mode=probe
fi
if [[ $# != 6 ]]; then
    echo "Usage: run.sh prepare | run.sh [probe] CONFIG CANDLES STRATEGY PAIRS NEW_OUTPUT TIMERANGE" >&2
    exit 2
fi
if [[ $EUID == 0 ]]; then
    echo "Use an unprivileged Linux user." >&2
    exit 2
fi

config=$(realpath -e -- "$1")
candles=$(realpath -e -- "$2")
strategy=$(realpath -e -- "$3")
pairs=$(realpath -e -- "$4")
output=$(realpath -m -- "$5")
timerange=$6
[[ -f $config && -d $candles && -f $strategy && -f $pairs && -f $assets ]]
[[ $(dirname -- "$output") == "$runner" && $timerange =~ ^[0-9]{8}-[0-9]{8}$ ]]
sha256sum --check --status <<<"$pin  $strategy"
python_home=$(dirname -- "$(dirname -- "$(realpath -e -- "$cache/venv/bin/python")")")
[[ $python_home == "$cache/python/cpython-3.12.10-linux-x86_64-gnu" && -d $sites ]]
mkdir -- "$output"

# ponytail: use one CPU and a global lock for this one research runner.
cpu=$(awk '/^Cpus_allowed_list:/ {split($2, cpus, /[-,]/); print cpus[1]}' /proc/self/status)
mounts=()
if [[ $mode == backtest ]]; then
    mounts=(--ro-bind "$strategy" /inputs/strategy/NostalgiaForInfinityX8.py)
fi
ulimit -c 0 -f 131072 -n 256 -t 300 -v 6291456
flock --nonblock --close "$cache/job.lock" \
    timeout --kill-after=5s 360s taskset -c "$cpu" \
    bwrap --unshare-all --unshare-user --unshare-cgroup --disable-userns \
    --assert-userns-disabled --cap-drop ALL --die-with-parent --new-session --seccomp 3 \
    --clearenv --setenv HOME /scratch --setenv TMPDIR /scratch --setenv TZ UTC \
    --setenv LC_ALL C.UTF-8 --setenv PYTHONHASHSEED 0 --setenv PYTHONPATH /engine \
    --setenv OPENBLAS_NUM_THREADS 1 --setenv OMP_NUM_THREADS 1 --setenv MKL_NUM_THREADS 1 \
    --setenv NUMEXPR_NUM_THREADS 1 --setenv ARROW_IO_THREADS 1 \
    --ro-bind /usr/lib/x86_64-linux-gnu /usr/lib/x86_64-linux-gnu \
    --symlink usr/lib /lib --symlink usr/lib/x86_64-linux-gnu /lib64 \
    --ro-bind "$python_home" /python --ro-bind "$sites" /engine \
    --ro-bind "$adapter" /offline.py \
    --ro-bind "$config" /inputs/config.json --ro-bind "$candles" /inputs/candles \
    --ro-bind "$pairs" /inputs/pairs.json --ro-bind "$assets" /inputs/assets.json \
    "${mounts[@]}" --proc /proc --remount-ro /proc --dev /dev \
    --size 134217728 --tmpfs /scratch --bind "$output" /output --remount-ro / \
    --chdir /scratch -- /python/bin/python3.12 -s -P -B -u /offline.py "$mode" "$timerange" \
    3< <(/usr/bin/python3 -I -B "$adapter" seccomp) </dev/null >"$output/console.log" 2>&1
