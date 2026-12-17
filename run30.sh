#!/bin/bash
set -eu
echo 'Starting 30-second paced Radeon replay'
if (( $# )); then
    echo 'Run bash run30.sh with no extra arguments' >&2
    exit 2
fi
cd "$(dirname "$0")"
exec bash ./run_vk_verify.sh --radeon-paced-4m-30s
