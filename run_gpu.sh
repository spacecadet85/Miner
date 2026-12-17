#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
exec > >(tee "gpu-session-$(date +%Y%m%d-%H%M%S).log") 2>&1
export RUSTICL_ENABLE="${RUSTICL_ENABLE:-radeonsi}"
if ! /usr/bin/python3 -c 'import pyopencl,numpy' 2>/dev/null || ! command -v clinfo >/dev/null || ! compgen -G '/etc/OpenCL/vendors/*.icd' >/dev/null; then
    sudo apt-get update
    sudo apt-get install python3-pyopencl python3-numpy clinfo mesa-opencl-icd
fi
clinfo -l
/usr/bin/python3 -u gpu_bench.py