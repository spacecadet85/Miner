#!/bin/bash
set -eu
cd "$(dirname "$0")"
out=${1:-v2}
mkdir -p "$out"
build() {
    local name=$1
    shift
    g++ -static -O3 -std=c++20 -pthread -DMINER_ASM "$@" miner.cpp sha_pair.S -o "$out/$name"
}
build baseline
build aligned -DALIGN_LOOP
build early -DEARLY_SCHEDULE
cp bench_v2.py "$out/"