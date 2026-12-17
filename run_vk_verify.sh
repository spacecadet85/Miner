#!/bin/bash
set -euo pipefail
printf 'Miner Vulkan launcher starting in %s\n' "$PWD"
usage_error() {
    printf 'Expected one supported option. Received' >&2
    printf ' %q' "$@" >&2
    printf '\nFor the 30-second Radeon replay use bash run30.sh\n' >&2
    exit 2
}
cd "$(dirname "$0")"
export MESA_SHADER_CACHE_DISABLE=true
mode=software
if (( $# )); then
    (( $# == 1 )) || usage_error "$@"
    case "$1" in
        --radeon-one|--radeon-five|--radeon-64|--radeon-1024|--radeon-timed|--radeon-64k|--radeon-scan|--radeon-burst|--radeon-packed|--radeon-packed-256k|--radeon-packed-1m|--radeon-list-1m|--radeon-replay-1s|--radeon-replay-5s|--radeon-power10-5s|--radeon-2m-5s|--radeon-4m-5s|--radeon-host-4m-5s|--radeon-host-4m-15s|--radeon-paced-4m-15s|--radeon-paced-4m-30s|--radeon-paced-4m-60s|--radeon-combined-5s|--radeon-combined8-5s|--radeon-combined12-5s|--radeon-combined16-5s|--radeon-combined22-5s|--radeon-combined22-1070-5s|--radeon-combined22-unpaced-5s|--radeon-combined23-5s|--radeon-combined24-5s) ;;
        --software-64|--software-1024|--software-timed|--software-64k|--software-scan|--software-burst|--software-packed|--software-packed-256k|--software-packed-1m|--software-list-1m|--software-replay-1s|--software-replay-5s|--software-power10-5s|--software-2m-5s|--software-4m-5s|--software-host-4m-5s|--software-host-4m-15s|--software-paced-4m-15s|--software-paced-4m-30s|--software-paced-4m-60s|--software-combined-5s|--software-combined8-5s|--software-combined12-5s|--software-combined16-5s|--software-combined22-5s|--software-combined22-1070-5s|--software-combined22-unpaced-5s|--software-combined23-5s|--software-combined24-5s) ;;
        *) usage_error "$@" ;;
    esac
    mode=${1#--}
fi
exec 9<run_vk_verify.sh
flock -n 9 || { echo "Vulkan launcher already active or lock unavailable"; exit 1; }
log="vk-${mode}-$(date +%Y%m%d-%H%M%S).log"
printf 'Mode %s, log %s/%s\n' "$mode" "$PWD" "$log"
exec > >(tee "$log") 2>&1
echo "Checking thermal sensors"
# Share thresholds with the worker, but independently poll every channel.
channels=$(/usr/bin/python3 -BS miner_thermal.py)
sensors=()
limits=()
labels=()
while read -r name ceiling path; do
    [[ -n $path && $ceiling =~ ^[0-9]+$ ]] || { echo "Invalid sensor configuration"; exit 1; }
    sensors+=("$path")
    limits+=("$ceiling")
    labels+=("$name")
    echo "Stop $name at $((ceiling / 1000)) C"
done <<< "$channels"
check_temp() {
    local i temp
    for i in "${!sensors[@]}"; do
        if ! read -r temp < "${sensors[i]}" || [[ ! $temp =~ ^[0-9]{1,6}$ ]] ||
           ((10#$temp <= 0 || 10#$temp >= limits[i])); then
            echo "Stopped: ${labels[i]} invalid or at limit (reading ${temp:-missing} mC)"
            return 1
        fi
    done
}
check_temp
limit=20s
if [[ $mode == *-combined-5s || $mode == *-combined8-5s || $mode == *-combined12-5s || $mode == *-combined16-5s || $mode == *-combined22-5s || $mode == *-combined22-1070-5s || $mode == *-combined22-unpaced-5s || $mode == *-combined23-5s || $mode == *-combined24-5s ]]; then
    limit=55s
elif [[ $mode == *-paced-4m-60s ]]; then
    limit=95s
elif [[ $mode == *-paced-4m-30s ]]; then
    limit=65s  # Includes scalar setup. Fence timeout unchanged.
elif [[ $mode == *-1m || $mode == *-2m-5s || $mode == *-4m-5s || $mode == *-4m-15s ]]; then
    limit=45s  # Includes up to 12,582,720 scalar checks. Fence timeout is unchanged.
fi
timeout "$limit" /usr/bin/python3 -BSu vk_verify.py "$@" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
while kill -0 "$pid" 2>/dev/null; do
    check_temp || { echo 'Stopped on temperature limit or lost sensor'; exit 1; }
    sleep 0.1
done
status=0
wait "$pid" || status=$?
trap - EXIT
if (( status != 0 )); then
    echo "Worker stopped with status $status. See $log"
    exit "$status"
fi
