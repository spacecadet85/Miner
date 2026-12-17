"""Project Miner software cutoffs in degrees Celsius."""
LIMITS = {'k10temp_Tctl': 88, 'amdgpu_edge': 85,
          'amdgpu_junction': 95, 'amdgpu_mem': 90}


def cutoff(key):
    # Additional Ryzen CCD channels retain the CPU cutoff.
    return LIMITS.get(key, 88)


def checked_celsius(key, sample):
    try:
        raw = int(sample)
    except (ValueError, TypeError):
        raise SystemExit(f'Invalid temperature reading for {key}')
    limit = cutoff(key)
    if raw <= 0 or raw >= limit * 1000:
        raise SystemExit(f'Stopped at {key} {raw/1000:g} C (limit {limit} C)')
    return raw / 1000


def require_channels(temps):
    missing = LIMITS.keys() - temps.keys()
    if missing:
        raise SystemExit('Missing temperature channels: ' + ', '.join(sorted(missing)))


if __name__ == '__main__':
    from gpu_bench import sensors
    temps, _ = sensors()
    for key, path in temps.items():
        print(key, cutoff(key) * 1000, path)
