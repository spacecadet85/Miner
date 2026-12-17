#!/bin/bash
set -eu
cd "$(dirname "$0")"
case "$#:$*" in
    0:|1:4) option=--radeon-combined-5s ;;
    1:8) option=--radeon-combined8-5s ;;
    1:12) option=--radeon-combined12-5s ;;
    1:16) option=--radeon-combined16-5s ;;
    "2:22 unpaced") option=--radeon-combined22-unpaced-5s ;;
    "2:22 1070") option=--radeon-combined22-1070-5s ;;
    1:22) option=--radeon-combined22-5s ;;
    1:23) option=--radeon-combined23-5s ;;
    1:24) option=--radeon-combined24-5s ;;
    *) echo 'Usage: bash run_combined.sh [4|8|12|16|22|23|24] or bash run_combined.sh 22 {1070|unpaced}' >&2; exit 2 ;;
esac
echo "Starting 5-second Radeon replay with ${1:-4} CPU workers"
exec bash ./run_vk_verify.sh "$option"
